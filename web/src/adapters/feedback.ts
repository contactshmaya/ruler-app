// @NATIVE_MIGRATION network: window "online" + document "visibilitychange" events and a setTimeout retry send the feedback outbox again; native: NetInfo listener (@react-native-community/netinfo), AppState "active" and a JS timer.
// D-101 / T-047: feedback from any screen reaches the engine (POST /api/v1/feedback). Each note goes into the device
// outbox first (core/feedback.ts: oldest first, a stable client_id per note, removed only after the engine's OK), then
// the outbox is sent. It is sent again at app start / login (`flushFeedback`), after each note that went through, when
// the browser says the connection is back, when the app comes to the front, and (T-047 r2) by a capped timer after a
// run that left notes: 1, 2, 5, 10 min (a rate limit: its own minutes), then no more timers until one of the events
// above. The timer never sends while the tab is hidden (it waits for the app to come to the front). Never a photo or
// a map: screen id, text, time and ids only.
import type { FeedbackNote, FeedbackOutcome } from '../core/api';
import type { CloudClient } from '../core/cloud';
import { enqueueNote, flushOutbox, nextRetryMs, type FeedbackDeps, type FlushResult } from '../core/feedback';
import { deviceKv, lastLogin, newId } from './storage';
import { appVersion } from './config';

let client: CloudClient | null = null;
let running: Promise<FlushResult> | null = null;
let listening = false;
let timer: ReturnType<typeof setTimeout> | null = null;
let attempt = 0;                 // timer retries since the last event-started run (capped by core nextRetryMs)
let dueWhileHidden = false;      // the timer fired while the tab was hidden: send when it comes to the front

function deps(c: CloudClient): FeedbackDeps {
  return { kv: deviceKv, newId, appVersion: appVersion(), send: (n) => c.sendFeedback(n) };
}

const hidden = () => typeof document !== 'undefined' && document.visibilityState === 'hidden';

function clearTimer() {
  if (timer !== null) { clearTimeout(timer); timer = null; }
}

/** After a run: a timer for the next try (or none: nothing left, or the cap reached). */
function plan(r: FlushResult) {
  clearTimer();
  const ms = nextRetryMs(attempt, r);
  if (ms === null) return;
  timer = setTimeout(() => {
    timer = null;
    attempt += 1;
    if (hidden()) { dueWhileHidden = true; return; }   // never in the background: on the next visibilitychange
    void run(lastLogin());
  }, ms);
}

/** An event (app start, login, connection back, app to the front, a new note) starts the retry count again. */
function fromEvent(uid: string | null) {
  attempt = 0;
  dueWhileHidden = false;
  return run(uid);
}

/** Connect the store to the engine client (once, by the app's single instances) and listen for the connection and
 * for the app coming to the front. */
export function connectFeedback(c: CloudClient): void {
  client = c;
  if (!listening && typeof window !== 'undefined') {
    listening = true;
    window.addEventListener('online', () => { void fromEvent(lastLogin()); });
    document.addEventListener('visibilitychange', () => {
      if (hidden()) return;
      if (dueWhileHidden || timer !== null) void fromEvent(lastLogin());
    });
  }
}

/** One run at a time; a second call waits for the running one, then runs. */
async function run(uid: string | null): Promise<FlushResult> {
  const c = client;
  if (!c) return { sent: [], left: 0, stopped: 'offline' };
  const before = running;
  const job = (async () => {
    if (before) await before.catch(() => undefined);
    return flushOutbox(deps(c), uid);
  })();
  running = job;
  try {
    const r = await job;
    plan(r);
    return r;
  } finally { if (running === job) running = null; }
}

/** Send the outbox under the current login (app start / login). */
export function flushFeedback(uid: string | null = lastLogin()): Promise<FlushResult> {
  return fromEvent(uid);
}

/** T-057: keep the note on the device NOW (synchronously, with this build's app version), then send the outbox.
 * `settled` says what happened to THIS note; the screen closes its dialog as soon as this returns, before the network. */
export function queueFeedback(note: FeedbackNote): { id: string; settled: Promise<FeedbackOutcome> } {
  const uid = lastLogin();
  const id = enqueueNote({ kv: deviceKv, newId, appVersion: appVersion() }, note, uid);
  return { id, settled: outcome(id, uid) };
}

/** Keep the note on the device, then try to send the outbox. 'sent' only when the engine took THIS note. */
export function saveFeedback(note: FeedbackNote): Promise<FeedbackOutcome> {
  return queueFeedback(note).settled;
}

async function outcome(id: string, uid: string | null): Promise<FeedbackOutcome> {
  const r = await fromEvent(uid);
  if (r.sent.includes(id)) return { state: 'sent' };
  // T-047 r3 (Vera): refused as invalid – no timer retries it, so the toast must not promise them
  if (r.kept?.includes(id)) return { state: 'refused', kept: true };
  if (r.dropped?.includes(id)) return { state: 'refused', kept: false };
  return { state: 'queued', reason: r.stopped ?? 'other', ...(r.minutes !== undefined ? { minutes: r.minutes } : {}) };
}
