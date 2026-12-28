// T-155: overlapping loads of the maps, the settings, the editor's map and the job's photos: only the newest load
// applies, an edit made while it ran (or still being saved) stays, and a forget during a load stops the spinner.
// Fake engine client and in-memory backends; synthetic map only.
import { describe, expect, it } from 'vitest';
import { EngineError, type CloudClient, type Job, type Photo, type Project } from './cloud';
import type { Api, MapSource } from './api';
import type { JobQuote, QuoteSettings } from './quoteFlow';
import { createQuoteStore, type QuoteBackend } from './quoteStore';
import { createEditorStore, whenLanded } from './store';
import { createShellStore, type Kv } from './shellStore';
import { loadRace } from './loadRace';
import { MAP_CONSENT_VERSION } from './shell';
import type { MapSpec } from './schema';

const TEXTS = { taxLabel: 'VAT', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: ['x'] };
const MAP: MapSpec = {
  lines: { T: [[0, 0], [1000, 0]], B: [[0, 400], [1000, 400]], L: [[0, 0], [0, 1000]], R: [[300, 0], [300, 1000]] },
  fronts: [{ id: 'D1', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'L'] }],
};
const photo = (id: string, n = 1): Photo => ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false,
  created_at: `2026-12-16T00:00:0${n}Z` });
const until = async (f: () => boolean) => { for (let i = 0; i < 200 && !f(); i++) await new Promise((r) => setTimeout(r, 0)); };

/** A gate per call while `on`: each held call waits for its own release. */
function gates() {
  const open: (() => void)[] = [];
  let on = false;
  return {
    open,
    hold(v: boolean) { on = v; },
    wait: () => (on ? new Promise<void>((r) => { open.push(r); }) : Promise.resolve()),
  };
}

function quoteSetup() {
  const engine = { map: MAP };   // the engine's copy of p1's map (another device may change it)
  const g = gates();          // job reads (client.project)
  const sg = gates();         // settings reads (backend.loadSettings)
  const wg = gates();         // settings writes (backend.saveSettings)
  const project: Project = { project_id: 'j1', job_number: 1, title: 'Kitchen', training_consent: false, created_at: '',
    photos: [photo('p1')] };
  const client = {
    project: async () => { await g.wait(); return project; },
    getMap: async (id: string) => ({ photo_id: id, version: 1, source: 'auto', saved_at: '', map: structuredClone(engine.map) }),
    elevation: async () => { throw new EngineError('ELEVATION_TOO_FEW', 422); },
    kitchen: async () => ({ version: 0, doc: null }),
  } as unknown as CloudClient;
  const data = new Map<string, unknown>();
  const backend: QuoteBackend = {
    loadSettings: async () => { const v = (data.get('s') as QuoteSettings) ?? null; await sg.wait(); return v; },
    saveSettings: async (s) => { await wg.wait(); data.set('s', s); },
    loadJob: async (j) => (data.get(j) as JobQuote) ?? null,
    saveJob: async (j, q) => void data.set(j, q),
    hasPin: async () => false, setPin: async () => {}, checkPin: async () => ({ ok: false, waitMs: 0 }), pinWait: async () => 0,
    clearPin: async () => {}, forgetJobs: async () => {},
  };
  return { store: createQuoteStore({ client, backend }), data, g, sg, wg, engine };
}

describe('T-155 quote store', () => {
  it('a map changed on the Openings tab while the job loads again is kept (and the kitchen follows it)', async () => {
    const { store, g } = quoteSetup();
    await store.getState().openJob('j1', TEXTS);
    g.hold(true);
    const again = store.getState().openJob('j1', TEXTS);      // e.g. the kitchen screen opens the job again
    await until(() => g.open.length === 1);
    const edited: MapSpec = { ...MAP, fronts: [...MAP.fronts, { id: 'D2', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'L'] }] };
    store.getState().setMap('p1', edited);                     // a front drawn while the load runs
    g.open[0]!();
    await again;
    expect(store.getState().loading).toBe(false);
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.fronts.map((f) => f.id)).toEqual(['D1', 'D2']);
    expect(store.getState().kitchen!.fronts.some((f) => f.sightings.some((x) => x.photo === 'p1' && x.front === 'D2'))).toBe(true);
  });

  it('r2: an editor edit whose save has not reached the engine when the job opens again is kept until it lands', async () => {
    const { store } = quoteSetup();
    await store.getState().openJob('j1', TEXTS);
    let land!: () => void;
    const edited: MapSpec = { ...MAP, fronts: [] };            // the front deleted in the editor, its save still on its way
    store.getState().setMap('p1', edited, new Promise<void>((r) => { land = r; }));
    await store.getState().openJob('j1', TEXTS);             // e.g. back to the kitchen screen at once: reads the old copy
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.fronts).toEqual([]);
    land();
    await new Promise((r) => setTimeout(r, 0));
    await store.getState().openJob('j1', TEXTS);             // landed: the engine's copy counts again (here still the old one)
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.fronts.map((f) => f.id)).toEqual(['D1']);
  });

  it('r3: a failed editor save keeps the edit through later loads (no discard here); the load applies the rest', async () => {
    const { store, engine } = quoteSetup();
    await store.getState().openJob('j1', TEXTS);
    store.getState().setMap('p1', { ...MAP, fronts: [] }, Promise.resolve(false));   // the save failed: unsaved
    await new Promise((r) => setTimeout(r, 0));
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.fronts).toEqual([]);
    expect(store.getState().title).toBe('Kitchen');          // the rest of the load applied
    // a newer edit of the photo that lands decides again: the engine's copy counts once more
    engine.map = { ...MAP, no_plinth: true };
    store.getState().setMap('p1', { ...MAP, fronts: [] }, Promise.resolve(true));
    await new Promise((r) => setTimeout(r, 0));
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.no_plinth).toBe(true);
  });

  it('r3: an older failed save that answers after a newer landed one keeps nothing', async () => {
    const { store, engine } = quoteSetup();
    await store.getState().openJob('j1', TEXTS);
    let failOld!: (v: boolean) => void;
    store.getState().setMap('p1', { ...MAP, fronts: [] }, new Promise<boolean>((r) => { failOld = r; }));
    store.getState().setMap('p1', { ...MAP, fronts: [] }, Promise.resolve(true));
    await new Promise((r) => setTimeout(r, 0));
    failOld(false);
    await new Promise((r) => setTimeout(r, 0));
    engine.map = { ...MAP, no_plinth: true };
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.no_plinth).toBe(true);
  });

  for (const how of ['logout', 'job deleted'] as const) {
    it(`r3: ${how}: an editor save still on its way holds back no later load of the job (another device's change shows)`, async () => {
      const { store, engine } = quoteSetup();
      await store.getState().openJob('j1', TEXTS);
      store.getState().setMap('p1', { ...MAP, fronts: [] }, new Promise<boolean>(() => {}));   // never answers
      if (how === 'logout') store.getState().forgetInMemory(); else await store.getState().forgetJob('j1');
      await store.getState().openJob('j1', TEXTS);
      engine.map = { ...MAP, no_plinth: true };                // another device changed it
      await store.getState().openJob('j1', TEXTS);
      expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.no_plinth).toBe(true);
    });
  }

  it('r3: logout while a settings save hangs: the next login\'s settings read applies', async () => {
    const { store, wg } = quoteSetup();
    await store.getState().loadSettings(TEXTS);
    const s = store.getState().settings!;
    wg.hold(true);
    void store.getState().saveSettings({ ...s, tax: { ...s.tax, ratePct: 9 } }).catch(() => undefined);
    await until(() => wg.open.length === 1);
    store.getState().forgetInMemory();
    await store.getState().loadSettings(TEXTS);
    expect(store.getState().settings).not.toBeNull();
  });

  it('a settings change saved while the settings are read is kept; the older read puts nothing back', async () => {
    const { store, data, sg } = quoteSetup();
    await store.getState().loadSettings(TEXTS);
    sg.hold(true);
    const read = store.getState().loadSettings(TEXTS);        // e.g. a job opens (it reads the settings too)
    await until(() => sg.open.length === 1);
    const s = store.getState().settings!;
    await store.getState().saveSettings({ ...s, tax: { ...s.tax, ratePct: 7 } });
    sg.open[0]!();
    await read;
    expect(store.getState().settings!.tax.ratePct).toBe(7);
    expect((data.get('s') as QuoteSettings).tax.ratePct).toBe(7);
  });

  it('a settings read that starts while a save is still on its way keeps the change, and the chip stays "saving"', async () => {
    const { store, data, wg } = quoteSetup();
    await store.getState().loadSettings(TEXTS);
    const s = store.getState().settings!;
    wg.hold(true);
    const save = store.getState().saveSettings({ ...s, tax: { ...s.tax, ratePct: 9 } });
    await until(() => wg.open.length === 1);
    await store.getState().loadSettings(TEXTS);                // reads the copy from before the save
    expect(store.getState().saveState).toBe('saving');
    expect(store.getState().settings!.tax.ratePct).toBe(9);
    wg.open[0]!();
    await save;
    expect(store.getState().saveState).toBe('saved');
    expect(store.getState().settings!.tax.ratePct).toBe(9);
    expect((data.get('s') as QuoteSettings).tax.ratePct).toBe(9);
  });

  it('two settings reads overlap: the older answer that comes last changes nothing', async () => {
    const { store, data, sg } = quoteSetup();
    await store.getState().loadSettings(TEXTS);
    const s = store.getState().settings!;
    sg.hold(true);
    const older = store.getState().loadSettings(TEXTS);       // reads the copy from before the other device's change
    await until(() => sg.open.length === 1);
    data.set('s', { ...s, tax: { ...s.tax, ratePct: 5 } });   // another device saved meanwhile
    const newer = store.getState().loadSettings(TEXTS);
    await until(() => sg.open.length === 2);
    sg.open[1]!();
    await newer;
    sg.open[0]!();
    await older;
    expect(store.getState().settings!.tax.ratePct).toBe(5);
  });

  it('a logout while the settings are read: the late answer puts no settings back', async () => {
    const { store, sg } = quoteSetup();
    await store.getState().loadSettings(TEXTS);
    sg.hold(true);
    const read = store.getState().loadSettings(TEXTS);
    await until(() => sg.open.length === 1);
    store.getState().forgetInMemory();
    sg.open[0]!();
    await read;
    expect(store.getState().settings).toBeNull();
  });

  it('a job deleted while it loads: the spinner stops and nothing comes back', async () => {
    const { store, g } = quoteSetup();
    g.hold(true);
    const load = store.getState().openJob('j1', TEXTS);
    await until(() => g.open.length === 1);
    await store.getState().forgetJob('j1');
    expect(store.getState().loading).toBe(false);
    g.open[0]!();
    await load;
    expect(store.getState().loading).toBe(false);
    expect(store.getState().job).toBeNull();
    expect(store.getState().quote).toBeNull();
  });

  it('a logout while a job loads: the spinner stops', async () => {
    const { store, g } = quoteSetup();
    g.hold(true);
    const load = store.getState().openJob('j1', TEXTS);
    await until(() => g.open.length === 1);
    store.getState().forgetInMemory();
    expect(store.getState().loading).toBe(false);
    g.open[0]!();
    await load;
    expect(store.getState().loading).toBe(false);
    expect(store.getState().maps).toEqual([]);
  });
});

function editorApi() {
  const g = gates();
  const maps: Record<string, MapSpec> = { k1: structuredClone(MAP), k2: { ...structuredClone(MAP), fronts: [] } };
  const api = {
    kitchens: async () => [{ id: 'k1', maps: ['agent'] as MapSource[], edits: [] }, { id: 'k2', maps: ['agent'] as MapSource[], edits: [] }],
    photoUrl: () => '',
    getMap: async (k: string) => { const m = structuredClone(maps[k]!); await g.wait(); return m; },
    saveMap: async (k: string, _b: MapSource, m: MapSpec) => { maps[k] = structuredClone(m); },
    log: async () => {},
    history: async () => [],
  } as unknown as Api;
  return { api, g };
}

describe('T-155 editor store', () => {
  it('r2: whenLanded asked from a listener of the map change (as the editor route does) waits for that edit\'s save', async () => {
    const { api } = editorApi();
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    const save = api.saveMap.bind(api);
    api.saveMap = async (k, b, m) => { await gate; return save(k, b, m); };
    const s = createEditorStore(api);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    await until(() => s.getState().saveState === 'saved');
    let landed = false;
    const un = s.subscribe((st, prev) => { if (st.map !== prev.map) void whenLanded(s).then(() => { landed = true; }); });
    s.getState().selectFront('D1');
    s.getState().remove();
    un();
    await new Promise((r) => setTimeout(r, 0));
    expect(landed).toBe(false);                               // the delete's save is still held
    release();
    await until(() => landed);
    expect(landed).toBe(true);
  });

  it('r3: whenLanded answers false when the save fails (the edit stays unsaved in the store), true once a later save lands', async () => {
    const { api } = editorApi();
    let fail = true;
    api.saveMap = (() => { const save = api.saveMap.bind(api); return async (k: string, b: MapSource, m: MapSpec) => { if (fail) throw new Error('down'); return save(k, b, m); }; })();
    const s = createEditorStore(api);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    await until(() => s.getState().saveState === 'saved');
    s.getState().selectFront('D1');
    s.getState().remove();
    let got: boolean | undefined;
    void whenLanded(s).then((v) => { got = v; });
    await until(() => got !== undefined);
    expect(got).toBe(false);
    expect(s.getState().unsaved).toBeGreaterThan(0);
    fail = false;
    s.getState().retrySave();
    expect(await whenLanded(s)).toBe(true);
  });

  it('a quick switch to another photo and back: the older open that answers last does not bring its map back', async () => {
    const { api, g } = editorApi();
    const s = createEditorStore(api);
    await s.getState().loadKitchens();
    g.hold(true);
    const a = s.getState().open('k1', 'agent');
    await until(() => g.open.length === 1);
    const b = s.getState().open('k2', 'agent');
    await until(() => g.open.length === 2);
    g.open[1]!();
    await b;
    expect(s.getState().kitchen).toBe('k2');
    g.open[0]!();
    await a;
    expect(s.getState().kitchen).toBe('k2');
    expect(s.getState().map!.fronts).toEqual([]);
    expect(s.getState().busy).toBe(false);
  });

  it('a change made to the map while the same map loads again stays on screen (and is saved)', async () => {
    const { api, g } = editorApi();
    const s = createEditorStore(api);
    await s.getState().loadKitchens();
    await s.getState().open('k1', 'agent');
    g.hold(true);
    const again = s.getState().open('k1', 'agent');           // e.g. another tab refreshes the shared store
    await until(() => g.open.length === 1);
    s.getState().selectFront('D1');
    s.getState().remove();
    expect(s.getState().map!.fronts).toEqual([]);
    g.open[0]!();
    await again;
    expect(s.getState().map!.fronts).toEqual([]);
    expect(s.getState().busy).toBe(false);
  });
});

function shellSetup() {
  const g = gates();           // job reads (client.project)
  const mg = gates();          // map version reads (client.getMap)
  const project: Project = { project_id: 'j1', job_number: 1, title: '', training_consent: false, created_at: '',
    photos: [photo('p1', 1), photo('p2', 2)] };
  const mapped = new Set<string>();
  const client = {
    project: async (id: string) => { const p = { ...structuredClone(project), project_id: id }; await g.wait(); return p; },
    getMap: async (id: string) => { const v = mapped.has(id) ? { photo_id: id, version: 1, source: 'auto', saved_at: '' } : null; await mg.wait(); return v; },
    uploadPhoto: async () => { const ph = photo('p3', 3); project.photos.push(ph); return ph; },
    deletePhoto: async (id: string) => { project.photos = project.photos.filter((x) => x.photo_id !== id); },
    autoMap: async (id: string, rid: string): Promise<Job> => ({ job_id: `job-${id}-${rid}`, kind: 'map', status: 'queued', photo_id: id } as unknown as Job),
    job: async (jid: string): Promise<Job> => { const id = jid.split('-')[1]!; mapped.add(id); return { job_id: jid, kind: 'map', status: 'done', photo_id: id } as unknown as Job; },
  } as unknown as CloudClient;
  const kvData = new Map<string, string>();
  const kv: Kv = { get: (k) => kvData.get(k) ?? null, set: (k, v) => void kvData.set(k, v), del: (k) => void kvData.delete(k) };
  let n = 0;
  const store = createShellStore({ client, kv, uuid: () => `u${++n}`, sleep: async () => {}, pollMs: 0 });
  return { store, g, mg };
}

describe('T-155 shell store (the job\'s photos and map versions)', () => {
  it('a photo uploaded and one deleted while the job is read again: the older read brings neither back', async () => {
    const { store, g } = shellSetup();
    await store.getState().openProject('j1');
    g.hold(true);
    const read = store.getState().openProject('j1');          // read before the upload and the delete
    await until(() => g.open.length === 1);
    g.hold(false);
    expect(await store.getState().upload(new Uint8Array([1]), 'image/jpeg', { allowSmall: false, longSide: 2000 })).toBe(true);
    expect(await store.getState().deletePhoto('p1')).toBe(true);
    g.open[0]!();
    await read;
    expect(store.getState().project!.photos.map((x) => x.photo_id)).toEqual(['p2', 'p3']);
    expect('p1' in store.getState().maps).toBe(false);
  });

  it('a map that finished while the job is read again keeps its version (no second map is asked for)', async () => {
    const { store, mg } = shellSetup();
    await store.getState().openProject('j1');
    mg.hold(true);
    const read = store.getState().openProject('j1');          // reads both versions before the maps are made
    await until(() => mg.open.length === 2);
    mg.hold(false);
    await store.getState().consentToMaps(MAP_CONSENT_VERSION);   // the carpenter's tap: the maps are made
    expect(store.getState().maps.p1).toBe(1);
    mg.open.forEach((r) => r());
    await read;
    expect(store.getState().maps.p1).toBe(1);
  });

  it('two jobs opened one after the other: the older read that answers last shows nothing of its job', async () => {
    const { store, g } = shellSetup();
    g.hold(true);
    const a = store.getState().openProject('j1');
    await until(() => g.open.length === 1);
    const b = store.getState().openProject('j2');
    await until(() => g.open.length === 2);
    g.open[1]!();
    await b;
    g.open[0]!();
    await a;
    expect(store.getState().project!.project_id).toBe('j2');
  });
});

describe('T-155 loadRace', () => {
  it('only the newest load is latest; edits and saves on their way count per item; drop ends every load', async () => {
    const r = loadRace();
    const a = r.start();
    r.edit('x');
    const b = r.start();
    expect([a.latest(), b.latest()]).toEqual([false, true]);
    expect([a.edited('x'), a.edited('y'), a.edited(), b.edited('x')]).toEqual([true, false, true, false]);
    let land!: () => void;
    const save = r.saving(new Promise<void>((res) => { land = res; }), 'y');
    const c = r.start();
    expect(c.edited('y')).toBe(true);                         // still on its way: the read may be older
    land();
    await save;
    expect(c.edited('y')).toBe(true);                         // landed after this read started
    expect(r.start().edited('y')).toBe(false);
    r.drop();
    expect(c.latest()).toBe(false);
  });
});
