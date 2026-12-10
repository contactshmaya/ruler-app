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
