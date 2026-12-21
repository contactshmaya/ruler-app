import { describe, expect, it } from 'vitest';
import { addFill, clearFills, fillsOf, floodFill, maskRects, refill, type Pixels } from './fill';
import type { MapSpec } from './schema';
import { parseMap } from './schema';

// Synthetic 20 x 20 image: grey door, a dark "chair back" frame (ring) with door seen through its middle.
function image(): Pixels {
  const w = 20, h = 20;
  const data = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const ring = x >= 4 && x < 14 && y >= 4 && y < 14 && !(x >= 7 && x < 11 && y >= 7 && y < 11);
    const v = ring ? 40 : 200;
    const k = (y * w + x) * 4;
    data[k] = v; data[k + 1] = v; data[k + 2] = v + (ring && x === 13 ? 30 : 0); data[k + 3] = 255;
  }
  return { width: w, height: h, data };
}

function doorMap(): MapSpec {
  const r = parseMap({
    lines: { T: [[0, 0], [20, 0]], B: [[0, 18], [20, 18]], L: [[0, 0], [0, 20]], R: [[18, 0], [18, 20]] },
    fronts: [{ id: 'N1', type: 'front', sides: ['T', 'R', 'B', 'L'] }],
    occluders: [[[1, 1], [2, 1], [2, 2], [1, 2]]],
  });
  if (!r.ok) throw new Error('bad test map');
  return r.map;
}

const area = (rects: number[][]) => rects.reduce((s, r) => s + (r[2]! - r[0]!) * (r[3]! - r[1]!), 0);

describe('keep-from-photo fill (I35)', () => {
  it('rectangles cover a mask exactly, holes included', () => {
    const m = new Uint8Array([1, 1, 1, 1, 0, 1, 1, 1, 1]);
    const rects = maskRects(m, 3, 3);
    expect(area(rects)).toBe(8);
    expect(rects.some((r) => r[0]! <= 1 && r[2]! > 1 && r[1]! <= 1 && r[3]! > 1)).toBe(false);
  });

  it('fills the ring only: the door seen through it stays paintable', () => {
    const q: [number, number][] = [[0, 0], [18, 0], [18, 18], [0, 18]];
    const r = floodFill(image(), [5, 5], 10, q);
    expect(r.count).toBe(100 - 16 - 10);     // ring minus the bluer column at x = 13 (10 px, outside the tolerance)
    const r2 = floodFill(image(), [5, 5], 40, q);
    expect(r2.count).toBe(100 - 16);
    expect(area(r2.rects)).toBe(84);
  });

  it('stays inside the tapped front', () => {
    const r = floodFill(image(), [1, 1], 10, [[0, 0], [3, 0], [3, 3], [0, 3]]);
    expect(r.count).toBe(9);
  });

  it('writes occluders, redoes with another tolerance and clears, keeping other occluders', () => {
    const px = image();
    const a = addFill(doorMap(), px, [5, 5], 10);
    if ('error' in a) throw new Error(a.error);
    const occ = (m: MapSpec) => (m as unknown as { occluders?: unknown[] }).occluders ?? [];
    expect(fillsOf(a.map)).toHaveLength(1);
    expect(occ(a.map).length).toBe(1 + fillsOf(a.map)[0]!.rects.length);
    const b = refill(a.map, px, a.id, 40);
    if ('error' in b) throw new Error(b.error);
    expect(occ(b.map).length).toBe(1 + fillsOf(b.map)[0]!.rects.length);
    expect(fillsOf(b.map)[0]!.tol).toBe(40);
    const c = clearFills(b.map, 'N1');
    expect(fillsOf(c)).toHaveLength(0);
    expect(occ(c)).toEqual([[[1, 1], [2, 1], [2, 2], [1, 2]]]);
  });

  it('refuses a tap outside every front', () => {
    const r = addFill(doorMap(), image(), [19, 19], 10);
    expect(r).toEqual({ error: 'notOnFront' });
  });
});
