import { describe, expect, it } from 'vitest';
import type { MapSpec, Pt } from './schema';
import { parseMap } from './schema';
import { hitFront, hitLine, intersect, lineExtent, moveSize, quad, quads } from './geom';
import { carry, fitLine, joinCollinear, moveGroup, seamPartners } from './rows';
import { applyDrag, applySnap, dragMode, grabMode, startDrag } from './drag';
import { addFront, addFrontCorners, deleteFront, orderCorners, frontKind, isPainted, joinFronts, setFrontKind, splitFront } from './ops';
import { fitView, hitTolerance, pinch, toImage, toScreen, zoomAt } from './view';
import { EditClock } from './editlog';

/** Three doors in a row sharing top/bottom lines (agent-map style), plus a drawer row below. */
function rowMap(): MapSpec {
  return {
    lines: {
      T: [[0, 100], [600, 100]], B: [[0, 300], [600, 300]],
      V0: [[0, 0], [0, 400]], V1: [[200, 0], [200, 400]], V2: [[400, 0], [400, 400]], V3: [[600, 0], [600, 400]],
      DB: [[0, 380], [600, 380]],
    },
    fronts: [
      { id: 'U1', type: 'front', kind: 'door', sides: ['T', 'V1', 'B', 'V0'] },
      { id: 'U2', type: 'front', kind: 'door', sides: ['T', 'V2', 'B', 'V1'] },
      { id: 'U3', type: 'front', kind: 'door', sides: ['T', 'V3', 'B', 'V2'] },
      { id: 'D1', type: 'front', kind: 'drawer', sides: ['B', 'V3', 'DB', 'V0'] },
    ],
  };
}

/** "best"-map style: every front has its own four lines. */
function perSideMap(): MapSpec {
  const lines: MapSpec['lines'] = {};
  const fronts: MapSpec['fronts'] = [];
  for (let i = 0; i < 3; i++) {
    const x0 = i * 200, x1 = x0 + 200, id = `U${i + 1}`;
    lines[`${id}|T`] = [[x0, 100], [x1, 100.4]];
    lines[`${id}|R`] = [[x1, 100], [x1, 300]];
    lines[`${id}|B`] = [[x0, 300], [x1, 300]];
    lines[`${id}|L`] = [[x0, 100], [x0, 300]];
    fronts.push({ id, type: 'front', kind: 'door', sides: [`${id}|T`, `${id}|R`, `${id}|B`, `${id}|L`] });
  }
  return { lines, fronts };
}

const close = (a: Pt, b: Pt, eps = 1e-6) => {
  expect(a[0]).toBeCloseTo(b[0], -Math.log10(eps) | 0);
  expect(a[1]).toBeCloseTo(b[1], -Math.log10(eps) | 0);
};

describe('geom', () => {
  it('intersects infinite lines and reports parallel ones', () => {
    close(intersect([[0, 10], [10, 10]], [[3, 0], [3, 5]])!, [3, 10]);
    expect(intersect([[0, 0], [1, 0]], [[0, 1], [1, 1]])).toBeNull();
  });
  it('builds corners TL, TR, BR, BL from sides T, R, B, L (same as engine quads)', () => {
    const q = quad(rowMap(), rowMap().fronts[1]!)!;
    expect(q).toEqual([[200, 100], [400, 100], [400, 300], [200, 300]]);
  });
  it('visible extent spans the corners of every front on the line', () => {
    expect(lineExtent(rowMap(), 'T')).toEqual([[0, 100], [600, 100]]);
    expect(lineExtent(rowMap(), 'V1')).toEqual([[200, 100], [200, 300]]);
  });
  it('hit tests the nearest line within tolerance and the smallest front', () => {
    expect(hitLine(rowMap(), [300, 103], 5)?.name).toBe('T');
    expect(hitLine(rowMap(), [300, 110], 5)).toBeNull();
    expect(hitLine(rowMap(), [200, 50], 5)).toBeNull();      // beyond the visible extent of V1
    expect(hitFront(rowMap(), [250, 200])).toBe('U2');
    expect(hitFront(rowMap(), [250, 350])).toBe('D1');
  });
  it('measures a move as the larger end move across the old line', () => {
    expect(moveSize([[0, 100], [600, 100]], [[0, 103], [600, 97]])).toBeCloseTo(3, 6);
  });
});

describe('rows', () => {
  it('a shared top line moves all three doors (one drag)', () => {
    const d = startDrag(rowMap(), 'T', 0.5, false)!;
    const m = applyDrag(d, [0, 4]);
    const qs = quads(m);
    for (const id of ['U1', 'U2', 'U3']) expect(qs.get(id)![0]![1]).toBeCloseTo(104, 6);
    expect(qs.get('D1')![0]![1]).toBeCloseTo(300, 6);
  });
  it('row mode groups collinear sides end to end; off moves only the grabbed one', () => {
    const m = perSideMap();
    expect(moveGroup(m, 'U1|T', true).snap.sort()).toEqual(['U1|T', 'U2|T', 'U3|T']);
    expect(moveGroup(m, 'U1|T', false).snap).toEqual(['U1|T']);
  });
  it('side-by-side twin lines follow the grabbed line', () => {
    const m = perSideMap();
    expect(moveGroup(m, 'U1|R', false).follow).toEqual(['U2|L']);
  });
  it('seam edge lines are partners of each other and of the centre', () => {
    const m: MapSpec = { ...rowMap(), seams: [{ line: 'V1', edges: { '1': 'V1~p', '-1': 'V1~m' }, gap_px: 3 }] };
    expect(seamPartners(m, 'V1~p').sort()).toEqual(['V1', 'V1~m']);
  });
  it('joins collinear per-front sides into shared lines (strict 1 px)', () => {
    const j = joinCollinear(perSideMap());
    // tops (3 → 1), bottoms (3 → 1), the two inner R/L pairs (2 → 1 each)
    expect(j.removed).toBe(6);
    expect(new Set(j.map.fronts.map((f) => f.sides[0])).size).toBe(1);
    const q = quads(j.map).get('U2')!;
    expect(Math.abs(q[0]![1] - 100.2)).toBeLessThan(0.5);
  });
  it('does not join lines 3 px apart (a real gap)', () => {
    const m = perSideMap();
    m.lines['U2|T'] = [[200, 103], [400, 103]];
    expect(joinCollinear(m).groups.some((g) => g.includes('U2|T'))).toBe(false);
  });
  it('fits a line through points', () => {
    const l = fitLine([[0, 0], [10, 1], [20, 2]], [[0, 0], [1, 0]]);
    expect(l[0]).toEqual([0, 0]);
    expect(l[1][1]).toBeCloseTo(2, 1);
  });
  it('carries a point with a shifted line', () => {
    close(carry([50, 13], [[0, 10], [100, 10]], [[0, 15], [100, 15]]), [50, 18]);
  });
});

describe('drag', () => {
  it('end zones tilt, middle shifts', () => {
    expect(dragMode(0.05)).toBe('tilt-start');
    expect(dragMode(0.15)).toBe('shift');
    expect(dragMode(0.5)).toBe('shift');
    expect(dragMode(0.95)).toBe('tilt-end');
    const d = startDrag(rowMap(), 'T', 0.95, false)!;
    const m = applyDrag(d, [0, 6]);
    expect(m.lines.T![0]![1]).toBeCloseTo(100, 6);
    expect(m.lines.T![1]![1]).toBeCloseTo(106, 6);
  });
  it('only the across-line part of the finger move counts', () => {
    const m = applyDrag(startDrag(rowMap(), 'T', 0.5, false)!, [50, 3]);
    expect(m.lines.T).toEqual([[0, 103], [600, 103]]);
  });
  it('row mode moves every collinear side the same way', () => {
    const d = startDrag(perSideMap(), 'U2|T', 0.5, true)!;
    const m = applyDrag(d, [0, -5]);
    for (const n of ['U1|T', 'U2|T', 'U3|T']) expect(Math.abs(m.lines[n]![0]![1] - 95)).toBeLessThan(0.6);
  });
  it('after snap, followers keep their offset to the grabbed line', () => {
    const m = perSideMap();
    const d = startDrag(m, 'U1|R', 0.5, false)!;
    const moved = applyDrag(d, [4, 0]);
    const snapped = applySnap(moved, d, { 'U1|R': [[203, 100], [203, 300]] });
    expect(snapped.lines['U2|L']![0]![0]).toBeCloseTo(203, 6);
  });
  it('does not change the map it started from', () => {
    const m = rowMap();
    applyDrag(startDrag(m, 'T', 0.5, true)!, [0, 9]);
    expect(m.lines.T).toEqual([[0, 100], [600, 100]]);
  });
});

describe('ops', () => {
  it('splits a front left | right and top / bottom', () => {
    const r = splitFront(rowMap(), 'U2', 'v')!;
    const qs = quads(r.map);
    expect(qs.get(r.ids[0])![1]).toEqual([300, 100]);
    expect(qs.get(r.ids[1])![0]).toEqual([300, 100]);
    const h = splitFront(rowMap(), 'U2', 'h')!;
    expect(quads(h.map).get(h.ids[1])![0]).toEqual([200, 200]);
  });
  it('joins neighbours (shared line), refuses non-neighbours', () => {
    const j = joinFronts(rowMap(), 'U1', 'U2')!;
    expect(j.fronts.find((f) => f.id === 'U1')!.sides).toEqual(['T', 'V2', 'B', 'V0']);
    expect(j.fronts.some((f) => f.id === 'U2')).toBe(false);
    expect(joinFronts(rowMap(), 'U1', 'U3')).toBeNull();
    expect(joinFronts(rowMap(), 'U2', 'D1')).not.toBeNull();   // D1 below, shares B
  });
  it('split then join gives the same corners back', () => {
    const r = splitFront(rowMap(), 'U2', 'v')!;
    const j = joinFronts(r.map, r.ids[0], r.ids[1])!;
    expect(quads(j).get(r.ids[0])).toEqual(quads(rowMap()).get('U2'));
  });
  it('adds a front from a dragged box and deletes it', () => {
    const r = addFront(rowMap(), [700, 50], [650, 120]);
    expect(quads(r.map).get(r.id)).toEqual([[650, 50], [700, 50], [700, 120], [650, 120]]);
    expect(deleteFront(r.map, r.id).fronts.length).toBe(4);
  });
  it('adds a slanted front from 4 tapped corners in any order; near corners snap, a shared side reuses its line', () => {
    const taps: Pt[] = [[700, 60], [601, 302], [690, 360], [603, 98]];
    const r = addFrontCorners(rowMap(), taps, 8)!;
    const q = quads(r.map).get(r.id)!;
    const near = (a: Pt, b: Pt) => expect(Math.hypot(a[0] - b[0], a[1] - b[1])).toBeLessThan(0.01);
    near(q[0]!, [600, 100]); near(q[1]!, [700, 60]); near(q[2]!, [690, 360]); near(q[3]!, [600, 300]);
    expect(r.reused).toEqual(['V3']);                                   // the left side is U3's right line
    expect(r.map.fronts.find((f) => f.id === r.id)!.sides[3]).toBe('V3');
    expect(quads(r.map).get('U3')).toEqual(quads(rowMap()).get('U3')); // neighbours unchanged
  });
  it('refuses 4 corners that are not a convex shape', () => {
    expect(addFrontCorners(rowMap(), [[700, 0], [800, 0], [750, 100], [750, 20]], 2)).toBeNull();   // one inside
    expect(addFrontCorners(rowMap(), [[700, 0], [710, 0], [720, 0], [730, 0]], 2)).toBeNull();       // in a line
    expect(orderCorners([[10, 10], [0, 0], [0, 10], [10, 0]])).toEqual([[0, 0], [10, 0], [10, 10], [0, 10]]);
  });
  it('sets types; glass and other parts are not painted', () => {
    let m = setFrontKind(rowMap(), 'U1', 'glass');
    expect(frontKind(m.fronts[0]!)).toBe('glass');
    expect(isPainted(m.fronts[0]!)).toBe(false);
    m = setFrontKind(m, 'U1', 'door');
    expect(m.fronts[0]).toMatchObject({ type: 'front', kind: 'door' });
    expect(frontKind({ id: 'x', sides: ['a', 'b', 'c', 'd'], kind: 'drawer' })).toBe('drawer');
    expect(frontKind({ id: 'x', sides: ['a', 'b', 'c', 'd'], type: 'appliance' })).toBe('appliance');   // I26
    expect(isPainted({ id: 'x', sides: ['a', 'b', 'c', 'd'], type: 'appliance' })).toBe(false);
    expect(frontKind({ id: 'x', sides: ['a', 'b', 'c', 'd'], type: 'frame' })).toBe('other');
  });
});

describe('grab handles', () => {
  const ext: [Pt, Pt] = [[0, 0], [0, 400]];
  it('pressing near an end moves only that end; elsewhere the whole line moves', () => {
    expect(grabMode(ext, [3, 10], 22)).toBe('tilt-start');
    expect(grabMode(ext, [-5, 390], 22)).toBe('tilt-end');
    expect(grabMode(ext, [0, 30], 22)).toBe('shift');      // 30 px from the end: a tilt under the old 10 % rule (40 px)
    expect(grabMode(ext, [0, 200], 22)).toBe('shift');
  });
  it('on a short line the handles shrink so the middle can still be grabbed', () => {
    expect(grabMode([[0, 0], [0, 30]], [0, 15], 22)).toBe('shift');
    expect(grabMode([[0, 0], [0, 30]], [0, 4], 22)).toBe('tilt-start');
  });
  it('a tilt keeps the other end in place', () => {
    const d = startDrag(rowMap(), 'V0', 0, false, 'tilt-end')!;
    const m = applyDrag(d, [10, 0]);
    const e0 = lineExtent(rowMap(), 'V0')!;
    const e1 = lineExtent(m, 'V0')!;
    expect(Math.hypot(e1[0][0] - e0[0][0], e1[0][1] - e0[0][1])).toBeLessThan(0.2);
  });
});

describe('view', () => {
  it('fits, maps both ways, zooms about a point and pinches', () => {
    const v = fitView(2000, 1000, 1016, 516);
    expect(v.scale).toBeCloseTo(0.5, 6);
    const p: Pt = [400, 300];
    close(toImage(v, toScreen(v, p)), p);
    const z = zoomAt(v, [300, 200], 2, v.scale);
    close(toImage(z, [300, 200]), toImage(v, [300, 200]));
    const pz = pinch(v, [100, 100], [200, 100], [100, 100], [300, 100], v.scale);
    expect(pz.scale).toBeCloseTo(1, 6);
    expect(zoomAt(v, [0, 0], 1000, v.scale).scale).toBeCloseTo(v.scale * 16, 6);
    expect(hitTolerance(v)).toBeCloseTo(44, 6);
  });
});

describe('schema and log', () => {
  it('rejects maps with missing lines, keeps unknown fields', () => {
    const bad = { lines: {}, fronts: [{ id: 'a', sides: ['T', 'R', 'B', 'L'] }] };
    expect(parseMap(bad).ok).toBe(false);
    const ok = parseMap({ ...rowMap(), config: { reflectance: 0.8 } });
    expect(ok.ok && (ok.map as Record<string, unknown>).config).toEqual({ reflectance: 0.8 });
  });
  it('stamps time since the previous edit', () => {
    const c = new EditClock(1000);
    expect(c.stamp(1500)).toMatchObject({ seq: 1, dt_ms: null, session_ms: 500 });
    expect(c.stamp(4500)).toMatchObject({ seq: 2, dt_ms: 3000, session_ms: 3500 });
  });
});

describe('move one front, not the whole line (owner feedback hp04 TH/U3, bs06 L2.1/L3.1.1)', () => {
  // two fronts one above the other share their left line L; a third stands beside the lower one on line M
  const M: MapSpec = {
    lines: {
      T: [[0, 0], [400, 0]], C: [[0, 200], [400, 200]], B: [[0, 400], [400, 400]],
      L: [[100, 0], [100, 400]], M: [[300, 0], [300, 400]], R: [[500, 0], [500, 400]],
    },
    fronts: [
      { id: 'UP', type: 'front', kind: 'door', sides: ['T', 'M', 'C', 'L'] },
      { id: 'LO', type: 'front', kind: 'door', sides: ['C', 'M', 'B', 'L'] },
      { id: 'NB', type: 'front', kind: 'door', sides: ['C', 'R', 'B', 'M'] },
    ],
  };
  it('row mode off: pressing L beside the upper front moves only the upper front', () => {
    const d = startDrag(M, 'L', 0.25, false, 'shift', { p: [100, 100], tol: 5 })!;
    expect(d.detachedFrom).toBe('L');
    const out = applyDrag(d, [20, 0]);
    const up = out.fronts.find((f) => f.id === 'UP')!;
    const lo = out.fronts.find((f) => f.id === 'LO')!;
    expect(up.sides[3]).toBe('L.d1');
    expect(lo.sides[3]).toBe('L');
    expect(out.lines['L.d1']![0][0]).toBeCloseTo(120, 6);
    expect(out.lines.L).toEqual(M.lines.L);
    expect(d.orig).toBe(M);                                   // undo / cancel go back to the unsplit map
  });
  it('a line between two side-by-side fronts still moves for both', () => {
    const d = startDrag(M, 'M', 0.75, false, 'shift', { p: [300, 300], tol: 5 })!;
    // M is used by UP (above) and by LO + NB (at the press): UP keeps M, LO and NB move together
    expect(d.detachedFrom).toBe('M');
    const out = applyDrag(d, [10, 0]);
    expect(out.fronts.find((f) => f.id === 'LO')!.sides[1]).toBe(d.name);
    expect(out.fronts.find((f) => f.id === 'NB')!.sides[3]).toBe(d.name);
    expect(out.fronts.find((f) => f.id === 'UP')!.sides[1]).toBe('M');
  });
  it('row mode on: the whole line moves, nothing is split', () => {
    const d = startDrag(M, 'L', 0.25, true, 'shift', { p: [100, 100], tol: 5 })!;
    expect(d.detachedFrom).toBeNull();
    expect(d.name).toBe('L');
  });
  it('a line used only at the press is not split', () => {
    const d = startDrag(M, 'R', 0.75, false, 'shift', { p: [500, 300], tol: 5 })!;
    expect(d.detachedFrom).toBeNull();
  });
});
