// App shell state (Zustand, no DOM): jobs, the open job's photos, automatic-map jobs, previews, the last refusal.
// Paid work (automatic map) always carries a request id kept on the device per photo, so a double tap, a reload or a
// retry is the same job and is charged once (app-CLAUDE §5). Status polling is a $0 read and never starts new work.
import { createStore } from 'zustand/vanilla';
import { EngineError, type CloudClient, type Health, type Job, type Limits, type Project } from './cloud';
import { isCountry, type Country } from './locale';
import type { LoginNote } from './auth';
import { seedPreviews, type PreviewStateOf } from './previews';
import { loadRace } from './loadRace';
import { jobOpen, mapUnfinished, MAP_CONSENT_VERSION, NOT_INVITED, limitAckKey, limitDay, limitWarning, overLimitAckKey, photoCount, photoOrder, pollJob, stopsUploads, UPLOAD_NOT_ALLOWED, type ReasonLike, type Unfinished } from './shell';

/** T-025: what the shell keeps on the device for a photo (request ids of its map and preview). */
export const photoDeviceKeys = (photoId: string) => [requestKey('auto_map', photoId), requestKey('render', photoId),
  mapConsentKey(photoId)];

/** T-039 (D-209): the carpenter's tap on the provider notice for a photo; its value is the notice version. */
export const MAP_CONSENT_PREFIX = 'ruler.mapConsent.';
export const mapConsentKey = (photoId: string) => `${MAP_CONSENT_PREFIX}${photoId}`;
/** T-039 QA: the device keys of every provider-notice tap (all logins): they go at every logout / end of a login. */
export const mapConsentKeys = (keys: readonly string[]) => keys.filter((k) => k.startsWith(MAP_CONSENT_PREFIX));

/** Small key–value store on the device (adapters/storage.ts). */
export interface Kv { get(k: string): string | null; set(k: string, v: string): void; del(k: string): void }

export interface ShellDeps {
  client: CloudClient;
  kv: Kv;
  uuid: () => string;
  sleep: (ms: number) => Promise<void>;
  pollMs?: number;
  now?: () => Date;
}

export interface Refusal extends ReasonLike { at: 'jobs' | 'project' | 'upload' | 'map' | 'preview' | 'health' | 'delete' | 'account'; photo?: string; extra?: Record<string, number> }

export type PreviewState = PreviewStateOf<Refusal>;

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
  /** T-094: photo → its automatic map came back unfinished and is not marked checked (from the engine's photo list
   * at open, and from a map job that ends in this session); null / missing = none. */
  unfinished: Record<string, Unfinished | null>;
  previews: Record<string, PreviewState>;   // photo → last preview render
  health: Health | null;
  busy: boolean;
  refusal: Refusal | null;
  limits: Limits | null;                    // the login's daily map quota (GET /me; updated by each map submit)
  userId: string | null;                    // the login the quota belongs to
  /** D-149: the one-time "few photos left today" notice, until acknowledged (per login, per quota day). */
  limitWarn: { left: number; day: string } | null;
  /** D-151: the one-time "over the daily limit, this kitchen stops at 8 photos" notice for a started job. */
  overLimit: { job: string; day: string } | null;
  /** T-018: the account's country (GET /me); null = not chosen yet (first sign-in asks) or not read. */
  country: Country | null;
  /** Whether the account (GET /me) was read for this login: 'idle' not yet, 'ready' read, 'failed' could not be read
   * (the app still works; dates then follow the app language's home country). */
  account: 'idle' | 'ready' | 'failed';
  /** T-030: the login ended (not invited, account deleted): the login screen's note until the next login try. A note
   * is set only when the login ends, so the shell signs out when one appears. */
  loginNote: LoginNote | null;
  /** T-030 item 10 (D-13): the account's time zone (GET /me `tz`): reset times are shown on its clock. Null = not read. */
  tz: string | null;
  /** Vera T-030 web QA: the engine refused photo uploads for this login (UPLOAD_NOT_ALLOWED). From then on no upload is
   * sent (photos waiting as too small included): each try is refused here with the same reason. Reset at logout. */
  uploadsClosed: boolean;
  /** T-039 (D-209): photo → version of the provider notice the carpenter tapped "Send for mapping" on (kept on the
   * device per photo, so a reload re-attaches to its map job). A photo without it is never sent for automatic mapping. */
  mapConsent: Record<string, string>;
}

export interface ShellActions {
  loadProjects(): Promise<void>;
  /** A new job never has the photo-use tick: it is asked for on the photo-upload screen (D-156, opt-in). */
  createProject(title: string): Promise<Project | null>;
  /** D-156: tick / un-tick photo use for the open job (stored on the job by the engine; un-ticking deletes training
   * copies). On a refusal the job keeps its old value. */
  setTrainingConsent(consent: boolean): Promise<boolean>;
  openProject(id: string): Promise<void>;
  /** T-025: close the open job or open it again (stored by the engine). On a refusal nothing changes. */
  setClosed(closed: boolean): Promise<boolean>;
  /** T-025: delete one photo of the open job on the engine, then its copies here (request ids, state). */
  deletePhoto(photoId: string): Promise<boolean>;
  /** T-025: delete a job on the engine, then its copies here (its photos' request ids, the notice ack, state).
   * Returns the deleted job's photo ids (for the other device stores), or null on a refusal. */
  deleteProject(projectId: string): Promise<string[] | null>;
  /** Upload one reduced work image; `allowSmall` = the carpenter chose "use it anyway" (D-37). */
  upload(bytes: Uint8Array, contentType: string, o: { allowSmall: boolean; longSide: number }): Promise<boolean>;
  loadHealth(): Promise<void>;
  /** Start (or re-attach to) the automatic map of every photo without a map THAT HAS THE CARPENTER'S CONSENT
   * (`mapConsent`), then follow them to the end. Photos without consent are left alone (marked by hand or sent later). */
  startMaps(): Promise<void>;
  /** T-039 (D-209): the carpenter tapped "Send for mapping" on the provider notice (`version` = MAP_CONSENT_VERSION):
   * consent for every photo of the open job without a map or an open map job, then startMaps(). */
  consentToMaps(version: string): Promise<void>;
  /** T-039 QA: the login ended – the in-memory taps go (the device keys are removed by the caller, see
   * ui/quote/deps.ts forgetMapConsentHere); the next login is asked again. */
  forgetMapConsent(): void;
  /** The carpenter asks again after a failed map: a new request id (one tap = at most one new charge). */
  retryMap(photoId: string): Promise<void>;
  /** T-094: the carpenter marks the photo's unfinished map as checked (engine first; on a refusal nothing changes).
   * Map edits never clear the flag; only this does. */
  markMapChecked(photoId: string): Promise<boolean>;
  preview(photoId: string, color: string): Promise<void>;
  clearRefusal(): void;
  /** T-030: set (the login ended, see `loginNote`) or clear (a new login try) the login screen's note. */
  setLoginNote(n: LoginNote | null): void;
  /** Read the login's daily quota and account country ($0). A failed read changes nothing (the hard stop still comes
   * from the engine). */
  loadLimits(): Promise<void>;
  /** T-018: set the account's country (first sign-in or settings). Returns null when saved, else the reason code. Only
   * display follows it (dates, currency of NEW quotes, paper size); no stored money changes. */
  setCountry(c: Country): Promise<string | null>;
  /** The carpenter acknowledged the notice: not shown again to this login on this quota day. */
  ackLimitWarning(): void;
  /** The carpenter acknowledged the over-the-limit notice: not shown again for this job (login, quota day). */
  ackOverLimit(): void;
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
  const now = d.now ?? (() => new Date());
  return createStore<ShellState & ShellActions>()((set, get) => {
    // the notice for the current quota, unless this login already acknowledged it for this quota day
    const warnFor = (limits: Limits | null, userId: string | null) =>
      userId ? limitWarning(limits, d.kv.get(limitAckKey(userId)), now()) : null;
    // D-151: the engine let a started job's map run past the daily limit: tell once per job (login, quota day)
    const overLimitFor = (job: string) => {
      const l = get().limits;
      const day = l ? limitDay(l, now()) : now().toISOString().slice(0, 10);
      const uid = get().userId;
      if (get().overLimit?.job === job) return;
      if (uid && d.kv.get(overLimitAckKey(uid, job)) === day) return;
      set({ overLimit: { job, day } });
    };
    const mapsLeft = (left: number | null | undefined) => {
      const l = get().limits;
      if (!l || typeof left !== 'number') return;
      const limits = { ...l, maps_left_today: left };
      set({ limits, limitWarn: warnFor(limits, get().userId) });
    };
    const rendering = new Set<string>();     // photos whose preview request is on its way (a 2nd tap starts nothing)
    // T-155: project reads – only the newest applies; a photo whose map, upload or delete landed while one ran keeps
    // what this device has now (the read is older: a finished map would show as missing and could be asked for again)
    const projectLoads = loadRace();
    const counted = (p: Project) => set({ photoCounts: { ...get().photoCounts, [p.project_id]: p.photos.length } });

    async function follow(photoId: string, job: Job) {
      const end = await pollJob(d.client.job, job.job_id, d.sleep, {
        intervalMs: poll,
        onUpdate: (j) => set({ jobs: { ...get().jobs, [photoId]: j } }),
      }).catch((e) => { set({ refusal: refusal(e, 'map', photoId) }); return null; });
      if (end?.status === 'done') {
        const mv = await d.client.getMap(photoId).catch(() => null);
        projectLoads.edit(photoId);
        set({ maps: { ...get().maps, [photoId]: mv?.version ?? null },
          unfinished: { ...get().unfinished, [photoId]: mapUnfinished(end) } });   // T-094
      }
    }

    return {
      projects: null,
      photoCounts: {},
      project: null,
      maps: {},
      jobs: {},
      unfinished: {},
      previews: {},
      health: null,
      busy: false,
      refusal: null,
      limits: null,
      userId: null,
      limitWarn: null,
      overLimit: null,
      country: null,
      account: 'idle',
      loginNote: null,
      tz: null,
      uploadsClosed: false,
      mapConsent: {},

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

      async createProject(title) {
        set({ busy: true });
        try {
          const p = await d.client.createProject(title.trim(), false);
          set({ busy: false, project: p, maps: {}, jobs: {}, unfinished: {}, previews: {}, refusal: null });
          counted(p);
          return p;
        } catch (e) {
          set({ busy: false, refusal: refusal(e, 'project') });
          return null;
        }
      },

      async setTrainingConsent(consent) {
        const p = get().project;
        if (!p) return false;
        set({ busy: true });
        try {
          const r = await d.client.setTrainingConsent(p.project_id, consent);
          const cur = get().project;
          set({ busy: false, refusal: null,
            project: cur?.project_id === p.project_id ? { ...cur, training_consent: r.training_consent } : cur });
          return true;
        } catch (e) {
          // the change may be stored even though the answer is an error (an un-tick is saved before the training
          // copies are deleted): show what the engine has now, with the error
          const stored = await d.client.project(p.project_id).then((x) => x.training_consent).catch(() => null);
          const cur = get().project;
          set({ busy: false, refusal: refusal(e, 'project'),
            project: stored !== null && cur?.project_id === p.project_id ? { ...cur, training_consent: stored } : cur });
          return false;
        }
      },

      async openProject(id) {
        if (get().project?.project_id !== id) set({ project: null, maps: {}, jobs: {}, unfinished: {}, previews: {} });
        const load = projectLoads.start();
        try {
          let p = await d.client.project(id);
          const maps: Record<string, number | null> = {};
          await Promise.all(p.photos.map(async (ph) => {
            const mv = await d.client.getMap(ph.photo_id);
            maps[ph.photo_id] = mv?.version ?? null;
          }));
          const consent: Record<string, string> = {};
          // D-217: a tap stored on this device counts only for the notice text of today's version (else asked again)
          for (const ph of p.photos) { const v = d.kv.get(mapConsentKey(ph.photo_id)); if (v === MAP_CONSENT_VERSION) consent[ph.photo_id] = v; }
          // T-041b: each photo's last finished preview from the engine (a reload, another device), unless this session
          // has a newer one or one on its way
          // T-094: the engine's unfinished flags (a reload, another device)
          const unfinished: Record<string, Unfinished | null> = {};
          for (const ph of p.photos) unfinished[ph.photo_id] = ph.map_unfinished ?? null;
          // T-155: a newer open (Photos, Preview and Processing each open the job) or a delete meanwhile applies its own
          if (!load.latest()) return;
          const cur = get().project;
          if (cur?.project_id === id) {
            // photos uploaded, deleted or mapped while this read ran: this device's state is newer than the read
            const hit = (x: string) => load.edited(x);
            const had = new Set(p.photos.map((x) => x.photo_id));
            const now = new Set(cur.photos.map((x) => x.photo_id));
            p = { ...p, photos: [...p.photos.filter((x) => !hit(x.photo_id) || now.has(x.photo_id)),
              ...cur.photos.filter((x) => hit(x.photo_id) && !had.has(x.photo_id))] };
            for (const x of Object.keys(maps)) if (hit(x)) { if (x in get().maps) maps[x] = get().maps[x]!; else delete maps[x]; }
            for (const x of Object.keys(unfinished)) if (hit(x) && x in get().unfinished) unfinished[x] = get().unfinished[x]!;
          }
          set({ project: { ...p, photos: photoOrder(p.photos) }, maps: { ...get().maps, ...maps }, refusal: null, unfinished,
            mapConsent: { ...get().mapConsent, ...consent }, previews: seedPreviews(get().previews, p.photos) });
          counted(p);
        } catch (e) { if (load.latest()) set({ refusal: refusal(e, 'project') }); }
      },

      async setClosed(closed) {
        const p = get().project;
        if (!p) return false;
        set({ busy: true });
        try {
          const r = await d.client.setClosed(p.project_id, closed);
          const cur = get().project;
          const keep = { closed_at: r.closed_at ?? null, photos_delete_at: r.photos_delete_at ?? null,
            photos_deleted_at: r.photos_deleted_at ?? null, training_consent: r.training_consent };
          set({ busy: false, refusal: null, project: cur?.project_id === p.project_id ? { ...cur, ...keep } : cur,
            projects: get().projects?.map((x) => (x.project_id === p.project_id ? { ...x, ...keep } : x)) ?? null });
          return true;
        } catch (e) {
          set({ busy: false, refusal: refusal(e, 'project') });
          return false;
        }
      },

      async deletePhoto(photoId) {
        set({ busy: true });
        try {
          await d.client.deletePhoto(photoId);
        } catch (e) {
          // NOT_FOUND: already gone on the engine (another device, a retry): the copies here go too
          if (!(e instanceof EngineError && e.reason === 'NOT_FOUND')) {
            set({ busy: false, refusal: refusal(e, 'delete', photoId) });
            return false;
          }
        }
        photoDeviceKeys(photoId).forEach((k) => d.kv.del(k));
        projectLoads.edit(photoId);
        const drop = <T,>(r: Record<string, T>) => { const { [photoId]: _gone, ...rest } = r; return rest; };
        const cur = get().project;
        const project = cur ? { ...cur, photos: cur.photos.filter((x) => x.photo_id !== photoId) } : cur;
        set({ busy: false, refusal: null, project, maps: drop(get().maps), jobs: drop(get().jobs), previews: drop(get().previews) });
        if (project) counted(project);
        return true;
      },

      async deleteProject(projectId) {
        set({ busy: true });
        // its photos: from the open job, else read now (a failed read still deletes on the engine; ids unknown here)
        const open = get().project?.project_id === projectId ? get().project : null;
        const photos = (open ?? await d.client.project(projectId).catch(() => null))?.photos.map((x) => x.photo_id) ?? [];
        try {
          await d.client.deleteProject(projectId);
        } catch (e) {
          if (!(e instanceof EngineError && e.reason === 'NOT_FOUND')) {
            set({ busy: false, refusal: refusal(e, 'delete') });
            return null;
          }
        }
        photos.forEach((ph) => photoDeviceKeys(ph).forEach((k) => d.kv.del(k)));
        const uid = get().userId;
        if (uid) d.kv.del(overLimitAckKey(uid, projectId));
        const { [projectId]: _gone, ...photoCounts } = get().photoCounts;
        if (open) projectLoads.drop();   // T-155: a read of the deleted job still running brings nothing back
        set({ busy: false, refusal: null, photoCounts,
          projects: get().projects?.filter((x) => x.project_id !== projectId) ?? null,
          ...(open ? { project: null, maps: {}, jobs: {}, unfinished: {}, previews: {} } : {}),
          overLimit: get().overLimit?.job === projectId ? null : get().overLimit });
        return photos;
      },

      async upload(bytes, contentType, o) {
        const p = get().project;
        if (!p) return false;
        if (get().uploadsClosed) {   // already refused for this login: nothing more is sent
          set({ refusal: { at: 'upload', reason: UPLOAD_NOT_ALLOWED } });
          return false;
        }
        if (photoCount(p.photos.length).full) {
          set({ refusal: { at: 'upload', reason: 'PHOTO_LIMIT', params: { max: photoCount(0).max } } });
          return false;
        }
        set({ busy: true });
        try {
          const ph = await d.client.uploadPhoto(p.project_id, bytes, contentType,
            { requestId: d.uuid(), allowSmall: o.allowSmall });
          const cur = get().project;
          projectLoads.edit(ph.photo_id);
          const photos = cur && !cur.photos.some((x) => x.photo_id === ph.photo_id) ? [...cur.photos, ph] : cur?.photos ?? [ph];
          set({ busy: false, project: cur ? { ...cur, photos } : cur, maps: { ...get().maps, [ph.photo_id]: null }, refusal: null });
          if (cur) counted({ ...cur, photos });
          return true;
        } catch (e) {
          set({ busy: false, refusal: refusal(e, 'upload', undefined, { long_side: o.longSide }),
            ...(e instanceof EngineError && stopsUploads(e.reason) ? { uploadsClosed: true } : {}) });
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
          const version = get().mapConsent[id];
          if (!version) return;                    // T-039: never sent without the carpenter's tap on the notice
          const key = requestKey('auto_map', id);
          let rid = d.kv.get(key);
          if (!rid) { rid = d.uuid(); d.kv.set(key, rid); }
          try {
            const job = await d.client.autoMap(id, rid, version);
            set({ jobs: { ...get().jobs, [id]: job } });
            mapsLeft(job.maps_left_today);
            if (job.over_daily_limit) overLimitFor(p.project_id);
            await follow(id, job);
          } catch (e) {
            // a refusal (limit, switched off, outage) is shown with its reason; the photo can still be mapped by hand
            set({ refusal: refusal(e, 'map', id) });
          }
        }));
      },

      async consentToMaps(version) {
        const p = get().project;
        if (!p) return;
        const s = get();
        const add: Record<string, string> = {};
        for (const ph of p.photos) {
          if (s.maps[ph.photo_id] != null || jobOpen(s.jobs[ph.photo_id])) continue;
          add[ph.photo_id] = version;
          d.kv.set(mapConsentKey(ph.photo_id), version);
        }
        set({ mapConsent: { ...get().mapConsent, ...add } });
        await get().startMaps();
      },

      forgetMapConsent() {
        set({ mapConsent: {} });
      },

      async retryMap(photoId) {
        const j = get().jobs[photoId];
        if (jobOpen(j) || get().maps[photoId] != null) return;
        d.kv.set(requestKey('auto_map', photoId), d.uuid());
        const { [photoId]: _drop, ...jobs } = get().jobs;
        set({ jobs, refusal: null });
        await get().startMaps();
      },

      async markMapChecked(photoId) {
        try {
          await d.client.markMapChecked(photoId);
          set({ unfinished: { ...get().unfinished, [photoId]: null }, refusal: null });
          return true;
        } catch (e) {
          set({ refusal: refusal(e, 'map', photoId) });
          return false;
        }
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
      setLoginNote: (n) => set({ loginNote: n }),

      async loadLimits() {
        try {
          const me = await d.client.me();
          set({ userId: me.user_id, limits: me.limits, limitWarn: warnFor(me.limits, me.user_id), tz: me.tz || null,
            country: isCountry(me.country) ? me.country : null, account: 'ready' });
        } catch (e) {   // no quota read: nothing shown; a reached limit still comes back as USER_DAILY
          if (get().account === 'idle') set({ account: 'failed' });
          // T-030: a login the engine refuses as not invited ends here (the shell signs out and says why)
          if (e instanceof EngineError && e.reason === NOT_INVITED) set({ refusal: refusal(e, 'account') });
        }
      },

      async setCountry(c) {
        try {
          const me = await d.client.updateMe({ country: c });
          set({ country: isCountry(me.country) ? me.country : c, account: 'ready', ...(me.tz ? { tz: me.tz } : {}) });
          return null;
        } catch (e) {
          return e instanceof EngineError ? e.reason : 'SERVER_ERROR';
        }
      },

      ackOverLimit() {
        const { overLimit, userId } = get();
        if (overLimit && userId) d.kv.set(overLimitAckKey(userId, overLimit.job), overLimit.day);
        set({ overLimit: null });
      },

      ackLimitWarning() {
        const { limitWarn, userId } = get();
        if (limitWarn && userId) d.kv.set(limitAckKey(userId), limitWarn.day);
        set({ limitWarn: null });
      },
    };
  });
}
