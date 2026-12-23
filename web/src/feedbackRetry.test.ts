// T-047 r2: the feedback adapter tries the outbox again by itself – 1, 2, 5, 10 min after a failed run, a rate limit
// at its own minutes, never while the tab is hidden (then at the next "visible"), and no timer once nothing is left.
// Fake timers, an in-memory device store and a fake engine client; synthetic notes only.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudClient, EngineError } from './core/cloud';
import { FEEDBACK_OUTBOX_KEY } from './core/feedback';

const mem = new Map<string, string>();
vi.mock('./adapters/storage', () => ({
  deviceKv: { get: (k: string) => mem.get(k) ?? null, set: (k: string, v: string) => { mem.set(k, v); }, del: (k: string) => { mem.delete(k); } },
  lastLogin: () => 'u1',
  newId: (() => { let n = 0; return () => `cid-${++n}`; })(),
}));

type Listener = () => void;
const listeners: Record<string, Listener[]> = {};
const doc = { visibilityState: 'visible', addEventListener: (e: string, f: Listener) => { (listeners[e] ??= []).push(f); } };
const win = { addEventListener: (e: string, f: Listener) => { (listeners[e] ??= []).push(f); } };
const fire = (e: string) => { for (const f of listeners[e] ?? []) f(); };

let failing: EngineError | null = null;
const calls: number[] = [];
const client = {
  sendFeedback: async () => {
    calls.push(Date.now());
    if (failing) throw failing;
    return { id: 'x', client_id: 'x', received_at: 'x', duplicate: false };
  },
} as unknown as CloudClient;

// the adapter's own EngineError class (modules are re-loaded per test, so instanceof needs this copy)
let Err: typeof EngineError;
async function load() {
  vi.resetModules();
  const m = await import('./adapters/feedback');
  Err = (await import('./core/cloud')).EngineError;
  m.connectFeedback(client);
  return m;
}
const outbox = () => JSON.parse(mem.get(FEEDBACK_OUTBOX_KEY) ?? '[]') as unknown[];
const minutes = async (n: number) => { await vi.advanceTimersByTimeAsync(n * 60_000); };

describe('feedback retry timer (T-047 r2)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    mem.clear(); calls.length = 0; failing = null; doc.visibilityState = 'visible';
    for (const k of Object.keys(listeners)) delete listeners[k];
    vi.stubGlobal('window', win);
    vi.stubGlobal('document', doc);
  });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it('tries again after 1, 2, 5 and 10 min, then stops until an event; a later success ends the timers', async () => {
    const m = await load();
    failing = new Err('ENGINE_DOWN', 0);
    expect(await m.saveFeedback({ screen: 's', text: 'note', t: 't' })).toEqual({ state: 'queued', reason: 'offline' });
    expect(calls.length).toBe(1);
    for (const [wait, n] of [[1, 2], [2, 3], [5, 4], [10, 5]] as const) {
      await minutes(wait - 0.01);
      expect(calls.length, `before ${wait} min`).toBe(n - 1);
      await minutes(0.01);
      expect(calls.length, `at ${wait} min`).toBe(n);
    }
    await minutes(120);
    expect(calls.length).toBe(5);                       // capped: no tight loop, no endless timer
    fire('online');                                     // the connection is back: a new run, the count starts again
    await vi.advanceTimersByTimeAsync(0);
    expect(calls.length).toBe(6);
    failing = null;
    await minutes(1);
    expect(calls.length).toBe(7);
    expect(outbox()).toEqual([]);
    await minutes(60);
    expect(calls.length).toBe(7);                       // nothing left: no more timers
  });

  it('a rate limit retries at its own minutes', async () => {
    const m = await load();
    failing = new Err('RATE_FEEDBACK', 429, null, { minutes: 3 });
    expect(await m.saveFeedback({ screen: 's', text: 'note', t: 't' })).toEqual({ state: 'queued', reason: 'busy', minutes: 3 });
    failing = null;
    await minutes(3);
    expect(calls.length).toBe(1);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(calls.length).toBe(2);
    expect(outbox()).toEqual([]);
  });

  it('a note refused as invalid: the outcome says so (kept for one try at the next start, then dropped), no timer', async () => {
    const m = await load();
    failing = new Err('REQUEST_INVALID', 422);
    expect(await m.saveFeedback({ screen: 's', text: 'note', t: 't' })).toEqual({ state: 'refused', kept: true });
    await minutes(60);
    expect(calls.length).toBe(1);                       // no timer promised, none run
    expect(await m.saveFeedback({ screen: 's', text: '\u0000\u0001', t: 't' })).toEqual({ state: 'refused', kept: false });
    expect(calls.length).toBe(2);                       // the kept note's one retry ran (and was refused again); the empty one never went
    expect(outbox()).toEqual([]);
  });

  it('never sends while the tab is hidden: the due try runs when the app comes to the front', async () => {
    const m = await load();
    failing = new Err('ENGINE_DOWN', 0);
    await m.saveFeedback({ screen: 's', text: 'note', t: 't' });
    doc.visibilityState = 'hidden';
    await minutes(30);
    expect(calls.length).toBe(1);
    failing = null;
    doc.visibilityState = 'visible';
    fire('visibilitychange');
    await vi.advanceTimersByTimeAsync(0);
    expect(calls.length).toBe(2);
    expect(outbox()).toEqual([]);
  });
});
