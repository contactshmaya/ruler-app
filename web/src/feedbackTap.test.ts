// T-057: the feedback adapter keeps the note on the device BEFORE the network (the dialog closes at once), stamps this
// build's app version on it, and the POST body carries app_version. In-memory device store and a slow fake engine
// client; synthetic notes only.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudClient } from './core/cloud';
import { FEEDBACK_OUTBOX_KEY, sendOnce, type FeedbackSend } from './core/feedback';

const mem = new Map<string, string>();
vi.mock('./adapters/storage', () => ({
  deviceKv: { get: (k: string) => mem.get(k) ?? null, set: (k: string, v: string) => { mem.set(k, v); }, del: (k: string) => { mem.delete(k); } },
  lastLogin: () => 'u1',
  newId: (() => { let n = 0; return () => `cid-${++n}`; })(),
}));

const posts: FeedbackSend[] = [];
let answer: (() => void) | null = null;
const client = {
  sendFeedback: (n: FeedbackSend) => new Promise((ok) => {           // a slow engine: answers when the test says so
    posts.push(n);
    answer = () => ok({ id: 'x', client_id: n.client_id, received_at: 'x', duplicate: false });
  }),
} as unknown as CloudClient;
const outbox = () => JSON.parse(mem.get(FEEDBACK_OUTBOX_KEY) ?? '[]') as { text: string; app_version?: string }[];

describe('feedback: one tap = one note, in the outbox before the network (T-057)', () => {
  beforeEach(() => { mem.clear(); posts.length = 0; answer = null; });

  it('a double tap while the engine is slow: one outbox entry, one POST with app_version, then the outcome', async () => {
    vi.resetModules();
    const m = await import('./adapters/feedback');
    m.connectFeedback(client);
    const g = sendOnce();
    g.open();
    const outcomes: Promise<unknown>[] = [];
    for (let tap = 0; tap < 2; tap++) {
      if (g.start()) outcomes.push(m.queueFeedback({ screen: 'photos', text: 'slow engine (synthetic)', t: 't' }).settled);
    }
    // in the outbox at once, before the engine answered (the dialog closes on this)
    expect(outbox().map((n) => n.text)).toEqual(['slow engine (synthetic)']);
    expect(outbox()[0]!.app_version).toMatch(/^\S{1,32}$/);
    await vi.waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0]!.app_version).toBe(outbox()[0]!.app_version);
    answer!();
    expect(await outcomes[0]).toEqual({ state: 'sent' });
    expect(outcomes.length).toBe(1);
    expect(posts.length).toBe(1);
    expect(outbox()).toEqual([]);
  });

  it('the build defines the app version: package version + short git sha', async () => {
    const { appVersion } = await import('./adapters/config');
    expect(appVersion()).toMatch(/^[0-9A-Za-z.-]{1,20}\+([0-9a-f]{7}|nogit)$/);
  });
});
