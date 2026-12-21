// Owner 12-12 (own_075318): in precise mode, moving N1's bottom edge also moved N6's, because both used the same seam
// edge. With "one edge only" the pressed front now gets its own edge (and a seam of its own with the front facing it).
import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { applyDrag, startDrag } from './drag';
import { detachSeamEdge } from './rows';

// N1 | N6 on top, N2 | N5 below; one seam between the rows: centre E3, top edge E3~p, bottom edge E3~m
const MAP: MapSpec = {
  lines: {
    T: [[0, 100], [1000, 100]], B: [[0, 500], [1000, 500]],
    L: [[100, 0], [100, 600]], M: [[400, 0], [400, 600]], R: [[700, 0], [700, 600]],
    E3: [[0, 300], [1000, 300]], 'E3~p': [[0, 297], [1000, 297]], 'E3~m': [[0, 303], [1000, 303]],
  },
  fronts: [
    { id: 'N1', type: 'front', sides: ['T', 'M', 'E3~p', 'L'] },
    { id: 'N6', type: 'front', sides: ['T', 'R', 'E3~p', 'M'] },
    { id: 'N2', type: 'front', sides: ['E3~m', 'M', 'B', 'L'] },
    { id: 'N5', type: 'front', sides: ['E3~m', 'R', 'B', 'M'] },
  ],
  seams: [{ line: 'E3', edges: { '1': 'E3~p', '-1': 'E3~m' }, gap_px: 6 }],
};

const side = (m: MapSpec, id: string, i: number) => m.fronts.find((f) => f.id === id)!.sides[i]!;

describe('one edge only on a seam edge (owner 12-12)', () => {
  it('moves N1 bottom alone; N6 keeps its edge', () => {
    const d = startDrag(MAP, 'E3~p', 0.5, false, 'shift', { p: [250, 297], tol: 8 }, true, 'N1')!;
    const after = applyDrag(d, [0, 5]);
    const n1 = side(after, 'N1', 2);
    expect(n1).not.toBe('E3~p');
    expect(after.lines[n1]![0][1]).toBeCloseTo(302);
    expect(after.lines['E3~p']).toEqual(MAP.lines['E3~p']);
    expect(side(after, 'N6', 2)).toBe('E3~p');
  });

  it('the pair N1 / N2 gets a seam of its own; N6 / N5 keep the old one', () => {
    const r = detachSeamEdge(MAP, 'E3~p', new Set(['N1']));
    const m = r.map;
    const n1 = side(m, 'N1', 2);
    const n2 = side(m, 'N2', 0);
    expect(n2).not.toBe('E3~m');
    expect(side(m, 'N5', 0)).toBe('E3~m');
    expect(m.seams).toHaveLength(2);
    const mine = m.seams!.find((s) => s.edges['1'] === n1)!;
    expect(mine.edges['-1']).toBe(n2);
    expect(mine.line).not.toBe('E3');
    expect(m.seams![0]).toEqual(MAP.seams![0]);
  });

  it('plain copy when the front across faces both (one long door below)', () => {
    const one: MapSpec = { ...MAP, fronts: [...MAP.fronts.slice(0, 2), { id: 'N2', type: 'front', sides: ['E3~m', 'R', 'B', 'L'] }] };
    const r = detachSeamEdge(one, 'E3~p', new Set(['N1']));
    expect(side(r.map, 'N1', 2)).not.toBe('E3~p');
    expect(side(r.map, 'N2', 0)).toBe('E3~m');
    expect(r.map.seams).toEqual(MAP.seams);
  });

  it('without "one edge only" a seam edge still moves as one line', () => {
    const d = startDrag(MAP, 'E3~p', 0.5, false, 'shift', { p: [250, 297], tol: 8 }, false, 'N1')!;
    expect(d.name).toBe('E3~p');
  });
});
