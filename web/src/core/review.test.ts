// T-111 r1: the review store (answers saved with the draft's hash, resume, fix never touches the draft) and the client.
import { describe, expect, it } from 'vitest';
import { ApiError, type Api, type HttpFn, type MapSource } from './api';
import type { MapSpec } from './schema';
import { createEditorStore } from './store';
import { createReviewApi, createReviewStore, nextOpen, reviewFrom, tally, type AnswerBody, type ReviewApi, type ReviewItem } from './review';

const DRAFT: MapSpec = {
  lines: { T: [[0, 100], [600, 100]], B: [[0, 300], [600, 300]], V0: [[0, 0], [0, 400]], V1: [[200, 0], [200, 400]] },
  fronts: [{ id: 'U1', type: 'front', kind: 'door', sides: ['T', 'V1', 'B', 'V0'] }],
};
const IDS = ['k1', 'k2', 'k3'];
const hashOf = (k: string) => k.padEnd(64, '0');

/** The local server as the review sees it: drafts by kitchen (read only), edit copies, the answer log (with hashes). */
function fakeServer(answered: Record<string, ReviewItem['answer']> = {}) {
  const drafts = Object.fromEntries(IDS.map((k) => [k, JSON.stringify(DRAFT)]));
  const hashes: Record<string, string> = Object.fromEntries(IDS.map((k) => [k, hashOf(k)]));
  const edits: Record<string, MapSpec> = {};
  const log: (AnswerBody & { k: string })[] = Object.entries(answered).map(([k, a]) => ({ k, answer: a!, hash: hashes[k]! }));
  const reads: { k: string; edited: boolean }[] = [];
  const latest = (k: string) => [...log].reverse().find((e) => e.k === k && e.hash === hashes[k]);
  const review: ReviewApi = {
    review: async () => {
      const items = IDS.map((k) => ({ id: k, hash: hashes[k]!, answer: latest(k)?.answer ?? null, where: latest(k)?.where ?? null }));
      return { base: 'agent', name: 'review-batch-1', items, next: nextOpen(items) };
    },
    answer: async (k, body) => {
      if (body.hash !== hashes[k]) throw new ApiError('DRAFT_CHANGED', 409);
      if (body.answer === 'fix' && !edits[k]) throw new ApiError('FIX_NOT_SAVED', 409);
      log.push({ k, ...body });
    },
  };
  const api = {
    kitchens: async () => IDS.map((id) => ({ id, maps: ['agent'] as MapSource[], edits: edits[id] ? ['agent'] as MapSource[] : [] })),
    photoUrl: (k: string) => `/photo/${k}`,
    getMap: async (k: string, _s: MapSource, edited: boolean) => { reads.push({ k, edited }); return JSON.parse(edited ? JSON.stringify(edits[k]) : drafts[k]!); },
    saveMap: async (k: string, _b: MapSource, m: MapSpec) => { edits[k] = structuredClone(m); },
    log: async () => {},
    feedback: async () => {},
    history: async () => [],
    getSet: async () => ({ path: 'C:/r', name: 'review-batch-1', kitchens: 3, recent: [] }),
  } as unknown as Api;
  return { review, api, log, drafts, hashes, edits, reads };
}

function setup(answered: Record<string, ReviewItem['answer']> = {}) {
  const srv = fakeServer(answered);
  const editor = createEditorStore(srv.api, () => 1000);
  const r = createReviewStore(srv.review, editor, () => Date.parse('2026-12-26T10:00:00Z'));
  return { ...srv, editor, r };
}

describe('review (T-111)', () => {
  it('opens the first map without an answer, with its draft loaded (not an edit copy)', async () => {
    const { r, editor, reads } = setup();
    await r.getState().load();
    expect(r.getState().phase).toBe('look');
    expect(r.getState().index).toBe(0);
    expect(editor.getState().kitchen).toBe('k1');
    expect(editor.getState().map?.fronts).toHaveLength(1);
    expect(reads.at(-1)).toEqual({ k: 'k1', edited: false });
  });

  it('"Map right" saves the answer with the hash of the draft seen and moves to the next map', async () => {
    const { r, log, editor } = setup();
    await r.getState().load();
    await r.getState().right();
    expect(log).toEqual([{ k: 'k1', answer: 'right', hash: hashOf('k1'), t: '2026-12-26T10:00:00.000Z' }]);
    expect(r.getState().index).toBe(1);
    expect(editor.getState().kitchen).toBe('k2');
    expect(r.getState().items[0]!.answer).toBe('right');
  });

  it('"Wrong" with one optional tap saves the spot; without a tap it saves no spot', async () => {
    const { r, log } = setup();
    await r.getState().load();
    r.getState().tap([5, 5]);                              // a tap outside "where" is ignored
    expect(r.getState().mark).toBeNull();
    r.getState().wrong();
    expect(r.getState().phase).toBe('where');
    r.getState().tap([120.04, 33.36]);
    r.getState().tap([140.04, 43.36]);                     // tapping again moves the one spot
    await r.getState().saveWrong();
    expect(log[0]).toMatchObject({ k: 'k1', answer: 'wrong', where: [140, 43.4] });
    r.getState().wrong();
    await r.getState().saveWrong();
    expect(log[1]).toMatchObject({ k: 'k2', answer: 'wrong', where: null });
    r.getState().wrong();
    r.getState().cancelWhere();
    expect(r.getState().phase).toBe('look');
    expect(log).toHaveLength(2);
  });

  it('resume: after Stop and a new load, it starts at the first map without an answer', async () => {
    const { r, editor } = setup({ k1: 'right', k2: null });
    await r.getState().load();
    expect(r.getState().index).toBe(1);
    expect(editor.getState().kitchen).toBe('k2');
    r.getState().stop();
    expect(r.getState().phase).toBe('stopped');
    await r.getState().load();
    expect(r.getState().phase).toBe('look');
    expect(r.getState().index).toBe(1);
  });

  it('the last answer ends the review; a set with every map answered opens at "done"', async () => {
    const a = setup({ k1: 'right', k3: 'wrong' });
    await a.r.getState().load();
    expect(a.r.getState().index).toBe(1);
    await a.r.getState().right();
    expect(a.r.getState().phase).toBe('done');
    expect(tally(a.r.getState().items)).toEqual({ right: 2, wrong: 1, fix: 0, open: 0 });
    const b = setup({ k1: 'right', k2: 'right', k3: 'right' });
    await b.r.getState().load();
    expect(b.r.getState().phase).toBe('done');
  });

  it('an answer for a draft that changed meanwhile is refused and nothing moves on', async () => {
    const { r, hashes, log } = setup();
    await r.getState().load();
    hashes.k1 = hashOf('k1-new');                         // the engine remapped k1 while it was on screen
    await r.getState().right();
    expect(log).toHaveLength(0);
    expect(r.getState().message?.code).toBe('review.error.draftChanged');
    expect(r.getState().index).toBe(0);
    expect(r.getState().items[0]!.answer).toBeNull();
  });

  it('Fix: edits go to the edit copy (a new file), the draft is never written, then "fix" is logged', async () => {
    const { r, editor, drafts, edits, log, reads } = setup();
    const before = drafts.k1;
    await r.getState().load();
    await r.getState().fix();
    expect(r.getState().phase).toBe('fix');
    await r.getState().doneFix();                          // nothing changed yet: no answer
    expect(r.getState().message?.code).toBe('review.fixNothing');
    expect(log).toHaveLength(0);
    editor.getState().selectFront('U1');
    editor.getState().setKind('drawer');
    await r.getState().doneFix();
    expect(edits.k1?.fronts[0]!.kind).toBe('drawer');
    expect(drafts.k1).toBe(before);
    expect(log).toEqual([expect.objectContaining({ k: 'k1', answer: 'fix', hash: hashOf('k1') })]);
    expect(r.getState().phase).toBe('look');
    expect(r.getState().index).toBe(1);
    await r.getState().go(0);                              // back to k1: the draft is shown again, not the fix
    expect(reads.at(-1)).toEqual({ k: 'k1', edited: false });
    expect(editor.getState().map?.fronts[0]!.kind).toBe('door');
  });

  it('leaving Fix without finishing gives no answer and shows the draft again', async () => {
    const { r, editor, log } = setup();
    await r.getState().load();
    await r.getState().fix();
    editor.getState().selectFront('U1');
    editor.getState().setKind('panel');
    await r.getState().leaveFix();
    expect(log).toHaveLength(0);
    expect(r.getState().phase).toBe('look');
    expect(editor.getState().map?.fronts[0]!.kind).toBe('door');
  });

  it('a set that is not a review set says so', async () => {
    const srv = fakeServer();
    srv.review.review = async () => ({ base: null, name: 'web-kitchens', items: [], next: 0 });
    const r = createReviewStore(srv.review, createEditorStore(srv.api));
    await r.getState().load();
    expect(r.getState().phase).toBe('none');
  });

  it('nextOpen wraps round; reviewFrom reads ?review=1', () => {
    const it = (answer: ReviewItem['answer']): ReviewItem => ({ id: 'x', hash: 'h', answer, where: null });
    expect(nextOpen([it('right'), it(null), it(null)], 1)).toBe(2);
    expect(nextOpen([it(null), it('right'), it('right')], 1)).toBe(0);
    expect(nextOpen([it('right')], 0)).toBe(1);
    expect(nextOpen([])).toBe(0);
    expect(reviewFrom('?review=1')).toBe(true);
    expect(reviewFrom('?edition=internal&review')).toBe(true);
    expect(reviewFrom('?review=0')).toBe(false);
    expect(reviewFrom('')).toBe(false);
  });

  it('the client posts the answer to /review/{k} and names the server reason on a refusal', async () => {
    const calls: { url: string; body?: string }[] = [];
    const http: HttpFn = async (url, init) => {
      calls.push({ url, body: init?.body });
      return url.endsWith('/review/k%201')
        ? { ok: false, status: 409, json: async () => ({ detail: 'DRAFT_CHANGED' }) }
        : { ok: true, status: 200, json: async () => ({ base: 'agent', name: 'r', items: [], next: 0 }) };
    };
    const api = createReviewApi(http);
    expect((await api.review()).base).toBe('agent');
    await expect(api.answer('k 1', { answer: 'right', hash: 'h' })).rejects.toMatchObject({ code: 'DRAFT_CHANGED', status: 409 });
    expect(calls[1]).toEqual({ url: '/api/v1/review/k%201', body: JSON.stringify({ answer: 'right', hash: 'h' }) });
    const down = createReviewApi(async () => { throw new Error('refused'); });
    await expect(down.review()).rejects.toMatchObject({ code: 'ENGINE_DOWN' });
  });
});

describe('review: a draft changed after its answer (Vera r1)', () => {
  it('the map comes back unanswered with changed = true, and answering it clears the flag', async () => {
    const srv = fakeServer();
    const inner = srv.review.review;
    srv.review.review = async () => {
      const r = await inner();
      return { ...r, items: r.items.map((x) => (x.id === 'k1' ? { ...x, changed: true } : x)) };
    };
    const r = createReviewStore(srv.review, createEditorStore(srv.api, () => 1000));
    await r.getState().load();
    expect(r.getState().index).toBe(0);
    expect(r.getState().items[0]).toMatchObject({ answer: null, changed: true });
    await r.getState().right();
    expect(r.getState().items[0]).toMatchObject({ answer: 'right', changed: false });
  });

  it('the note is in both languages', async () => {
    const he = (await import('../../messages/he.json')).default as unknown as { review: Record<string, string> };
    const en = (await import('../../messages/en.json')).default as unknown as { review: Record<string, string> };
    expect(en.review.changed).toBe('This map changed since your answer. Please look again.');
    expect(he.review.changed).toMatch(/השתנתה/);
    for (const m of [he, en]) expect(m.review.remote).toContain('Chrome Remote Desktop');
  });
});
