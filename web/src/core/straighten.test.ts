// T-023 – "align fronts" preview step (D-176 step 2, D-177): flag, enable / disable rules, toggle, stale after a map
// edit, the store's stub job ($0, fake client), HE + EN keys.
import { describe, expect, it } from 'vitest';
import he from '../../messages/he.json';
import en from '../../messages/en.json';
import { EngineError, type CloudClient, type Job } from './cloud';
import { buildFlags, FLAGS_OFF } from './flags';
import { asIsKeyOf, createStraightenStore, mapCheckOf, NOT_SHOWN_CODES, notShownCode, straightenKey, straightenScreen, type ScreenIn } from './straighten';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';
import { requestKey, type Kv } from './shellStore';

const P = 'p1';
const render = (o: Partial<Job> & { result?: Record<string, unknown> | null } = {}): Job => ({
  job_id: 'r1', kind: 'render', status: 'done', request_id: 'x', photo_id: P, attempts: 1, created_at: '',
  result: { map_version: 3, color: '#4F7A6A' }, ...o,
});
const on: ScreenIn = { flag: true, server: { available: true }, map: { version: 3, checked: true }, asIs: render(),
  aligned: undefined, view: undefined };

describe('flag', () => {
  it('off by default and always off in production; on in the local test build; named flags in dev', () => {
    expect(FLAGS_OFF.straighten).toBe(false);
    expect(buildFlags({ production: false, mode: 'development' }).straighten).toBe(false);
    expect(buildFlags({ production: false, mode: 'localtest' }).straighten).toBe(true);
    expect(buildFlags({ production: true, mode: 'production', list: 'straighten' }).straighten).toBe(false);
    expect(buildFlags({ production: false, mode: 'development', list: ' straighten ,x' }).straighten).toBe(true);
  });
});

describe('enable / disable rules', () => {
  it('flag off: no button, no toggle, the as-is image as before', () => {
    const s = straightenScreen({ ...on, flag: false, aligned: { job: render({ job_id: 'a1' }), error: null } });
    expect(s).toMatchObject({ show: false, enabled: false, toggle: false, shown: 'asIs', why: null });
  });

  it('all rules met: enabled, no reason', () => {
    expect(straightenScreen(on)).toMatchObject({ show: true, enabled: true, why: null, serverReason: null, toggle: false });
  });

  it('no as-is preview for this colour and map version: disabled, "make the colour preview first"', () => {
    expect(straightenScreen({ ...on, asIs: undefined })).toMatchObject({ show: true, enabled: false, why: 'needPreview' });
  });

  it('map not checked: disabled, "check the map first"; neither: the preview reason first', () => {
    expect(straightenScreen({ ...on, map: { version: 3, checked: false } })).toMatchObject({ enabled: false, why: 'needCheck' });
    expect(straightenScreen({ ...on, map: { version: 3, checked: false }, asIs: undefined })).toMatchObject({ why: 'needPreview' });
    expect(straightenScreen({ ...on, map: undefined })).toMatchObject({ enabled: false, why: 'needCheck' });
  });

  it('engine without the step or switched off: disabled with its reason code; health not read yet: no reason', () => {
    expect(straightenScreen({ ...on, server: undefined })).toMatchObject({ enabled: false, why: null, serverReason: 'STRAIGHTEN_OFF' });
    expect(straightenScreen({ ...on, server: { available: false, reason: 'RENDER_OFF' } })).toMatchObject({ enabled: false, serverReason: 'RENDER_OFF' });
    expect(straightenScreen({ ...on, server: null })).toMatchObject({ enabled: false, why: null, serverReason: null });
  });

  it('while it runs: disabled (one job), no toggle yet', () => {
    const s = straightenScreen({ ...on, aligned: { job: render({ job_id: 'a1', status: 'running' }), error: null } });
    expect(s).toMatchObject({ enabled: false, running: true, toggle: false, shown: 'asIs' });
    expect(straightenScreen({ ...on, aligned: { job: null, error: null } })).toMatchObject({ enabled: false, running: true });
  });
});

describe('toggle and cache', () => {
  const done = { job: render({ job_id: 'a1', result: { map_version: 3, color: '#4F7A6A', mode: 'straighten' } }), error: null };
  it('made: the toggle shows, aligned first; As is switches back', () => {
    expect(straightenScreen({ ...on, aligned: done })).toMatchObject({ toggle: true, shown: 'aligned', button: false });
    expect(straightenScreen(on)).toMatchObject({ button: true });                 // owner-eye r3: the toggle replaces it
    expect(straightenScreen({ ...on, aligned: done, view: 'asIs' })).toMatchObject({ toggle: true, shown: 'asIs' });
    expect(straightenScreen({ ...on, aligned: done, view: 'aligned' })).toMatchObject({ shown: 'aligned' });
  });

  it('keys are per photo + colour + map version; a straighten job is never taken as the as-is one', () => {
    expect(straightenKey(P, '#4f7a6a', 3)).toBe('p1|#4F7A6A|3');
    expect(asIsKeyOf(P, render())).toBe('p1|#4F7A6A|3');
    expect(asIsKeyOf(P, render({ status: 'running' }))).toBeNull();
    expect(asIsKeyOf(P, render({ result: { map_version: 3, color: '#4F7A6A', mode: 'straighten' } }))).toBeNull();
    expect(asIsKeyOf(P, render({ result: null }))).toBeNull();
  });

  it('checked = owner_checked on the map (any edit clears it, D-77)', () => {
    expect(mapCheckOf({ version: 2, map: { lines: {}, fronts: [], owner_checked: '2026-12-19T10:00:00Z' } })).toEqual({ version: 2, checked: true });
    expect(mapCheckOf({ version: 3, map: { lines: {}, fronts: [] } })).toEqual({ version: 3, checked: false });
    expect(mapCheckOf(null)).toEqual({ version: null, checked: false });
  });
});

// ---------------------------------------------------------------- store with a fake engine ($0)
function setup(o: { version?: number; checked?: boolean; refuse?: string } = {}) {
  let version = o.version ?? 3;
  let checked = o.checked ?? true;
  const calls: { rid: string; color: string; v: number }[] = [];
  const jobs = new Map<string, Job[]>();
  const client = {
    getMap: async () => ({ photo_id: P, version, source: 'edit', saved_at: '', map: { lines: {}, fronts: [], ...(checked ? { owner_checked: 't' } : {}) } }),
    straighten: async (_p: string, rid: string, color: string, v: number) => {
      calls.push({ rid, color, v });
      if (o.refuse) throw new EngineError(o.refuse, 409);
      const id = `s${calls.length}`;
      const base = render({ job_id: id, request_id: rid, result: { map_version: v, color, mode: 'straighten', stub: true } });
      jobs.set(id, [{ ...base, status: 'running' }, base]);
      return { ...base, status: 'queued' };
    },
    job: async (id: string) => jobs.get(id)!.shift() ?? render({ job_id: id }),
  } as unknown as CloudClient;
  const kvData = new Map<string, string>();
  const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
  let n = 0;
  const store = createStraightenStore({ client, kv, uuid: () => `u${++n}`, sleep: async () => {}, pollMs: 0 });
  return { store, calls, kvData, edit: (c = false) => { version += 1; checked = c; } };
}

describe('straighten store (stub job, fake engine)', () => {
  it('refuses without step 1, then runs once the as-is preview of this version is known; toggle at "aligned"', async () => {
    const { store, calls, kvData } = setup();
    await store.getState().loadMap(P);
    await store.getState().straighten(P, '#4f7a6a');
    expect(calls).toHaveLength(0);                                       // no as-is preview yet
    store.getState().noteAsIs(P, render());
    await store.getState().straighten(P, '#4f7a6a');
    expect(calls).toEqual([{ rid: 'u1', color: '#4F7A6A', v: 3 }]);
    const k = straightenKey(P, '#4F7A6A', 3);
    expect(store.getState().aligned[k]?.job).toMatchObject({ status: 'done', result: { mode: 'straighten', stub: true } });
    expect(store.getState().view[k]).toBe('aligned');
    expect(kvData.has(requestKey('straighten', P))).toBe(false);         // ended: the next one is a new request
    store.getState().setView(k, 'asIs');
    expect(store.getState().view[k]).toBe('asIs');
    await store.getState().straighten(P, '#4f7a6a');                    // cached: no second job
    expect(calls).toHaveLength(1);
  });

  it('two fast taps start one job', async () => {
    const { store, calls } = setup();
    await store.getState().loadMap(P);
    store.getState().noteAsIs(P, render());
    await Promise.all([store.getState().straighten(P, '#4F7A6A'), store.getState().straighten(P, '#4F7A6A')]);
    expect(calls).toHaveLength(1);
  });

  it('not checked: no job', async () => {
    const { store, calls } = setup({ checked: false });
    await store.getState().loadMap(P);
    store.getState().noteAsIs(P, render());
    await store.getState().straighten(P, '#4F7A6A');
    expect(calls).toHaveLength(0);
  });

  it('a map edit makes both images stale: new version, no as-is or aligned image for it, the button waits again', async () => {
    const { store, edit } = setup();
    await store.getState().loadMap(P);
    store.getState().noteAsIs(P, render());
    await store.getState().straighten(P, '#4F7A6A');
    const old = straightenKey(P, '#4F7A6A', 3);
    edit(true);                                                          // edited (and checked again) → version 4
    await store.getState().loadMap(P);
    const s = store.getState();
    const k = straightenKey(P, '#4F7A6A', s.maps[P]!.version!);
    expect(k).not.toBe(old);
    const scr = straightenScreen({ flag: true, server: { available: true }, map: s.maps[P], asIs: s.asIs[k], aligned: s.aligned[k], view: s.view[k] });
    expect(scr).toMatchObject({ toggle: false, shown: 'asIs', enabled: false, why: 'needPreview' });
    expect(s.aligned[old]?.job?.status).toBe('done');                    // the old one stays cached under its own key
  });

  it('an edit that clears the check: "check the map first"', async () => {
    const { store, edit } = setup();
    edit(false);
    await store.getState().loadMap(P);
    store.getState().noteAsIs(P, render({ result: { map_version: 4, color: '#4F7A6A' } }));
    const s = store.getState();
    const k = straightenKey(P, '#4F7A6A', 4);
    expect(straightenScreen({ flag: true, server: { available: true }, map: s.maps[P], asIs: s.asIs[k], aligned: undefined, view: undefined }))
      .toMatchObject({ enabled: false, why: 'needCheck' });
  });

  it('an engine refusal shows its reason and ends the request id', async () => {
    const { store, kvData } = setup({ refuse: 'MAP_NOT_CHECKED' });
    await store.getState().loadMap(P);
    store.getState().noteAsIs(P, render());
    await store.getState().straighten(P, '#4F7A6A');
    expect(store.getState().aligned[straightenKey(P, '#4F7A6A', 3)]?.error).toMatchObject({ reason: 'MAP_NOT_CHECKED' });
    expect(kvData.has(requestKey('straighten', P))).toBe(false);
  });
});

describe('i18n (HE + EN), own key group', () => {
  it('preview.straighten.* in both languages; the button says "align fronts", apart from the editor\'s straighten', () => {
    type M = { preview: { straighten: Record<string, string> }; reason: Record<string, string>; tool: { straighten: string } };
    const keys = ['make', 'running', 'needPreview', 'needCheck', 'view', 'asIs', 'aligned'];
    for (const m of [he, en] as unknown as M[]) {
      for (const k of keys) expect(m.preview.straighten[k], k).toBeTruthy();
      for (const r of ['STRAIGHTEN_OFF', 'MAP_NOT_CHECKED']) expect(m.reason[r], r).toBeTruthy();
      expect(m.preview.straighten.make).not.toBe(m.tool.straighten);
    }
    expect((en as unknown as M).preview.straighten.make).toBe('Align fronts');
    // owner-eye r3: the reason uses the preview button's own words; the HE toggle is «רגיל | מיושר»
    type S = { preview: { straighten: Record<string, string> }; shell: { preview: { make: string } } };
    expect((en as unknown as S).preview.straighten.needPreview).toBe('Show the preview first');
    expect((he as unknown as S).preview.straighten.needPreview).toBe('קודם הציגו את ההדמיה');
    expect([(he as unknown as S).preview.straighten.asIs, (he as unknown as S).preview.straighten.aligned]).toEqual(['רגיל', 'מיושר']);
    expect((he as unknown as M).preview.straighten.make).toBe('יישור חזיתות');
  });
});

describe('engine says no (T-023 r3, contract RESULT.md: shown false + reason)', () => {
  const notShown = (code: unknown) => ({ job: render({ job_id: 'a2', result: { map_version: 3, color: '#4F7A6A', mode: 'straighten',
    shown: false, reason_code: code } }), error: null });
  it('not shown: no toggle, the as-is image, its reason; the button waits for a new map version', () => {
    expect(straightenScreen({ ...on, aligned: notShown('weak_vp') }))
      .toMatchObject({ toggle: false, shown: 'asIs', notShown: 'weak_vp', enabled: false, error: null, button: true });
    expect(straightenScreen({ ...on, aligned: notShown('something new') }).notShown).toBe('other');
    expect(notShownCode(undefined)).toBe('other');
  });

  it('shown: toggle, no reason; a finished job is not asked again', () => {
    const ok = { job: render({ job_id: 'a3', result: { map_version: 3, color: '#4F7A6A', mode: 'straighten', shown: true, reason_code: null } }), error: null };
    expect(straightenScreen({ ...on, aligned: ok })).toMatchObject({ toggle: true, notShown: null, enabled: false });
  });

  it('every code has a text in HE and EN, and the codes are the server\'s', () => {
    type M = { preview: { straighten: { notShown: Record<string, string> } } };
    for (const m of [he, en] as unknown as M[]) for (const c of NOT_SHOWN_CODES) expect(m.preview.straighten.notShown[c], c).toBeTruthy();
    const py = readFileSync(new URL('../../../server/cloud/straighten.py', import.meta.url), 'utf8') as string;
    const server = [...py.matchAll(/\("[^"]+", "([a-z_]+)"\)/g)].map((x) => x[1]).concat(['other']);
    expect([...server].sort()).toEqual([...NOT_SHOWN_CODES].sort());
  });
});
