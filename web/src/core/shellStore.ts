// App shell state (Zustand, no DOM): jobs, the open job's photos, automatic-map jobs, previews, the last refusal.
// Paid work (automatic map) always carries a request id kept on the device per photo, so a double tap, a reload or a
// retry is the same job and is charged once (app-CLAUDE §5). Status polling is a $0 read and never starts new work.
import { createStore } from 'zustand/vanilla';
import { EngineError, type CloudClient, type Health, type Job, type Project } from './cloud';
import { jobOpen, photoCount, photoOrder, pollJob, type ReasonLike } from './shell';

/** Small key–value store on the device (adapters/storage.ts). */
export interface Kv { get(k: string): string | null; set(k: string, v: string): void; del(k: string): void }

export interface ShellDeps {
  client: CloudClient;
  kv: Kv;
  uuid: () => string;
  sleep: (ms: number) => Promise<void>;
  pollMs?: number;
}

export interface Refusal extends ReasonLike { at: 'jobs' | 'project' | 'upload' | 'map' | 'preview' | 'health'; photo?: string; extra?: Record<string, number> }

export interface PreviewState { color: string; job: Job | null; error: Refusal | null }

/** Job list: at most this many jobs are read for their photo count per list load, this many at a time (the engine's
 * list route has no photo counts yet; a `photo_count` there would make it one request). */
export const COUNT_READS_MAX = 20;
export const COUNT_READS_AT_ONCE = 4;

export interface ShellState {
  projects: Project[] | null;               // the job list (from the list route: without photos)
  photoCounts: Record<string, number>;      // job → photo count, where known
  project: Project | null;
  maps: Record<string, number | null>;      // photo → latest map version (null = none yet)
  jobs: Record<string, Job>;                // photo → its automatic-map job
  previews: Record<string, PreviewState>;   // photo → last preview render
  health: Health | null;
  busy: boolean;
  refusal: Refusal | null;
}

export interface ShellActions {
  loadProjects(): Promise<void>;
  createProject(title: string, trainingConsent: boolean): Promise<Project | null>;
  openProject(id: string): Promise<void>;
  /** Upload one reduced work image; `allowSmall` = the carpenter chose "use it anyway" (D-37). */
  upload(bytes: Uint8Array, contentType: string, o: { homeownerConsent: boolean; allowSmall: boolean; longSide: number }): Promise<boolean>;
  loadHealth(): Promise<void>;
  /** Start (or re-attach to) the automatic map of every photo without a map, then follow them to the end. */
  startMaps(): Promise<void>;
  /** The carpenter asks again after a failed map: a new request id (one tap = at most one new charge). */
  retryMap(photoId: string): Promise<void>;
  preview(photoId: string, color: string): Promise<void>;
  clearRefusal(): void;
}

export type ShellStore = ReturnType<typeof createShellStore>;

const refusal = (e: unknown, at: Refusal['at'], photo?: string, extra?: Record<string, number>): Refusal =>
  e instanceof EngineError
    ? { at, photo, reason: e.reason, resetsAt: e.resetsAt, params: e.params, extra }
    : { at, photo, reason: 'SERVER_ERROR', extra };

export const requestKey = (kind: string, id: string) => `ruler.req.${kind}.${id}`;

/** Run `f` over `xs`, `n` at a time. */
async function inBatches<T>(xs: T[], n: number, f: (x: T) => Promise<void>) {
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(n, xs.length) }, async () => {
    while (next < xs.length) await f(xs[next++]!);
  }));
}

export function createShellStore(d: ShellDeps) {
  const poll = d.pollMs ?? 1500;
  return createStore<ShellState & ShellActions>()((set, get) => {
    const rendering = new Set<string>();     // photos whose preview request is on its way (a 2nd tap starts nothing)
    const counted = (p: Project) => set({ photoCounts: { ...get().photoCounts, [p.project_id]: p.photos.length } });

    async function follow(photoId: string, job: Job) {
      const end = await pollJob(d.client.job, job.job_id, d.sleep, {
        intervalMs: poll,
        onUpdate: (j) => set({ jobs: { ...get().jobs, [photoId]: j } }),
      }).catch((e) => { set({ refusal: refusal(e, 'map', photoId) }); return null; });
      if (end?.status === 'done') {
        const mv = await d.client.getMap(photoId).catch(() => null);
        set({ maps: { ...get().maps, [photoId]: mv?.version ?? null } });
      }
    }

    return {
      projects: null,
      photoCounts: {},
      project: null,
      maps: {},
      jobs: {},
      previews: {},
      health: null,
      busy: false,
      refusal: null,

      async loadProjects() {
        let list: Project[];
        try {
          list = [...(await d.client.projects())].reverse();         // one request; newest first, shown at once
        } catch (e) { set({ refusal: refusal(e, 'jobs') }); return; }
        set({ projects: list, refusal: null });
        // the list route has no photos: counts already known this session are kept; the rest are read for the
        // newest jobs only, a few at a time (a failed read leaves that count unknown, the list still works)
        const known = get().photoCounts;
        const todo = list.filter((p) => known[p.project_id] === undefined).slice(0, COUNT_READS_MAX);
        await inBatches(todo, COUNT_READS_AT_ONCE, async (p) => {
          const full = await d.client.project(p.project_id).catch(() => null);
          if (full) counted(full);
        });
      },

      async createProject(title, trainingConsent) {
        set({ busy: true });
        try {
          const p = await d.client.createProject(title.trim(), trainingConsent);
          set({ busy: false, project: p, maps: {}, jobs: {}, previews: {}, refusal: null });
          counted(p);
          return p;
        } catch (e) {
          set({ busy: false, refusal: refusal(e, 'project') });
          return null;
        }
      },

      async openProject(id) {
        if (get().project?.project_id !== id) set({ project: null, maps: {}, jobs: {}, previews: {} });
        try {
          const p = await d.client.project(id);
          const maps: Record<string, number | null> = {};
          await Promise.all(p.photos.map(async (ph) => {
            const mv = await d.client.getMap(ph.photo_id);
            maps[ph.photo_id] = mv?.version ?? null;
          }));
          set({ project: { ...p, photos: photoOrder(p.photos) }, maps: { ...get().maps, ...maps }, refusal: null });
          counted(p);
        } catch (e) { set({ refusal: refusal(e, 'project') }); }
      },

      async upload(bytes, contentType, o) {
        const p = get().project;
        if (!p) return false;
        if (photoCount(p.photos.length).full) {
          set({ refusal: { at: 'upload', reason: 'PHOTO_LIMIT', params: { max: photoCount(0).max } } });
          return false;
        }
        set({ busy: true });
        try {
          const ph = await d.client.uploadPhoto(p.project_id, bytes, contentType,
            { requestId: d.uuid(), homeownerConsent: o.homeownerConsent, allowSmall: o.allowSmall });
          const cur = get().project;
          const photos = cur && !cur.photos.some((x) => x.photo_id === ph.photo_id) ? [...cur.photos, ph] : cur?.photos ?? [ph];
          set({ busy: false, project: cur ? { ...cur, photos } : cur, maps: { ...get().maps, [ph.photo_id]: null }, refusal: null });
          if (cur) counted({ ...cur, photos });
          return true;
        } catch (e) {
          set({ busy: false, refusal: refusal(e, 'upload', undefined, { long_side: o.longSide }) });
          return false;
        }
      },

      async loadHealth() {
        try { set({ health: await d.client.health() }); } catch (e) { set({ health: null, refusal: refusal(e, 'health') }); }
      },

      async startMaps() {
        const p = get().project;
        if (!p) return;
        await Promise.all(p.photos.map(async (ph) => {
          const id = ph.photo_id;
          if (get().maps[id] != null || jobOpen(get().jobs[id])) return;
          const key = requestKey('auto_map', id);
          let rid = d.kv.get(key);
          if (!rid) { rid = d.uuid(); d.kv.set(key, rid); }
          try {
            const job = await d.client.autoMap(id, rid);
            set({ jobs: { ...get().jobs, [id]: job } });
            await follow(id, job);
          } catch (e) {
            // a refusal (limit, switched off, outage) is shown with its reason; the photo can still be mapped by hand
            set({ refusal: refusal(e, 'map', id) });
          }
        }));
      },

      async retryMap(photoId) {
        const j = get().jobs[photoId];
        if (jobOpen(j) || get().maps[photoId] != null) return;
        d.kv.set(requestKey('auto_map', photoId), d.uuid());
        const { [photoId]: _drop, ...jobs } = get().jobs;
        set({ jobs, refusal: null });
        await get().startMaps();
      },

      async preview(photoId, color) {
        // one preview per photo at a time, guarded from the tap itself (before the request leaves), so two fast taps
        // start one render; the request id is kept on the device until that render ends, so a resend is the same job
        if (rendering.has(photoId)) return;
        const prev = get().previews[photoId];
        if (prev?.job && jobOpen(prev.job)) return;
        rendering.add(photoId);
        const put = (x: Partial<PreviewState>) =>
          set({ previews: { ...get().previews, [photoId]: { color, job: null, error: null, ...get().previews[photoId], ...x } } });
        const key = requestKey('render', photoId);
        const held = ((): { rid?: unknown; color?: unknown } | null => {
          try { return JSON.parse(d.kv.get(key) ?? 'null') as { rid?: unknown; color?: unknown } | null; } catch { return null; }
        })();
        const rid = held && held.color === color && typeof held.rid === 'string' ? held.rid : d.uuid();
        d.kv.set(key, JSON.stringify({ rid, color }));
        put({ color, job: null, error: null });
        try {
          const job = await d.client.render(photoId, rid, color);              // the latest map (edits included)
          put({ job });
          const end = await pollJob(d.client.job, job.job_id, d.sleep, { intervalMs: poll, onUpdate: (j) => put({ job: j }) });
          if (!jobOpen(end)) d.kv.del(key);                                    // ended: the next tap is a new preview
          put({ job: end, error: end.status === 'failed' && end.error
            ? { at: 'preview', photo: photoId, reason: end.error.reason, resetsAt: end.error.resets_at, params: end.error.params } : null });
        } catch (e) {
          // refused or no answer: a refusal ends it (new id next time); no answer keeps the id (a resend is the same job)
          if (e instanceof EngineError && e.status !== 0) d.kv.del(key);
          put({ job: null, error: refusal(e, 'preview', photoId) });
        } finally {
          rendering.delete(photoId);
        }
      },

      clearRefusal: () => set({ refusal: null }),
    };
  });
}
