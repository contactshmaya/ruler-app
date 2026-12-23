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

/** A note in the device outbox (older ones have only screen / text / t / kitchen). */
export interface OutboxNote extends FeedbackNote { uid?: string }

/** What the engine takes (server/openapi/v1.json FeedbackIn). `ref`: an older note's `kitchen` id (a photo or a job,
 * not said which; the engine keeps it only when it is one of the caller's own). */
export interface FeedbackSend {
  client_id: string; screen: string; text: string; t?: string;
  project_id?: string; photo_id?: string; job_id?: string; ref?: string;
}

export interface FeedbackDeps {
  kv: Kv;
  send(note: FeedbackSend): Promise<unknown>;
  newId(): string;
}

/** Why the outbox could not be sent now (the screen tells which, D-13): no connection / engine down, too many notes
 * in a short time (`minutes` until it goes), or another refusal (it stays and is tried again later). */
export type QueuedReason = 'offline' | 'busy' | 'other';
export interface FlushResult { sent: string[]; left: number; stopped: QueuedReason | null; minutes?: number }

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
export function enqueueNote(d: Pick<FeedbackDeps, 'kv' | 'newId'>, note: FeedbackNote, uid: string | null): string {
  const list = readOutbox(d.kv);
  const client_id = note.client_id || d.newId();
  list.push({ ...note, client_id, text: note.text.slice(0, FEEDBACK_MAX_TEXT), ...(uid ? { uid } : {}) });
  writeOutbox(d.kv, list);
  return client_id;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The engine's body for one outbox note: never a photo or a map, only ids. */
export function toSend(n: OutboxNote & { client_id: string }): FeedbackSend {
  const out: FeedbackSend = { client_id: n.client_id, screen: (n.screen || 'unknown').slice(0, 64), text: n.text.slice(0, FEEDBACK_MAX_TEXT) };
  if (n.t) out.t = n.t;
  if (n.project_id) out.project_id = n.project_id;
  if (n.photo_id) out.photo_id = n.photo_id;
  if (n.job_id) out.job_id = n.job_id;
  if (!n.project_id && !n.photo_id && n.kitchen && UUID.test(n.kitchen)) out.ref = n.kitchen;
  return out;
}

/** A refusal that sending again later can't fix for this note alone (it stays; the next notes still go). */
const NOTE_ONLY = new Set(['REQUEST_INVALID', 'REQUEST_TOO_LARGE']);

function reasonOf(e: unknown): { stop: QueuedReason | null; minutes?: number } {
  if (!(e instanceof EngineError)) return { stop: 'offline' };
  if (NOTE_ONLY.has(e.reason)) return { stop: null };
  if (e.reason === 'RATE_FEEDBACK') {
    const m = e.params?.minutes;
    return { stop: 'busy', ...(typeof m === 'number' ? { minutes: m } : {}) };
  }
  if (e.reason === 'ENGINE_DOWN' || e.status === 0 || e.status >= 500) return { stop: 'offline' };
  return { stop: 'other' };
}

/** Send the outbox, oldest first, under login `uid`. Each note is removed only after the engine's OK; the first
 * refusal that is not about the note itself (no connection, engine down, rate limit, login) stops the run and
 * leaves the rest for later. */
export async function flushOutbox(d: FeedbackDeps, uid: string | null): Promise<FlushResult> {
  const sent: string[] = [];
  let stopped: QueuedReason | null = null;
  let minutes: number | undefined;
  for (const n of ensureClientIds(d)) {
    if (n.uid && uid && n.uid !== uid) continue;            // another login's note: waits for that login
    try {
      await d.send(toSend(n as OutboxNote & { client_id: string }));
    } catch (e) {
      const r = reasonOf(e);
      if (r.stop === null) continue;                       // stays in the outbox; the next notes still go
      stopped = r.stop; minutes = r.minutes;
      break;
    }
    sent.push(n.client_id!);
    // re-read: a note added while this one was on its way must not be lost
    writeOutbox(d.kv, readOutbox(d.kv).filter((x) => x.client_id !== n.client_id));
  }
  return { sent, left: readOutbox(d.kv).length, stopped, ...(minutes !== undefined ? { minutes } : {}) };
}
