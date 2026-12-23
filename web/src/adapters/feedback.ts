// @NATIVE_MIGRATION network: window "online" event starts sending the feedback outbox when the connection is back; native: NetInfo listener (@react-native-community/netinfo) or AppState "active".
// D-101 / T-047: feedback from any screen reaches the engine (POST /api/v1/feedback). Each note goes into the device
// outbox first (core/feedback.ts: oldest first, a stable client_id per note, removed only after the engine's OK), then
// the outbox is sent. It is sent again at app start / login (`flushFeedback`), after each note that went through, and
// when the browser says the connection is back. Never a photo or a map: screen id, text, time and ids only.
import type { FeedbackNote, FeedbackOutcome } from '../core/api';
import type { CloudClient } from '../core/cloud';
import { enqueueNote, flushOutbox, type FeedbackDeps, type FlushResult } from '../core/feedback';
import { deviceKv, lastLogin, newId } from './storage';

let client: CloudClient | null = null;
let running: Promise<FlushResult> | null = null;
let listening = false;

function deps(c: CloudClient): FeedbackDeps {
  return { kv: deviceKv, newId, send: (n) => c.sendFeedback(n) };
}

/** Connect the store to the engine client (once, by the app's single instances) and listen for the connection. */
export function connectFeedback(c: CloudClient): void {
  client = c;
  if (!listening && typeof window !== 'undefined') {
    listening = true;
    window.addEventListener('online', () => { void flushFeedback(); });
  }
}

/** Send the outbox under the current login (one run at a time; a second call waits for the running one, then runs). */
export async function flushFeedback(uid: string | null = lastLogin()): Promise<FlushResult> {
  const c = client;
  if (!c) return { sent: [], left: 0, stopped: 'offline' };
  const before = running;
  const run = (async () => {
    if (before) await before.catch(() => undefined);
    return flushOutbox(deps(c), uid);
  })();
  running = run;
  try { return await run; } finally { if (running === run) running = null; }
}

/** Keep the note on the device, then try to send the outbox. 'sent' only when the engine took THIS note. */
export async function saveFeedback(note: FeedbackNote): Promise<FeedbackOutcome> {
  const uid = lastLogin();
  const id = enqueueNote({ kv: deviceKv, newId }, note, uid);
  const r = await flushFeedback(uid);
  if (r.sent.includes(id)) return { state: 'sent' };
  return { state: 'queued', reason: r.stopped ?? 'other', ...(r.minutes !== undefined ? { minutes: r.minutes } : {}) };
}
