// T-024 (D-178): glass fronts – not painted, out of the quote unless the carpenter includes them (quote: true).
// The truth is type / kind 'glass' + quote (CTO 12-19: no new glass / include fields). Synthetic maps only.
import { afterEach, describe, expect, it } from 'vitest';
import en from '../../messages/en.json';
import he from '../../messages/he.json';
import js from '../../../schema/map.schema.json';
import type { Api, MapSource } from './api';
import { classChoices, migrateMap, paintsFront, quoteClass } from './classes';
import { glassHintOpen, glassHints, glassIncluded, glassOn, glassOut, isGlass, setGlass, setGlassFlag, setGlassInclude } from './glass';
import { frontsFromMap } from './pricing';
import { inQuote } from './quote';
import { parseMap, type Front, type MapSpec } from './schema';
import { createEditorStore, whenSaved } from './store';

const LINES: MapSpec['lines'] = {
  T: [[0, 0], [900, 0]], B: [[0, 400], [900, 400]],
  L: [[0, 0], [0, 400]], C: [[300, 0], [300, 400]], D: [[600, 0], [600, 400]], R: [[900, 0], [900, 400]],
};
// D solid door, G glass by type, K glass by kind only (older agent maps), H a door the engine thinks is glass
const MAP: MapSpec = {
  lines: LINES,
  fronts: [
    { id: 'D', type: 'front', kind: 'door', sides: ['T', 'C', 'B', 'L'] },
    { id: 'G', type: 'glass', kind: 'door', sides: ['T', 'D', 'B', 'C'] },
    { id: 'H', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'D'], glass_hint: true },
  ],
};
const K: Front = { id: 'K', type: 'front', kind: 'glass', sides: ['T', 'C', 'B', 'L'] };
const by = (m: MapSpec, id: string) => m.fronts.find((f) => f.id === id)!;
const classes = (m: MapSpec) => {
  const r = frontsFromMap(m, { frontId: 'D', widthMm: 600 });
  if (!r.ok) throw new Error(r.errors.join(','));
  return Object.fromEntries(r.fronts.map((f) => [f.id, f.cls]));
};

afterEach(() => setGlassFlag(false));

describe('T-024 glass rule', () => {
  it('flag is off by default', () => {
    expect(glassOn()).toBe(false);
  });

  it('glass = type or kind glass; out by default, quote: true includes it (flag on)', () => {
    setGlassFlag(true);
    const g = by(MAP, 'G');
    expect([isGlass(g), isGlass(K), isGlass(by(MAP, 'D')), isGlass(by(MAP, 'H'))]).toEqual([true, true, false, false]);
    expect([glassOut(g), glassOut(K), inQuote(g), inQuote(K), paintsFront(g), paintsFront(K)]).toEqual([true, true, false, false, false, false]);
    const gi: Front = { ...g, quote: true }, ki: Front = { ...K, quote: true };
    expect([glassIncluded(gi), glassIncluded(ki), inQuote(gi), inQuote(ki)]).toEqual([true, true, true, true]);
    expect([quoteClass(gi), quoteClass(ki)]).toEqual(['quoted', 'quoted']);
    // never painted in the preview, like the render today (server providers.paints / engine_map leave glass out)
    expect([paintsFront(gi), paintsFront(ki)]).toEqual([false, false]);
    // glass has its own controls: no D-96 class buttons
    expect([classChoices(g), classChoices(K)]).toEqual([[], []]);
    expect(classChoices(by(MAP, 'D')).length).toBe(4);
  });

  it('flag off = today exactly: kind-glass on a front stays a painted, quoted door', () => {
    expect([inQuote(K), paintsFront(K), quoteClass(K), classChoices(K).length]).toEqual([true, true, 'quoted', 4]);
    const g = by(MAP, 'G');
    expect([inQuote(g), paintsFront(g), inQuote({ ...g, quote: true })]).toEqual([false, false, true]);
    expect(glassOut(K)).toBe(false);
    expect(glassIncluded({ ...g, quote: true })).toBe(false);
  });

  it('quote lines: glass not included is out, included is in (as a door / drawer); flag off unchanged', () => {
    const m: MapSpec = { ...MAP, fronts: [...MAP.fronts, { ...K, sides: ['T', 'C', 'B', 'L'], id: 'K' }] };
    expect(classes(m)).toEqual({ D: 'quoted', G: 'notReplaced', H: 'quoted', K: 'quoted' });          // flag off
    setGlassFlag(true);
    expect(classes(m)).toEqual({ D: 'quoted', G: 'notReplaced', H: 'quoted', K: 'notReplaced' });
    const inc = setGlassInclude(setGlassInclude(m, 'G', true), 'K', true);
    expect(classes(inc)).toEqual({ D: 'quoted', G: 'quoted', H: 'quoted', K: 'quoted' });
    const r = frontsFromMap(inc, { frontId: 'D', widthMm: 600 });
    if (!r.ok) throw new Error();
    expect(r.fronts.find((f) => f.id === 'G')!.kind).toBe('door');
  });

  it('setGlass / setGlassInclude write only type / kind / quote; old marks dropped', () => {
    const m1 = setGlass(MAP, 'D', true);
    expect(by(m1, 'D')).toEqual({ id: 'D', type: 'glass', kind: 'door', sides: ['T', 'C', 'B', 'L'] });
    expect(setGlass(m1, 'D', true)).toBe(m1);                                        // already glass: same map
    const drawer: MapSpec = { lines: LINES, fronts: [{ id: 'W', type: 'front', kind: 'drawer', sides: ['T', 'C', 'B', 'L'], quote: false, not_quoted: 'paint_only' }] };
    expect(by(setGlass(drawer, 'W', true), 'W')).toEqual({ id: 'W', type: 'glass', kind: 'drawer', sides: ['T', 'C', 'B', 'L'] });
    const m2 = setGlassInclude(m1, 'D', true);
    expect(by(m2, 'D').quote).toBe(true);
    expect(by(setGlassInclude(m2, 'D', false), 'D').quote).toBeUndefined();
    expect(setGlassInclude(MAP, 'D', true)).toBe(MAP);                               // not glass: no include
    // off: back to a solid front, in the quote by default (quote mark dropped)
    expect(by(setGlass(m2, 'D', false), 'D')).toEqual({ id: 'D', type: 'front', kind: 'door', sides: ['T', 'C', 'B', 'L'] });
    const k = setGlass({ lines: LINES, fronts: [{ ...K, quote: true }] }, 'K', false);
    expect(by(k, 'K')).toEqual({ id: 'K', type: 'front', kind: 'door', sides: ['T', 'C', 'B', 'L'] });
    // appliances and plinths get no glass toggle
    const app: MapSpec = { lines: LINES, fronts: [{ id: 'A', type: 'appliance', sides: ['T', 'C', 'B', 'L'] }] };
    expect(setGlass(app, 'A', true)).toBe(app);
  });

  it('hints: listed, never applied by themselves', () => {
    setGlassFlag(true);
    expect(glassHints(MAP)).toEqual(['H']);
    expect(glassHintOpen(by(MAP, 'H'))).toBe(true);
    expect(isGlass(by(MAP, 'H'))).toBe(false);
    expect([inQuote(by(MAP, 'H')), paintsFront(by(MAP, 'H'))]).toEqual([true, true]);   // a hint changes nothing
    expect(migrateMap(MAP).map).toBe(MAP);                                                  // nor does loading
    expect(glassHints(setGlass(MAP, 'H', true))).toEqual([]);                               // accepted: no longer open
  });
});

describe('T-024 shared rule cases (schema/rules.cases.json "glass", the server runs the same on cloud/providers.py)', () => {
  it('paints and quoted, flag on', async () => {
    const cases = (await import('../../../schema/rules.cases.json')).default.glass.cases;
    setGlassFlag(true);
    for (const c of cases) {
      const f = { ...c.front, sides: ['T', 'C', 'B', 'L'] } as Front;
      expect([paintsFront(f), inQuote(f)], c.front.id).toEqual([c.paints, c.quoted]);
    }
  });
});

describe('T-024 map format', () => {
  it('glass_hint is in the JSON Schema and Zod; no new glass / include fields', () => {
    const props = js.properties.fronts.items.properties as Record<string, { type?: string }>;
    expect(props.glass_hint?.type).toBe('boolean');
    expect(props.glass).toBeUndefined();
    expect(props.include).toBeUndefined();
  });

  it('round trip: glass maps parse and come back unchanged; old maps unchanged', () => {
    const inc = setGlassInclude(MAP, 'G', true);
    for (const m of [MAP, inc, { lines: LINES, fronts: [K] }]) {
      const r = parseMap(JSON.parse(JSON.stringify(m)));
      expect(r.ok).toBe(true);
      if (r.ok) expect(r.map).toEqual(m);
    }
    expect(parseMap({ lines: LINES, fronts: [{ ...by(MAP, 'H'), glass_hint: 'yes' }] }).ok).toBe(false);
  });
});

describe('T-024 messages', () => {
  it('every glass key in Hebrew and English', () => {
    const keys = ['title', 'toggle', 'include', 'isOut', 'isIncluded', 'note', 'hint', 'accept', 'hintsTitle'];
    const g = (m: object) => (m as { glass: Record<string, string> }).glass;
    for (const k of keys) {
      expect(g(en)[k], `en glass.${k}`).toBeTruthy();
      expect(g(he)[k], `he glass.${k}`).toBeTruthy();
    }
    expect(Object.keys(g(en)).sort()).toEqual([...keys].sort());
    expect(g(he).hint).toContain('{{id}}');
    expect(g(he).hintsTitle).toContain('{{n}}');
  });
});

// ------------------------------------------------------------------ editor store
function fakeApi(map: MapSpec) {
  const saved: MapSpec[] = [];
  const logged: { op: string; detail?: Record<string, unknown> }[] = [];
  const api = {
    kitchens: async () => [{ id: 'k1', maps: ['agent'] as MapSource[], edits: [] }],
    photoUrl: () => '',
    getMap: async () => structuredClone(map),
    saveMap: async (_k: string, _b: string, m: MapSpec) => { saved.push(m); },
    log: async (_k: string, _b: string, ev: { op: string; detail?: Record<string, unknown> }[]) => { logged.push(...ev); },
    feedback: async () => {},
    history: async () => [],
  } as unknown as Api;
  return { api, saved, logged };
}

async function opened(map: MapSpec = MAP) {
  const f = fakeApi(map);
  const s = createEditorStore(f.api);
  await s.getState().loadKitchens();
  await s.getState().open('k1', 'agent');
  return { s, ...f };
}

describe('T-024 editor', () => {
  it('Glass and Include: one undo step each, through commit (saved + logged)', async () => {
    setGlassFlag(true);
    const { s, saved, logged } = await opened();
    s.getState().selectFront('D');
    const past = s.getState().past.length;
    s.getState().setGlass(true);
    expect(by(s.getState().map!, 'D').type).toBe('glass');
    expect(s.getState().past.length).toBe(past + 1);
    s.getState().setGlassInclude(true);
    expect(by(s.getState().map!, 'D').quote).toBe(true);
    expect(s.getState().past.length).toBe(past + 2);
    await whenSaved(s);
    expect(by(saved.at(-1)!, 'D')).toMatchObject({ type: 'glass', quote: true });
    expect(logged.filter((e) => e.op !== 'open').map((e) => [e.op, e.detail])).toEqual([
      ['type', { from: { type: 'front', kind: 'door' }, glass: true }],
      ['quote', { glass_include: true }],
    ]);
    s.getState().undo();
    expect(by(s.getState().map!, 'D').quote).toBeUndefined();
    s.getState().undo();
    expect(by(s.getState().map!, 'D')).toEqual(by(MAP, 'D'));
  });

  it('a hint is not applied on open; one tap accepts it (one undo step, logged as a hint)', async () => {
    setGlassFlag(true);
    const { s, logged } = await opened();
    expect(s.getState().map).toEqual(MAP);
    expect(by(s.getState().map!, 'H').type).toBe('front');
    const past = s.getState().past.length;
    s.getState().acceptGlassHint('H');
    expect(by(s.getState().map!, 'H')).toMatchObject({ type: 'glass', kind: 'door', glass_hint: true });
    expect(s.getState().selectedFront).toBe('H');
    expect(s.getState().past.length).toBe(past + 1);
    await whenSaved(s);
    expect(logged.at(-1)).toMatchObject({ op: 'type', detail: { glass: true, hint: true } });
    s.getState().acceptGlassHint('H');                                    // already glass: nothing
    expect(s.getState().past.length).toBe(past + 1);
    s.getState().undo();
    expect(by(s.getState().map!, 'H').type).toBe('front');
  });

  it('flag off: the glass actions do nothing and the map is untouched', async () => {
    const { s } = await opened();
    s.getState().selectFront('D');
    s.getState().setGlass(true);
    s.getState().acceptGlassHint('H');
    s.getState().selectFront('G');
    s.getState().setGlassInclude(true);
    expect(s.getState().map).toEqual(MAP);
    expect(s.getState().past.length).toBe(0);
  });
});
