// T-047 (D-101): the feedback outbox reaches the engine – oldest first, a stable client_id per note (written before the
// first send), removed only after the engine's OK, kept on every failure. Synthetic notes only.
import { describe, expect, it } from 'vitest';
import { EngineError } from './cloud';
import { APP_VERSION_MAX, FEEDBACK_OUTBOX_KEY, FEEDBACK_OUTBOX_MAX, RETRY_MINUTES, cleanText, enqueueNote, ensureClientIds, flushOutbox, nextRetryMs, readOutbox, sendOnce, toSend, versionLabel, type FeedbackSend } from './feedback';
import type { Kv } from './shellStore';

function memKv(init: Record<string, string> = {}): Kv & { m: Map<string, string> } {
  const m = new Map(Object.entries(init));
  return { m, get: (k) => m.get(k) ?? null, set: (k, v) => { m.set(k, v); }, del: (k) => { m.delete(k); } };
}
function ids() { let n = 0; return () => `cid-${++n}`; }
const OLD = [   // what the T-013 stub left on a phone: no client_id, `kitchen` = a photo or job id
  { screen: 'photos', text: 'first (oldest)', t: '2026-12-23T06:00:00.000Z', kitchen: '11111111-2222-4333-8444-555555555555' },
  { screen: 'jobs', text: 'second', t: '2026-12-23T06:01:00.000Z' },
];

describe('feedback outbox (T-047)', () => {
  it('sends the outbox oldest first and empties it after each OK', async () => {
    const kv = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify(OLD) });
    const sent: FeedbackSend[] = [];
    const r = await flushOutbox({ kv, newId: ids(), send: async (n) => { sent.push(n); } }, 'u1');
    expect(sent.map((n) => n.text)).toEqual(['first (oldest)', 'second']);
    expect(r).toEqual({ sent: ['cid-1', 'cid-2'], left: 0, stopped: null });
    expect(kv.m.has(FEEDBACK_OUTBOX_KEY)).toBe(false);
    // the older `kitchen` id goes as `ref` (the engine keeps it only if it is the caller's own); never a map
    expect(sent[0]).toEqual({ client_id: 'cid-1', screen: 'photos', text: 'first (oldest)', t: OLD[0]!.t, ref: OLD[0]!.kitchen });
    expect(sent[1]).toEqual({ client_id: 'cid-2', screen: 'jobs', text: 'second', t: OLD[1]!.t });
  });

  it('writes the new client_id to the device BEFORE the first send, so a retry after a lost answer dedupes', async () => {
    const kv = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify(OLD) });
    const seenAtSend: (string | undefined)[][] = [];
    const lost = async () => {
      seenAtSend.push(readOutbox(kv).map((n) => n.client_id));
      throw new EngineError('ENGINE_DOWN', 0);                 // the server may have stored it; the answer was lost
    };
    const r1 = await flushOutbox({ kv, newId: ids(), send: lost }, 'u1');
    expect(seenAtSend[0]).toEqual(['cid-1', 'cid-2']);
    expect(r1).toEqual({ sent: [], left: 2, stopped: 'offline' });
    // the next run (new id maker) sends the SAME ids again
    const sent: string[] = [];
    await flushOutbox({ kv, newId: () => 'never-used', send: async (n) => { sent.push(n.client_id); } }, 'u1');
    expect(sent).toEqual(['cid-1', 'cid-2']);
  });

  it('keeps every note on failure and stops at the first one (no connection, rate limit, login)', async () => {
    for (const [err, why] of [[new EngineError('ENGINE_DOWN', 0), 'offline'], [new Error('fetch failed'), 'offline'],
      [new EngineError('SERVER_ERROR', 503), 'offline'], [new EngineError('RATE_FEEDBACK', 429, null, { minutes: 3 }), 'busy'],
      [new EngineError('AUTH_EXPIRED', 401), 'other'], [new EngineError('NOT_INVITED', 403), 'other']] as const) {
      const kv = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify(OLD) });
      let calls = 0;
      const r = await flushOutbox({ kv, newId: ids(), send: async () => { calls++; throw err; } }, 'u1');
      expect(calls, why).toBe(1);
      expect(r.stopped).toBe(why);
      expect(r.left).toBe(2);
      expect(readOutbox(kv).map((n) => n.text)).toEqual(['first (oldest)', 'second']);
      if (why === 'busy') expect(r.minutes).toBe(3);
    }
  });

  it('a note refused as invalid is marked and cleaned, the notes after it still go; refused again it is dropped', async () => {
    const bad = { screen: 'photos', text: 'bad\u0000 note\u0007', t: 't1' };
    const kv = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify([bad, OLD[1]]) });
    const refuse = async (n: FeedbackSend) => { if (n.client_id === 'cid-1') throw new EngineError('REQUEST_INVALID', 422); };
    const r = await flushOutbox({ kv, newId: ids(), send: refuse }, 'u1');
    expect(r).toEqual({ sent: ['cid-2'], left: 1, stopped: null, kept: ['cid-1'] });
    expect(readOutbox(kv)).toEqual([{ ...bad, text: 'bad note', client_id: 'cid-1', bad: 1 }]);
    // its one retry: refused again (any 4xx-invalid status) → gone, nothing blocks the outbox
    const r2 = await flushOutbox({ kv, newId: ids(), send: async () => { throw new EngineError('SERVER_ERROR', 413); } }, 'u1');
    expect(r2).toEqual({ sent: [], left: 0, stopped: null, dropped: ['cid-1'] });
    expect(kv.m.has(FEEDBACK_OUTBOX_KEY)).toBe(false);
    // the one retry can also succeed (the cleaned text goes)
    const kv3 = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify([{ ...bad, client_id: 'k', bad: 1 }]) });
    const got: string[] = [];
    expect((await flushOutbox({ kv: kv3, newId: ids(), send: async (n) => { got.push(n.text); } }, 'u1')).sent).toEqual(['k']);
    expect(got).toEqual(['bad note']);
  });

  it('control characters (U+0000 and the other C0 except new line / tab) never reach the engine', async () => {
    expect(cleanText('a\u0000b\u0007c\r\nd\te\u001bf\u007fg')).toBe('abc\nd\tefg');
    const kv = memKv();
    const newId = ids();
    enqueueNote({ kv, newId }, { screen: 'ph\u0000otos', text: 'x\u0000y', t: 't' }, null);
    expect(readOutbox(kv)[0]).toMatchObject({ screen: 'photos', text: 'xy' });
    // an old outbox note with U+0000 is cleaned when sent; one with nothing left is dropped, not sent
    kv.set(FEEDBACK_OUTBOX_KEY, JSON.stringify([{ screen: 's', text: 'o\u0000k', t: 't' }, { screen: 's', text: '\u0000\u0001 ', t: 't' }]));
    const sent: string[] = [];
    const r = await flushOutbox({ kv, newId, send: async (n) => { sent.push(n.text); } }, 'u1');
    expect(sent).toEqual(['ok']);
    expect(r.left).toBe(0);
    expect(r.dropped).toEqual(['cid-3']);
  });

  it('retry timer plan: 1, 2, 5, 10 min, then none; a rate limit waits its own minutes; nothing left → none', () => {
    const off = { left: 2, stopped: 'offline' as const };
    expect(RETRY_MINUTES).toEqual([1, 2, 5, 10]);
    expect([0, 1, 2, 3, 4, 9].map((a) => nextRetryMs(a, off))).toEqual([60_000, 120_000, 300_000, 600_000, null, null]);
    expect(nextRetryMs(0, { left: 1, stopped: 'busy', minutes: 3 })).toBe(3 * 60_000 + 5_000);
    expect(nextRetryMs(0, { left: 1, stopped: 'busy', minutes: 500 })).toBe(60 * 60_000 + 5_000);
    expect(nextRetryMs(0, { left: 1, stopped: 'busy' })).toBe(60_000);
    expect(nextRetryMs(0, { left: 1, stopped: 'other' })).toBe(60_000);
    expect(nextRetryMs(0, { left: 0, stopped: 'offline' })).toBeNull();
    expect(nextRetryMs(0, { left: 1, stopped: null })).toBeNull();
  });

  it('removes only the sent note: one added while a send was on its way stays', async () => {
    const kv = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify([OLD[0]]) });
    const newId = ids();
    const r = await flushOutbox({ kv, newId, send: async () => { enqueueNote({ kv, newId }, { screen: 's', text: 'added meanwhile', t: 'x' }, 'u1'); } }, 'u1');
    expect(r.sent).toEqual(['cid-1']);
    expect(readOutbox(kv).map((n) => n.text)).toEqual(['added meanwhile']);
  });

  it("another login's note waits for that login; older notes without one go with the current login", async () => {
    const kv = memKv();
    const newId = ids();
    enqueueNote({ kv, newId }, { screen: 's', text: 'by u2', t: 't' }, 'u2');
    enqueueNote({ kv, newId }, { screen: 's', text: 'no login known', t: 't' }, null);
    const sent: string[] = [];
    const r = await flushOutbox({ kv, newId, send: async (n) => { sent.push(n.text); } }, 'u1');
    expect(sent).toEqual(['no login known']);
    expect(r.left).toBe(1);
    await flushOutbox({ kv, newId, send: async (n) => { sent.push(n.text); } }, 'u2');
    expect(sent).toEqual(['no login known', 'by u2']);
  });

  it('enqueue: own client_id, text cut to 5000, at most 50 kept (oldest dropped), ids sent, never a map', () => {
    const kv = memKv();
    const newId = ids();
    const id = enqueueNote({ kv, newId }, { screen: 'photos', text: 'x'.repeat(6000), t: 't', project_id: 'p1', photo_id: 'ph1' }, 'u1');
    expect(id).toBe('cid-1');
    const n = readOutbox(kv)[0]!;
    expect(n.text.length).toBe(5000);
    expect(n.uid).toBe('u1');
    expect(toSend({ ...n, client_id: id })).toEqual({ client_id: 'cid-1', screen: 'photos', text: n.text, t: 't', project_id: 'p1', photo_id: 'ph1' });
    for (let i = 0; i < FEEDBACK_OUTBOX_MAX + 5; i++) enqueueNote({ kv, newId }, { screen: 's', text: `n${i}`, t: 't' }, null);
    const list = readOutbox(kv);
    expect(list.length).toBe(FEEDBACK_OUTBOX_MAX);
    expect(list.at(-1)!.text).toBe(`n${FEEDBACK_OUTBOX_MAX + 4}`);
    // a local-editor name in `kitchen` is no id: not sent
    expect(toSend({ client_id: 'c', screen: 'editor', text: 't', t: 't', kitchen: 'kitchen-7', base: 'agent' })).toEqual({ client_id: 'c', screen: 'editor', text: 't', t: 't' });
  });

  it('ensureClientIds leaves existing ids alone and a broken outbox reads as empty', () => {
    const kv = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify([{ ...OLD[0], client_id: 'keep' }, OLD[1]]) });
    expect(ensureClientIds({ kv, newId: ids() }).map((n) => n.client_id)).toEqual(['keep', 'cid-1']);
    expect(readOutbox(memKv({ [FEEDBACK_OUTBOX_KEY]: '{not json' }))).toEqual([]);
    expect(readOutbox(memKv({ [FEEDBACK_OUTBOX_KEY]: '{"a":1}' }))).toEqual([]);
  });
});

describe('one tap = one note; app_version on every note (T-057)', () => {
  it('sendOnce: only the first start after open says yes', () => {
    const g = sendOnce();
    expect([g.start(), g.start(), g.start()]).toEqual([true, false, false]);
    g.open();
    expect([g.start(), g.start()]).toEqual([true, false]);
  });

  it('a double tap through the guard puts ONE note in the outbox and sends it once, with app_version', async () => {
    const kv = memKv();
    const newId = ids();
    const g = sendOnce();
    g.open();
    for (let tap = 0; tap < 2; tap++) {
      if (g.start()) enqueueNote({ kv, newId, appVersion: '0.0.0+69be163' }, { screen: 'photos', text: 'one note', t: 't' }, 'u1');
    }
    expect(readOutbox(kv).map((n) => [n.text, n.app_version])).toEqual([['one note', '0.0.0+69be163']]);
    const sent: FeedbackSend[] = [];
    await flushOutbox({ kv, newId, appVersion: '0.0.0+69be163', send: async (n) => { sent.push(n); } }, 'u1');
    expect(sent).toEqual([{ client_id: 'cid-1', screen: 'photos', text: 'one note', t: 't', app_version: '0.0.0+69be163' }]);
  });

  it("a note keeps the version that wrote it; an older note without one gets the sending build's", async () => {
    const kv = memKv({ [FEEDBACK_OUTBOX_KEY]: JSON.stringify([{ ...OLD[1], client_id: 'old' }, { screen: 's', text: 'mine', t: 't', client_id: 'v1', app_version: '0.0.0+aaaaaaa' }]) });
    const sent: FeedbackSend[] = [];
    await flushOutbox({ kv, newId: ids(), appVersion: '0.0.0+bbbbbbb', send: async (n) => { sent.push(n); } }, 'u1');
    expect(sent.map((n) => [n.client_id, n.app_version])).toEqual([['old', '0.0.0+bbbbbbb'], ['v1', '0.0.0+aaaaaaa']]);
  });

  it('versionLabel: no control characters, at most the engine limit, empty → none', () => {
    expect(versionLabel('0.0.0+abc\u0000\n1234')).toBe('0.0.0+abc1234');
    expect(versionLabel('x'.repeat(50))!.length).toBe(APP_VERSION_MAX);
    expect(versionLabel('  ')).toBeUndefined();
    expect(versionLabel(undefined)).toBeUndefined();
    expect(toSend({ client_id: 'c', screen: 's', text: 't', t: 't' }, '')).toEqual({ client_id: 'c', screen: 's', text: 't', t: 't' });
  });
});
