// Client for the cloud engine API v1 (server/openapi/v1.json). No DOM: the HTTP function and the login token come
// from adapters. Every refusal becomes an EngineError with the server's reason code (D-13); the UI shows its own text.
import type { HttpResponse } from './api';
import type { ElevationWallIn, OrderSheetAsk } from './quoteFlow';
import type { Country } from './locale';
import type { KitchenDoc, KitchenVersion } from './kitchen';
import { glassOn } from './glass';
import type { FeedbackSend } from './feedback';

export interface CloudHttpInit { method?: string; headers?: Record<string, string>; body?: string | Uint8Array }
export type CloudHttp = (url: string, init?: CloudHttpInit) => Promise<HttpResponse>;

export interface ServiceState { available: boolean; reason?: string | null; paused_until?: string | null }
/** `straighten`: the "align fronts" preview step (T-023, D-176); missing on an engine without it. */
// `env`: the engine may leave its environment name out (t033-ops: null in production); nothing in the app reads it
/** `commit`: the deployed commit's short sha, or 'unknown' (T-087); missing on an older engine. */
export interface Health { ok: boolean; api: string; env?: string | null; auto_map: ServiceState; render: ServiceState; straighten?: ServiceState | null; commit?: string }
export interface Limits { maps_left_today: number; maps_per_day: number; maps_reset_at: string; paused?: string | null; paused_until?: string | null }
/** `country`: the account's country (T-018); null until the carpenter chose it (first sign-in). */
export interface Me { user_id: string; tz: string; lang: 'he' | 'en'; country?: Country | null; limits: Limits }
/** D-200 (Israel pilot): the app never sets the profile's time zone (the engine keeps its default, Asia/Jerusalem, so
 * every account's reset times are Israel time); `tz` is left out on purpose until that is decided again before the US. */
export interface MeUpdate { lang?: 'he' | 'en'; country?: Country }
/** T-041b: the photo's newest finished colour preview (engine PhotoOut.latest_render); its image is jobImagePath(job_id). */
/** T-145: `worktop_trimmed` = ids of the fronts T-144's worktop band trimmed in that render (optional: an older engine
 * leaves it out). */
export interface LatestRender { job_id: string; color: string; finished_at: string; map_version: number; worktop_trimmed?: string[] }
/** `latest_render`: optional (an older engine leaves it out); null = no preview yet. */
export interface Photo {
  photo_id: string; project_id: string; width: number; height: number; small_override: boolean; created_at: string;
  latest_render?: LatestRender | null;
  /** T-094: the newest automatic map came back unfinished and is not marked checked yet (engine; survives a reload,
   * map edits and other devices). Optional: an older engine leaves it out. */
  map_unfinished?: 'deadline' | 'turns' | null;
}
/** `job_number`: per-account number from 1, never reused (engine); shown when the job has no name.
 * T-025: `closed_at` (null = open), `photos_delete_at` (when the engine's retention deletes the photos; null = not
 * planned) and `photos_deleted_at` (done; the job and its maps stay). Optional: an older engine leaves them out. */
export interface Project {
  project_id: string; job_number: number; title: string; training_consent: boolean; created_at: string; photos: Photo[];
  closed_at?: string | null; photos_delete_at?: string | null; photos_deleted_at?: string | null;
}
export interface MapVersion { photo_id: string; version: number; source: 'auto' | 'edit'; saved_at: string; map?: unknown }
export interface JobError { reason: string; message: string; resets_at?: string | null; params?: Record<string, unknown> | null }
export interface Job {
  job_id: string; kind: 'auto_map' | 'render'; status: 'queued' | 'running' | 'done' | 'failed'; request_id: string;
  photo_id: string; attempts: number; created_at: string; started_at?: string | null; finished_at?: string | null;
  result?: Record<string, unknown> | null; error?: JobError | null; maps_left_today?: number | null;
  /** On auto-map submit: this map runs past the daily limit because its job was already started (D-151). */
  over_daily_limit?: boolean | null;
}

/** A refusal or outage from the engine: reason code, when it ends (ISO, where known) and the public numbers. */
export class EngineError extends Error {
  constructor(public reason: string, public status: number, public resetsAt: string | null = null,
    public params: Record<string, unknown> = {}) { super(reason); }
}

/** Elevation without measurements (D-91): relative boxes per wall, never mm (server/openapi/v1.json ElevationOut). */
export interface Elevation { photo_id: string; map_version: number; measurements: false; to_scale: boolean; walls: ElevationWallIn[] }

export interface UploadOptions { requestId: string; allowSmall: boolean }

/** T-040 item 4: the carpenter's business details for the customer's estimate (server/openapi/v1.json BusinessOut). */
export interface Business {
  name: string; phone: string; email: string; address: string; tax_id: string;
  has_logo: boolean; logo_type: string | null; updated_at: string | null;
}
export type BusinessUpdate = Partial<Pick<Business, 'name' | 'phone' | 'email' | 'address' | 'tax_id'>>;
/** The table's length caps (migration 20261222000002), so a screen never sends what the engine refuses. */
export const BUSINESS_MAX: Record<keyof BusinessUpdate, number> = { name: 120, phone: 40, email: 254, address: 240, tax_id: 40 };
/** Upload cap of the logo file (the engine re-encodes it to ≤ 1 MB, ≤ 1024 px). */
export const LOGO_MAX_BYTES = 3 * 1024 * 1024;

export interface CloudClient {
  health(): Promise<Health>;
  me(): Promise<Me>;
  /** Change my profile (T-018: the account's country; display only, never any stored money). */
  updateMe(u: MeUpdate): Promise<Me>;
  /** T-030 (app-CLAUDE §6, privacy B1): delete the account and all its data on the engine (jobs, photos, maps,
   * renders, training copies and the login itself). Cannot be undone. */
  deleteMe(): Promise<void>;
  projects(): Promise<Project[]>;
  project(id: string): Promise<Project>;
  createProject(title: string, trainingConsent: boolean): Promise<Project>;
  /** D-156: the job's photo-use tick (internal quality control, opt-in). false deletes the job's training copies. */
  setTrainingConsent(projectId: string, consent: boolean): Promise<Project>;
  uploadPhoto(projectId: string, bytes: Uint8Array, contentType: string, o: UploadOptions): Promise<Photo>;
  /** T-025: close the job (its photos are deleted after the retention time unless photo use is ticked) or open it
   * again. */
  setClosed(projectId: string, closed: boolean): Promise<Project>;
  /** T-025: delete a photo (work image, renders, training copy, maps) / a whole job, on the engine. */
  deletePhoto(photoId: string): Promise<void>;
  deleteProject(projectId: string): Promise<void>;
  /** The latest map, or null when the photo has none yet. */
  getMap(photoId: string): Promise<MapVersion | null>;
  /** `openingsSigned`: the job's customer signed (D-159 core gate open), so the save may set openings and handles;
   * without it the engine refuses such a save (OPENINGS_LOCKED). */
  putMap(photoId: string, map: unknown, baseVersion: number | null, openingsSigned?: boolean): Promise<MapVersion>;
  /** T-094: the carpenter marks an unfinished automatic map as checked (the only thing that clears the flag). */
  markMapChecked(photoId: string): Promise<{ photo_id: string; map_unfinished: null }>;
  /** T-039 (D-209): only after the carpenter tapped the provider notice; `consentVersion` = the notice's version
   * (MAP_CONSENT_VERSION). The engine refuses a map without it (PROVIDER_CONSENT_REQUIRED, nothing reserved or sent). */
  autoMap(photoId: string, requestId: string, consentVersion: string): Promise<Job>;
  render(photoId: string, requestId: string, color: string, mapVersion?: number): Promise<Job>;
  /** T-023 (D-176 step 2, D-177 checked maps only): the "align fronts" preview of one map version. The engine's
   * contract is mirrored HERE only (today: POST /jobs/straighten, a render job whose result has mode 'straighten'). */
  straighten(photoId: string, requestId: string, color: string, mapVersion: number): Promise<Job>;
  job(id: string): Promise<Job>;
  /** The numbered elevation of a photo's latest map, no mm ($0, computed on the server). */
  elevation(photoId: string): Promise<Elevation>;
  /** The customer PDF of that elevation (POST with this body; the download adapter fetches it with the login header). */
  /** `country`: the account's (T-018): the PDF's date format and paper size follow it; else the engine uses the stored
   * one. */
  elevationPdf(photoId: string, lang: 'he' | 'en', country?: Country | null): { path: string; body: string };
  /** T-020 r2: the ordering sheet with sizes (the engine keeps it off until a signed-final-quote record exists, D-113):
   * the quote's signed state, scale, units stamp and typed sizes (core orderSheetAsk, only when it is ok – sizes out of
   * range are never sent); `country` sets only the date and the paper. */
  elevationMmPdf(photoId: string, lang: 'he' | 'en', ask: OrderSheetAsk, country?: Country | null): { path: string; body: string };
  /** Paths of the owner-only images (they need the login header: the image adapter fetches them). */
  photoImagePath(photoId: string): string;
  jobImagePath(jobId: string): string;
  authHeaders(): Promise<Record<string, string>>;
  /** T-040: my business details (empty strings until saved), their update (fields left out keep their value), and
   * the logo: upload (the engine cleans it), remove, and its owner-only path for the image adapter. */
  business(): Promise<Business>;
  updateBusiness(b: BusinessUpdate): Promise<Business>;
  uploadLogo(bytes: Uint8Array, contentType: string): Promise<Business>;
  deleteLogo(): Promise<Business>;
  logoPath(): string;
  /** T-042 P1 (D-211): the job's kitchen – photo order, kitchen-wide numbers, linked fronts (version 0 = none saved). */
  kitchen(projectId: string): Promise<KitchenVersion>;
  /** Save a new version; `baseVersion` = the version the edit started from (another one now → KITCHEN_CONFLICT). */
  putKitchen(projectId: string, doc: KitchenDoc, baseVersion: number): Promise<KitchenVersion>;
  /** T-047 (D-101): one feedback note; the same client_id again is the same note (stored once, duplicate true). */
  sendFeedback(note: FeedbackSend): Promise<FeedbackReceipt>;
  /** T-056: the price-screen code per account (hashed on the engine; wrong tries counted there). */
  quotePin(): Promise<QuotePinState>;
  setQuotePin(body: QuotePinSet): Promise<QuotePinState>;
  verifyQuotePin(pin: string): Promise<QuotePinState>;
  deleteQuotePin(): Promise<void>;
}

/** T-056: the price-screen code on the engine (server/openapi/v1.json QuotePinOut): whether the account has one, whether
 * the code sent was right (null: nothing checked) and the ms until the next code is checked (wrong tries). */
export interface QuotePinState { set: boolean; ok: boolean | null; wait_ms: number; code_id?: string | null }
/** T-056: set the code (`current` = the old one, when the account has one), or move a device code in once (its salt
 * and sha256("<salt>:<code>"), never the code). */
export type QuotePinSet = { pin: string; current?: string } | { device: { salt: string; hash: string }; base?: string };

/** T-047: the engine's answer to a feedback note (server/openapi/v1.json FeedbackOut). */
export interface FeedbackReceipt { id: string; client_id: string; received_at: string; duplicate: boolean }

export interface CloudClientOptions {
  http: CloudHttp;
  root: string;                          // e.g. '/cloud/api/v1'
  token: () => Promise<string | null>;   // the login adapter's current access token
  lang: () => string;                    // he | en (Accept-Language: the server's fallback text matches the screen)
}

const enc = encodeURIComponent;

export function createCloudClient(o: CloudClientOptions): CloudClient {
  async function headers(): Promise<Record<string, string>> {
    const t = await o.token();
    if (!t) throw new EngineError('AUTH_REQUIRED', 401);
    return { Authorization: `Bearer ${t}`, 'Accept-Language': o.lang() };
  }

  async function call<T>(path: string, init: CloudHttpInit = {}, auth = true): Promise<T> {
    const h = { ...(auth ? await headers() : {}), ...(init.headers ?? {}) };
    let r: HttpResponse;
    try {
      r = await o.http(o.root + path, { ...init, headers: h });
    } catch {
      throw new EngineError('ENGINE_DOWN', 0);
    }
    if (r.status === 204) return undefined as T;
    const body = (await r.json().catch(() => null)) as Record<string, unknown> | null;
    if (!r.ok) {
      const reason = typeof body?.reason === 'string' ? body.reason : r.status >= 502 ? 'ENGINE_DOWN' : 'SERVER_ERROR';
      const resets = typeof body?.resets_at === 'string' ? body.resets_at : null;
      const params = body?.params && typeof body.params === 'object' ? (body.params as Record<string, unknown>) : {};
      throw new EngineError(reason, r.status, resets, params);
    }
    return body as T;
  }

  const json = (method: string, data: unknown): CloudHttpInit =>
    ({ method, body: JSON.stringify(data), headers: { 'Content-Type': 'application/json' } });

  return {
    health: () => call('/health', {}, false),
    me: () => call('/me'),
    updateMe: (u) => call('/me', json('PUT', u)),
    deleteMe: () => call('/me', { method: 'DELETE' }),
    projects: () => call('/projects'),
    project: (id) => call(`/projects/${enc(id)}`),
    createProject: (title, trainingConsent) => call('/projects', json('POST', { title, training_consent: trainingConsent })),
    setTrainingConsent: (projectId, consent) => call(`/projects/${enc(projectId)}`, json('PATCH', { training_consent: consent })),
    setClosed: (projectId, closed) => call(`/projects/${enc(projectId)}`, json('PATCH', { closed })),
    deletePhoto: (photoId) => call(`/photos/${enc(photoId)}`, { method: 'DELETE' }),
    deleteProject: (projectId) => call(`/projects/${enc(projectId)}`, { method: 'DELETE' }),
    uploadPhoto: (projectId, bytes, contentType, u) => call(
      `/projects/${enc(projectId)}/photos?request_id=${enc(u.requestId)}&allow_small=${u.allowSmall}`,
      { method: 'POST', body: bytes, headers: { 'Content-Type': contentType } }),
    async getMap(photoId) {
      try {
        return await call<MapVersion>(`/photos/${enc(photoId)}/map`);
      } catch (e) {
        if (e instanceof EngineError && e.reason === 'NOT_FOUND') return null;
        throw e;
      }
    },
    putMap: (photoId, map, baseVersion, openingsSigned) => call(`/photos/${enc(photoId)}/map`,
      json('PUT', { map, base_version: baseVersion, ...(openingsSigned ? { openings_signed: true } : {}) })),
    markMapChecked: (photoId) => call(`/photos/${enc(photoId)}/map/checked`, { method: 'POST' }),
    autoMap: (photoId, requestId, consentVersion) => call('/jobs/auto-map', json('POST',
      { photo_id: photoId, request_id: requestId, provider_consent: true, consent_version: consentVersion })),
    // T-024 (D-178): with the glass flag on, the engine paints glass the carpenter included (quote: true)
    render: (photoId, requestId, color, mapVersion) => call('/jobs/render',
      json('POST', { photo_id: photoId, request_id: requestId, color, ...(mapVersion ? { map_version: mapVersion } : {}),
        ...(glassOn() ? { paint_included_glass: true } : {}) })),
    straighten: (photoId, requestId, color, mapVersion) => call('/jobs/straighten',
      json('POST', { photo_id: photoId, request_id: requestId, color, map_version: mapVersion,
        ...(glassOn() ? { paint_included_glass: true } : {}) })),
    job: (id) => call(`/jobs/${enc(id)}`),
    elevation: (photoId) => call(`/photos/${enc(photoId)}/elevation`, json('POST', {})),
    elevationPdf: (photoId, lang, country) => ({ path: `${o.root}/photos/${enc(photoId)}/elevation/pdf`,
      body: JSON.stringify({ lang, ...(country ? { country } : {}) }) }),
    elevationMmPdf: (photoId, lang, ask, country) => ({ path: `${o.root}/photos/${enc(photoId)}/elevation/pdf-mm`,
      body: JSON.stringify({ lang, final_quote_signed: ask.final_quote_signed, scale: ask.scale, units: ask.units, measures: ask.measures,
        ...(country ? { country } : {}) }) }),
    photoImagePath: (photoId) => `${o.root}/photos/${enc(photoId)}/image`,
    jobImagePath: (jobId) => `${o.root}/jobs/${enc(jobId)}/image`,
    authHeaders: headers,
    business: () => call('/me/business'),
    updateBusiness: (b) => call('/me/business', json('PUT', b)),
    uploadLogo: (bytes, contentType) => call('/me/business/logo', { method: 'PUT', body: bytes, headers: { 'Content-Type': contentType } }),
    deleteLogo: () => call('/me/business/logo', { method: 'DELETE' }),
    logoPath: () => `${o.root}/me/business/logo`,
    kitchen: (projectId) => call(`/projects/${enc(projectId)}/kitchen`),
    putKitchen: (projectId, doc, baseVersion) => call(`/projects/${enc(projectId)}/kitchen`, json('PUT', { base_version: baseVersion, doc })),
    sendFeedback: (note) => call('/feedback', json('POST', note)),
    quotePin: () => call('/me/quote-pin'),
    setQuotePin: (body) => call('/me/quote-pin', json('PUT', body)),
    verifyQuotePin: (pin) => call('/me/quote-pin/verify', json('POST', { pin })),
    deleteQuotePin: () => call('/me/quote-pin', { method: 'DELETE' }),
  };
}
