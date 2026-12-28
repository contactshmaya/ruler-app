// Quote store + quote routes (T-016b). Fake engine client and an in-memory backend; synthetic map only.
import { describe, expect, it } from 'vitest';
import { EngineError, type CloudClient, type Photo, type Project } from './cloud';
import type { JobQuote, QuoteSettings } from './quoteFlow';
import { createQuoteStore, withDefaults, type QuoteBackend } from './quoteStore';
import { parseRoute, routeHash, stepOf, type Route } from './shell';

const TEXTS = { taxLabel: 'VAT', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: ['x'] };
const MAP = {
  lines: { T: [[0, 0], [1000, 0]], B: [[0, 400], [1000, 400]], L: [[0, 0], [0, 1000]], R: [[300, 0], [300, 1000]] },
  fronts: [{ id: 'D1', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'L'] },
    { id: 'A', type: 'appliance', sides: ['T', 'R', 'B', 'L'], quote: true }],
};
const photo = (id: string, t: string): Photo => ({ photo_id: id, project_id: 'j1', width: 1800, height: 1200, small_override: false, created_at: t });

function setup(o: { fail?: boolean; codes?: 'down' | 'few'; hold?: () => Promise<void> } = {}) {
  const project: Project = { project_id: 'j1', job_number: 1, title: 'Kitchen', training_consent: false, created_at: '',
    photos: [photo('p2', '2026-12-16T00:00:02Z'), photo('p1', '2026-12-16T00:00:01Z'), photo('p3', '2026-12-16T00:00:03Z')] };
  const client = {
    project: async () => { await o.hold?.(); if (o.fail) throw new EngineError('ENGINE_DOWN', 0); return project; },
    getMap: async (id: string) => (id === 'p3' ? null : { photo_id: id, version: 1, source: 'auto', saved_at: '', map: MAP }),
    elevation: async (id: string) => {
      if (o.codes === 'down' && id === 'p2') throw new EngineError('ENGINE_DOWN', 0);
      if (o.codes === 'few') throw new EngineError('ELEVATION_TOO_FEW', 422);
      return { walls: [{ fronts: [{ id: 'F1', label: 'W1' }] }] };
    },
  } as unknown as CloudClient;
  const data = new Map<string, unknown>();
  let pin: string | null = null;
  const backend: QuoteBackend = {
    loadSettings: async () => (data.get('s') as QuoteSettings) ?? null,
    saveSettings: async (s) => void data.set('s', s),
    loadJob: async (j) => (data.get(j) as JobQuote) ?? null,
    saveJob: async (j, q) => void data.set(j, q),
    hasPin: async () => !!pin, setPin: async (p) => { pin = p; },
    checkPin: async (p) => (p === pin ? { ok: true } : { ok: false, waitMs: 0 }), pinWait: async () => 0, clearPin: async () => { pin = null; },
    forgetJobs: async () => { for (const k of [...data.keys()]) if (k !== 's') data.delete(k); },
  };
  return { store: createQuoteStore({ client, backend }), data };
}

describe('quote store', () => {
  it('Vera T-009c: a failed elevation is said (its reason), never swallowed; too few fronts is no fault', async () => {
    const ok = setup();
    await ok.store.getState().openJob('j1', TEXTS);
    expect(ok.store.getState().codesError).toBeNull();
    expect(ok.store.getState().maps.map((m) => [m.photo, m.codes])).toEqual([['p1', { F1: 'W1' }], ['p2', { F1: 'W1' }]]);
    const down = setup({ codes: 'down' });
    await down.store.getState().openJob('j1', TEXTS);
    expect(down.store.getState().codesError).toBe('ENGINE_DOWN');
    expect(down.store.getState().maps.map((m) => !!m.codes)).toEqual([true, false]);   // p1 keeps the engine's codes
    const few = setup({ codes: 'few' });
    await few.store.getState().openJob('j1', TEXTS);
    expect(few.store.getState().codesError).toBeNull();
  });

  it('T-009d: a new row type drops that photo\'s engine codes (worked out here until the next load); other edits keep them', async () => {
    const { store } = setup();
    await store.getState().openJob('j1', TEXTS);
    const p1 = store.getState().maps.find((m) => m.photo === 'p1')!;
    store.getState().setMap('p1', { ...p1.map, no_plinth: true });
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.codes).toEqual({ F1: 'W1' });
    store.getState().setMap('p1', { ...p1.map, row_override: 'B' });
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.codes).toBeUndefined();
    expect(store.getState().maps.find((m) => m.photo === 'p1')!.map.row_override).toBe('B');
    expect(store.getState().maps.find((m) => m.photo === 'p2')!.codes).toEqual({ F1: 'W1' });
  });

  it('account delete (forget) removes the job quotes (device and memory); the settings stay (logout keeps them, D-201)', async () => {
    const { store, data } = setup();
    await store.getState().openJob('j1', TEXTS);
    await store.getState().update((q) => ({ ...q, siteNote: 'x' }));
    await store.getState().saveSettings(store.getState().settings!);
    expect(data.has('j1')).toBe(true);
    await store.getState().forget();
    expect(data.has('j1')).toBe(false);
    expect(data.has('s')).toBe(true);
    expect(store.getState().quote).toBeNull();
    expect(store.getState().job).toBeNull();
  });

  it('opens a job: settings seeded, photos in the order taken, only mapped photos, maps migrated (D-119)', async () => {
    const { store } = setup();
    await store.getState().openJob('j1', TEXTS);
    const s = store.getState();
    expect(s.error).toBeNull();
    expect(s.title).toBe('Kitchen');
    expect(s.photos.map((p) => p.photo_id)).toEqual(['p1', 'p2', 'p3']);
    expect(s.maps.map((m) => m.photo)).toEqual(['p1', 'p2']);
    expect(s.maps[0]!.map.fronts.find((f) => f.id === 'A')!.quote).toBeUndefined();   // old appliance mark removed
    expect(s.settings!.tax.label).toBe('VAT');
    expect(s.quote).toEqual({ scales: {}, calc: {}, simple: { lines: [] }, measures: {}, currency: 'ILS', country: 'IL', units: 'mm' });   // T-018/T-019/T-020: stamped (no country = IL)
  });

  it('every change is saved at once and comes back when the job is opened again', async () => {
    const { store, data } = setup();
    await store.getState().openJob('j1', TEXTS);
    await store.getState().update((q) => ({ ...q, scales: { p1: { frontId: 'D1', widthMm: 600 } } }));
    expect((data.get('j1') as JobQuote).scales.p1!.widthMm).toBe(600);
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().quote!.scales.p1).toEqual({ frontId: 'D1', widthMm: 600 });
  });

  it('T-153: two opens of one job overlap: the loading ends with the newest, and a front picked meanwhile is kept', async () => {
    // the preview's summary bar opens the job, then the quote screen opens it again before the first answer came
    const gates: (() => void)[] = [];
    let held = false;
    const { store, data } = setup({ hold: () => (held ? new Promise<void>((r) => { gates.push(r); }) : Promise.resolve()) });
    const until = async (f: () => boolean) => { for (let i = 0; i < 100 && !f(); i++) await new Promise((r) => setTimeout(r, 0)); };
    await store.getState().openJob('j1', TEXTS);           // the job was open already (the kitchen screen)
    held = true;
    const first = store.getState().openJob('j1', TEXTS);
    await until(() => gates.length === 1);
    const second = store.getState().openJob('j1', TEXTS);
    await until(() => gates.length === 2);
    gates[0]!();
    await first;
    expect(store.getState().loading).toBe(true);           // the newer open still runs: the screen waits for it
    // a tap while it runs (as on a slow line): the newer open read the quote before it, and must not put that back
    await store.getState().update((q) => ({ ...q, scales: { p1: { frontId: 'D1', widthMm: 0 } } }));
    gates[1]!();
    await second;
    expect(store.getState().loading).toBe(false);
    expect(store.getState().quote!.scales.p1).toEqual({ frontId: 'D1', widthMm: 0 });
    expect((data.get('j1') as JobQuote).scales.p1!.frontId).toBe('D1');
  });

  it('T-153: an older open of another job that answers late changes nothing', async () => {
    const gates: (() => void)[] = [];
    const { store } = setup({ hold: () => new Promise<void>((r) => { gates.push(r); }) });
    const until = async (f: () => boolean) => { for (let i = 0; i < 100 && !f(); i++) await new Promise((r) => setTimeout(r, 0)); };
    const a = store.getState().openJob('j1', TEXTS);
    await until(() => gates.length === 1);
    const b = store.getState().openJob('j2', TEXTS);
    await until(() => gates.length === 2);
    gates[0]!();
    await a;
    expect(store.getState().job).toBe('j2');
    expect(store.getState().loading).toBe(true);
    expect(store.getState().title).toBe('');
    gates[1]!();
    await b;
    expect(store.getState().loading).toBe(false);
  });

  it('settings: saved, and older saved settings get the fields added since', async () => {
    const { store, data } = setup();
    const s = await store.getState().loadSettings(TEXTS);
    await store.getState().saveSettings({ ...s, bufferPct: 7 });
    expect((data.get('s') as QuoteSettings).bufferPct).toBe(7);
    expect(withDefaults({ bufferPct: 3 }, TEXTS)).toMatchObject({ bufferPct: 3, gate: 'pin', allowancePct: 5 });
  });

  it('T-123: brand-new settings start the first-run steps (pending, saved so); saved settings keep their mark or none', async () => {
    const fresh = setup();
    expect((await fresh.store.getState().loadSettings(TEXTS)).setup).toBe('pending');
    expect((fresh.data.get('s') as QuoteSettings).setup).toBe('pending');
    for (const mark of [undefined, 'done'] as const) {
      const { store, data } = setup();
      const old = withDefaults({ profitPct: 20 }, TEXTS);
      data.set('s', mark ? { ...old, setup: mark } : old);           // an older build's settings have no mark at all
      expect((await store.getState().loadSettings(TEXTS)).setup).toBe(mark);
      expect((data.get('s') as QuoteSettings).setup).toBe(mark);
    }
    const { store, data } = setup();
    const s = await store.getState().loadSettings(TEXTS);
    await store.getState().saveSettings({ ...s, setup: 'done' });
    expect((await store.getState().loadSettings(TEXTS)).setup).toBe('done');
    expect((data.get('s') as QuoteSettings).setup).toBe('done');
  });

  it('D-150: a new carpenter starts with a 10 % buffer; saved settings keep their own buffer (also 0)', async () => {
    const fresh = setup();
    expect((await fresh.store.getState().loadSettings(TEXTS)).bufferPct).toBe(10);
    for (const saved of [0, 7, 12]) {
      const { store, data } = setup();
      data.set('s', { ...withDefaults({}, TEXTS), bufferPct: saved });
      expect((await store.getState().loadSettings(TEXTS)).bufferPct).toBe(saved);
      expect((data.get('s') as QuoteSettings).bufferPct).toBe(saved);        // loading never writes the default back
    }
    // an older build's settings without the field get the default; one that has it keeps it
    expect(withDefaults({ profitPct: 20 }, TEXTS).bufferPct).toBe(10);
    expect(withDefaults({ bufferPct: 0 }, TEXTS).bufferPct).toBe(0);
  });

  it('settings are read again on every open (a new login on the device never sees the previous one\'s)', async () => {
    const { store, data } = setup();
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().settings!.bufferPct).toBe(10);
    data.set('s', { ...store.getState().settings!, bufferPct: 12 });   // what the backend holds for the login now
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().settings!.bufferPct).toBe(12);
  });

  it('an engine refusal is kept as its reason code', async () => {
    const { store } = setup({ fail: true });
    await store.getState().openJob('j1', TEXTS);
    expect(store.getState().error).toBe('ENGINE_DOWN');
    expect(store.getState().loading).toBe(false);
  });
});

describe('quote routes', () => {
  const all: Route[] = [
    { name: 'quote', job: 'a1', step: 'scale' }, { name: 'quote', job: 'a1', step: 'price' }, { name: 'quote', job: 'a1', step: 'estimate' },
    { name: 'quote', job: 'a1', step: 'measure' }, { name: 'quote', job: 'a1', step: 'elevation' }, { name: 'quoteSettings' },
  ];
  it('round trip, the job step and unknown steps', () => {
    for (const r of all) expect(parseRoute(routeHash(r))).toEqual(r);
    expect(all.map(stepOf)).toEqual(['quote', 'quote', 'quote', 'quote', 'quote', null]);
    for (const h of ['#/jobs/a1/quote', '#/jobs/a1/quote/final', '#/jobs/a1/quote/price/x', '#/settings', '#/settings/quote/x'])
      expect(parseRoute(h)).toEqual({ name: 'jobs' });
  });
});
