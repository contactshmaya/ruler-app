// Pure geometry of a map: corners from line intersections, line extents, hit tests. No DOM.
import type { Front, Line, MapSpec, Pt } from './schema';

export const sub = (a: Pt, b: Pt): Pt => [a[0] - b[0], a[1] - b[1]];
export const add = (a: Pt, b: Pt): Pt => [a[0] + b[0], a[1] + b[1]];
export const mul = (a: Pt, k: number): Pt => [a[0] * k, a[1] * k];
export const dot = (a: Pt, b: Pt): number => a[0] * b[0] + a[1] * b[1];
export const cross = (a: Pt, b: Pt): number => a[0] * b[1] - a[1] * b[0];
export const len = (a: Pt): number => Math.hypot(a[0], a[1]);

/** Unit direction p -> q. */
export function dir(l: Line): Pt {
  const d = sub(l[1], l[0]);
  const n = len(d) || 1;
  return [d[0] / n, d[1] / n];
}

/** Left normal of p -> q (same convention as the engine: (-dy, dx)). */
export function normal(l: Line): Pt {
  const u = dir(l);
  return [-u[1], u[0]];
}

/** Intersection of two infinite lines (same maths as the engine's quads.intersect). null if parallel. */
export function intersect(l1: Line, l2: Line): Pt | null {
  const da = sub(l1[1], l1[0]);
  const db = sub(l2[1], l2[0]);
  const den = cross(da, db);
  if (Math.abs(den) < 1e-9) return null;
  const t = cross(sub(l2[0], l1[0]), db) / den;
  return add(l1[0], mul(da, t));
}

/** Corners [top-left, top-right, bottom-right, bottom-left]; sides = [top, right, bottom, left]. */
export function quad(map: MapSpec, f: Front): Pt[] | null {
  const [t, r, b, l] = f.sides.map((s) => map.lines[s]);
  if (!t || !r || !b || !l) return null;
  const c = [intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)];
  return c.every((p) => p !== null) ? (c as Pt[]) : null;
}

export function quads(map: MapSpec): Map<string, Pt[]> {
  const out = new Map<string, Pt[]>();
  for (const f of map.fronts) {
    const q = quad(map, f);
    if (q) out.set(f.id, q);
  }
  return out;
}

export function centroid(pts: Pt[]): Pt {
  let x = 0, y = 0;
  for (const p of pts) { x += p[0]; y += p[1]; }
  return [x / pts.length, y / pts.length];
}

export function polygonArea(pts: Pt[]): number {
  let a = 0;
  for (let i = 0; i < pts.length; i++) a += cross(pts[i]!, pts[(i + 1) % pts.length]!);
  return Math.abs(a) / 2;
}

/** Fronts that use a line, with the index of the side (0 top, 1 right, 2 bottom, 3 left). */
export function lineUsers(map: MapSpec, name: string): { front: Front; side: number }[] {
  const out: { front: Front; side: number }[] = [];
  for (const f of map.fronts) f.sides.forEach((s, i) => { if (s === name) out.push({ front: f, side: i }); });
  return out;
}

export function usedLines(map: MapSpec): string[] {
  const s = new Set<string>();
  for (const f of map.fronts) for (const n of f.sides) s.add(n);
  return [...s].filter((n) => n in map.lines);
}

/** The visible piece of a line: from the first to the last front corner on it (lines themselves are infinite). */
export function lineExtent(map: MapSpec, name: string, qs: Map<string, Pt[]> = quads(map)): Line | null {
  const l = map.lines[name];
  if (!l) return null;
  const u = dir(l);
  let lo = Infinity, hi = -Infinity;
  for (const { front, side } of lineUsers(map, name)) {
    const q = qs.get(front.id);
    if (!q) continue;
    // corners on side i: top = 0,1 · right = 1,2 · bottom = 2,3 · left = 3,0
    for (const c of [q[side]!, q[(side + 1) % 4]!]) {
      const t = dot(sub(c, l[0]), u);
      lo = Math.min(lo, t); hi = Math.max(hi, t);
    }
  }
  if (!isFinite(lo)) return [l[0], l[1]];
  return [add(l[0], mul(u, lo)), add(l[0], mul(u, hi))];
}

/** Distance from p to segment a-b, and the position t (0..1) of the closest point. */
export function distToSegment(p: Pt, s: Line): { d: number; t: number } {
  const d = sub(s[1], s[0]);
  const L2 = dot(d, d);
  const t = L2 > 0 ? Math.max(0, Math.min(1, dot(sub(p, s[0]), d) / L2)) : 0;
  return { d: len(sub(p, add(s[0], mul(d, t)))), t };
}

/** Signed distance of p from the infinite line (positive on the left-normal side). */
export function signedDist(p: Pt, l: Line): number {
  return dot(sub(p, l[0]), normal(l));
}

export function pointInPolygon(p: Pt, poly: Pt[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const a = poly[i]!, b = poly[j]!;
    if (a[1] > p[1] !== b[1] > p[1] && p[0] < ((b[0] - a[0]) * (p[1] - a[1])) / (b[1] - a[1]) + a[0]) inside = !inside;
  }
  return inside;
}

/** Nearest used line within tol (image px) of p, with the grab position t along its extent. */
export function hitLine(map: MapSpec, p: Pt, tolPx: number): { name: string; t: number; d: number } | null {
  const qs = quads(map);
  let best: { name: string; t: number; d: number } | null = null;
  for (const n of usedLines(map)) {
    const e = lineExtent(map, n, qs);
    if (!e) continue;
    const { d, t } = distToSegment(p, e);
    if (d <= tolPx && (!best || d < best.d)) best = { name: n, t, d };
  }
  return best;
}

/** Smallest front containing p (small fronts inside big ones stay reachable). */
export function hitFront(map: MapSpec, p: Pt): string | null {
  const hits: { id: string; a: number }[] = [];
  for (const [id, q] of quads(map)) if (pointInPolygon(p, q)) hits.push({ id, a: polygonArea(q) });
  // a front marked as standing behind another one under the finger is not the one tapped (I8)
  const ids = new Set(hits.map((h) => h.id));
  const behind = new Map(map.fronts.map((f) => [f.id, f.behind ?? []] as const));
  const front = hits.filter((h) => !(behind.get(h.id) ?? []).some((b) => ids.has(b)));
  const pool = front.length ? front : hits;
  pool.sort((x, y) => x.a - y.a);
  return pool[0]?.id ?? null;
}

/** Angle between two lines in degrees, 0..90 (direction-free). */
export function angleBetween(a: Line, b: Line): number {
  const c = Math.abs(dot(dir(a), dir(b)));
  return (Math.acos(Math.min(1, c)) * 180) / Math.PI;
}

/** Largest distance of segment s's ends from the infinite line l. */
export function maxOffset(s: Line, l: Line): number {
  return Math.max(Math.abs(signedDist(s[0], l)), Math.abs(signedDist(s[1], l)));
}

/** How far a line moved, in px: the larger move of its two visible ends, measured across the old line. */
export function moveSize(before: Line, after: Line, extent: Line | null = null): number {
  const e = extent ?? before;
  const u = dir(before);
  const proj = (p: Pt): Pt => add(before[0], mul(u, dot(sub(p, before[0]), u)));
  // positions on the old line where the extent ends sit; measure the new line's offset there
  return Math.max(...e.map((p) => {
    const q = proj(p);
    const hit = intersect(after, [q, add(q, normal(before))]);
    return hit ? len(sub(hit, q)) : Infinity;
  }));
}
