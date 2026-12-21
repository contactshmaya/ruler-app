import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { applyDrag, startDrag } from './drag';
import { moveGroup } from './rows';

const h = (y: number): [[number, number], [number, number]] => [[0, y], [600, y]];
const v = (x: number): [[number, number], [number, number]] => [[x, 0], [x, 600]];

// I29 (owner 12-10, hp10 / sh08): an upper door above a glass door share G; the glass door's bottom B has the
// drawer's top line K 2 px below it (two lines side by side, no seam).
const MAP: MapSpec = {
  lines: { T: h(100), G: h(200), B: h(400), K: h(402), D: h(500), L: v(0), R: v(600) },
  fronts: [
    { id: 'U', type: 'front', kind: 'door', sides: ['T', 'R', 'G', 'L'] },
    { id: 'GL', type: 'front', kind: 'glass', sides: ['G', 'R', 'B', 'L'] },
    { id: 'DR', type: 'front', kind: 'drawer', sides: ['K', 'R', 'D', 'L'] },
  ],
};

describe('move one edge only (I29)', () => {
  it('off: a line beside it moves too; on: only the grabbed line', () => {
    expect(moveGroup(MAP, 'B', true).follow).toContain('K');
    expect(moveGroup(MAP, 'B', true, true)).toEqual({ snap: ['B'], follow: [] });
    expect(moveGroup(MAP, 'B', false, true)).toEqual({ snap: ['B'], follow: [] });
  });

  it('a shared line: only the selected front\'s edge moves, the other front keeps the line', () => {
    const d = startDrag(MAP, 'G', 0.5, true, 'shift', { p: [300, 200], tol: 8 }, true, 'GL')!;
    expect(d.detachedFrom).toBe('G');
    const next = applyDrag(d, [0, 5]);
    const gl = next.fronts.find((f) => f.id === 'GL')!;
    const u = next.fronts.find((f) => f.id === 'U')!;
    expect(gl.sides[0]).not.toBe('G');
    expect(next.lines[gl.sides[0]]![0][1]).toBe(205);
    expect(u.sides[2]).toBe('G');
    expect(next.lines.G![0][1]).toBe(200);
  });

  it('without a selected front, the side the finger is on moves', () => {
    const d = startDrag(MAP, 'G', 0.5, true, 'shift', { p: [300, 197], tol: 8 }, true)!;
    const next = applyDrag(d, [0, -4]);
    expect(next.fronts.find((f) => f.id === 'U')!.sides[2]).not.toBe('G');
    expect(next.fronts.find((f) => f.id === 'GL')!.sides[0]).toBe('G');
  });

  it('off: the shared line moves both fronts, as before', () => {
    const d = startDrag(MAP, 'G', 0.5, true, 'shift', { p: [300, 200], tol: 8 }, false, 'GL')!;
    expect(d.detachedFrom).toBeNull();
    expect(applyDrag(d, [0, 5]).lines.G![0][1]).toBe(205);
  });
});

describe('add a front next to a seam (owner 12-11, own_075318 N6)', () => {
  it('the new front takes the seam edge on its own side', async () => {
    const { addFrontCorners } = await import('./ops');
    // seam S between an upper door (above, edge S~m at y 198.5) and a lower door (below, edge S~p at y 201.5)
    const map: MapSpec = {
      lines: { T: h(100), S: h(200), 'S~m': h(198.5), 'S~p': h(201.5), B: h(400), L: v(0), M: v(300), R: v(600) },
      fronts: [
        { id: 'UP', type: 'front', kind: 'door', sides: ['T', 'M', 'S~m', 'L'] },
        { id: 'LO', type: 'front', kind: 'door', sides: ['S~p', 'R', 'B', 'L'] },
      ],
      seams: [{ line: 'S', edges: { '1': 'S~p', '-1': 'S~m' }, gap_px: 3 }],
    };
    // tap a new upper door right of UP, its bottom corners on the lower door's edge S~p
    const r = addFrontCorners(map, [[300, 100], [600, 100], [600, 201.5], [300, 201.5]], 4)!;
    const f = r.map.fronts.find((x) => x.id === r.id)!;
    expect(f.sides[2]).toBe('S~m');
  });
});

describe('repair: a seam edge used from both sides (own_075318 N6)', () => {
  it('Split moves the front across the seam to its own edge', async () => {
    const { canSplitSeam, splitSeam } = await import('./seams');
    const map: MapSpec = {
      lines: { T: h(100), S: h(200), 'S~m': h(198.5), 'S~p': h(201.5), B: h(400), L: v(0), M: v(300), R: v(600) },
      fronts: [
        { id: 'UP', type: 'front', kind: 'door', sides: ['T', 'M', 'S~m', 'L'] },
        { id: 'LO', type: 'front', kind: 'door', sides: ['S~p', 'R', 'B', 'L'] },
        { id: 'N6', type: 'front', kind: 'door', sides: ['T', 'R', 'S~p', 'M'] },     // wrong edge: LO's
      ],
      seams: [{ line: 'S', edges: { '1': 'S~p', '-1': 'S~m' }, gap_px: 3 }],
    };
    expect(canSplitSeam(map, 'S~p')).toBe(true);
    expect(canSplitSeam(map, 'S~m')).toBe(false);
    const r = splitSeam(map, 'S~p')!;
    expect(r.map.fronts.find((f) => f.id === 'N6')!.sides[2]).toBe('S~m');
    expect(r.map.fronts.find((f) => f.id === 'LO')!.sides[0]).toBe('S~p');
  });
});
