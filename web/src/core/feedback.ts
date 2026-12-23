// T-047 (D-101): feedback notes reach the engine (POST /api/v1/feedback). No DOM: the device store, the sender and the
// id maker are injected by the feedback adapter.
//
// Every note first goes into the device outbox (oldest first, at most FEEDBACK_OUTBOX_MAX); the outbox is then sent
// one note after another. A note leaves the outbox only after the engine said OK (a re-send with the same client_id
// is stored once there), so nothing is lost when the connection drops halfway. Notes saved before T-047 have no
// client_id: one is made and written to the outbox BEFORE the first send, so a retry after a lost answer dedupes.
// A note keeps the login it was written under (`uid`, when known) and is sent only under that login; older notes
// without one go with the next login on this device.
import type { FeedbackNote } from './api';
import { EngineError } from './cloud';
import type { Kv } from './shellStore';

export const FEEDBACK_OUTBOX_KEY = 'ruler.feedback.outbox';
export const FEEDBACK_OUTBOX_MAX = 50;
export const FEEDBACK_MAX_TEXT = 5000;

/** A note in the device outbox (older ones have only screen / text / t / kitchen). `bad`: the engine refused it once as
 * invalid; it is cleaned and tried once more, then dropped – one bad note never blocks the outbox. */
export interface OutboxNote extends FeedbackNote { uid?: string; bad?: number; app_version?: string }

/** T-057: the engine keeps at most this many characters of a note's app version (server cloud/feedback.py). */
export const APP_VERSION_MAX = 32;

/** U+0000 and the other C0 controls (and DEL) out of a note, except new line and tab (the engine does the same; Postgres
 * text can't hold U+0000). A Windows line end (CR LF) becomes LF. */
export function cleanText(v: string): string {
  // eslint-disable-next-line no-control-regex
  return v.replace(/[\u0000-\u0008\u000B-\u001F\u007F]/g, '');
}

/** What the engine takes (server/openapi/v1.json FeedbackIn). `ref`: an older note's `kitchen` id (a photo or a job,
 * not said which; the engine keeps it only when it is one of the caller's own). */
export interface FeedbackSend {
  client_id: string; screen: string; text: string; t?: string;
  project_id?: string; photo_id?: string; job_id?: string; ref?: string;
  /** T-057: the app build that wrote the note (build version + short git sha, vite.config.ts). */
  app_version?: string;
}

export interface FeedbackDeps {
  kv: Kv;
  send(note: FeedbackSend): Promise<unknown>;
  newId(): string;
  /** T-057: this build's version (build version + short git sha); stamped on every new note and sent with each. */
  appVersion?: string;
}

/** Why the outbox could not be sent now (the screen tells which, D-13): no connection / engine down, too many notes
 * in a short time (`minutes` until it goes), or another refusal (it stays and is tried again later). */
export type QueuedReason = 'offline' | 'busy' | 'other';
/** `kept`: notes refused as invalid in this run, cleaned and kept for one more try (at the next app start, never by a
 * timer); `dropped`: notes refused again on that try, or with no text left after cleaning – gone. Present when not empty. */
export interface FlushResult { sent: string[]; left: number; stopped: QueuedReason | null; minutes?: number; kept?: string[]; dropped?: string[] }

export function readOutbox(kv: Kv): OutboxNote[] {
  try {
    const v = JSON.parse(kv.get(FEEDBACK_OUTBOX_KEY) ?? '[]') as unknown;
    return Array.isArray(v) ? v.filter((n): n is OutboxNote => !!n && typeof n === 'object' && typeof (n as OutboxNote).text === 'string') : [];
  } catch { return []; }
}

function writeOutbox(kv: Kv, list: OutboxNote[]): void {
  if (list.length) kv.set(FEEDBACK_OUTBOX_KEY, JSON.stringify(list.slice(-FEEDBACK_OUTBOX_MAX)));
  else kv.del(FEEDBACK_OUTBOX_KEY);
}

/** Give every note without a client_id a new one and write the outbox back (before anything is sent). */
export function ensureClientIds(d: Pick<FeedbackDeps, 'kv' | 'newId'>): OutboxNote[] {
  const list = readOutbox(d.kv);
  let changed = false;
  for (const n of list) {
    if (!n.client_id) { n.client_id = d.newId(); changed = true; }
  }
  if (changed) writeOutbox(d.kv, list);
  return list;
}

/** Put a new note at the end of the outbox (text cut to FEEDBACK_MAX_TEXT); returns its client_id. */
export function enqueueNote(d: Pick<FeedbackDeps, 'kv' | 'newId' | 'appVersion'>, note: FeedbackNote, uid: string | null): string {
  const list = readOutbox(d.kv);
  const client_id = note.client_id || d.newId();
  const app_version = versionLabel(d.appVersion);
  list.push({ ...note, client_id, screen: cleanText(note.screen), text: cleanText(note.text).slice(0, FEEDBACK_MAX_TEXT),
    ...(uid ? { uid } : {}), ...(app_version ? { app_version } : {}) });
  writeOutbox(d.kv, list);
  return client_id;
}

/** An app version as the engine keeps it: no control characters, at most APP_VERSION_MAX characters; none → undefined. */
export function versionLabel(v: string | undefined): string | undefined {
  const s = cleanText(v ?? '').replace(/[\n\t]/g, '').trim().slice(0, APP_VERSION_MAX);
  return s || undefined;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The engine's body for one outbox note: never a photo or a map, only ids. T-057: the note's own app version (the
 * build that wrote it); an older note without one gets `appVersion` (the build that sends it). */
export function toSend(n: OutboxNote & { client_id: string }, appVersion?: string): FeedbackSend {
  const out: FeedbackSend = { client_id: n.client_id, screen: (cleanText(n.screen || '') || 'unknown').slice(0, 64), text: cleanText(n.text).slice(0, FEEDBACK_MAX_TEXT) };
  if (n.t) out.t = n.t;
  if (n.project_id) out.project_id = n.project_id;
  if (n.photo_id) out.photo_id = n.photo_id;
  if (n.job_id) out.job_id = n.job_id;
  if (!n.project_id && !n.photo_id && n.kitchen && UUID.test(n.kitchen)) out.ref = n.kitchen;
  const v = versionLabel(n.app_version) ?? versionLabel(appVersion);
  if (v) out.app_version = v;
  return out;
}

/** A refusal about this note alone (it is marked and the next notes still go). */
const NOTE_ONLY = new Set(['REQUEST_INVALID', 'REQUEST_TOO_LARGE']);

function reasonOf(e: unknown): { stop: QueuedReason | null; minutes?: number } {
  if (!(e instanceof EngineError)) return { stop: 'offline' };
  if (NOTE_ONLY.has(e.reason) || e.status === 400 || e.status === 413 || e.status === 422) return { stop: null };
  if (e.reason === 'RATE_FEEDBACK') {
    const m = e.params?.minutes;
    return { stop: 'busy', ...(typeof m === 'number' ? { minutes: m } : {}) };
  }
  if (e.reason === 'ENGINE_DOWN' || e.status === 0 || e.status >= 500) return { stop: 'offline' };
  return { stop: 'other' };
}

/** Replace one note in the outbox by client_id (re-read, so a note added meanwhile stays); `null` removes it. */
function putNote(kv: Kv, clientId: string, next: OutboxNote | null): void {
  const list = readOutbox(kv);
  writeOutbox(kv, next ? list.map((x) => (x.client_id === clientId ? next : x)) : list.filter((x) => x.client_id !== clientId));
}

/** Send the outbox, oldest first, under login `uid`. Each note is removed only after the engine's OK; the first
 * refusal that is not about the note itself (no connection, engine down, rate limit, login) stops the run and
 * leaves the rest for later. A note refused as invalid is cleaned and marked (`bad`) and the run goes on; refused
 * again on its one retry, it is dropped. A note with nothing left after cleaning is dropped. */
export async function flushOutbox(d: FeedbackDeps, uid: string | null): Promise<FlushResult> {
  const sent: string[] = [];
  const kept: string[] = [];
  const dropped: string[] = [];
  let stopped: QueuedReason | null = null;
  let minutes: number | undefined;
  for (const n of ensureClientIds(d)) {
    if (n.uid && uid && n.uid !== uid) continue;            // another login's note: waits for that login
    const id = n.client_id!;
    if (!cleanText(n.text).trim()) { putNote(d.kv, id, null); dropped.push(id); continue; }   // nothing to send
    try {
      await d.send(toSend(n as OutboxNote & { client_id: string }, d.appVersion));
    } catch (e) {
      const r = reasonOf(e);
      if (r.stop === null) {                               // about this note only: one more try, cleaned, then gone
        putNote(d.kv, id, n.bad ? null : { ...n, text: cleanText(n.text), screen: cleanText(n.screen || ''), bad: 1 });
        (n.bad ? dropped : kept).push(id);
        continue;
      }
      stopped = r.stop; minutes = r.minutes;
      break;
    }
    sent.push(id);
    putNote(d.kv, id, null);                               // re-read inside: a note added meanwhile stays
  }
  return { sent, left: readOutbox(d.kv).length, stopped, ...(minutes !== undefined ? { minutes } : {}),
    ...(kept.length ? { kept } : {}), ...(dropped.length ? { dropped } : {}) };
}

/** T-047 r2: when the adapter tries the outbox again by itself after a run that left notes (CLAUDE.md §6: the toast
 * tells what really happens). Attempt 0, 1, 2, 3 → 1, 2, 5, 10 min; after that no timer (app start, connection back
 * and the app coming to the front still send it). A rate-limit refusal waits exactly its `minutes` (+ 5 s), at most
 * 60 min. Nothing left or nothing stopped → no timer. */
export const RETRY_MINUTES = [1, 2, 5, 10] as const;
export function nextRetryMs(attempt: number, r: Pick<FlushResult, 'left' | 'stopped' | 'minutes'>): number | null {
  if (!r.left || !r.stopped) return null;
  if (attempt >= RETRY_MINUTES.length) return null;
  if (r.stopped === 'busy' && typeof r.minutes === 'number' && r.minutes > 0) return Math.min(r.minutes, 60) * 60_000 + 5_000;
  return RETRY_MINUTES[attempt]! * 60_000;
}

/** T-057: one tap = one note. The send button's guard: the first `start()` after `open()` says yes, every later one
 * says no until the dialog is opened again (a second tap that lands before the screen redraws, a double tap, or a
 * tap while a slow engine answers). */
export function sendOnce(): { open(): void; start(): boolean } {
  let done = false;
  return {
    open() { done = false; },
    start() { if (done) return false; done = true; return true; },
  };
}
