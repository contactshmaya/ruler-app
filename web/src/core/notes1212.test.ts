// Owner notes of 2026-12-12 (own kitchen, own_075332): plinth defaults, plinth behind, "same size as", copy a front,
// precise mapping (two edges per seam without moving existing lines). Synthetic maps only.
import { describe, expect, it } from 'vitest';
import type { Api, MapSource } from './api';
import type { MapSpec } from './schema';
import { quad } from './geom';
import { addFrontCorners, copyFront, movableFront, moveFront } from './ops';
import { inQuote, partsToCheck, setSizeLike } from './quote';
import { plinthsBehind } from './rules';
import { seamGap } from './seams';
import { createEditorStore } from './store';

// two doors on a row, a plinth strip under them that the doors overlap a little, a door half past the photo edge
const MAP: MapSpec = {
  lines: {
    T: [[0, 100], [1000, 100]], B: [[0, 300], [1000, 300]],
    V0: [[100, 0], [100, 400]], V1: [[300, 0], [300, 400]], V2: [[500, 0], [500, 400]],
    PT: [[0, 290], [1000, 290]], PB: [[0, 330], [1000, 330]],
    XT: [[0, 100], [1000, 100]], XB: [[0, 900], [1000, 900]], XL: [[700, 0], [700, 400]], XR: [[900, 0], [900, 400]],
  },
  fronts: [
    { id: 'D1', type: 'front', kind: 'door', sides: ['T', 'V1', 'B', 'V0'] },
    { id: 'D2', type: 'front', kind: 'door', sides: ['T', 'V2', 'B', 'V1'] },
    { id: 'P1', type: 'plinth', kind: 'plinth', sides: ['PT', 'V2', 'PB', 'V0'] },
    { id: 'X', type: 'front', kind: 'door', sides: ['XT', 'XR', 'XB', 'XL'] },
  ],
};
const PHOTO = { w: 1000, h: 800 };

describe('plinth (owner 12-12)', () => {
  it('is in the quote (replaced) by default and is no longer an open question', () => {
    expect(inQuote(MAP.fronts[2]!)).toBe(true);
    expect(partsToCheck(MAP, PHOTO).some((x) => x.id === 'P1')).toBe(false);
  });

  it('always stands behind the fronts over it; a reverse mark is removed', () => {
    const m0: MapSpec = { ...MAP, fronts: MAP.fronts.map((f) => (f.id === 'D1' ? { ...f, behind: ['P1'] } : f)) };
    const r = plinthsBehind(m0);
    const p = r.map.fronts.find((f) => f.id === 'P1')!;
    expect(p.behind).toEqual(['D1', 'D2']);
    expect(r.map.fronts.find((f) => f.id === 'D1')!.behind).toBeUndefined();
    expect(plinthsBehind(r.map).map).toBe(r.map);   // nothing more to do
  });

  it('replace / keep on one plinth part applies to all of them', () => {
    const api = {
      kitchens: async () => [{ id: 'k', maps: ['hand'] as MapSource[], edits: [] }],
      getMap: async () => structuredClone({ ...MAP, fronts: [...MAP.fronts, { id: 'P2', type: 'plinth', kind: 'plinth', sides: ['PT', 'XR', 'PB', 'V2'] as [string, string, string, string] }] }),
      saveMap: async () => {}, log: async () => {}, history: async () => [], getSet: async () => null,
    } as unknown as Api;
    const s = createEditorStore(api, () => 0);
    return (async () => {
      await s.getState().loadKitchens();
      await s.getState().open('k', 'hand');
      expect(s.getState().precise).toBe(true);        // hand map = mapping from scratch: precise by default
      expect(s.getState().edgeOnly).toBe(true);
      s.getState().selectFront('P1');
      s.getState().setQuote(false);
      expect(s.getState().map!.fronts.filter((f) => f.kind === 'plinth').map((f) => f.quote)).toEqual([false, false]);
      expect(s.getState().map!.fronts.find((f) => f.id === 'D1')!.quote).toBeUndefined();
    })();
  });
});

describe('same size as (owner 12-12)', () => {
  it('settles a part the photo does not fully show; loops are refused', () => {
    expect(partsToCheck(MAP, PHOTO).find((x) => x.id === 'X')?.reasons).toEqual(['outside']);
    const m = setSizeLike(MAP, 'X', 'D1')!;
    expect(m.fronts.find((f) => f.id === 'X')!.size_like).toBe('D1');
    expect(partsToCheck(m, PHOTO).some((x) => x.id === 'X')).toBe(false);
    expect(setSizeLike(m, 'D1', 'X')).toBeNull();     // D1 → X → D1
    expect(setSizeLike(m, 'X', 'X')).toBeNull();
    expect(setSizeLike(m, 'X', null)!.fronts.find((f) => f.id === 'X')!.size_like).toBeUndefined();
  });
});

describe('copy a front (owner 12-12)', () => {
  it('same shape and kind, centred on the tap', () => {
    const r = copyFront(MAP, 'D1', [800, 600])!;
    const f = r.map.fronts.find((x) => x.id === r.id)!;
    expect(f.kind).toBe('door');
    const q = quad(r.map, f)!;
    expect(q[0]).toEqual([700, 500]);
    expect(q[2]).toEqual([900, 700]);
  });
});

describe('copy keeps the edited shape and moves as a whole (I42)', () => {
  // a slanted door; the copy lands next to D2, where a snap would have bent it onto V2 / T / B
  const slant: MapSpec = {
    ...MAP,
    lines: { ...MAP.lines, ST: [[600, 120], [800, 110]], SR: [[800, 110], [790, 320]], SB: [[790, 320], [610, 300]], SL: [[610, 300], [600, 120]] },
    fronts: [...MAP.fronts, { id: 'S', type: 'front', kind: 'drawer', sides: ['ST', 'SR', 'SB', 'SL'] }],
  };
  it('copy = the same corners, shifted; own lines; kind kept', () => {
    const src = quad(slant, slant.fronts.find((f) => f.id === 'S')!)!;
    const cx = src.reduce((a, p) => a + p[0], 0) / 4, cy = src.reduce((a, p) => a + p[1], 0) / 4;
    const at: [number, number] = [cx - 95, cy - 5];   // left side lands about 5 px from V2 and T
    const r = copyFront(slant, 'S', at)!;
    const f = r.map.fronts.find((x) => x.id === r.id)!;
    expect(f.kind).toBe('drawer');
    const q = quad(r.map, f)!;
    q.forEach((p, i) => { expect(p[0]).toBeCloseTo(src[i]![0] - 95, 0); expect(p[1]).toBeCloseTo(src[i]![1] - 5, 0); });
    expect(f.sides.some((n) => ['T', 'B', 'V2', 'ST', 'SR', 'SB', 'SL'].includes(n))).toBe(false);
    expect(movableFront(r.map, r.id)).toBe(true);
  });
  it('moveFront shifts only that front; shared or seam fronts do not move as a whole', () => {
    const m = moveFront(slant, 'S', [10, -4])!;
    expect(quad(m, m.fronts.find((f) => f.id === 'S')!)![0]).toEqual([610, 116]);
    expect(quad(m, m.fronts.find((f) => f.id === 'D1')!)).toEqual(quad(slant, slant.fronts.find((f) => f.id === 'D1')!));
    expect(movableFront(slant, 'D1')).toBe(false);    // shares T / B / V1 with D2
    expect(moveFront(slant, 'D1', [5, 5])).toBeNull();
  });
});

describe('copy tool in the store (I42)', () => {
  it('one tap = one copy, then select; Ctrl keeps copying; a move is one undo step', async () => {
    const api = {
      kitchens: async () => [{ id: 'k', maps: ['hand'] as MapSource[], edits: [] }],
      getMap: async () => structuredClone(MAP),
      saveMap: async () => {}, log: async () => {}, history: async () => [], getSet: async () => null,
    } as unknown as Api;
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k', 'hand');
    s.getState().selectFront('D1');
    s.getState().setTool('copy');
    expect(s.getState().copyTo([800, 600], true)).toBe(true);
    expect(s.getState().tool).toBe('copy');
    expect(s.getState().copyTo([400, 600])).toBe(true);
    expect(s.getState().tool).toBe('select');
    const id = s.getState().selectedFront!;
    const before = s.getState().map!;
    s.getState().previewMove(id, before, [20, 0]);
    s.getState().finishMove(id, before, [20, 0]);
    const f = s.getState().map!.fronts.find((x) => x.id === id)!;
    expect(quad(s.getState().map!, f)![0]).toEqual([320, 500]);
    s.getState().undo();
    expect(s.getState().map).toBe(before);
  });
});

describe('precise mapping: two edges per seam (owner 12-12)', () => {
  // a new door drawn right of D2, its left corners tapped on D2's right edge
  const taps: [number, number][] = [[500, 100], [700, 100], [700, 300], [500, 300]];
  const only: MapSpec = { ...MAP, fronts: MAP.fronts.filter((f) => f.id === 'D1' || f.id === 'D2') };

  it('off: the new door shares D2\'s edge line (they move together)', () => {
    const r = addFrontCorners(only, taps, 8)!;
    expect(r.map.fronts.find((f) => f.id === r.id)!.sides[3]).toBe('V2');
  });

  it('on: the new door gets its own edge, a seam is made, and no existing line moves', () => {
    const r = addFrontCorners(only, taps, 8, true)!;
    const f = r.map.fronts.find((x) => x.id === r.id)!;
    expect(f.sides[3]).not.toBe('V2');
    for (const n of Object.keys(only.lines)) expect(r.map.lines[n]).toEqual(only.lines[n]);
    const seam = r.map.seams!.find((s) => Object.values(s.edges).includes('V2'))!;
    expect(Object.values(seam.edges)).toContain(f.sides[3]);
    expect(seamGap(r.map, seam.line)).toBeCloseTo(3, 1);
    // the top and bottom continue D2's row lines (same side): shared, not paired
    expect(f.sides[0]).toBe('T');
    expect(f.sides[2]).toBe('B');
  });
});
