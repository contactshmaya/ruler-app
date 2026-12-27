// Elevation (b): openings, hinges and handles on a drawn (synthetic) kitchen, the mockup's layout. Rule values come
// from schema/hinge-rules.json.
import { describe, expect, it } from 'vitest';
import rules from '../../../schema/hinge-rules.json';
import { parseMap, type Front, type MapSpec } from './schema';
import {
  applyGuesses, confirmOpening, cupsOf, defaultHinges, frontSizeMm, guessOpening, handleForAll, handleOf, handlesNotSet,
  hingeCount, HINGE_RULES, inferRows, nextToConfirm, openingSymbols, readingOrder, sameForSimilar, setCup, setHandle, setHinges,
  firstRowWidth, labelRows, setOpening, sidewaysInchRow, similarFronts, sizeLabelFit, stampSetBy, toConfirm, type Opening,
} from './openings';
import { setFrontKind } from './ops';
import { createEditorStore } from './store';
import type { Api } from './api';

// wall row W1–W4 (200 × 300 px), base row: B1 door, B2 / B3 drawers stacked, B4 door (photo px)
const V = (x: number): [[number, number], [number, number]] => [[x, 0], [x, 1000]];
const H = (y: number): [[number, number], [number, number]] => [[0, y], [1000, y]];
export const KITCHEN: MapSpec = {
  lines: { T0: H(100), T1: H(400), T2: H(600), T3: H(720), T4: H(900),
    X1: V(100), X3: V(300), X5: V(500), X7: V(700), X9: V(900), XA: V(366), XB: V(633) },
  fronts: [
    { id: 'W1', type: 'front', kind: 'door', group: 'U', sides: ['T0', 'X3', 'T1', 'X1'] },
    { id: 'W2', type: 'front', kind: 'door', group: 'U', sides: ['T0', 'X5', 'T1', 'X3'] },
    { id: 'W3', type: 'front', kind: 'door', group: 'U', sides: ['T0', 'X7', 'T1', 'X5'] },
    { id: 'W4', type: 'front', kind: 'door', group: 'U', sides: ['T0', 'X9', 'T1', 'X7'] },
    { id: 'B1', type: 'front', kind: 'door', group: 'B', sides: ['T2', 'XA', 'T4', 'X1'] },
    { id: 'B2', type: 'front', kind: 'drawer', group: 'B', sides: ['T2', 'XB', 'T3', 'XA'] },
    { id: 'B3', type: 'front', kind: 'drawer', group: 'B', sides: ['T3', 'XB', 'T4', 'XA'] },
    { id: 'B4', type: 'front', kind: 'door', group: 'B', sides: ['T2', 'X9', 'T4', 'XB'] },
  ],
};
const ops = (m: MapSpec) => Object.fromEntries(m.fronts.map((f) => [f.id, f.opening]));
const GUESS = { W1: 'hinge_left', W2: 'hinge_right', W3: 'hinge_left', W4: 'hinge_right', B1: 'hinge_left', B2: 'drawer', B3: 'drawer', B4: 'hinge_right' };

describe('the guess (design §1.4)', () => {
  it('pairs open outwards, end doors hinge on the end, drawers are drawers – all marked guess', () => {
    const m = applyGuesses(KITCHEN);
    expect(ops(m)).toEqual(GUESS);
    expect(m.fronts.every((f) => f.opening_src === 'guess')).toBe(true);
    expect(parseMap(m).ok).toBe(true);
  });

  it('works without groups too (the fake engine map): the wall row is what stands above the floor parts', () => {
    const m = applyGuesses({ ...KITCHEN, fronts: KITCHEN.fronts.map(({ group: _g, ...f }) => f) });
    expect(ops(m)).toEqual(GUESS);
  });

  it('lift-up for a wide wall door; a fixed false front under the sink; no opening on glass, panels, appliances', () => {
    const m: MapSpec = {
      ...KITCHEN,
      lines: { ...KITCHEN.lines, T9: H(60), XW: V(940) },
      fronts: [
        ...KITCHEN.fronts.filter((f) => f.id !== 'B1' && f.id !== 'W4'),
        { id: 'L1', type: 'front', kind: 'door', group: 'U', sides: ['T0', 'X9', 'T1', 'X7'] },
        { id: 'S1', type: 'front', kind: 'door', group: 'B', sink: true, sides: ['T2', 'XA', 'T3', 'X1'] },
        { id: 'G1', type: 'glass', kind: 'door', group: 'U', sides: ['T9', 'XW', 'T0', 'X1'] },
        { id: 'A1', type: 'appliance', group: 'B', sides: ['T3', 'XA', 'T4', 'X1'] },
      ],
    };
    m.lines.X9 = V(900);
    const wide: MapSpec = { ...m, fronts: m.fronts.map((f) => (f.id === 'L1' ? { ...f, sides: ['T9', 'XW', 'T0', 'X5'] } : f)) };
    const g = applyGuesses(wide);
    const by = (id: string) => g.fronts.find((f) => f.id === id)!;
    expect(by('L1').opening).toBe('lift_up');
    expect(by('S1').opening).toBe('fixed');
    expect(by('G1').opening).toBeUndefined();
    expect(by('A1').opening).toBeUndefined();
  });

  it('never overwrites what the carpenter set; a guess follows a change of kind', () => {
    let m = setOpening(applyGuesses(KITCHEN), 'W1', 'hinge_right');
    m = applyGuesses(setFrontKind(m, 'W2', 'drawer'));
    expect(m.fronts.find((f) => f.id === 'W1')).toMatchObject({ opening: 'hinge_right', opening_src: 'set' });
    expect(m.fronts.find((f) => f.id === 'W2')).toMatchObject({ opening: 'drawer', opening_src: 'guess' });
    const app = applyGuesses(setFrontKind(m, 'W1', 'appliance'));        // not a door any more: every opening field goes
    const w1 = app.fronts.find((f) => f.id === 'W1')!;
    expect([w1.opening, w1.opening_src, w1.handle]).toEqual([undefined, undefined, undefined]);
    expect(applyGuesses(app)).toBe(app);                                  // nothing to do: the same object
  });
});

describe('hinges, cups and handles (rule file)', () => {
  it('reads every value from schema/hinge-rules.json (Yuval changes data, not code)', () => {
    expect(rules.status).toBe('provisional');
    expect(rules.us.status).toMatch(/provisional/);
    expect(HINGE_RULES.cupTopMm).toBe(rules.cup_top_mm);
    expect(HINGE_RULES.byHeight.map((r) => r.hinges)).toEqual(rules.hinges_by_height.map((r) => r.hinges));
  });

  it('hinge count by height; unknown height (no scale) uses the rule file\'s value', () => {
    expect([defaultHinges(720), defaultHinges(900), defaultHinges(1000), defaultHinges(1700), defaultHinges(2100), defaultHinges(2500)])
      .toEqual([2, 2, 3, 4, 5, 6]);
    expect(defaultHinges(null)).toBe(rules.hinges_unknown_height);
  });

  it('cups: cup 1 from the top, the rest from the bottom, middle ones spaced evenly; unknown without a size', () => {
    const f = { ...KITCHEN.fronts[0]!, opening: 'hinge_left' as const };
    expect(cupsOf(f, { w: 600, h: 1000 }, 3)).toEqual([{ edge: 'top', mm: 100 }, { edge: 'bottom', mm: 500 }, { edge: 'bottom', mm: 100 }]);
    expect(cupsOf(f, { w: null, h: null }, 3)[1]).toEqual({ edge: 'bottom', mm: null });
    const lift = { ...f, opening: 'lift_up' as const };
    expect(cupsOf(lift, { w: 900, h: 300 }, 2)).toEqual([{ edge: 'left', mm: 100 }, { edge: 'right', mm: 100 }]);
  });

  it('− / + writes the count and the cups when the size is known; a typed cup; all stay valid for the schema', () => {
    let m = applyGuesses(KITCHEN);
    m = setHinges(m, 'B1', 3, { w: 600, h: 1000 });
    const b1 = m.fronts.find((f) => f.id === 'B1')!;
    expect([b1.hinges, b1.hinge_cups?.length, b1.opening_src]).toEqual([3, 3, 'set']);
    m = setCup(m, 'B1', 0, 80, { w: 600, h: 1000 });
    expect(m.fronts.find((f) => f.id === 'B1')!.hinge_cups![0]).toEqual({ edge: 'top', mm: 80 });
    expect(setHinges(m, 'B1', 99, { w: 600, h: 1000 }).fronts.find((f) => f.id === 'B1')!.hinges).toBe(rules.max_hinges);
    const noSize = setHinges(applyGuesses(KITCHEN), 'B1', 3, { w: null, h: null }).fronts.find((f) => f.id === 'B1')!;
    expect([noSize.hinges, noSize.hinge_cups]).toEqual([3, undefined]);   // cups wait for the size (scale)
    const three = setHinges(applyGuesses(KITCHEN), 'B1', 3, { w: null, h: null });   // the middle cup needs the size
    expect(setCup(three, 'B1', 0, 80, { w: null, h: null }).fronts.find((f) => f.id === 'B1')!.hinge_cups).toBeUndefined();
    // two hinges: both cups are known without a size (from top / from bottom)
    expect(setCup(applyGuesses(KITCHEN), 'B1', 0, 80, { w: null, h: null }).fronts.find((f) => f.id === 'B1')!.hinge_cups)
      .toEqual([{ edge: 'top', mm: 80 }, { edge: 'bottom', mm: 100 }]);
    expect(parseMap(m).ok).toBe(true);
    // a drawer has no hinges: switching to it drops them
    const d = setOpening(m, 'B1', 'drawer').fronts.find((f) => f.id === 'B1')!;
    expect([d.hinges, d.hinge_cups]).toEqual([undefined, undefined]);
  });

  it('handles: none is guessed (owner 12-18); the kitchen default, the front\'s own', () => {
    const m = applyGuesses(KITCHEN);
    const by = (mm: MapSpec, id: string) => handleOf(mm, mm.fronts.find((f) => f.id === id)!);
    expect([by(m, 'W1'), by(m, 'B1'), by(m, 'B2')]).toEqual([null, null, null]);
    expect(m.fronts.some((f) => f.handle !== undefined)).toBe(false);
    expect(openingSymbols(m, m.fronts.find((f) => f.id === 'B1')!).some((s) => ['bar', 'knob', 'profile', 'push'].includes(s.k))).toBe(false);
    // the carpenter picks a bar: it sits where the rule file says for its kind and row
    const bar = setHandle(m, 'W1', { type: 'bar' }).fronts.find((f) => f.id === 'W1')!;
    expect(bar.handle).toEqual({ type: 'bar', place: rules.handle_places.wall_door });
    const k = { ...m, handle_default: { type: 'knob' as const, place: 'middle' as const } };
    expect(by(k, 'B1')).toEqual({ type: 'knob', place: 'middle' });
    expect(by(k, 'B2')).toEqual({ type: 'knob', place: 'center' });
    const own = setHandle(m, 'B1', { type: 'profile' });
    expect(own.fronts.find((f) => f.id === 'B1')).toMatchObject({ handle: { type: 'profile' }, opening_src: 'set' });
    expect(parseMap(own).ok).toBe(true);
  });
});

describe('Same for N similar, confirm and the walk', () => {
  it('similar = same kind, row and size; copying "hinges right" from W2 mirrors pair partners', () => {
    const m = applyGuesses(KITCHEN);
    expect(similarFronts(m, 'W2').sort()).toEqual(['W1', 'W3', 'W4']);
    expect(similarFronts(m, 'B1')).toEqual(['B4']);
    const withHandle = setHandle(setOpening(m, 'W2', 'hinge_right'), 'W2', { type: 'knob' });
    const r = sameForSimilar(withHandle, 'W2');
    expect(r.ids.sort()).toEqual(['W1', 'W3', 'W4']);
    const o = ops(r.map);
    expect([o.W1, o.W2, o.W3, o.W4]).toEqual(['hinge_left', 'hinge_right', 'hinge_left', 'hinge_right']);
    expect(r.map.fronts.filter((f) => f.id.startsWith('W')).every((f) => f.opening_src === 'set' && (f.handle as { type: string }).type === 'knob')).toBe(true);
    expect(parseMap(r.map).ok).toBe(true);
  });

  it('reading order: wall row first, left to right, in both languages; confirm marks set and the next one comes', () => {
    let m = applyGuesses(KITCHEN);
    expect(readingOrder(m)).toEqual(['W1', 'W2', 'W3', 'W4', 'B1', 'B2', 'B3', 'B4']);
    expect(toConfirm(m)).toHaveLength(8);
    m = confirmOpening(m, 'W1');
    expect(nextToConfirm(m, 'W1')).toBe('W2');
    for (const id of readingOrder(m)) m = confirmOpening(m, id);
    expect(toConfirm(m)).toEqual([]);
    expect(nextToConfirm(m, 'B4')).toBeNull();
  });

  it('planned drop-down cannot be set yet', () => {
    const m = applyGuesses(KITCHEN);
    expect(setOpening(m, 'W1', 'drop_down' as Opening)).toBe(m);
  });
});

describe('canvas symbols (photo px, drawing only in ui/)', () => {
  it('apex on the hinge side, cups by the hinge edge, a "?" while guessed', () => {
    const m = applyGuesses(KITCHEN);
    const s = openingSymbols(m, m.fronts.find((f) => f.id === 'W1')!);   // hinge_left: x 100–300, y 100–400
    const apex = s.find((x) => x.k === 'apex') as { pts: [number, number][] };
    expect(apex.pts[1]).toEqual([100, 250]);                            // the apex = middle of the left (hinge) edge
    const cups = s.filter((x) => x.k === 'cup') as { at: [number, number] }[];
    expect(cups).toHaveLength(2);
    expect(cups.every((c) => c.at[0] < 120)).toBe(true);
    expect(s.some((x) => x.k === 'guess')).toBe(true);
    const set = confirmOpening(m, 'W1');
    expect(openingSymbols(set, set.fronts.find((f) => f.id === 'W1')!).some((x) => x.k === 'guess')).toBe(false);
  });

  it('size from the scale is snapped (the estimate shown) and drives the default hinge count', () => {
    const f = KITCHEN.fronts.find((x) => x.id === 'B1')!;
    const s = frontSizeMm(KITCHEN, f, 3);                                // 266 × 300 px at 3 mm / px ≈ 798 × 900
    expect(s).toEqual({ w: 797, h: 897 });
    expect(hingeCount({ ...f, opening: 'hinge_left' }, s)).toBe(2);
    expect(frontSizeMm(KITCHEN, f, null)).toEqual({ w: null, h: null });
  });
});

describe('schema checks on both sides (same rules as server/cloud/mapdoc.py)', () => {
  const base = applyGuesses(KITCHEN);
  const bad = (patch: Record<string, unknown>, id = 'W1') => parseMap({ ...base, fronts: base.fronts.map((f) => (f.id === id ? { ...f, ...patch } : f)) });
  it('refuses wrong combinations', () => {
    expect(bad({ type: 'appliance' })).toEqual({ ok: false, errors: ['OPENING_KIND:W1'] });
    expect(bad({ opening: 'drawer', hinges: 2 })).toEqual({ ok: false, errors: ['HINGES_OPENING:W1'] });
    expect(bad({ hinges: 2, hinge_cups: [{ edge: 'top', mm: 100 }] })).toEqual({ ok: false, errors: ['HINGE_CUPS_COUNT:W1'] });
    expect(bad({ hinges: 7 }).ok).toBe(false);
    expect(bad({ hinges: 2.5 }).ok).toBe(false);
    expect(bad({ opening: 'sideways' }).ok).toBe(false);
    expect(bad({ handle: { type: 'bar', place: 'left' } }).ok).toBe(false);
    expect(parseMap({ ...base, handle_default: { type: 'knob' } }).ok).toBe(true);
  });
});

describe('front codes (F17): the PDF\'s W / B naming on every screen', () => {
  it('rowCodes mirrors the engine: wall row W, base B, numbered left to right then top down', async () => {
    const { rowCodes } = await import('./quoteFlow');
    expect(Object.fromEntries(rowCodes(KITCHEN))).toEqual({ W1: 'W1', W2: 'W2', W3: 'W3', W4: 'W4', B1: 'B1', B2: 'B2', B3: 'B3', B4: 'B4' });
  });
});

describe('unset handles and who set it (D-159)', () => {
  it('no handle is guessed: every door and drawer counts as "not set"; None counts as set; fixed needs none', () => {
    const m = applyGuesses(KITCHEN);
    expect(handlesNotSet(m)).toEqual(['W1', 'W2', 'W3', 'W4', 'B1', 'B2', 'B3', 'B4']);
    const none = setHandle(m, 'W1', { type: 'none' });
    const fixed = setOpening(none, 'B1', 'fixed');
    expect(handlesNotSet(fixed)).toEqual(['W2', 'W3', 'W4', 'B2', 'B3', 'B4']);
    expect(openingSymbols(m, m.fronts.find((f) => f.id === 'W2')!).some((s) => ['bar', 'knob', 'push', 'profile'].includes(s.k))).toBe(false);
  });

  it('"Use this handle on N fronts" copies the type, places it per front, keeps the guesses unconfirmed', () => {
    const m = setHandle(applyGuesses(KITCHEN), 'W1', { type: 'bar' });
    const r = handleForAll(m, 'W1');
    expect(r.ids).toEqual(['W2', 'W3', 'W4', 'B1', 'B2', 'B3', 'B4']);
    const by = (id: string) => r.map.fronts.find((f) => f.id === id)!;
    expect(by('W3').handle).toEqual({ type: 'bar', place: 'bottom' });   // wall door
    expect(by('B1').handle).toEqual({ type: 'bar', place: 'top' });      // base door
    expect(by('B2').handle).toEqual({ type: 'bar', place: 'center' });   // drawer
    expect(by('W3').opening_src).toBe('guess');
    expect(handlesNotSet(r.map)).toEqual([]);
    expect(handleForAll(r.map, 'W1').ids).toEqual([]);                   // nothing left: no step
    expect(handleForAll(applyGuesses(KITCHEN), 'W1').ids).toEqual([]);   // the source has no handle
  });

  it('set_by: stamped on what the person changed, never on a guess; checked by the schema', () => {
    const g = applyGuesses(KITCHEN);
    expect(stampSetBy(KITCHEN, g, 'measurer')).toBe(g);                 // guesses only: nothing stamped
    const m = stampSetBy(g, setOpening(g, 'W2', 'hinge_left'), 'measurer');
    expect(m.fronts.filter((f) => f.set_by).map((f) => [f.id, f.set_by])).toEqual([['W2', 'measurer']]);
    const h = stampSetBy(m, handleForAll(setHandle(m, 'W2', { type: 'knob' }), 'W2').map, 'carpenter');
    expect(h.fronts.find((f) => f.id === 'B4')!.set_by).toBe('carpenter');   // a handle set on a guessed front
    expect(parseMap(h).ok).toBe(true);
    expect(parseMap({ ...g, fronts: g.fronts.map((f) => (f.id === 'W1' ? { ...f, set_by: 'boss' } : f)) }).ok).toBe(false);
  });
});

describe('editor store: the Openings tab (D-159)', () => {
  const api = {
    kitchens: async () => [{ id: 'k', maps: ['hand'], edits: [] }], getMap: async () => KITCHEN, saveMap: async () => {},
    log: async () => {}, history: async () => [], getSet: async () => { throw new Error('none'); },
  } as unknown as Api;

  it('first open guesses in one undo step; taps, bulk, confirm · next and undo', async () => {
    const st = createEditorStore(api);
    await st.getState().loadKitchens();
    await st.getState().open('k', 'hand');
    st.getState().startOpenings('measurer', false);                       // D-159 gate: not signed – nothing happens
    expect(st.getState().map!.fronts.some((f) => f.opening)).toBe(false);
    st.getState().selectFront('W1');
    st.getState().setOpening('hinge_right');
    st.getState().confirmNext();
    expect(st.getState().map!.fronts.some((f) => f.opening)).toBe(false);
    expect(st.getState().past).toHaveLength(0);
    st.getState().startOpenings('measurer', true);
    expect(ops(st.getState().map!)).toEqual(GUESS);
    expect(st.getState().selectedFront).toBe('W1');
    expect(st.getState().past).toHaveLength(1);
    st.getState().selectFront('W2');
    st.getState().setOpening('hinge_right');
    expect(st.getState().map!.fronts.find((f) => f.id === 'W2')!.set_by).toBe('measurer');
    expect(st.getState().map!.fronts.find((f) => f.id === 'W1')!.set_by).toBeUndefined();
    st.getState().sameForSimilar(null);
    expect(st.getState().bulkSet?.sort()).toEqual(['W1', 'W3', 'W4']);
    st.getState().undo();                                                   // the bulk step only
    expect(st.getState().map!.fronts.find((f) => f.id === 'W1')!.opening_src).toBe('guess');
    expect(st.getState().map!.fronts.find((f) => f.id === 'W2')!.opening_src).toBe('set');
    st.getState().confirmNext();
    expect(st.getState().selectedFront).toBe('W3');
    st.getState().setHandle({ type: 'knob' });                             // W3
    const before = st.getState().past.length;
    st.getState().handleForAll();
    expect(st.getState().past.length).toBe(before + 1);                    // one undo step
    expect(st.getState().bulkSet).toHaveLength(7);
    st.getState().selectFront('W4');
    st.getState().setKind('drawer');                                       // a shape edit: the guess follows
    expect(st.getState().map!.fronts.find((f) => f.id === 'W4')!.opening).toBe('drawer');
  });
});

describe('Openings mode shows the measure sheet\'s sizes', () => {
  it('photoSizes: the typed front exact, the others snapped – the same numbers as jobFronts', async () => {
    const { photoSizes, jobFronts } = await import('./quoteFlow');
    const sc = { frontId: 'W1', widthMm: 600 };
    const sizes = photoSizes('p1', KITCHEN, sc);
    expect(sizes.get('W1')!.w).toBe(600);                                 // typed width stays exact (D-111)
    const jf = jobFronts([{ photo: 'p1', map: KITCHEN, w: 0, h: 0 }], { p1: sc });
    for (const f of jf.fronts) expect(sizes.get(f.id)).toEqual({ w: f.snapWidthMm, h: f.snapHeightMm });
  });
});

describe('shared rule cases (schema/rules.cases.json, the server runs the same on cloud/*.py)', () => {
  it('snap, hinges, cups and handles give the same answers as the engine', async () => {
    const cases = (await import('../../../schema/rules.cases.json')).default;
    const { snapMm, snapSizes } = await import('./sizes');
    for (const c of cases.snap) expect(snapMm(c.raw, c.axis as 'w' | 'h')).toEqual({ mm: c.mm, std: c.std });
    const got = snapSizes(cases.snap_sizes.fronts);
    for (const [k, e] of Object.entries(cases.snap_sizes.expect)) expect({ w: got.get(k)!.w, h: got.get(k)!.h }).toEqual(e);
    for (const c of cases.hinges) expect(defaultHinges(c.edge_mm)).toBe(c.n);
    const { formatDay } = await import('./dates');                       // F16: one date format, app and PDF
    for (const c of cases.dates) for (const lang of ['en', 'he'] as const) expect(formatDay(new Date(`${c.iso}T12:00:00Z`), lang, 'UTC')).toBe(c[lang]);
    for (const c of cases.cups) {
      const f = { id: 'X', sides: ['a', 'b', 'c', 'd'], ...c.front } as unknown as Front;
      expect(cupsOf(f, { w: c.w, h: c.h }).map((x) => [x.edge, x.mm])).toEqual(c.cups);
    }
    for (const c of cases.handles) {
      const f = { id: 'X', sides: ['a', 'b', 'c', 'd'], ...c.front } as unknown as Front;
      const map = { lines: {}, fronts: [f], ...(c.kitchen ? { handle_default: c.kitchen } : {}) } as unknown as MapSpec;
      expect(handleOf(map, f, c.row as 'W' | 'B')).toEqual(c.handle);
    }
    const { frontCodes, labelOrder } = await import('./quoteFlow');
    const byOrder = (a: string, b: string) => { const x = labelOrder(a), y = labelOrder(b); return x[0] - y[0] || x[1] - y[1]; };
    expect(['B4', 'W10', 'B3', 'W2', 'T1', 'G1', 'P1'].sort(byOrder)).toEqual(['W2', 'W10', 'T1', 'B3', 'B4', 'P1', 'G1']);   // F20                  // F17 / F19 / F20: the engine's front codes
    for (const c of cases.codes) {
      const walls = c.walls as unknown as { boxes: Record<string, [number, number, number, number]> }[];
      const cc = c as { row_override?: 'W' | 'B'; guessed?: boolean };
      expect(Object.fromEntries(frontCodes(walls, c.fronts as unknown as Record<string, { kind?: string }>, c.infer, cc.row_override)), c.$comment).toEqual(c.expect);
      if (c.infer) {   // T-009d: the row read with no floor cue is marked guessed (all its fronts), the same in Python
        const kinds = c.fronts as unknown as Record<string, { kind?: string }>;
        const g = inferRows(walls.flatMap((w) => Object.entries(w.boxes)), (k) => kinds[k]?.kind, cc.row_override).guessed;
        expect(typeof cc.guessed, c.$comment).toBe('boolean');
        expect(g.size > 0, c.$comment).toBe(cc.guessed);
        if (cc.guessed) expect([...g].sort(), c.$comment).toEqual(Object.keys(kinds).filter((k) => kinds[k]!.kind !== 'plinth').sort());
      }
    }
  });

  // Vera: the old 3.0 test built a number 3 and always passed. In JS, JSON text "3.0" and "3" give the same number, so
  // this side can only check that the text form is read as 3 hinges and that a real fraction is refused; the engine's
  // own "3.0" (a float in Python) is tested in server/tests/test_map_openings.py.
  it('JSON text with "hinges": 3.0 is read as 3 hinges; 3.5 is refused', () => {
    const text = JSON.stringify(applyGuesses(KITCHEN)).replace('"opening":"hinge_left","opening_src":"guess"', '"opening":"hinge_left","opening_src":"guess","hinges":3.0');
    expect(text).toContain('"hinges":3.0');
    const r = parseMap(JSON.parse(text));
    expect(r.ok).toBe(true);
    if (r.ok) expect(hingeCount(r.map.fronts.find((f) => f.id === 'W1')!, { w: 600, h: 760 })).toBe(3);
    expect(parseMap(JSON.parse(text.replace('"hinges":3.0', '"hinges":3.5'))).ok).toBe(false);
  });
});

describe('T-045: size labels on the Openings drawing', () => {
  it('one line when it fits, at most the label size', () => {
    expect(sizeLabelFit('≈ 600 × 760', { w: 200, h: 100 }, 12, 4, false)).toEqual({ lines: ['≈ 600 × 760'], size: 12 });
  });
  it('a longer inch size shrinks first, then goes on two lines (width over height), never under the floor', () => {
    const long = '≈ 23 3/4″ × 30 3/8″';
    const shrunk = sizeLabelFit(long, { w: 100, h: 100 }, 12, 4, false)!;
    expect(shrunk.lines).toEqual([long]);
    expect(shrunk.size).toBeLessThan(12);
    expect(shrunk.size).toBeGreaterThanOrEqual(4);
    const two = sizeLabelFit(long, { w: 60, h: 100 }, 12, 6, false)!;
    expect(two.lines).toEqual(['≈ 23 3/4″', '× 30 3/8″']);
    expect(two.size).toBeGreaterThanOrEqual(6);
  });
  it('same-width fronts: «24″» and «23 3/4″» both get a size (no size vanishes by its text length)', () => {
    const room = { w: 90, h: 60 };
    expect(sizeLabelFit('≈ 24″ × 30 3/8″', room, 12, 6, false)).not.toBeNull();
    expect(sizeLabelFit('≈ 23 3/4″ × 30 3/8″', room, 12, 6, false)).not.toBeNull();
  });
  it('a tiny front shows none, unless it is the selected one', () => {
    expect(sizeLabelFit('≈ 600 × 760', { w: 10, h: 5 }, 12, 6, false)).toBeNull();
    const sel = sizeLabelFit('≈ 600 × 760', { w: 10, h: 5 }, 12, 6, true)!;
    expect(sel.lines).toEqual(['≈ 600', '× 760']);
    expect(sel.size).toBe(6);
  });
  it('an inch size from sizeText (no-break spaces around ×) also goes on two lines (Vera nit a)', () => {
    const nb = '≈ 23 3/4″ × 30 3/8″';
    const two = sizeLabelFit(nb, { w: 60, h: 100 }, 12, 6, false)!;
    expect(two.lines).toEqual(['≈ 23 3/4″', '× 30 3/8″']);
  });
});

describe('labelRows (T-050, one size per row on the Openings drawing)', () => {
  it('puts the wall doors in one row and the base doors with their stacked drawers in another', () => {
    const rows = labelRows([
      { id: 'B2', y0: 600, y1: 720 }, { id: 'W2', y0: 100, y1: 400 }, { id: 'B1', y0: 600, y1: 900 },
      { id: 'W1', y0: 100, y1: 400 }, { id: 'B3', y0: 720, y1: 900 }, { id: 'B4', y0: 600, y1: 900 },
    ]);
    expect(rows.map((r) => [...r].sort())).toEqual([['W1', 'W2'], ['B1', 'B2', 'B3', 'B4']]);
  });
  it('keeps a front that only touches the row apart; empty in, empty out', () => {
    expect(labelRows([{ id: 'a', y0: 0, y1: 100 }, { id: 'b', y0: 90, y1: 300 }])).toEqual([['a'], ['b']]);
    expect(labelRows([])).toEqual([]);
  });
});

describe('firstRowWidth (T-050 F3b, the sideways phone: the top row fits above the bottom bar)', () => {
  // a wall row 0–30 units high and a base row 50–100, drawing from y −5, 200 units wide
  const items = [{ id: 'W1', y0: 0, y1: 30 }, { id: 'W2', y0: 0, y1: 30 }, { id: 'B1', y0: 50, y1: 100 }, { id: 'D1', y0: 50, y1: 70 }];
  it('caps the width so the first row ends at the room below the drawing\'s top', () => {
    // row bottom 35 units below the top; 140 px of room → 4 px per unit → 800 px wide, capped by a 720 px card
    expect(firstRowWidth(items, -5, 200, 140, 720)).toBe(720);
    // 105 px of room → 3 px per unit → 600 px
    expect(firstRowWidth(items, -5, 200, 105, 720)).toBeCloseTo(600, 6);
  });
  it('uses only the top row, whatever the order of the fronts', () => {
    expect(firstRowWidth([...items].reverse(), -5, 200, 105, 720)).toBeCloseTo(600, 6);
  });
  it('falls back to the card\'s width when nothing can be measured', () => {
    expect(firstRowWidth([], -5, 200, 105, 720)).toBe(720);
    expect(firstRowWidth(items, -5, 200, 0, 720)).toBe(720);
    expect(firstRowWidth(items, -5, 0, 105, 720)).toBe(720);
  });
});

describe('sidewaysInchRow (T-050 F3b, the inch sizes of one row on a sideways phone drawing)', () => {
  const t = '≈ 23 3/4″ × 30 3/8″';                       // 19 characters; at 11 px: 0.6 × 11 = 6.6 px each; tight: 17
  const w1 = '≈ 24″ × 30 3/8″';                          // 15 characters
  it('keeps every text when each fits on one line', () => {
    expect(sidewaysInchRow([{ text: t, roomW: 19 * 6.6 }, { text: w1, roomW: 19 * 6.6 }], 11)).toEqual([t, w1]);
  });
  it('one size needing the tight form puts the whole row in it; the ≈ stays', () => {
    expect(sidewaysInchRow([{ text: w1, roomW: 17 * 6.6 }, { text: t, roomW: 17 * 6.6 }], 11))
      .toEqual(['≈ 24″×30 3/8″', '≈ 23 3/4″×30 3/8″']);
  });
  it('STACK-1: when the tight form still breaks, the tighter one closes the space after the ≈ too (the ≈ stays)', () => {
    expect(sidewaysInchRow([{ text: w1, roomW: 16 * 6.6 }, { text: t, roomW: 16 * 6.6 }], 11))
      .toEqual(['≈24″×30 3/8″', '≈23 3/4″×30 3/8″']);
    // the least tight form that fits wins: 17 characters of room keep the space after the ≈
    expect(sidewaysInchRow([{ text: t, roomW: 17 * 6.6 }], 11)).toEqual(['≈ 23 3/4″×30 3/8″']);
  });
  it('never drops the ≈: when even the tighter form does not fit, the row stays as it is (two lines, as before)', () => {
    expect(sidewaysInchRow([{ text: t, roomW: 15 * 6.6 }, { text: w1, roomW: 15 * 6.6 }], 11)).toEqual([t, w1]);
  });
});
