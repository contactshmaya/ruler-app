// T-149 (D-295): the wall-cabinet underside cover – the mark per cabinet, the strip, the quote line. Synthetic maps only.
import { describe, expect, it } from 'vitest';
import js from '../../../schema/map.schema.json';
import { FACINGS, parseMap, type MapSpec } from './schema';
import { computeQuote, type CoverQuote, type PricingSettings, type QuotedFront, type QuoteResult } from './pricing';
import { frontLabels, jobFronts, rowCodes } from './quoteFlow';
import { deleteFront, joinFronts, splitFront } from './ops';
import {
  addStrip, canMark, coverEntries, coverLines, coverOf, proposedCabinet, setCover, stripPainted, toggleCabinetFront,
  undersideChecks,
} from './underside';

const L = (x0: number, y0: number, x1: number, y1: number): [[number, number], [number, number]] => [[x0, y0], [x1, y1]];
/** Wall run U1–U3 (shared bottom line UB), base run B1–B2 with drawers, a plinth: the rows are clear. */
function kitchen(): MapSpec {
  return {
    lines: {
      UT: L(0, 100, 1000, 100), UB: L(0, 400, 1000, 400), V0: L(100, 0, 100, 1200), V1: L(300, 0, 300, 1200),
      V2: L(500, 0, 500, 1200), V3: L(700, 0, 700, 1200), BT: L(0, 600, 1000, 600), BM: L(0, 700, 1000, 700),
      BB: L(0, 1000, 1000, 1000), KB: L(0, 1080, 1000, 1080),
    },
    fronts: [
      { id: 'U1', kind: 'door', group: 'U', sides: ['UT', 'V1', 'UB', 'V0'] },
      { id: 'U2', kind: 'door', group: 'U', sides: ['UT', 'V2', 'UB', 'V1'] },
      { id: 'U3', kind: 'door', group: 'U', sides: ['UT', 'V3', 'UB', 'V2'] },
      { id: 'B1', kind: 'drawer', group: 'B', sides: ['BT', 'V1', 'BM', 'V0'] },
      { id: 'B2', kind: 'door', group: 'B', sides: ['BM', 'V1', 'BB', 'V0'] },
      { id: 'K1', type: 'plinth', kind: 'plinth', group: 'B', sides: ['BB', 'V3', 'KB', 'V0'] },
    ],
  };
}
function withStrip(m = kitchen()): MapSpec {
  return { ...m, lines: { ...m.lines, US: L(0, 420, 1000, 420) },
    fronts: [...m.fronts, { id: 'UD1', type: 'underside', kind: 'underside', facing: 'under', sides: ['UB', 'V3', 'US', 'V0'] }] };
}

describe('T-149 schema', () => {
  it('facing and underside_covers mirror the JSON Schema', () => {
    expect([...FACINGS]).toEqual(js.properties.fronts.items.properties.facing.enum);
    expect(js.properties.underside_covers.items.required).toEqual(['fronts', 'cover']);
  });
  it('a marked map parses and keeps its marks; an old map is unchanged', () => {
    const m = { ...withStrip(), underside_covers: [{ fronts: ['U1', 'U2', 'U3'], cover: true, depth_mm: 320, strip: 'UD1', extra_work: true }] };
    const r = parseMap(JSON.parse(JSON.stringify(m)));
    expect(r).toEqual({ ok: true, map: m });
    expect(parseMap(kitchen())).toEqual({ ok: true, map: kitchen() });
  });
  it('hard checks: missing ids, depth ≤ 0 or > 3000, facing outside front | side | under', () => {
    const base = withStrip();
    const bad = (c: object) => parseMap({ ...base, underside_covers: [{ fronts: ['U1'], cover: true, ...c }] });
    expect(bad({ fronts: ['U9'] })).toEqual({ ok: false, errors: ['UNDERSIDE_FRONT:0:U9'] });
    expect(bad({ strip: 'UD9' })).toEqual({ ok: false, errors: ['UNDERSIDE_STRIP:0:UD9'] });
    for (const d of [0, -1, 3001]) expect(bad({ depth_mm: d }).ok).toBe(false);
    expect(bad({ fronts: [] }).ok).toBe(false);
    expect(bad({ depth_mm: 3000 }).ok).toBe(true);
    const f = { ...base, fronts: base.fronts.map((x) => (x.id === 'U1' ? { ...x, facing: 'below' } : x)) };
    expect(parseMap(f).ok).toBe(false);
  });
});

describe('T-149 the mark and the strip', () => {
  it('a strip no entry names counts as on (the map found it); its cabinet = the doors above it, no depth', () => {
    const m = withStrip();
    expect(coverEntries(m)).toEqual([{ fronts: ['U1', 'U2', 'U3'], cover: true, strip: 'UD1', implied: true, index: -1 }]);
    expect(stripPainted(m, 'UD1')).toBe(true);
  });
  it('the mark off: not painted; on again: painted', () => {
    const off = setCover(withStrip(), 'U2', { cover: false });
    expect(off.underside_covers).toEqual([{ fronts: ['U1', 'U2', 'U3'], cover: false, strip: 'UD1' }]);
    expect(stripPainted(off, 'UD1')).toBe(false);
    expect(stripPainted(setCover(off, 'UD1', { cover: true }), 'UD1')).toBe(true);
  });
  it('a door with no strip: its proposed cabinet = the wall doors on its bottom line, left to right; the mark starts off', () => {
    expect(proposedCabinet(kitchen(), 'U3')).toEqual(['U1', 'U2', 'U3']);
    const m = setCover(kitchen(), 'U2', { cover: true, depth_mm: 330 });
    expect(m.underside_covers).toEqual([{ fronts: ['U1', 'U2', 'U3'], cover: true, depth_mm: 330 }]);
    expect(coverOf(kitchen(), 'U2')).toBeNull();
    expect(setCover(m, 'U1', { depth_mm: undefined }).underside_covers).toEqual([{ fronts: ['U1', 'U2', 'U3'], cover: true }]);
  });
  it('only wall-row fronts and strips carry the mark', () => {
    const m = withStrip();
    expect(['U1', 'UD1', 'B1', 'B2', 'K1'].map((id) => canMark(m, id))).toEqual([true, true, false, false, false]);
  });
  it('"Which doors?": a tap adds or takes out a wall door (never the last), taking it from another cabinet', () => {
    let m = setCover(kitchen(), 'U1', { cover: true, fronts: ['U1'] });
    m = setCover(m, 'U3', { cover: true, fronts: ['U2', 'U3'] });
    m = toggleCabinetFront(m, 'U1', 'U2');
    expect(m.underside_covers!.map((c) => c.fronts)).toEqual([['U1', 'U2'], ['U3']]);
    m = toggleCabinetFront(m, 'U1', 'U2');
    expect(m.underside_covers!.map((c) => c.fronts)).toEqual([['U1'], ['U3']]);
    expect(toggleCabinetFront(m, 'U1', 'U1')).toBe(m);                 // never the last door
    expect(toggleCabinetFront(m, 'U1', 'B1')).toBe(m);                 // a base front is no wall cabinet
  });
  it('"Mark it on the photo": a strip under the doors, top = their bottom line (shared), a lower line to drag', () => {
    const r = addStrip(setCover(kitchen(), 'U2', { cover: true, depth_mm: 320 }), 'U2')!;
    const s = r.map.fronts.find((f) => f.id === r.id)!;
    expect(s).toMatchObject({ type: 'underside', kind: 'underside', facing: 'under' });
    expect(s.sides[0]).toBe('UB');
    expect(s.sides[1]).toBe('V3');
    expect(s.sides[3]).toBe('V0');
    expect(r.map.lines[s.sides[2]]).toEqual(L(0, 418, 1000, 418));     // 6 % of the 300 px doors (≥ 12 px)
    expect(r.map.underside_covers).toEqual([{ fronts: ['U1', 'U2', 'U3'], cover: true, depth_mm: 320, strip: r.id }]);
    expect(stripPainted(r.map, r.id)).toBe(true);
    expect(parseMap(r.map).ok).toBe(true);
  });
  it('the strip takes no row code and no label (the doors keep W1–W3)', () => {
    const m = withStrip();
    expect(rowCodes(m).has('UD1')).toBe(false);
    expect(frontLabels(m).has('UD1')).toBe(false);
    expect(['U1', 'U2', 'U3'].map((id) => rowCodes(m).get(id))).toEqual(['U1', 'U2', 'U3'].map((id) => rowCodes(kitchen()).get(id)));
  });
  it('deleting, joining or splitting fronts keeps the marks on parts that exist', () => {
    const m = { ...withStrip(), underside_covers: [{ fronts: ['U1', 'U2'], cover: true, strip: 'UD1' }] };
    expect(deleteFront(m, 'UD1').underside_covers).toEqual([{ fronts: ['U1', 'U2'], cover: true }]);
    expect(deleteFront(deleteFront(m, 'U1'), 'U2').underside_covers).toEqual([]);
    expect(joinFronts(m, 'U1', 'U2')!.underside_covers).toEqual([{ fronts: ['U1'], cover: true, strip: 'UD1' }]);
    const sp = splitFront(m, 'U2', 'v')!;
    expect(sp.map.underside_covers).toEqual([{ fronts: ['U1', ...sp.ids], cover: true, strip: 'UD1' }]);
    for (const x of [deleteFront(m, 'U1'), joinFronts(m, 'U1', 'U2')!, sp.map]) expect(parseMap(x).ok).toBe(true);
    expect(deleteFront(kitchen(), 'U1')).not.toHaveProperty('underside_covers');   // old maps: no key added
  });
  it('soft checks: no depth, a front not in the wall row, a strip off the doors\' bottom line', () => {
    expect(undersideChecks(kitchen())).toEqual([]);
    expect(undersideChecks(withStrip())).toEqual([{ code: 'underside.check.noDepth', id: 'U1' }]);
    let m = setCover(withStrip(), 'U1', { depth_mm: 320 });
    expect(undersideChecks(m)).toEqual([]);
    m = { ...m, underside_covers: [{ ...m.underside_covers![0]!, fronts: ['U1', 'B1'] }] };
    expect(undersideChecks(m)).toEqual([{ code: 'underside.check.notWall', id: 'B1' }]);
    const off = { ...withStrip(), lines: { ...withStrip().lines, UT2: L(0, 410, 1000, 410) } };
    off.fronts = off.fronts.map((f) => (f.id === 'UD1' ? { ...f, sides: ['UT2', 'V3', 'US', 'V0'] } : f));
    const o = { ...off, underside_covers: [{ fronts: ['U1', 'U2', 'U3'], cover: true, depth_mm: 320, strip: 'UD1' }] };
    expect(undersideChecks(o)).toEqual([{ code: 'underside.check.off', id: 'U1' }]);
  });
});

// ---------- quote ----------

const S: PricingSettings = {
  method: 'area', areaUnit: 'm2',
  materials: [{ id: 'm1', name: 'Slot 1', ratePerArea: 500 }], activeMaterial: 'm1', perFrontFee: 50,
  delivery: { mode: 'percentOfMaterial', pct: 10 }, install: { mode: 'daily', dayRate: 1000, frontsPerDay: 6 },
  hardware: { hingesPerDoor: 40, handlePerFront: 20 }, bufferPct: 10, profitPct: 25, minProfit: 1000,
  tax: { label: 'VAT', ratePct: 18, mode: 'add' },
  payments: [{ label: 'a', pct: 30 }, { label: 'b', pct: 40 }, { label: 'c', pct: 30 }], allowancePct: 5, roundTo: 10,
};
const fr = (id: string, kind: QuotedFront['kind'], w: number, h: number): QuotedFront => ({ id, kind, widthMm: w, heightMm: h, cls: 'quoted' });
const FRONTS: QuotedFront[] = [fr('D1', 'door', 600, 700), fr('D2', 'door', 600, 700), fr('W1', 'drawer', 600, 200)];
const ok = (r: QuoteResult) => { if (!r.ok) throw new Error(r.errors.join(',')); return r; };
const cover = (key: string, w: number, d: number | null, extra = false): CoverQuote => ({ key, label: null, widthMm: w, depthMm: d, extra });

describe('T-149 quote: priced as a panel by area', () => {
  it('no covers: the quote is exactly as before', () => {
    const a = ok(computeQuote(S, FRONTS)), b = ok(computeQuote(S, FRONTS, {}, []));
    expect(b.customer).toEqual(a.customer);
    expect(b.internal.undersides).toEqual({ covers: [], noDepth: 0, extras: [], extraAmount: 0, extraMissing: 0 });
  });
  it('width × depth in the material line, no per-front fee, then buffer and profit; the counts do not change', () => {
    const a = ok(computeQuote(S, FRONTS));
    const b = ok(computeQuote(S, FRONTS, {}, [cover('p/U1', 1800, 320)]));
    // 0.96 m² of fronts + 1.8 × 0.32 = 0.576 m² of cover = 1.536, shown 1.54 m² × 500 (T-020: the shown area × rate)
    expect([a.internal.material.byArea, b.internal.material.byArea]).toEqual([480, 770]);
    expect(b.internal.material.fees).toBe(a.internal.material.fees);
    expect(b.internal.fronts).toEqual(a.internal.fronts);
    expect(b.internal.install).toBe(a.internal.install);
    // the cover's own line as the screens print it: shown area 0.58 m² × 500 (a share of the material line, T-020 rule)
    expect(b.internal.undersides.covers).toEqual([{ key: 'p/U1', label: null, area: 0.576, amount: 290 }]);
    expect(b.internal.buffer).toBeGreaterThan(a.internal.buffer);
  });
  it('no depth = no price: out of the material total and counted for the send warning', () => {
    const a = ok(computeQuote(S, FRONTS));
    const b = ok(computeQuote(S, FRONTS, {}, [cover('p/U1', 1800, null)]));
    expect(b.internal.material).toEqual(a.internal.material);
    expect(b.customer).toEqual(a.customer);
    expect(b.internal.undersides.noDepth).toBe(1);
    expect(b.internal.undersides.covers[0]!.amount).toBeNull();
  });
  it('lighting / cornice: its own line, the amount as typed (no buffer, no profit); none typed = no price', () => {
    const c = [cover('p/U1', 1800, 320, true)];
    const none = ok(computeQuote(S, FRONTS, {}, c));
    expect(none.internal.undersides.extraMissing).toBe(1);
    expect(none.customer.lines.some((l) => l.kind === 'undersideExtra')).toBe(false);
    const r = ok(computeQuote(S, FRONTS, { undersideExtra: { 'p/U1': 350 } }, c));
    expect(r.internal.package).toBe(none.internal.package);
    expect(r.customer.beforeTax).toBe(none.customer.beforeTax + 350);
    expect(r.customer.lines).toContainEqual({ kind: 'undersideExtra', key: 'p/U1', label: null, amount: 350 });
    expect(computeQuote(S, FRONTS, { undersideExtra: { 'p/U1': -1 } }, c)).toEqual({ ok: false, errors: ['UNDERSIDE_EXTRA_INVALID'] });
  });
});

describe('T-149 job covers (width from the quote\'s sizes)', () => {
  it('a cover on gives one line per cabinet: Σ its fronts\' widths, the typed depth, key photo/first front', () => {
    const m = setCover(withStrip(), 'U1', { depth_mm: 320, extra_work: true });
    const jf = jobFronts([{ photo: 'p1', map: m, w: 1000, h: 1200 }], { p1: { frontId: 'U1', widthMm: 600 } });
    const w = (id: string) => jf.fronts.find((f) => f.id === id)!.snapWidthMm;
    expect(jf.covers).toEqual([{ key: 'p1/U1', label: expect.any(String), widthMm: w('U1') + w('U2') + w('U3'), depthMm: 320, extra: true }]);
    expect(jf.fronts.find((f) => f.id === 'UD1')!.cls).toBe('notFront');   // the strip itself is never priced
  });
  it('mark off or an unscaled photo: no line; old maps: none', () => {
    const off = setCover(withStrip(), 'U1', { cover: false, depth_mm: 320 });
    expect(jobFronts([{ photo: 'p1', map: off, w: 1, h: 1 }], { p1: { frontId: 'U1', widthMm: 600 } }).covers).toEqual([]);
    expect(jobFronts([{ photo: 'p1', map: withStrip(), w: 1, h: 1 }], {}).covers).toEqual([]);
    expect(jobFronts([{ photo: 'p1', map: kitchen(), w: 1, h: 1 }], { p1: { frontId: 'U1', widthMm: 600 } }).covers).toEqual([]);
  });
  it('coverLines skips a cover with no fronts and reads the depth only when > 0', () => {
    expect(coverLines(withStrip(), () => 600)).toEqual([{ key: 'U1', fronts: ['U1', 'U2', 'U3'], widthMm: 1800, depthMm: null, extra: false }]);
  });
});
