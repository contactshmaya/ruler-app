// T-024 (D-178): glass fronts – not painted, out of the quote unless the carpenter includes them (quote: true).
// The truth is type / kind 'glass' + quote (CTO 12-19: no new glass / include fields). Synthetic maps only.
import { afterEach, describe, expect, it } from 'vitest';
import en from '../../messages/en.json';
import he from '../../messages/he.json';
import js from '../../../schema/map.schema.json';
import type { Api, MapSource } from './api';
import { classChoices, migrateMap, paintsFront, quoteClass } from './classes';
import {
  glassHintOpen, glassHints, glassIncluded, glassOn, glassOut, glassPainted, isGlass, kindKey, readGlassSuggestions, setGlass, setGlassFlag,
  setGlassInclude, setGlassKind, shownKind, withGlassSuggestions,
} from './glass';
import { createCloudClient, type CloudHttp } from './cloud';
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
    { id: 'H', type: 'front', kind: 'door', sides: ['T', 'R', 'B', 'D'], glass_hint: { glass: true, score: 0.9, why: { inner_edge_sides: 4 } } },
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
    // r2 (D-178): included glass is painted (whole front, like the render with paint_included_glass); not included: never
    expect([paintsFront(gi), paintsFront(ki)]).toEqual([true, true]);
    expect([paintsFront(g), paintsFront(K), paintsFront({ ...g, not_quoted: 'paint_only' })]).toEqual([false, false, false]);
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
    // appliances and plinths get no glass toggle (r2: panels below)
    const app: MapSpec = { lines: LINES, fronts: [{ id: 'A', type: 'appliance', sides: ['T', 'C', 'B', 'L'] }] };
    expect(setGlass(app, 'A', true)).toBe(app);
  });

  it('r2: a panel switched to glass stays a panel – only the glass marker changes', () => {
    const panel: MapSpec = { lines: LINES, fronts: [{ id: 'P', type: 'panel', kind: 'panel', sides: ['T', 'C', 'B', 'L'] }] };
    const g = setGlass(panel, 'P', true);
    expect(by(g, 'P')).toEqual({ id: 'P', type: 'glass', kind: 'panel', sides: ['T', 'C', 'B', 'L'] });
    expect(by(setGlass(g, 'P', false), 'P')).toEqual(by(panel, 'P'));                    // back: the same panel
    const fp: MapSpec = { lines: LINES, fronts: [{ id: 'Q', type: 'front', kind: 'panel', sides: ['T', 'C', 'B', 'L'] }] };
    expect(by(setGlass(fp, 'Q', true), 'Q')).toMatchObject({ type: 'glass', kind: 'panel' });
    // included glass panel: quoted and priced as a panel, painted (flag on)
    setGlassFlag(true);
    const inc = setGlassInclude(g, 'P', true);
    expect([inQuote(by(inc, 'P')), paintsFront(by(inc, 'P')), quoteClass(by(inc, 'P'))]).toEqual([true, true, 'quoted']);
    const m: MapSpec = { lines: LINES, fronts: [...MAP.fronts.slice(0, 1), { ...by(inc, 'P'), id: 'P', sides: ['T', 'D', 'B', 'C'] }] };
    const r = frontsFromMap(m, { frontId: 'D', widthMm: 600 });
    if (!r.ok) throw new Error(r.errors.join(','));
    expect(r.fronts.find((f) => f.id === 'P')!.kind).toBe('panel');
    // Vera r2 (low): flag off = today exactly – a glass panel quoted by its mark is priced as a door
    setGlassFlag(false);
    const off = frontsFromMap(m, { frontId: 'D', widthMm: 600 }, (f) => (f.id === 'P' ? 'quoted' : 'quoted'));
    if (!off.ok) throw new Error(off.errors.join(','));
    expect(off.fronts.find((f) => f.id === 'P')!.kind).toBe('door');
  });

  it('r3: kind row on a glass front – its kind stays lit, Door / Drawer / Panel keep it glass', () => {
    const g = by(MAP, 'G');
    expect([shownKind(g), shownKind({ ...g, kind: 'panel' }), shownKind({ ...g, kind: 'drawer' }), shownKind(K), shownKind(by(MAP, 'D'))])
      .toEqual(['door', 'panel', 'drawer', 'door', 'door']);
    const inc = setGlassInclude(MAP, 'G', true);
    const p = setGlassKind(inc, 'G', 'panel');
    expect(by(p, 'G')).toMatchObject({ type: 'glass', kind: 'panel', quote: true });
    expect(setGlassKind(p, 'G', 'panel')).toBe(p);
    expect(setGlassKind(MAP, 'D', 'panel')).toBe(MAP);                                   // not glass: not here
  });

  it('r2: included glass is not called "kept"', () => {
    setGlassFlag(true);
    const g = by(MAP, 'G');
    expect([kindKey(g), kindKey({ ...g, quote: true }), kindKey(by(MAP, 'D'))]).toEqual(['kind.glass', 'glass.kindIncluded', 'kind.door']);
    expect((en as { kind: { glass: string } }).kind.glass).toBe('Glass (not painted)');   // T-111 r2 owner's eye: "kept" said nothing
    expect((en as unknown as { glass: { kindIncluded: string } }).glass.kindIncluded).toBe('Glass (included)');
    expect((he as unknown as { glass: { kindIncluded: string } }).glass.kindIncluded).not.toContain('נשארת');
    setGlassFlag(false);
    expect(kindKey({ ...g, quote: true })).toBe('kind.glass');                             // flag off: as before
  });

  it('r2: the render request asks for included glass to be painted only with the flag on', async () => {
    const bodies: Record<string, unknown>[] = [];
    const http: CloudHttp = async (_url, init) => {
      bodies.push(JSON.parse(String(init?.body)));
      return { ok: true, status: 202, json: async () => ({ job_id: 'j' }) } as never;
    };
    const c = createCloudClient({ http, root: '/r', token: async () => 'fake:x', lang: () => 'en' });
    await c.render('p', 'q', '#112233');
    setGlassFlag(true);
    await c.render('p', 'q2', '#112233', 3);
    expect(bodies).toEqual([
      { photo_id: 'p', request_id: 'q', color: '#112233' },
      { photo_id: 'p', request_id: 'q2', color: '#112233', map_version: 3, paint_included_glass: true },
    ]);
  });

  it('T-023 join: the align-fronts request carries the glass option like the render request', async () => {
    const bodies: Record<string, unknown>[] = [];
    const urls: string[] = [];
    const http: CloudHttp = async (url, init) => {
      urls.push(String(url));
      bodies.push(JSON.parse(String(init?.body)));
      return { ok: true, status: 202, json: async () => ({ job_id: 'j' }) } as never;
    };
    const c = createCloudClient({ http, root: '/r', token: async () => 'fake:x', lang: () => 'en' });
    setGlassFlag(false);
    await c.straighten('p', 'q', '#112233', 3);
    setGlassFlag(true);
    await c.straighten('p', 'q2', '#112233', 3);
    expect(urls.every((u) => u.endsWith('/jobs/straighten'))).toBe(true);
    expect(bodies).toEqual([
      { photo_id: 'p', request_id: 'q', color: '#112233', map_version: 3 },
      { photo_id: 'p', request_id: 'q2', color: '#112233', map_version: 3, paint_included_glass: true },
    ]);
  });

  it('r3 engine contract: glass painted with quote true or quote false + paint_only; not with no quote or not_replaced', () => {
    const g = by(MAP, 'G');
    const po: Front = { ...g, quote: false, not_quoted: 'paint_only' }, nr: Front = { ...g, quote: false, not_quoted: 'not_replaced' };
    expect([glassPainted(po), paintsFront(po)]).toEqual([false, false]);                    // flag off: as before
    expect(quoteClass(po)).toBe('notReplaced');
    setGlassFlag(true);
    expect([po, nr, g, { ...g, quote: true }].map(glassPainted)).toEqual([true, false, false, true]);
    expect([po, nr, g, { ...g, quote: true }].map(paintsFront)).toEqual([true, false, false, true]);
    expect([po, nr].map(quoteClass)).toEqual(['paintOnly', 'notReplaced']);
    expect([inQuote(po), inQuote(nr)]).toEqual([false, false]);
    expect(kindKey(po)).toBe('glass.kindPaintOnly');                                         // r4: paint only, not "included"
    const m: MapSpec = { lines: LINES, fronts: [by(MAP, 'D'), { ...po, sides: ['T', 'D', 'B', 'C'] }] };
    expect(classes(m)).toEqual({ D: 'quoted', G: 'paintOnly' });                              // painted, not priced
  });

  it('r4: paint-only glass is named "Glass (paint only)" (kind name, canvas label, inspector title), flag on only', () => {
    const g = by(MAP, 'G');
    const po: Front = { ...g, quote: false, not_quoted: 'paint_only' };
    expect(kindKey(po)).toBe('kind.glass');                                                  // flag off: as before
    setGlassFlag(true);
    expect([kindKey(po), kindKey({ ...g, quote: true }), kindKey({ ...g, quote: false, not_quoted: 'not_replaced' }), kindKey(g)])
      .toEqual(['glass.kindPaintOnly', 'glass.kindIncluded', 'kind.glass', 'kind.glass']);
    expect(kindKey({ ...K, quote: false, not_quoted: 'paint_only' })).toBe('glass.kindPaintOnly');   // kind-glass too
    const name = (m: object) => (m as { glass: { kindPaintOnly: string } }).glass.kindPaintOnly;
    expect([name(he), name(en)]).toEqual(['זכוכית (צביעה בלבד)', 'Glass (paint only)']);
  });

  it('r3: migration keeps a valid class on glass with quote false (same as the server), drops it elsewhere on glass', () => {
    const fr = (x: Partial<Front>): Front => ({ id: 'G', type: 'glass', kind: 'door', sides: ['T', 'C', 'B', 'L'], ...x });
    const keep: MapSpec = { lines: LINES, fronts: [fr({ quote: false, not_quoted: 'paint_only' }), fr({ id: 'N', quote: false, not_quoted: 'not_replaced' })] };
    expect(migrateMap(keep).map).toBe(keep);
    const drop: MapSpec = { lines: LINES, fronts: [fr({ not_quoted: 'paint_only' }), fr({ id: 'Q', quote: true, not_quoted: 'paint_only' }), fr({ id: 'F', quote: false })] };
    const r = migrateMap(drop);
    expect(r.changed).toEqual(['G', 'Q']);
    expect(r.map.fronts.map((f) => f.not_quoted)).toEqual([undefined, undefined, undefined]);   // no class added to glass
  });

  it('r3: engine suggestions (suggest_glass {id, glass, score, why}) read and put on the map as hints only', () => {
    const raw = [
      { id: 'D', glass: true, score: 1, why: { inner_edge_sides: 4, side_ratio: { left: 14.8 } } },
      { id: 'G', glass: true, score: 0.8, why: {} },
      { id: 'X', glass: true, score: 0.7 },
      { id: 'H', glass: false, score: 0.1, why: { texture_ratio: 0.9 } },
      { id: 'bad', glass: 'yes', score: 1 }, { glass: true, score: 1 }, null,
    ];
    const list = readGlassSuggestions(raw);
    expect(list.map((x) => x.id)).toEqual(['D', 'G', 'X', 'H']);
    expect(readGlassSuggestions({ D: true })).toEqual([]);
    const m = withGlassSuggestions(MAP, list);
    expect(by(m, 'D').glass_hint).toEqual({ glass: true, score: 1, why: { inner_edge_sides: 4, side_ratio: { left: 14.8 } } });
    expect(by(m, 'H').glass_hint).toEqual({ glass: false, score: 0.1, why: { texture_ratio: 0.9 } });
    // never applied: type, kind and quote unchanged on every front
    expect(m.fronts.map((f) => [f.id, f.type, f.kind, f.quote])).toEqual(MAP.fronts.map((f) => [f.id, f.type, f.kind, f.quote]));
    expect(parseMap(JSON.parse(JSON.stringify(m))).ok).toBe(true);
    setGlassFlag(true);
    expect(glassHints(m)).toEqual(['D']);                // G is glass already; H: the engine says not glass
    expect(withGlassSuggestions(MAP, [])).toBe(MAP);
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
    expect(props.glass_hint?.type).toBe('object');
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
    for (const bad of ['yes', true, { score: 1 }, { glass: true }, { glass: true, score: 2 }, { glass: 'y', score: 1 }])
      expect(parseMap({ lines: LINES, fronts: [{ ...by(MAP, 'H'), glass_hint: bad }] }).ok, JSON.stringify(bad)).toBe(false);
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
    expect(Object.keys(g(en)).sort()).toEqual([...keys, 'kindIncluded', 'kindPaintOnly', 'hintTag'].sort());
    // owner-eye r3: exact wording
    expect([g(he).include, g(en).include]).toEqual(['לצבוע ולתמחר', 'Paint and quote']);
    expect([g(he).isIncluded, g(en).isIncluded]).toEqual(['בהצעת המחיר', 'In the quote']);
    expect([g(he).isOut, g(en).isOut]).toEqual(['לא נצבעת, לא בהצעת המחיר', 'Not painted, not in the quote']);
    expect([g(he).hintTag, g(en).hintTag]).toEqual(['זכוכית?', 'glass?']);
    expect([g(he).hintsTitle, g(en).hintsTitle]).toEqual(['אולי זכוכית ({{n}})', 'Maybe glass ({{n}})']);
    expect([g(he).hint, g(en).hint]).toEqual(['חזית {{id}} – אולי זכוכית', 'Front {{id}} – maybe glass']);
    expect([g(he).accept, g(en).accept]).toEqual(['לסמן כזכוכית', 'Mark as glass']);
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
    expect(by(s.getState().map!, 'H')).toMatchObject({ type: 'glass', kind: 'door', glass_hint: { glass: true } });
    expect(s.getState().selectedFront).toBe('H');
    expect(s.getState().past.length).toBe(past + 1);
    await whenSaved(s);
    expect(logged.at(-1)).toMatchObject({ op: 'type', detail: { glass: true, hint: true } });
    s.getState().acceptGlassHint('H');                                    // already glass: nothing
    expect(s.getState().past.length).toBe(past + 1);
    s.getState().undo();
    expect(by(s.getState().map!, 'H').type).toBe('front');
  });

  it('r2: the Glass kind button on a panel keeps the panel (flag on); flag off unchanged', async () => {
    const panelMap: MapSpec = { lines: LINES, fronts: [{ id: 'P', type: 'panel', kind: 'panel', sides: ['T', 'C', 'B', 'L'] }] };
    setGlassFlag(true);
    const a = await opened(panelMap);
    a.s.getState().selectFront('P');
    a.s.getState().setKind('glass');
    expect(by(a.s.getState().map!, 'P')).toMatchObject({ type: 'glass', kind: 'panel' });
    a.s.getState().setGlass(false);
    expect(by(a.s.getState().map!, 'P')).toMatchObject({ type: 'panel', kind: 'panel' });
    setGlassFlag(false);
    const b = await opened(panelMap);
    b.s.getState().selectFront('P');
    b.s.getState().setKind('glass');
    expect(by(b.s.getState().map!, 'P')).toMatchObject({ type: 'glass', kind: 'door' });   // today's kind change
  });

  it('r3: Door / Drawer / Panel on a selected glass front change its kind only (flag on), one undo step', async () => {
    setGlassFlag(true);
    const { s } = await opened(setGlassInclude(MAP, 'G', true));
    s.getState().selectFront('G');
    const past = s.getState().past.length;
    s.getState().setKind('drawer');
    expect(by(s.getState().map!, 'G')).toMatchObject({ type: 'glass', kind: 'drawer', quote: true });
    expect(s.getState().past.length).toBe(past + 1);
    s.getState().setKind('opening');                                                     // other kinds: as before
    expect(by(s.getState().map!, 'G').type).toBe('opening');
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
