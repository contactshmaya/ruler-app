// Keep-from-photo fill (owner 12-12, I35): a simple flood fill like a paint program's bucket.
// The carpenter taps an object in front of a door (a see-through chair back); pixels of similar colour that touch the tap,
// inside that door, are kept as in the photo. Everything else of the door is still painted.
// The engine already never paints inside `occluders` polygons, so a fill is written there as small rectangles
// (their union is exactly the filled pixels, holes included). `fills` keeps each fill apart so it can be redone or removed.
import type { MapSpec, Pt } from './schema';
import { hitFront, pointInPolygon, quads } from './geom';

/** RGBA pixels of the work image (row by row, 4 bytes a pixel). */
export interface Pixels { width: number; height: number; data: ArrayLike<number> }

/** One fill: rectangles [x0, y0, x1, y1] in image px (x1 / y1 exclusive). */
export interface Fill { id: string; front: string; seed: Pt; tol: number; rects: number[][] }

export const FILL_TOL_DEFAULT = 28;     // largest difference of one colour channel (0-255) from the tapped pixel
export const FILL_TOL_STEP = 10;
export const FILL_TOL_MIN = 4;
export const FILL_TOL_MAX = 120;
export const FILL_MAX_RECTS = 4000;     // more = the fill ran into noise; refuse rather than write a huge map

export function fillsOf(map: MapSpec): Fill[] {
  return ((map as unknown as Record<string, unknown>).fills as Fill[] | undefined) ?? [];
}

/** Pixels touching `seed` (4-neighbours) whose colour is within `tol` of the seed's, inside polygon `clip`. */
export function floodFill(px: Pixels, seed: Pt, tol: number, clip: Pt[]): { rects: number[][]; count: number } {
  const sx = Math.floor(seed[0]);
  const sy = Math.floor(seed[1]);
  const xs = clip.map((p) => p[0]);
  const ys = clip.map((p) => p[1]);
  const x0 = Math.max(0, Math.floor(Math.min(...xs)));
  const y0 = Math.max(0, Math.floor(Math.min(...ys)));
  const x1 = Math.min(px.width, Math.ceil(Math.max(...xs)));
  const y1 = Math.min(px.height, Math.ceil(Math.max(...ys)));
  const w = x1 - x0;
  const h = y1 - y0;
  if (w <= 0 || h <= 0 || sx < x0 || sx >= x1 || sy < y0 || sy >= y1) return { rects: [], count: 0 };
  const inside = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) inside[y * w + x] = pointInPolygon([x0 + x + 0.5, y0 + y + 0.5], clip) ? 1 : 0;
  const d = px.data;
  const si = (sy * px.width + sx) * 4;
  const r0 = d[si]!, g0 = d[si + 1]!, b0 = d[si + 2]!;
  const near = (i: number) => {
    const k = ((y0 + Math.floor(i / w)) * px.width + x0 + (i % w)) * 4;
    return Math.abs(d[k]! - r0) <= tol && Math.abs(d[k + 1]! - g0) <= tol && Math.abs(d[k + 2]! - b0) <= tol;
  };
  const mask = new Uint8Array(w * h);
  const start = (sy - y0) * w + (sx - x0);
  if (!inside[start]) return { rects: [], count: 0 };
  const stack = [start];
  mask[start] = 1;
  let count = 0;
  while (stack.length) {
    const i = stack.pop()!;
    count++;
    const x = i % w;
    const nb = [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w];
    for (const j of nb) {
      if (j < 0 || j >= w * h || mask[j] || !inside[j] || !near(j)) continue;
      mask[j] = 1;
      stack.push(j);
    }
  }
  return { rects: maskRects(mask, w, h, x0, y0), count };
}

/** Exact cover of a mask by rectangles: runs of each row, joined downwards while the run is the same. */
export function maskRects(mask: Uint8Array, w: number, h: number, ox = 0, oy = 0): number[][] {
  const out: number[][] = [];
  let open = new Map<string, number[]>();
  for (let y = 0; y <= h; y++) {
    const next = new Map<string, number[]>();
    if (y < h) {
      let x = 0;
      while (x < w) {
        if (!mask[y * w + x]) { x++; continue; }
        const a = x;
        while (x < w && mask[y * w + x]) x++;
        const key = `${a},${x}`;
        const r = open.get(key);
        if (r) { r[3] = oy + y + 1; next.set(key, r); open.delete(key); }
        else next.set(key, [ox + a, oy + y, ox + x, oy + y + 1]);
      }
    }
    for (const r of open.values()) out.push(r);
    open = next;
  }
  return out;
}

const rectPoly = (r: number[]): Pt[] => {
  const [x0 = 0, y0 = 0, x1 = 0, y1 = 0] = r;
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
};
const polyKey = (p: unknown) => JSON.stringify(p);

/** Set the fills and keep `occluders` in step: the old fills' rectangles out, the new ones in; other occluders stay. */
export function withFills(map: MapSpec, fills: Fill[]): MapSpec {
  const m = map as unknown as Record<string, unknown>;
  const old = new Set(fillsOf(map).flatMap((f) => f.rects.map((r) => polyKey(rectPoly(r)))));
  const kept = ((m.occluders as unknown[] | undefined) ?? []).filter((p) => !old.has(polyKey(p)));
  const occluders = [...kept, ...fills.flatMap((f) => f.rects.map(rectPoly))];
  const next: Record<string, unknown> = { ...m, fills, occluders };
  if (!fills.length) delete next.fills;
  if (!occluders.length) delete next.occluders;
  return next as unknown as MapSpec;
}

export type FillResult = { map: MapSpec; id: string; front: string; n: number } | { error: 'notOnFront' | 'tooNoisy' | 'nothing' };

/** New fill from a tap at `seed` (image px) inside the front under it. */
export function addFill(map: MapSpec, px: Pixels, seed: Pt, tol: number): FillResult {
  const front = hitFront(map, seed);
  const q = front ? quads(map).get(front) : null;
  if (!front || !q) return { error: 'notOnFront' };
  const r = floodFill(px, seed, tol, q);
  if (!r.count) return { error: 'nothing' };
  if (r.rects.length > FILL_MAX_RECTS) return { error: 'tooNoisy' };
  const fills = fillsOf(map);
  let k = fills.length + 1;
  while (fills.some((f) => f.id === `F${k}`)) k++;
  const id = `F${k}`;
  return { map: withFills(map, [...fills, { id, front, seed, tol, rects: r.rects }]), id, front, n: r.count };
}

/** Redo fill `id` with another tolerance (more / less of the object kept). */
export function refill(map: MapSpec, px: Pixels, id: string, tol: number): FillResult {
  const fills = fillsOf(map);
  const f = fills.find((x) => x.id === id);
  const q = f ? quads(map).get(f.front) : null;
  if (!f || !q) return { error: 'nothing' };
  const r = floodFill(px, f.seed, tol, q);
  if (!r.count) return { error: 'nothing' };
  if (r.rects.length > FILL_MAX_RECTS) return { error: 'tooNoisy' };
  return { map: withFills(map, fills.map((x) => (x.id === id ? { ...x, tol, rects: r.rects } : x))), id, front: f.front, n: r.count };
}

/** Remove every fill of `front` (or all fills when front is null). */
export function clearFills(map: MapSpec, front: string | null): MapSpec {
  const fills = fillsOf(map);
  const keep = front ? fills.filter((f) => f.front !== front) : [];
  return keep.length === fills.length ? map : withFills(map, keep);
}
