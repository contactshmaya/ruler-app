// App shell logic (no DOM): routes, the photo-count rule, reason texts, job stages, polling.
import type { Job, Limits, Photo } from './cloud';
import type { QuoteStep } from './quoteFlow';
import type { Country } from './locale';
import { formatTime } from './dates';

/** D-98: 5–8 photos per kitchen for front verification; about 3 (up to 5) of them for the colour demo. */
export const PHOTO_MIN = 5;
export const PHOTO_MAX = 8;
/** D-37: long side under 1600 px → ask for a bigger photo ("use it anyway" allowed, logged); work image ≤ 2016 px. */
export const MIN_LONG_SIDE = 1600;
export const WORK_LONG_SIDE = 2016;

export function photoCount(n: number) {
  return { n, min: PHOTO_MIN, max: PHOTO_MAX, enough: n >= PHOTO_MIN, full: n >= PHOTO_MAX };
}

/** D-156 + CTO 12-17: a job without a name shows its per-account job number («עבודה 12» / "Job 12"). */
export function jobLabel(p: { title: string; job_number: number }): { name: string } | { number: number } {
  const name = p.title.trim();
  return name ? { name } : { number: p.job_number };
}

/** Size of the reduced work image for a photo of w × h (never scaled up). */
export function workSize(w: number, h: number, limit = WORK_LONG_SIDE): { w: number; h: number; scale: number } {
  const long = Math.max(w, h);
  const scale = long > limit ? limit / long : 1;
  return { w: Math.max(1, Math.round(w * scale)), h: Math.max(1, Math.round(h * scale)), scale };
}

// ---------------------------------------------------------------- daily photo limit, early warning (D-149)
/** D-149: when this many automatic maps (one per photo) are left today, the carpenter is told once and acknowledges. */
export const LIMIT_WARN_AT = 5;
/** Device key of the acknowledgement: one per login (user id); its value is the quota day it was given for. */
export const limitAckKey = (userId: string) => `ruler.limitWarn.${userId}`;
/** The quota day: the engine's reset time identifies it (the day ends at the user's own midnight); else the date. */
export const limitDay = (l: Pick<Limits, 'maps_reset_at'>, now: Date): string =>
  l.maps_reset_at || now.toISOString().slice(0, 10);
/** The one-time warning, or null: shown when 1..LIMIT_WARN_AT maps are left and not yet acknowledged for this day.
 * At 0 left the hard stop (reason USER_DAILY) speaks instead. */
export function limitWarning(l: Limits | null, ackedDay: string | null, now: Date): { left: number; day: string } | null {
  if (!l || !Number.isFinite(l.maps_left_today)) return null;
  const left = l.maps_left_today;
  if (left <= 0 || left > LIMIT_WARN_AT) return null;
  const day = limitDay(l, now);
  return ackedDay === day ? null : { left, day };
}

/** D-151: a started job may finish past the daily limit (the engine decides, up to PHOTO_MAX photos per job); the
 * carpenter is told once per job and quota day. Device key per login and job; its value is the quota day. */
export const overLimitAckKey = (userId: string, job: string) => `ruler.overLimit.${userId}.${job}`;

// ---------------------------------------------------------------- provider notice (T-039, D-209)
/** Version of the one-tap notice before automatic mapping (texts `shell.mapConsent.*` and the privacy paragraph it
 * opens, `privacy.autoMap.*`): sent with every automatic map and stored on the engine's job. A new notice text gets a
 * new version, and a tap on an older version no longer counts (the notice is shown again).
 * 2026-12-23 (D-217): the 30-day deletion sentence added to `privacy.autoMap.text`. */
export const MAP_CONSENT_VERSION = '2026-12-23';

/** Photos that still need the carpenter's tap before their automatic map: no map yet, no open map job, no consent. */
export function photosNeedingConsent(photoIds: readonly string[], maps: Record<string, number | null>,
  jobs: Record<string, Job | undefined>, consent: Record<string, string>): string[] {
  return photoIds.filter((id) => maps[id] == null && !jobOpen(jobs[id]) && !consent[id]);
}

// ---------------------------------------------------------------- reasons (D-13, app-CLAUDE §6)
/** Every reason code the engine sends (server/cloud/errors.py); a test keeps the two lists and the texts in step. */
export const REASONS = [
  'USER_DAILY', 'APP_DAILY', 'APP_MONTHLY', 'KILL', 'ENGINE_DOWN', 'PROVIDER_DOWN', 'AUTO_MAP_OFF', 'RENDER_OFF',
  'TIMEOUT', 'JOB_FAILED', 'RENDER_QA_FAILED', 'ELEVATION_TOO_FEW', 'ELEVATION_FAILED', 'ELEVATION_FONT_MISSING',
  'ELEVATION_MM_LOCKED', 'ELEVATION_MM_OFF', 'ELEVATION_TOO_MANY', 'ELEVATION_SCALE_REQUIRED', 'ELEVATION_SCALE_INVALID',
  'AUTH_REQUIRED', 'AUTH_INVALID', 'AUTH_EXPIRED', 'NOT_INVITED', 'UPLOAD_NOT_ALLOWED',
  'PROVIDER_CONSENT_REQUIRED', 'BLUR_FAILED',                    // T-039 (D-209)
  'NOT_FOUND', 'PHOTO_TOO_SMALL',
  'PHOTO_TOO_LARGE', 'PHOTO_TYPE',
  'PHOTO_LIMIT', 'CONSENT_REQUIRED', 'REQUEST_ID_REUSED', 'REQUEST_ID_INVALID', 'MAP_INVALID', 'MAP_CONFLICT',
  'OPENINGS_LOCKED', 'STRAIGHTEN_OFF', 'MAP_NOT_CHECKED',
  'COLOR_INVALID', 'TZ_INVALID', 'REQUEST_INVALID', 'SERVER_ERROR',
  // T-030 items 5 + 6: request limits (server/cloud/limits.py)
  'REQUEST_TOO_LARGE', 'PHOTO_PIXELS', 'UPLOADS_BUSY', 'RATE_UPLOAD', 'RATE_RENDER', 'RATE_STRAIGHTEN', 'RATE_PDF',
  'JOBS_BUSY', 'QUEUE_FULL',
  // T-040: the business logo (server/cloud/business.py)
  'LOGO_TYPE', 'LOGO_TOO_LARGE',
  // T-042 P1: the job's kitchen (server/cloud/kitchen.py)
  'KITCHEN_INVALID', 'KITCHEN_CONFLICT', 'KITCHEN_TOO_LARGE',
  // T-047: feedback notes (server/cloud/feedback.py)
  'RATE_FEEDBACK',
  // T-073: the maker-site simulator (server/cloud/sim.py)
  'SIM_OFF', 'SIM_CODE', 'SIM_CODE_LOCKED', 'SIM_CODE_PAUSED', 'SIM_PHOTOS_DAILY', 'SIM_RENDERS_DAILY', 'SIM_CAP', 'SIM_LEAD_INVALID',
  'SIM_VISITOR_INVALID', 'SIM_CONSENT_REQUIRED',
] as const;
export type Reason = (typeof REASONS)[number];

/** Numbers each reason's text may use: the engine's public params, or ones the app works out itself. */
export const REASON_PARAMS: Partial<Record<Reason, readonly string[]>> = {
  USER_DAILY: ['limit', 'hours', 'minutes', 'time'],
  APP_DAILY: ['time'],
  TIMEOUT: ['seconds'],
  JOB_FAILED: ['attempts'],
  ELEVATION_TOO_MANY: ['max'],
  PHOTO_TOO_SMALL: ['long_side', 'min_side'],
  PHOTO_LIMIT: ['max'],
  PHOTO_PIXELS: ['max'],
  UPLOADS_BUSY: ['max'],
  RATE_UPLOAD: ['minutes'],
  RATE_RENDER: ['minutes'],
  RATE_STRAIGHTEN: ['minutes'],
  RATE_PDF: ['minutes'],
  RATE_FEEDBACK: ['minutes'],
  JOBS_BUSY: ['max'],
};

export interface ReasonLike { reason: string; resetsAt?: string | null; params?: Record<string, unknown> | null }
export interface ReasonText { key: string; params: Record<string, string | number> }
/** Whose clock a reset time is shown on: the account's country (its time style) or the app language, and the
 * profile's time zone (`Me.tz`; null = not read: the device's own zone). `deviceZone` only for tests. */
export interface ReasonClock { who: Country | string; tz?: string | null; deviceZone?: string }

/** Message key + numbers for a refusal. Unknown codes show the server-error text; a missing number never shows as
 * a placeholder (the reason's text without that number is chosen instead: `reason.X_short`). */
export function reasonText(r: ReasonLike, now: Date, extra: Record<string, number> = {}, when?: ReasonClock): ReasonText {
  const known = (REASONS as readonly string[]).includes(r.reason);
  const reason = known ? (r.reason as Reason) : 'SERVER_ERROR';
  const params: Record<string, string | number> = {};
  for (const [k, v] of Object.entries({ ...(r.params ?? {}), ...extra })) {
    if (typeof v === 'number' || typeof v === 'string') params[k] = v;
  }
  if (reason === 'USER_DAILY' && r.resetsAt) {
    const mins = Math.max(0, Math.floor((Date.parse(r.resetsAt) - now.getTime()) / 60000));
    params.hours = Math.floor(mins / 60);
    params.minutes = mins % 60;
  }
  // T-030 item 10 (D-13): the clock time the limit resets / the pause ends, in the account's own time zone. Without
  // the account's settings (or a readable time) the text without the time is chosen (`_short`), never a fixed 00:00.
  if ((reason === 'USER_DAILY' || reason === 'APP_DAILY') && r.resetsAt && when) {
    const time = formatTime(r.resetsAt, when.who, when.tz, when.deviceZone);
    if (time) params.time = time;
  }
  if (reason === 'PHOTO_TOO_SMALL' && params.min_side === undefined) params.min_side = MIN_LONG_SIDE;
  const need = REASON_PARAMS[reason] ?? [];
  const complete = need.every((k) => params[k] !== undefined);
  return { key: complete ? `reason.${reason}` : `reason.${reason}_short`, params };
}

/** Reasons that need a new login (the screen goes back to the login). */
export const isLoginReason = (reason: string) => reason === 'AUTH_REQUIRED' || reason === 'AUTH_INVALID' || reason === 'AUTH_EXPIRED';

/** T-030 (security B1, pilot invite only): the engine refuses a valid login whose user is not invited. The engine's
 * reason code (in REASONS, like every code in server/cloud/messages/en.json). */
export const NOT_INVITED = 'NOT_INVITED';
/** D-196: the engine refuses photo uploads (403) from an account that may not store raw photos yet (the privacy step
 * is not done). Not a passing outage: the app never retries it, and a batch of photos stops at the first refusal. */
export const UPLOAD_NOT_ALLOWED = 'UPLOAD_NOT_ALLOWED';
/** A refusal after which the rest of a batch of photos is not sent (it would be refused the same way): also the
 * per-user upload rate (T-030 item 6), which ends only after minutes. */
export const stopsUploads = (reason: string) => reason === UPLOAD_NOT_ALLOWED || reason === 'RATE_UPLOAD';

/** What an engine refusal does to the login: null = nothing; else sign out, and the login screen shows `notice` (a
 * login reason, `login.error.*`) or nothing (an expired login just asks to sign in again). */
export function loginEnd(reason: string): { notice: 'NOT_INVITED' | null } | null {
  if (reason === NOT_INVITED) return { notice: 'NOT_INVITED' };
  return isLoginReason(reason) ? { notice: null } : null;
}

// ---------------------------------------------------------------- photo stages on the processing screen
export type Stage = 'uploaded' | 'queued' | 'mapping' | 'mapped' | 'failed';

export function photoStage(hasMap: boolean, job: Job | undefined): Stage {
  if (hasMap) return 'mapped';
  if (!job) return 'uploaded';
  if (job.status === 'failed') return 'failed';
  if (job.status === 'done') return 'mapped';
  return job.status === 'running' ? 'mapping' : 'queued';
}

/** T-094: an automatic map the agent did not finish (job result `finished: false`): 'deadline' = it ran out of time,
 * 'turns' = it stopped early for another reason. The map is there but needs checking. Else null. */
export type Unfinished = 'deadline' | 'turns';
export function mapUnfinished(job: Job | undefined): Unfinished | null {
  const r = job?.kind === 'auto_map' && job.status === 'done' ? job.result : null;
  if (!r || r.finished !== false) return null;
  return r.reason === 'deadline' ? 'deadline' : 'turns';
}

/** A job that still runs on the server. */
export const jobOpen = (j: Job | undefined) => !!j && (j.status === 'queued' || j.status === 'running');

// ---------------------------------------------------------------- polling (status reads only: $0, never a new paid call)
export async function pollJob(get: (id: string) => Promise<Job>, id: string, sleep: (ms: number) => Promise<void>,
  o: { intervalMs?: number; maxPolls?: number; onUpdate?: (j: Job) => void } = {}): Promise<Job> {
  const interval = o.intervalMs ?? 1500;
  const max = o.maxPolls ?? 400;
  let j = await get(id);
  for (let i = 0; jobOpen(j) && i < max; i++) {
    o.onUpdate?.(j);
    await sleep(interval);
    j = await get(id);
  }
  o.onUpdate?.(j);
  return j;
}

// ---------------------------------------------------------------- routes (hash: #/jobs, #/jobs/<id>/photos, …)
export type Route =
  | { name: 'jobs' }
  | { name: 'newJob' }
  | { name: 'photos'; job: string }
  | { name: 'processing'; job: string }
  | { name: 'kitchen'; job: string }                    // T-042 P1: the whole kitchen from all the photos
  | { name: 'editor'; job: string; photo: string }
  | { name: 'preview'; job: string; photo: string }
  | { name: 'quote'; job: string; step: QuoteStep }
  | { name: 'quoteSettings' };

export const QUOTE_STEPS: readonly QuoteStep[] = ['scale', 'price', 'estimate', 'measure', 'openings', 'elevation'];

const ID = /^[A-Za-z0-9_-]{1,64}$/;

export function parseRoute(hash: string): Route {
  const p = hash.replace(/^#?\/?/, '').split('/').filter(Boolean);
  const ok = (...xs: (string | undefined)[]) => xs.every((x) => !!x && ID.test(x));
  if (p[0] === 'jobs' && p[1] === 'new' && p.length === 2) return { name: 'newJob' };
  if (p[0] === 'settings' && p[1] === 'quote' && p.length === 2) return { name: 'quoteSettings' };
  if (p[0] === 'jobs' && ok(p[1])) {
    const job = p[1]!;
    if (p[2] === 'photos' && p.length === 3) return { name: 'photos', job };
    if (p[2] === 'processing' && p.length === 3) return { name: 'processing', job };
    if (p[2] === 'kitchen' && p.length === 3) return { name: 'kitchen', job };
    if (p[2] === 'photo' && ok(p[3]) && p[4] === 'map' && p.length === 5) return { name: 'editor', job, photo: p[3]! };
    if (p[2] === 'photo' && ok(p[3]) && p[4] === 'preview' && p.length === 5) return { name: 'preview', job, photo: p[3]! };
    if (p[2] === 'quote' && p.length === 4 && (QUOTE_STEPS as readonly string[]).includes(p[3]!)) return { name: 'quote', job, step: p[3] as QuoteStep };
  }
  return { name: 'jobs' };
}

/** T-025 (owner-eye #5): the job list shows open jobs first, closed (archived) ones after; the order inside each group
 * stays as given (newest first). */
export function jobsOpenFirst<T extends { closed_at?: string | null }>(list: T[]): T[] {
  return [...list.filter((p) => !p.closed_at), ...list.filter((p) => !!p.closed_at)];
}

export function routeHash(r: Route): string {
  switch (r.name) {
    case 'jobs': return '#/jobs';
    case 'newJob': return '#/jobs/new';
    case 'photos': return `#/jobs/${r.job}/photos`;
    case 'processing': return `#/jobs/${r.job}/processing`;
    case 'kitchen': return `#/jobs/${r.job}/kitchen`;
    case 'editor': return `#/jobs/${r.job}/photo/${r.photo}/map`;
    case 'preview': return `#/jobs/${r.job}/photo/${r.photo}/preview`;
    case 'quote': return `#/jobs/${r.job}/quote/${r.step}`;
    case 'quoteSettings': return '#/settings/quote';
  }
}

/** The step of a job a route belongs to (the job's step bar). */
export function stepOf(r: Route): 'photos' | 'map' | 'kitchen' | 'preview' | 'quote' | null {
  if (r.name === 'photos') return 'photos';
  if (r.name === 'processing' || r.name === 'editor') return 'map';
  if (r.name === 'kitchen') return 'kitchen';
  if (r.name === 'preview') return 'preview';
  if (r.name === 'quote') return 'quote';
  return null;
}

/** Photos sorted oldest first (the order the carpenter took them). */
export const photoOrder = (ps: Photo[]) => [...ps].sort((a, b) => a.created_at.localeCompare(b.created_at));
