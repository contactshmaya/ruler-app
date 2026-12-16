import { describe, expect, it } from 'vitest';
import { EngineError, type CloudClient, type Job, type Photo, type Project } from './cloud';
import { createShellStore, requestKey, type Kv } from './shellStore';

const photo = (id: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: `2026-12-16T00:00:0${id.slice(1)}Z` });
const job = (photoId: string, status: Job['status'], rid = 'r'): Job =>
  ({ job_id: `job-${photoId}-${rid}`, kind: 'auto_map', status, request_id: rid, photo_id: photoId, attempts: 0, created_at: '' });

function setup(o: { photos?: number; autoMap?: (photoId: string, rid: string) => Promise<Job>; maps?: Set<string> } = {}) {
  const photos = Array.from({ length: o.photos ?? 2 }, (_, i) => photo(`p${i + 1}`));
  const project: Project = { project_id: 'j1', title: '', training_consent: false, created_at: '', photos };
  const maps = o.maps ?? new Set<string>();
  const submitted: [string, string][] = [];
  const statuses = new Map<string, Job['status'][]>();
  const client = {
    project: async () => project,
    projects: async () => [{ ...project, photos: [] }],
    getMap: async (id: string) => (maps.has(id) ? { photo_id: id, version: 1, source: 'auto', saved_at: '' } : null),
    autoMap: async (id: string, rid: string) => {
      submitted.push([id, rid]);
      const j = await (o.autoMap?.(id, rid) ?? Promise.resolve(job(id, 'queued', rid)));
      statuses.set(j.job_id, j.status === 'failed' ? ['failed'] : ['running', 'done']);
      return j;
    },
    job: async (jid: string) => {
      const st = statuses.get(jid)?.shift() ?? 'done';
      const [, pid, rid] = jid.split('-');
      if (st === 'done') maps.add(pid!);
      return job(pid!, st, rid);
    },
    render: async (id: string, rid: string, color: string) => ({ ...job(id, 'queued', rid), kind: 'render' as const, color }),
    uploadPhoto: async () => photo('p9'),
  } as unknown as CloudClient;
  const kvData = new Map<string, string>();
  const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v) };
  let n = 0;
  const store = createShellStore({ client, kv, uuid: () => `u${++n}`, sleep: async () => {}, pollMs: 0 });
  return { store, submitted, kvData, maps };
}

describe('shell store', () => {
  it('job list: each job read for its photos', async () => {
    const { store } = setup({ photos: 3 });
    await store.getState().loadProjects();
    expect(store.getState().projects?.[0]?.photos).toHaveLength(3);
  });

  it('maps every photo without a map; one request id per photo, kept on the device', async () => {
    const { store, submitted, kvData } = setup({ photos: 2 });
    await store.getState().openProject('j1');
    await store.getState().startMaps();
    expect(submitted).toEqual([['p1', 'u1'], ['p2', 'u2']]);
    expect(kvData.get(requestKey('auto_map', 'p1'))).toBe('u1');
    expect(store.getState().maps).toEqual({ p1: 1, p2: 1 });
    // again (reload, double tap): nothing new is submitted for mapped photos
    await store.getState().startMaps();
    expect(submitted).toHaveLength(2);
  });

  it('a repeat after a reload re-uses the request id (charged once)', async () => {
    const { store, submitted, kvData } = setup({ photos: 1 });
    kvData.set(requestKey('auto_map', 'p1'), 'kept');
    await store.getState().openProject('j1');
    await store.getState().startMaps();
    expect(submitted).toEqual([['p1', 'kept']]);
  });

  it('a limit refusal is kept with its reason and reset time; nothing is retried by itself', async () => {
    const { store, submitted } = setup({
      photos: 1,
      autoMap: async () => { throw new EngineError('USER_DAILY', 429, '2026-12-16T22:00:00Z', { limit: 20 }); },
    });
    await store.getState().openProject('j1');
    await store.getState().startMaps();
    expect(store.getState().refusal).toMatchObject({ at: 'map', photo: 'p1', reason: 'USER_DAILY', resetsAt: '2026-12-16T22:00:00Z', params: { limit: 20 } });
    expect(submitted).toHaveLength(1);
  });

  it('retry after a failed map: a new request id, once', async () => {
    let first = true;
    const { store, submitted } = setup({
      photos: 1,
      autoMap: async (id, rid) => { if (first) { first = false; return { ...job(id, 'failed', rid), error: { reason: 'PROVIDER_DOWN', message: '' } }; } return job(id, 'queued', rid); },
    });
    await store.getState().openProject('j1');
    await store.getState().startMaps();
    expect(store.getState().jobs.p1?.status).toBe('failed');
    await store.getState().retryMap('p1');
    expect(submitted.map((x) => x[1])).toEqual(['u1', 'u2']);
    expect(store.getState().maps.p1).toBe(1);
  });

  it('upload refused at the photo limit without a request (D-98: 8)', async () => {
    const { store } = setup({ photos: 8 });
    await store.getState().openProject('j1');
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 2000 })).toBe(false);
    expect(store.getState().refusal).toMatchObject({ reason: 'PHOTO_LIMIT', params: { max: 8 } });
  });

  it('upload adds the photo with no map yet', async () => {
    const { store } = setup({ photos: 1 });
    await store.getState().openProject('j1');
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 2000 })).toBe(true);
    expect(store.getState().project?.photos.map((p) => p.photo_id)).toEqual(['p1', 'p9']);
    expect(store.getState().maps.p9).toBeNull();
  });

  it('preview: follows the render job to the end', async () => {
    const { store } = setup({ photos: 1, maps: new Set(['p1']) });
    await store.getState().openProject('j1');
    await store.getState().preview('p1', '#4F7A6A');
    expect(store.getState().previews.p1).toMatchObject({ color: '#4F7A6A', error: null, job: { status: 'done' } });
  });
});
