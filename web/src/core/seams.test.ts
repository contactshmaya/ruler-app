import { describe, expect, it } from 'vitest';
import type { Api } from './api';
import type { MapSpec } from './schema';
import { canSplitSeam, keepsSide, seamGap, twinOf, splitAllSeams, splitSeam, splittableSeams } from './seams';
import { moveGroup } from './rows';
import { frameView } from './view';
import { createEditorStore } from './store';

const h = (y: number): [[number, number], [number, number]] => [[0, y], [600, y]];
const v = (x: number): [[number, number], [number, number]] => [[x, 0], [x, 600]];

// two drawers stacked, sharing G; two doors beside each other below, sharing M
const MAP: MapSpec = {
  lines: { T: h(100), G: h(200), B: h(400), L: v(0), M: v(300), R: v(600) },
  fronts: [
    { id: 'D1', type: 'front', kind: 'drawer', sides: ['T', 'R', 'G', 'L'] },
    { id: 'A', type: 'front', kind: 'door', sides: ['G', 'M', 'B', 'L'] },
    { id: 'C', type: 'front', kind: 'door', sides: ['G', 'R', 'B', 'M'] },
  ],
};

describe('seam pairs (D-78)', () => {
  it('only lines with fronts on both sides can become a seam', () => {
    expect(canSplitSeam(MAP, 'G')).toBe(true);
    expect(canSplitSeam(MAP, 'M')).toBe(true);
    expect(canSplitSeam(MAP, 'T')).toBe(false);     // outer edge: fronts on one side only
    expect(splittableSeams(MAP).sort()).toEqual(['G', 'M']);
  });

  it('a split gives each side its own edge, 3 px apart, and records the seam', () => {
    const r = splitSeam(MAP, 'G')!;
    const f = (id: string) => r.map.fronts.find((x) => x.id === id)!;
    const up = f('D1').sides[2], down = f('A').sides[0];
    expect(up).not.toBe(down);
    expect(f('C').sides[0]).toBe(down);
    expect(r.map.lines[up]![0][1]).toBeLessThan(r.map.lines[down]![0][1]);      // the upper front's edge is above
    expect(seamGap(r.map, 'G')).toBe(3);
    expect(r.map.seams).toEqual([{ line: 'G', edges: { '1': r.edges[0], '-1': r.edges[1] }, gap_px: 3 }]);
    expect(canSplitSeam(r.map, 'G')).toBe(false);
    expect(canSplitSeam(r.map, up)).toBe(false);
  });

  it('the two edges move together, unless "one edge only" is on', () => {
    const r = splitSeam(MAP, 'G')!;
    const [p, m] = r.edges;
    expect(moveGroup(r.map, p, false).follow.sort()).toEqual(['G', m].sort());
    expect(moveGroup(r.map, p, false, true).follow).toEqual([]);
    expect(moveGroup(r.map, 'G', false, true).follow.sort()).toEqual([p, m].sort());   // the centre line still moves both
  });

  it('split all makes every shared line a seam in one go', () => {
    const r = splitAllSeams(MAP);
    expect(r.edges.length).toBe(4);
    expect(r.map.seams!.length).toBe(2);
    expect(splittableSeams(r.map)).toEqual([]);
  });

  it('nudge with "one edge only" changes the gap and keeps gap_px in step', async () => {
    const api = {
      kitchens: async () => [{ id: 'k', maps: ['hand'], edits: [] }],
      getMap: async () => structuredClone(MAP), saveMap: async () => {}, log: async () => {}, history: async () => [],
      photoUrl: () => '', snap: async () => ({ lines: {}, ms: 0, engine: 'T7' }),
      straighten: async () => ({ lines: {}, ms: 0, engine: 'T7' }),
    } as unknown as Api;
    const s = createEditorStore(api, () => 0);
    await s.getState().loadKitchens();
    await s.getState().open('k', 'hand');
    s.getState().set({ snapOn: false });
    s.getState().selectLine('G');
    await s.getState().splitSeam();
    const edge = s.getState().selectedLine!;
    s.getState().set({ edgeOnly: true });
    s.getState().nudge(0, -1);
    const lower = s.getState().map!.lines[edge]![0][1];
    expect(Math.abs(seamGap(s.getState().map!, 'G')! - 3)).toBe(1);
    expect(s.getState().map!.seams![0]!.gap_px).toBe(seamGap(s.getState().map!, 'G'));
    s.getState().set({ edgeOnly: false });
    s.getState().nudge(0, 1);
    expect(s.getState().map!.lines[edge]![0][1]).toBeCloseTo(lower + 1, 5);
    expect(Math.abs(seamGap(s.getState().map!, 'G')! - 3)).toBe(1);               // both moved: same gap
  });

  it('inspect view frames the front plus a margin, centred', () => {
    const q: [number, number][] = [[100, 100], [300, 100], [300, 200], [100, 200]];
    const vw = frameView(q, 0.25, 800, 600, 1);
    // box 200 × 100 + 50 margin each side → 300 × 200 → scale min(800/300, 600/200) = 2.67
    expect(vw.scale).toBeCloseTo(800 / 300, 5);
    expect(200 * vw.scale + vw.tx).toBeCloseTo(400, 5);
    expect(150 * vw.scale + vw.ty).toBeCloseTo(300, 5);
  });

  it('a snapped edge that crosses to the other side of the seam is not kept', () => {
    const r = splitSeam(MAP, 'G')!;
    const [p, m] = r.edges;                       // p below the centre (y 201.5), m above (y 198.5)
    expect(keepsSide(r.map, p, h(203))).toBe(true);
    expect(keepsSide(r.map, p, h(200))).toBe(false);   // on the centre line: gap gone
    expect(keepsSide(r.map, m, h(201.5))).toBe(false); // crossed over
    expect(keepsSide(r.map, m, h(197))).toBe(true);
  });

  it('two lines on top of each other, one per front (bs05 T3 / T5), become a seam too', () => {
    const m: MapSpec = {
      lines: { T: h(100), B: h(400), L: v(0), R: v(600), VA: [[300, 100], [301, 400]], VB: [[300.5, 100], [300, 250]], B2: h(250) },
      fronts: [
        { id: 'T3', type: 'front', kind: 'door', sides: ['T', 'VA', 'B', 'L'] },
        { id: 'T5', type: 'front', kind: 'door', sides: ['T', 'R', 'B2', 'VB'] },
      ],
    };
    expect(twinOf(m, 'VA')).toBe('VB');
    expect(canSplitSeam(m, 'VA')).toBe(true);
    expect(splittableSeams(m)).toEqual(['VA']);                 // the pair once
    const r = splitSeam(m, 'VA')!;
    expect(r.map.fronts).toEqual(m.fronts);                    // each front keeps its own line
    expect(seamGap(r.map, r.map.seams![0]!.line)).toBeGreaterThanOrEqual(1);   // touching lines pushed apart
    const left = r.map.seams![0]!.edges;
    expect(Object.values(left).sort()).toEqual(['VA', 'VB']);
    expect(moveGroup(r.map, 'VA', false, true).follow).toEqual([]);           // now one edge can move alone
  });
});

