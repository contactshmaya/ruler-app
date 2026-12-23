// Client for the local engine server (/api/v1). The HTTP function is injected by an adapter (core has no fetch).
import type { Line, MapSpec } from './schema';

export interface HttpResponse { ok: boolean; status: number; json(): Promise<unknown> }
export type HttpFn = (url: string, init?: { method?: string; body?: string; headers?: Record<string, string> }) => Promise<HttpResponse>;

export type MapSource = 'hand' | 'agent' | 'best';
export const MAP_SOURCES: MapSource[] = ['hand', 'agent', 'best'];

export interface KitchenInfo { id: string; maps: MapSource[]; edits: MapSource[]; checked?: MapSource[] }
export interface SnapLine { line: Line; action: string | null; shift_px: [number, number] | null }
export interface SnapResult { lines: Record<string, SnapLine>; ms: number; engine: string }
/** I18: each line the vanishing-point corrector looked at; `apply` = turn it (the photo does not clearly disagree). */
export interface StraightenLine { line: Line | null; action: string; apply: boolean; shift_px: number | null }
export interface StraightenResult { lines: Record<string, StraightenLine>; ms: number; engine: string }

/** D-84: the open folder (set) of photos and maps, and the folders opened before. */
export interface SetInfo { path: string; name: string; kitchens: number; recent: string[]; made_maps?: number }
export interface FolderEntry { name: string; path: string; photos: number; maps: number }
/** One folder in the Browse dialog ('' = the list of drives). */
export interface FolderList { path: string; parent: string | null; dirs: FolderEntry[]; photos?: number; maps?: number }

/** A feedback note (D-101). `kitchen` / `base`: the local editor's open kitchen (the cloud editor: the photo id).
 * T-047: `client_id` (the note's own id, so a re-send is stored once), and in the cloud app the job (`project_id`) /
 * photo it was written on. Never a photo or a map. */
export interface FeedbackNote {
  screen: string; text: string; t: string; kitchen?: string; base?: MapSource;
  client_id?: string; project_id?: string; photo_id?: string; job_id?: string;
}
/** T-047: what the cloud app's feedback store answers: sent now, or kept on the device with the reason (D-13). */
export type FeedbackOutcome = { state: 'sent' } | { state: 'queued'; reason: 'offline' | 'busy' | 'other'; minutes?: number }
  /** T-047 r3: the engine refused the note as invalid: kept for one more try at the next app start, or dropped. */
  | { state: 'refused'; kept: boolean };

export class ApiError extends Error {
  constructor(public code: string, public status: number) { super(code); }
}

export interface Api {
  kitchens(): Promise<KitchenInfo[]>;
  photoUrl(k: string): string;
  getMap(k: string, source: MapSource, edited: boolean): Promise<unknown>;
  saveMap(k: string, base: MapSource, map: MapSpec): Promise<void>;
  log(k: string, base: MapSource, events: object[]): Promise<void>;
  /** D-101: a feedback note from any screen; the open kitchen (and its map) is attached when there is one. */
  feedback(note: FeedbackNote): Promise<void | FeedbackOutcome>;
  /** Earlier saved versions of the edited map, oldest first (undo after a reload). */
  history(k: string, base: MapSource): Promise<unknown[]>;
  snap(k: string, map: MapSpec, names: string[], searchPx: number): Promise<SnapResult>;
  straighten(k: string, map: MapSpec): Promise<StraightenResult>;
  getSet(): Promise<SetInfo>;
  openSet(path: string): Promise<SetInfo>;
  browse(path: string): Promise<FolderList>;
}

export function createApi(http: HttpFn, root = '/api/v1'): Api {
  async function call<T>(url: string, init?: Parameters<HttpFn>[1]): Promise<T> {
    let r: HttpResponse;
    try {
      r = await http(root + url, init);
    } catch {
      throw new ApiError('ENGINE_DOWN', 0);
    }
    const body = (await r.json().catch(() => ({}))) as { detail?: unknown };
    if (!r.ok) throw new ApiError(typeof body.detail === 'string' ? body.detail : `HTTP_${r.status}`, r.status);
    return body as T;
  }
  const json = (method: string, data: unknown) => ({
    method,
    body: JSON.stringify(data),
    headers: { 'Content-Type': 'application/json' },
  });
  return {
    kitchens: async () => (await call<{ kitchens: KitchenInfo[] }>('/kitchens')).kitchens,
    photoUrl: (k) => `${root}/kitchens/${encodeURIComponent(k)}/photo`,
    getMap: (k, s, edited) => call(`/kitchens/${encodeURIComponent(k)}/maps/${edited ? 'edit-' : ''}${s}`),
    saveMap: async (k, base, map) => { await call(`/kitchens/${encodeURIComponent(k)}/maps/edit-${base}`, json('PUT', { map })); },
    log: async (k, base, events) => { await call(`/kitchens/${encodeURIComponent(k)}/log`, json('POST', { base, events })); },
    feedback: async (note) => { await call('/feedback', json('POST', note)); },
    history: async (k, base) => (await call<{ versions: unknown[] }>(`/kitchens/${encodeURIComponent(k)}/history/${base}`)).versions,
    snap: (k, map, names, searchPx) => call('/snap', json('POST', { kitchen: k, map, names, search_px: searchPx })),
    straighten: (k, map) => call('/straighten', json('POST', { kitchen: k, map })),
    getSet: () => call('/set'),
    openSet: (path) => call('/set', json('POST', { path })),
    browse: (path) => call(`/browse?path=${encodeURIComponent(path)}`),
  };
}
