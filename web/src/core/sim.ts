// T-073: the maker-site simulator (/s/<maker>): client for the engine's /api/v1/sim routes and the screen logic that
// is not drawing. No DOM: the HTTP function, the access code and the visitor id come from adapters. Never any price.
import type { HttpResponse } from './api';
import { EngineError, type CloudHttp, type CloudHttpInit } from './cloud';

export type SimLang = 'he' | 'en';
export interface SimName { he: string; en: string }
export type SimProfile = 'flat' | 'frame' | 'groove' | 'handleless';
// show_code (T-141): false = a made-up code that only repeats the name: the app shows the name only
export interface SimModel { code: string; name: SimName; profile: SimProfile; image?: string | null; show_code?: boolean }
export interface SimColour { code: string; name: SimName; hex: string; image?: string | null }
export interface SimTheme { primary: string; accent: string; background: string; text: string }
export interface SimLeft { photos: number; renders: number; photos_per_day: number; renders_per_day: number; resets_at: string }
export interface SimConfig {
  id: string; name: SimName; tagline?: SimName | null; theme: SimTheme; logo?: string | null;
  models: SimModel[]; colours: SimColour[]; lead_colour: string; left?: SimLeft | null;
  services: { auto_map: boolean; render: boolean; capped: boolean }; gallery: boolean;
  sim_pass?: string | null;           // T-119: only after the right code; sent as X-Sim-Pass, keeps working through a pause
}
export interface SimPhoto { photo_id: string; width: number; height: number; photos_left: number }
export interface SimJob {
  job_id: string; kind: 'auto_map' | 'render'; status: 'queued' | 'running' | 'done' | 'failed'; photo_id: string;
  fronts?: number | null; colour_code?: string | null; model_code?: string | null;
  /** T-121: a done auto map's painted fronts, one quad each (work image px); a swatch tap flashes them. */
  outlines?: [number, number][][] | null;
  error?: { reason: string; resets_at?: string | null } | null; renders_left?: number | null;
}
export type SimRegion = 'north' | 'centre' | 'south';
export const SIM_REGIONS: readonly SimRegion[] = ['north', 'centre', 'south'];
export interface SimLeadIn {
  request_id: string; first_name: string; contact: string; region: SimRegion; privacy_consent: boolean;
  marketing_opt_in: boolean; photo_ids: string[]; model_code: string | null; colour_code: string | null; lang: SimLang;
}
export interface SimLeadOut { lead_id: string; received_at: string; duplicate: boolean }
export interface SimGallery { kitchens: { id: string; variants: { colour_code: string; model_code?: string | null }[] }[] }

export const SIM_MAX_PHOTOS = 3;
/** Reasons after which only "contact us" helps today (no new map can start). */
export const SIM_CONTACT_REASONS = ['SIM_CAP', 'APP_DAILY', 'APP_MONTHLY', 'KILL', 'AUTO_MAP_OFF'] as const;
export const wantsContact = (reason: string) => (SIM_CONTACT_REASONS as readonly string[]).includes(reason);

export interface SimClientOptions {
  http: CloudHttp;
  root: string;                       // the engine API v1 root, e.g. '/cloud/api/v1'
  maker: string;
  code: () => string | null;          // the demo access code the visitor typed (adapters keep it for the session)
  pass?: { get(): string | null; set(p: string): void };   // T-119: the engine's code pass (adapters keep it for the session)
  visitor: () => string;              // the device's random visitor id
  lang: () => SimLang;
}

export interface SimClient {
  config(): Promise<SimConfig>;
  upload(bytes: Uint8Array, requestId: string): Promise<SimPhoto>;
  startMap(photoId: string, requestId: string): Promise<SimJob>;
  render(photoId: string, colourCode: string, modelCode: string, requestId: string): Promise<SimJob>;
  job(jobId: string): Promise<SimJob>;
  lead(body: SimLeadIn): Promise<SimLeadOut>;
  gallery(): Promise<SimGallery>;
  photoImagePath(photoId: string): string;
  jobImagePath(jobId: string): string;
  galleryImagePath(kitchen: string, variant: string): string;
  assetPath(name: string): string;
  headers(): Record<string, string>;
}

const enc = encodeURIComponent;

export function createSimClient(o: SimClientOptions): SimClient {
  const base = () => `${o.root}/sim/${enc(o.maker)}`;
  function headers(): Record<string, string> {
    const h: Record<string, string> = { 'X-Sim-Visitor': o.visitor(), 'Accept-Language': o.lang() };
    const c = o.code();
    if (c) h['X-Sim-Code'] = c;
    const p = o.pass?.get();
    if (p) h['X-Sim-Pass'] = p;
    return h;
  }
  async function call<T>(path: string, init: CloudHttpInit = {}): Promise<T> {
    let r: HttpResponse;
    try {
      r = await o.http(base() + path, { ...init, headers: { ...headers(), ...(init.headers ?? {}) } });
    } catch {
      throw new EngineError('ENGINE_DOWN', 0);
    }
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
    config: async () => {
      const c = await call<SimConfig>('');
      if (c.sim_pass) o.pass?.set(c.sim_pass);
      return c;
    },
    upload: (bytes, requestId) => call(`/photos?request_id=${enc(requestId)}&provider_consent=true`,
      { method: 'POST', body: bytes, headers: { 'Content-Type': 'image/jpeg' } }),
    startMap: (photoId, requestId) => call('/maps', json('POST', { photo_id: photoId, request_id: requestId })),
    render: (photoId, colourCode, modelCode, requestId) => call('/renders', json('POST',
      { photo_id: photoId, request_id: requestId, colour_code: colourCode, model_code: modelCode })),
    job: (jobId) => call(`/jobs/${enc(jobId)}`),
    lead: (body) => call('/leads', json('POST', body)),
    gallery: () => call('/gallery'),
    photoImagePath: (photoId) => `${base()}/photos/${enc(photoId)}/image`,
    jobImagePath: (jobId) => `${base()}/jobs/${enc(jobId)}/image`,
    galleryImagePath: (kitchen, variant) => `${base()}/gallery/${enc(kitchen)}/${enc(variant)}`,
    assetPath: (name) => `${base()}/assets/${enc(name)}`,
    headers,
  };
}

/** Poll a job until it is done or failed (or `timeoutMs` passed → TIMEOUT). Never re-submits a paid job. */
export async function waitJob(c: SimClient, first: SimJob, sleep: (ms: number) => Promise<void>, now: () => number,
  timeoutMs = 240_000, everyMs = 1200): Promise<SimJob> {
  let j = first;
  const end = now() + timeoutMs;
  while (j.status === 'queued' || j.status === 'running') {
    if (now() > end) throw new EngineError('TIMEOUT', 504, null, { seconds: Math.round(timeoutMs / 1000) });
    await sleep(everyMs);
    j = await c.job(j.job_id);
  }
  if (j.status === 'failed') throw new EngineError(j.error?.reason ?? 'SERVER_ERROR', 0, j.error?.resets_at ?? null);
  return j;
}

// ---------------------------------------------------------------- lead form (the engine checks the same again)
export interface LeadDraft { firstName: string; contact: string; region: SimRegion | null; privacy: boolean; marketing: boolean }
export type LeadField = 'firstName' | 'contact' | 'region' | 'privacy';
const EMAIL = /^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,63}$/;
const PHONE = /^\+?[0-9][0-9 -]{6,18}[0-9]$/;

export function contactKind(v: string): 'email' | 'phone' | null {
  const s = v.trim();
  return EMAIL.test(s) ? 'email' : PHONE.test(s) ? 'phone' : null;
}

/** The fields still wrong, in form order (empty = ready to send). */
export function leadProblems(d: LeadDraft): LeadField[] {
  const out: LeadField[] = [];
  const name = d.firstName.trim();
  if (!name || name.length > 60) out.push('firstName');
  if (!contactKind(d.contact) || d.contact.trim().length > 254) out.push('contact');
  if (!d.region) out.push('region');
  if (!d.privacy) out.push('privacy');
  return out;
}

export function leadBody(d: LeadDraft, o: { requestId: string; photoIds: string[]; model: string | null; colour: string | null; lang: SimLang }): SimLeadIn {
  return {
    request_id: o.requestId, first_name: d.firstName.trim().replace(/\s+/g, ' '), contact: d.contact.trim(),
    region: d.region ?? 'centre', privacy_consent: d.privacy === true, marketing_opt_in: d.marketing === true,
    photo_ids: o.photoIds.slice(0, SIM_MAX_PHOTOS), model_code: o.model, colour_code: o.colour, lang: o.lang,
  };
}

// ---------------------------------------------------------------- picture choice, watermark, theme
/** A render is a colour on a photo; the model code is a label only (the renderer paints colour, not door shape),
 *  so switching the model keeps the picture and changes the codes. */
export const renderKey = (photoId: string, colourCode: string) => `${photoId}|${colourCode}`;

/** The watermark's two lines: the maker's name and the chosen codes (Latin codes stay as they are in Hebrew too). */
export function watermarkLines(cfg: SimConfig, lang: SimLang, modelCode: string | null, colourCode: string | null): [string, string] {
  const m = cfg.models.find((x) => x.code === modelCode);
  const shown = m ? shownModelCode(m) : modelCode;            // T-141: a hidden design code is left out of the band too
  const codes = [shown, colourCode].filter((x): x is string => !!x).join(' · ');
  return [cfg.name[lang], codes];
}

/** T-122 (D-276 b): the chosen model and colour by name, the same two chips the result shows under the picture, for the
 *  saved / shared picture's band ("" when nothing is chosen). Unknown codes are left out (the codes line has them). */
export function watermarkChips(cfg: SimConfig, lang: SimLang, modelCode: string | null, colourCode: string | null): string {
  const m = cfg.models.find((x) => x.code === modelCode), c = cfg.colours.find((x) => x.code === colourCode);
  return [m?.name[lang], c?.name[lang]].filter((x): x is string => !!x).join(' · ');
}

export const shareFileName = (maker: string, modelCode: string | null, colourCode: string | null) =>
  `${maker}-${[modelCode, colourCode].filter(Boolean).join('-') || 'kitchen'}.jpg`;

/** T-141: the model code to show beside its name, or null when the maker marked it as not shown. */
export function shownModelCode(m: SimModel): string | null {
  return m.show_code === false ? null : m.code;
}

/** T-141 owner's eye: a very light colour (relative luminance above 0.7, e.g. Greige, Antique white) needs a stronger
 * ring to read as a chip on a white page. */
export function lightChip(hex: string): boolean {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  if (!m) return false;
  const [r, g, b] = [m[1]!, m[2]!, m[3]!].map((x) => parseInt(x, 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b! > 0.7;
}

/** Text colour (dark or light) that reads on a background hex colour. */
export function inkOn(hex: string): '#111111' | '#FFFFFF' {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  if (!m) return '#111111';
  const [r, g, b] = [m[1]!, m[2]!, m[3]!].map((x) => parseInt(x, 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  const L = 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
  return L > 0.4 ? '#111111' : '#FFFFFF';
}

/** Before/after slider position (0..100) from a pointer x inside a box (left edge, width); clamped. */
export function sliderAt(x: number, left: number, width: number): number {
  if (width <= 0) return 50;
  return Math.max(0, Math.min(100, ((x - left) / width) * 100));
}

/** The landing title's key (owner's eye F4): a Hebrew name takes the prefix as one word («בפורמקס»); a Latin name
 * takes «ב־» joined to it with a word joiner, so the line never breaks after the prefix. */
export function headlineKey(makerName: string): 'sim.landing.headline' | 'sim.landing.headlineLatin' {
  return /^[A-Za-z0-9]/.test(makerName.trim()) ? 'sim.landing.headlineLatin' : 'sim.landing.headline';
}
