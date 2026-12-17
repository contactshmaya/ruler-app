import { describe, expect, it } from 'vitest';
import { EngineError, type CloudClient, type Job, type Photo, type Project } from './cloud';
import { COUNT_READS_AT_ONCE, COUNT_READS_MAX, createShellStore, requestKey, type Kv } from './shellStore';

const photo = (id: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: `2026-12-16T00:00:0${id.slice(1)}Z` });
const job = (photoId: string, status: Job['status'], rid = 'r'): Job =>
  ({ job_id: `job-${photoId}-${rid}`, kind: 'auto_map', status, request_id: rid, photo_id: photoId, attempts: 0, created_at: '' });

function setup(o: { photos?: number; autoMap?: (photoId: string, rid: string) => Promise<Job>; maps?: Set<string>; consentDown?: boolean; consentSavedThenFails?: boolean } = {}) {
  const created: [string, boolean][] = [];
  const consents: [string, boolean][] = [];
  const photos = Array.from({ length: o.photos ?? 2 }, (_, i) => photo(`p${i + 1}`));
  const project: Project = { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos };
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
    uploadPhoto: async (_id: string, _b: Uint8Array, _c: string, u: { homeownerConsent: boolean }) => {
      if (!u.homeownerConsent) throw new EngineError('CONSENT_REQUIRED', 422, null, {});
      return photo('p9');
    },
    createProject: async (title: string, consent: boolean) => { created.push([title, consent]); return { ...project, title, training_consent: consent }; },
    setTrainingConsent: async (id: string, consent: boolean) => {
      if (o.consentDown) throw new EngineError('ENGINE_DOWN', 0, null, {});
      if (o.consentSavedThenFails) { project.training_consent = consent; throw new EngineError('SERVER_ERROR', 500, null, {}); }
      consents.push([id, consent]); project.training_consent = consent; return { ...project, photos: [] };
    },
  } as unknown as CloudClient;
  const kvData = new Map<string, string>();
  const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
  let n = 0;
  const store = createShellStore({ client, kv, uuid: () => `u${++n}`, sleep: async () => {}, pollMs: 0 });
  return { store, submitted, kvData, maps, created, consents };
}

describe('shell store', () => {
  it('job list: photo counts read for the jobs, newest first', async () => {
    const { store } = setup({ photos: 3 });
    await store.getState().loadProjects();
    expect(store.getState().projects?.map((p) => p.project_id)).toEqual(['j1']);
    expect(store.getState().photoCounts).toEqual({ j1: 3 });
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

  it('job list: one list request; counts only for unknown jobs, capped, a few at a time', async () => {
    const list: Project[] = Array.from({ length: 30 }, (_, i) =>
      ({ project_id: `j${i}`, job_number: i + 1, title: '', training_consent: false, created_at: `2026-12-${String(i % 28 + 1).padStart(2, '0')}`, photos: [] }));
    let reads = 0, open = 0, peak = 0, listCalls = 0;
    const client = {
      projects: async () => { listCalls++; return list; },
      project: async (id: string) => {
        reads++; open++; peak = Math.max(peak, open);
        await new Promise((r) => setTimeout(r, 1));
        open--;
        if (id === 'j28') throw new EngineError('ENGINE_DOWN', 0);
        return { ...list.find((p) => p.project_id === id)!, photos: [photo('p1')] };
      },
      getMap: async () => null,
    } as unknown as CloudClient;
    const kv: Kv = { get: () => null, set: () => {}, del: () => {} };
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {}, pollMs: 0 });
    await store.getState().openProject('j29');                          // the open job's count is known already
    reads = 0;
    await store.getState().loadProjects();
    expect(listCalls).toBe(1);
    expect(store.getState().projects?.[0]?.project_id).toBe('j29');     // newest first
    expect(reads).toBe(COUNT_READS_MAX);                                 // j29 skipped; only the newest 20 of the rest
    expect(peak).toBeLessThanOrEqual(COUNT_READS_AT_ONCE);
    expect(store.getState().photoCounts.j28).toBeUndefined();            // a failed read: count unknown, list kept
    expect(store.getState().refusal).toBeNull();
    // a second load reads only the jobs still unknown
    reads = 0;
    await store.getState().loadProjects();
    expect(reads).toBe(10);                                              // j28 again + the 9 older ones
    expect(Object.keys(store.getState().photoCounts)).toHaveLength(29);  // j28 still unknown (its read fails)
  });

  it('preview: two fast taps start one render with one request id', async () => {
    const kvData = new Map<string, string>();
    const calls: string[] = [];
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    // slow render POST: the second tap comes while the first request is still on its way
    const st = createShellStore({
      client: {
        render: async (id: string, rid: string) => { calls.push(rid); await gate; return { ...job(id, 'queued', rid), kind: 'render' }; },
        job: async (jid: string) => ({ ...job('p1', 'done', jid.split('-')[2]), kind: 'render' }),
      } as unknown as CloudClient,
      kv: { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) },
      uuid: (() => { let n = 0; return () => `r${++n}`; })(), sleep: async () => {}, pollMs: 0,
    });
    const a = st.getState().preview('p1', '#4F7A6A');
    const b = st.getState().preview('p1', '#4F7A6A');
    expect(kvData.get(requestKey('render', 'p1'))).toBe(JSON.stringify({ rid: 'r1', color: '#4F7A6A' }));
    release();
    await Promise.all([a, b]);
    expect(calls).toEqual(['r1']);
    expect(st.getState().previews.p1?.job?.status).toBe('done');
    expect(kvData.has(requestKey('render', 'p1'))).toBe(false);         // ended: the next tap is a new preview
    await st.getState().preview('p1', '#4F7A6A');
    expect(calls).toEqual(['r1', 'r2']);
  });

  it('preview: no answer keeps the request id, so the resend is the same render; a refusal drops it', async () => {
    const calls: string[] = [];
    let mode: 'down' | 'refuse' | 'ok' = 'down';
    const kvData = new Map<string, string>();
    let n = 0;
    const st = createShellStore({
      client: {
        render: async (id: string, rid: string) => {
          calls.push(rid);
          if (mode === 'down') throw new EngineError('ENGINE_DOWN', 0);
          if (mode === 'refuse') throw new EngineError('RENDER_OFF', 503);
          return { ...job(id, 'done', rid), kind: 'render' };
        },
        job: async () => ({ ...job('p1', 'done', 'x'), kind: 'render' }),
      } as unknown as CloudClient,
      kv: { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) },
      uuid: () => `r${++n}`, sleep: async () => {}, pollMs: 0,
    });
    await st.getState().preview('p1', '#4F7A6A');
    expect(st.getState().previews.p1?.error).toMatchObject({ reason: 'ENGINE_DOWN' });
    mode = 'refuse';
    await st.getState().preview('p1', '#4F7A6A');                      // same id: the engine treats it as the same job
    await st.getState().preview('p1', '#2F3E4E');                      // another colour: a new id
    mode = 'ok';
    await st.getState().preview('p1', '#2F3E4E');                      // after a refusal: a new id
    expect(calls).toEqual(['r1', 'r1', 'r2', 'r3']);
  });
});

describe('photo-use tick per job (D-156)', () => {
  it('a new job is created without the tick (opt-in; asked on the photo screen)', async () => {
    const { store, created } = setup();
    const p = await store.getState().createProject('  Kitchen  ');
    expect(created).toEqual([['Kitchen', false]]);
    expect(p?.training_consent).toBe(false);
  });

  it('tick and un-tick go to the engine for the open job and update it there', async () => {
    const { store, consents } = setup({ photos: 2 });
    await store.getState().openProject('j1');
    expect(store.getState().project?.training_consent).toBe(false);
    expect(await store.getState().setTrainingConsent(true)).toBe(true);
    expect(store.getState().project?.training_consent).toBe(true);
    expect(store.getState().project?.photos).toHaveLength(2);           // the photos stay
    expect(await store.getState().setTrainingConsent(false)).toBe(true);
    expect(store.getState().project?.training_consent).toBe(false);
    expect(consents).toEqual([['j1', true], ['j1', false]]);
  });

  it('a refused change keeps the old value and shows the reason', async () => {
    const { store } = setup({ consentDown: true });
    await store.getState().openProject('j1');
    expect(await store.getState().setTrainingConsent(true)).toBe(false);
    expect(store.getState().project?.training_consent).toBe(false);
    expect(store.getState().refusal).toMatchObject({ at: 'project', reason: 'ENGINE_DOWN' });
  });

  it('option (b): the required homeowner tick (D-133) is sent with each upload; refused without it; independent of the optional tick', async () => {
    const { store, consents } = setup({ photos: 1 });
    await store.getState().openProject('j1');
    expect(await store.getState().setTrainingConsent(true)).toBe(true);      // optional box ticked...
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { homeownerConsent: false, allowSmall: false, longSide: 2000 })).toBe(false);
    expect(store.getState().refusal).toMatchObject({ at: 'upload', reason: 'CONSENT_REQUIRED' });   // ...is no substitute
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { homeownerConsent: true, allowSmall: false, longSide: 2000 })).toBe(true);
    expect(store.getState().project?.training_consent).toBe(true);           // the upload did not change the optional tick
    expect(consents).toEqual([['j1', true]]);
  });

  it('an un-tick saved before its copy delete failed: the screen shows the stored (unticked) state and the error', async () => {
    const { store } = setup({ consentSavedThenFails: true });
    await store.getState().openProject('j1');
    store.setState({ project: { ...store.getState().project!, training_consent: true } });
    expect(await store.getState().setTrainingConsent(false)).toBe(false);
    expect(store.getState().project?.training_consent).toBe(false);
    expect(store.getState().refusal).toMatchObject({ at: 'project', reason: 'SERVER_ERROR' });
  });

  it('no open job: nothing is sent', async () => {
    const { store, consents } = setup();
    expect(await store.getState().setTrainingConsent(true)).toBe(false);
    expect(consents).toEqual([]);
  });
});

describe('daily photo limit: one early notice (D-149)', () => {
  const RESET = '2026-12-18T00:00:00+02:00';
  function make(left: { v: number }, user = { id: 'user-a' }, reset = { at: RESET }) {
    const autoLeft: (number | null)[] = [];
    const client = {
      me: async () => ({ user_id: user.id, tz: 'Asia/Jerusalem', lang: 'he', limits: { maps_left_today: left.v, maps_per_day: 30, maps_reset_at: reset.at } }),
      project: async () => ({ project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '', photos: [photo('p1')] }),
      getMap: async () => null,
      autoMap: async (id: string, rid: string) => ({ ...job(id, 'done', rid), maps_left_today: autoLeft.shift() ?? null }),
      job: async (jid: string) => job(jid.split('-')[1]!, 'done'),
    } as unknown as CloudClient;
    const kvData = new Map<string, string>();
    const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
    const store = createShellStore({ client, kv, uuid: () => 'u', sleep: async () => {}, pollMs: 0, now: () => new Date('2026-12-17T10:00:00Z') });
    return { store, kvData, autoLeft };
  }

  it('shown at 5 left, not at 6; not at 0 (the hard stop speaks then)', async () => {
    for (const [v, shown] of [[6, false], [5, true], [3, true], [1, true], [0, false]] as const) {
      const { store } = make({ v });
      await store.getState().loadLimits();
      expect(store.getState().limitWarn, `left ${v}`).toEqual(shown ? { left: v, day: RESET } : null);
    }
  });

  it('once: acknowledged → not again for this login today, after a reload too; a new day or another login sees it', async () => {
    const left = { v: 5 }; const user = { id: 'user-a' }; const reset = { at: RESET };
    const { store, kvData } = make(left, user, reset);
    await store.getState().loadLimits();
    store.getState().ackLimitWarning();
    expect(store.getState().limitWarn).toBeNull();
    expect(kvData.get('ruler.limitWarn.user-a')).toBe(RESET);
    left.v = 4;
    await store.getState().loadLimits();                                 // fewer left, same day: still once
    expect(store.getState().limitWarn).toBeNull();
    user.id = 'user-b';
    await store.getState().loadLimits();                                 // another login on the device: its own notice
    expect(store.getState().limitWarn).toEqual({ left: 4, day: RESET });
    store.getState().ackLimitWarning();
    user.id = 'user-a'; reset.at = '2026-12-19T00:00:00+02:00';
    await store.getState().loadLimits();                                 // next quota day: shown again
    expect(store.getState().limitWarn?.day).toBe('2026-12-19T00:00:00+02:00');
  });

  it('follows the count each map submit returns; a failed quota read shows nothing', async () => {
    const { store, autoLeft } = make({ v: 7 });
    await store.getState().loadLimits();
    expect(store.getState().limitWarn).toBeNull();
    autoLeft.push(5);
    await store.getState().openProject('j1');
    await store.getState().startMaps();
    expect(store.getState().limitWarn).toEqual({ left: 5, day: RESET });
    const bad = createShellStore({ client: { me: async () => { throw new EngineError('ENGINE_DOWN', 0); } } as unknown as CloudClient,
      kv: { get: () => null, set: () => {}, del: () => {} }, uuid: () => 'u', sleep: async () => {} });
    await bad.getState().loadLimits();
    expect(bad.getState().limitWarn).toBeNull();
  });
});

describe('started job past the daily limit (D-151)', () => {
  const RESET = '2026-12-18T00:00:00+02:00';
  function make(o: { over: Set<string>; refuse: Set<string> }) {
    const projects: Record<string, Project> = {
      started: { project_id: 'started', job_number: 1, title: '', training_consent: false, created_at: '', photos: [photo('p1'), photo('p2'), photo('p3')] },
      fresh: { project_id: 'fresh', job_number: 1, title: '', training_consent: false, created_at: '', photos: [photo('p4')] },
    };
    const client = {
      me: async () => ({ user_id: 'user-a', tz: 'Asia/Jerusalem', lang: 'he', limits: { maps_left_today: 0, maps_per_day: 30, maps_reset_at: RESET } }),
      project: async (id: string) => projects[id]!,
      getMap: async () => null,
      autoMap: async (id: string, rid: string) => {
        if (o.refuse.has(id)) throw new EngineError('USER_DAILY', 429, RESET, { limit: 30 });
        return { ...job(id, 'done', rid), maps_left_today: 0, over_daily_limit: o.over.has(id) };
      },
      job: async (jid: string) => job(jid.split('-')[1]!, 'done'),
    } as unknown as CloudClient;
    const kvData = new Map<string, string>();
    const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
    const store = createShellStore({ client, kv, uuid: () => crypto.randomUUID(), sleep: async () => {}, pollMs: 0, now: () => new Date('2026-12-17T10:00:00Z') });
    return { store, kvData };
  }

  it('a started job going past the limit: the notice once; acknowledged → not again for that job today', async () => {
    const { store, kvData } = make({ over: new Set(['p1', 'p2', 'p3']), refuse: new Set() });
    await store.getState().loadLimits();
    expect(store.getState().limitWarn).toBeNull();                       // 0 left: no "few left" notice
    await store.getState().openProject('started');
    await store.getState().startMaps();
    expect(store.getState().overLimit).toEqual({ job: 'started', day: RESET });
    expect(store.getState().refusal).toBeNull();                         // not a refusal: the maps ran
    store.getState().ackOverLimit();
    expect(kvData.get('ruler.overLimit.user-a.started')).toBe(RESET);
    expect(store.getState().overLimit).toBeNull();
    // more photos of the same job mapped past the limit later the same day: not shown again
    await store.getState().openProject('started');
    store.setState({ maps: {}, jobs: {} });
    await store.getState().startMaps();
    expect(store.getState().overLimit).toBeNull();
  });

  it('a new job keeps the hard stop: USER_DAILY refusal with its reset, no over-limit notice', async () => {
    const { store } = make({ over: new Set(), refuse: new Set(['p4']) });
    await store.getState().loadLimits();
    await store.getState().openProject('fresh');
    await store.getState().startMaps();
    expect(store.getState().overLimit).toBeNull();
    expect(store.getState().refusal).toMatchObject({ at: 'map', reason: 'USER_DAILY', resetsAt: RESET });
  });

  it('a map within the limit never shows it', async () => {
    const { store } = make({ over: new Set(), refuse: new Set() });
    await store.getState().loadLimits();
    await store.getState().openProject('started');
    await store.getState().startMaps();
    expect(store.getState().overLimit).toBeNull();
  });
});
