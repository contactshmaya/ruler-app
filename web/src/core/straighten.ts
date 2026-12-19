// T-023 – the "align fronts" preview step (D-176 step 2; D-177 checked maps only). Internal name: straighten.
// No DOM. Behind the `straighten` flag (core/flags.ts): with the flag off nothing here is used.
//
// Rules (owner decisions D-176 / D-177, card T-023):
// - The button is enabled only when (1) an as-is colour preview exists for this photo, this colour and the CURRENT map
//   version, and (2) that map version is checked: the map carries `owner_checked` (the owner's "mark as checked",
//   D-70 / D-77) or `carpenter_checked` (the carpenter's "finish", D-177, T-023 r2). Any edit clears both (core/store.ts).
// - Otherwise it is disabled with a visible reason: needPreview first, then needCheck.
// - Once made, a toggle "As is | Aligned" switches the shown image; both stay cached per photo + colour + map version.
// - A map edit makes a new map version: the key changes, so the old images are stale and are not shown (same key rule
//   for the as-is image here).
// - The engine's contract is mirrored in ONE place: CloudClient.straighten (core/cloud.ts) for the call, and the
//   result's `shown` / `reason_code` here (server side: cloud/straighten.py). Not shown → no toggle, the reason's text.
import { createStore } from 'zustand/vanilla';
import { EngineError, type CloudClient, type Job, type ServiceState } from './cloud';
import { jobOpen, pollJob, type ReasonLike } from './shell';
import { requestKey, type Kv } from './shellStore';

export type StraightenView = 'asIs' | 'aligned';
export type GateWhy = 'needPreview' | 'needCheck';

/** The engine's "not shown" reason codes (server cloud/straighten.py REASON_CODES); each has a text in
 * preview.straighten.notShown.* (HE + EN). An unknown code shows the 'other' text. */
export const NOT_SHOWN_CODES = ['not_checked', 'wide_lens', 'no_fronts', 'weak_vp', 'qa_failed', 'other'] as const;
export type NotShownCode = (typeof NOT_SHOWN_CODES)[number];
export const notShownCode = (c: unknown): NotShownCode =>
  (NOT_SHOWN_CODES as readonly string[]).includes(c as string) ? (c as NotShownCode) : 'other';

/** Cache key: photo + colour (upper case, as the engine stores it) + map version. */
export const straightenKey = (photo: string, color: string, mapVersion: number) => `${photo}|${color.toUpperCase()}|${mapVersion}`;

/** What the engine says about the photo's latest map: its version and whether it is checked (D-77). */
export interface MapCheck { version: number | null; checked: boolean }

export const mapCheckOf = (mv: { version: number; map?: unknown } | null): MapCheck => ({
  version: mv?.version ?? null,
  checked: !!(mv?.map && typeof mv.map === 'object'
    && ((mv.map as { owner_checked?: unknown }).owner_checked || (mv.map as { carpenter_checked?: unknown }).carpenter_checked)),
});

/** A finished as-is preview → the key it belongs to (null when it is not a done render with version + colour). */
export function asIsKeyOf(photo: string, job: Job | null | undefined): string | null {
  if (!job || job.status !== 'done' || job.result?.mode === 'straighten') return null;
  const v = job.result?.map_version, c = job.result?.color;
  return typeof v === 'number' && typeof c === 'string' ? straightenKey(photo, c, v) : null;
}

export interface AlignedState { job: Job | null; error: ReasonLike | null }

export interface ScreenIn {
  flag: boolean;
  server: ServiceState | null | undefined;   // health.straighten; null = health not read yet; undefined = an engine
                                             // without the step (treated as switched off)
  map: MapCheck | undefined;                 // undefined: not read yet
  asIs: Job | undefined;                     // the cached as-is preview for (photo, colour, current version)
  aligned: AlignedState | undefined;         // the cached aligned preview for the same key
  view: StraightenView | undefined;
}

export interface ScreenOut {
  show: boolean;               // the step is on the screen at all (flag)
  button: boolean;             // the "align fronts" button is shown (hidden while the aligned image exists: the
                               // toggle replaces it, owner-eye r3 fix 1)
  enabled: boolean;
  why: GateWhy | null;         // the visible reason when disabled by the rules
  serverReason: string | null; // the engine's reason code when the step is switched off there
  running: boolean;
  toggle: boolean;             // the As is | Aligned toggle is shown
  notShown: NotShownCode | null; // the engine said no (guard or hard QA): its reason; the image is the as-is one
  shown: StraightenView;       // which image is shown
  error: ReasonLike | null;
}

export function straightenScreen(i: ScreenIn): ScreenOut {
  const off: ScreenOut = { show: false, button: false, enabled: false, why: null, serverReason: null, running: false, toggle: false,
    shown: 'asIs', error: null, notShown: null };
  if (!i.flag) return off;
  const running = !!i.aligned && (jobOpen(i.aligned.job ?? undefined) || (!i.aligned.job && !i.aligned.error));
  const done = i.aligned?.job?.status === 'done';
  const why: GateWhy | null = !i.asIs ? 'needPreview' : !i.map?.checked ? 'needCheck' : null;
  const serverReason = i.server === null ? null
    : !i.server ? 'STRAIGHTEN_OFF' : !i.server.available ? (i.server.reason ?? 'STRAIGHTEN_OFF') : null;
  // engine contract (RESULT.md): result.shown false = not aligned, the image is the step-1 image, reason_code says why
  const notShown = done && i.aligned!.job!.result?.shown === false ? notShownCode(i.aligned!.job!.result?.reason_code) : null;
  const toggle = done && !notShown && !!i.asIs;
  return {
    show: true,
    button: !toggle,
    enabled: !why && !serverReason && !!i.server?.available && !running && !done && i.map?.version != null,
    why, serverReason: why ? null : serverReason, running, toggle, notShown,
    shown: toggle && (i.view ?? 'aligned') === 'aligned' ? 'aligned' : 'asIs',
    error: i.aligned?.error ?? null,
  };
}

// ---------------------------------------------------------------- store (its own, so the shell store is unchanged)
export interface StraightenDeps {
  client: CloudClient;
  kv: Kv;
  uuid: () => string;
  sleep: (ms: number) => Promise<void>;
  pollMs?: number;
}

export interface StraightenState {
  maps: Record<string, MapCheck>;                     // photo → latest map version + checked
  asIs: Record<string, Job>;                          // key → done as-is preview
  aligned: Record<string, AlignedState>;              // key → aligned preview
  view: Record<string, StraightenView>;               // key → toggle position
}

export interface StraightenActions {
  /** Read the photo's latest map ($0): its version and checked mark. Call on opening the preview screen. */
  loadMap(photo: string): Promise<void>;
  /** Keep a finished as-is preview under its key (photo + colour + the map version it was made from). */
  noteAsIs(photo: string, job: Job | null | undefined): void;
  /** Start (or re-attach to) the aligned preview of the current map version; refuses when the rules say no. */
  straighten(photo: string, color: string): Promise<void>;
  setView(key: string, v: StraightenView): void;
}

export type StraightenStore = ReturnType<typeof createStraightenStore>;

export function createStraightenStore(d: StraightenDeps) {
  const poll = d.pollMs ?? 1500;
  const busy = new Set<string>();
  return createStore<StraightenState & StraightenActions>()((set, get) => ({
    maps: {}, asIs: {}, aligned: {}, view: {},

    async loadMap(photo) {
      try {
        const mv = await d.client.getMap(photo);
        set({ maps: { ...get().maps, [photo]: mapCheckOf(mv) } });
      } catch { /* not read: the button stays disabled (needs a known map version) */ }
    },

    noteAsIs(photo, job) {
      const k = asIsKeyOf(photo, job);
      if (k && job && get().asIs[k]?.job_id !== job.job_id) set({ asIs: { ...get().asIs, [k]: job } });
    },

    async straighten(photo, color) {
      const m = get().maps[photo];
      if (m?.version == null) return;
      const key = straightenKey(photo, color, m.version);
      const gate = straightenScreen({ flag: true, server: { available: true }, map: m, asIs: get().asIs[key],
        aligned: get().aligned[key], view: undefined });
      if (!gate.enabled || busy.has(key) || get().aligned[key]?.job?.status === 'done') return;
      busy.add(key);
      const put = (x: Partial<AlignedState>) =>
        set({ aligned: { ...get().aligned, [key]: { job: null, error: null, ...get().aligned[key], ...x } } });
      // one request id per (photo, colour, version) until that job ends: a double tap or resend is the same job
      const kvKey = requestKey('straighten', photo);
      const held = ((): { rid?: unknown; key?: unknown } | null => {
        try { return JSON.parse(d.kv.get(kvKey) ?? 'null') as { rid?: unknown; key?: unknown } | null; } catch { return null; }
      })();
      const rid = held && held.key === key && typeof held.rid === 'string' ? held.rid : d.uuid();
      d.kv.set(kvKey, JSON.stringify({ rid, key }));
      put({ job: null, error: null });
      try {
        const job = await d.client.straighten(photo, rid, color.toUpperCase(), m.version);
        put({ job });
        const end = await pollJob(d.client.job, job.job_id, d.sleep, { intervalMs: poll, onUpdate: (j) => put({ job: j }) });
        if (!jobOpen(end)) d.kv.del(kvKey);
        put({ job: end, error: end.status === 'failed' && end.error
          ? { reason: end.error.reason, resetsAt: end.error.resets_at, params: end.error.params } : null });
        if (end.status === 'done' && end.result?.shown !== false) set({ view: { ...get().view, [key]: 'aligned' } });
      } catch (e) {
        if (e instanceof EngineError && e.status !== 0) d.kv.del(kvKey);
        put({ job: null, error: e instanceof EngineError
          ? { reason: e.reason, resetsAt: e.resetsAt, params: e.params } : { reason: 'SERVER_ERROR' } });
        // the engine says the map is not checked (it changed elsewhere): re-read it so the reason shows
        if (e instanceof EngineError && e.reason === 'MAP_NOT_CHECKED') await get().loadMap(photo);
      } finally {
        busy.delete(key);
      }
    },

    setView(key, v) { set({ view: { ...get().view, [key]: v } }); },
  }));
}
