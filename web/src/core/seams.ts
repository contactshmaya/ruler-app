// Seam pairs in the editor (D-78, direction D-44): a seam between two fronts is usually two edges with a small gap.
// A line shared by fronts on both sides can be turned into a seam: a centre line + one edge line per side
// (map format d42-1: seams[] = { line, edges: { '1': '<line>~p', '-1': '<line>~m' }, gap_px }). The two edges move
// together by default; "one edge only" moves just the grabbed edge. No DOM.
import type { Line, MapSpec, Pt } from './schema';
import { add, angleBetween, centroid, dir, dot, lineExtent, maxOffset, mul, normal, quads, sub } from './geom';
import { round1, seamPartners } from './rows';

/** Starting gap between the two edges of a new seam (image px). The photo snap then places each edge. */
export const SEAM_GAP_PX = 3;

/** Which side of line `l` the point is on: +1 (along its normal), -1, or 0 (on it). */
function side(l: Line, p: Pt): number {
  const s = dot(sub(p, l[0]), normal(l));
  return Math.abs(s) < 1e-6 ? 0 : Math.sign(s);
}

/** The seam record `name` belongs to (as centre or edge), if any. */
export function seamOf(map: MapSpec, name: string) {
  return (map.seams ?? []).find((s) => s.line === name || Object.values(s.edges).includes(name)) ?? null;
}

/** Fronts using line `name`, split by the side of the line they lie on. */
function usersBySide(map: MapSpec, name: string): { plus: string[]; minus: string[] } {
  const l = map.lines[name];
  const out = { plus: [] as string[], minus: [] as string[] };
  if (!l) return out;
  const qs = quads(map);
  for (const f of map.fronts) {
    if (!f.sides.includes(name)) continue;
    const q = qs.get(f.id);
    if (!q) continue;
    const sd = side(l, centroid(q));
    if (sd > 0) out.plus.push(f.id);
    else if (sd < 0) out.minus.push(f.id);
  }
  return out;
}

/** Twin lines: two lines this close (and this parallel) count as one boundary (same as ops "same boundary"). */
export const TWIN_DIST_PX = 6;
export const TWIN_ANGLE_DEG = 3;

function shared(map: MapSpec, name: string): boolean {
  const u = usersBySide(map, name);
  return u.plus.length > 0 && u.minus.length > 0;
}

/**
 * The twin of line `name`: another line lying on top of it (≤ 6 px, ≤ 3°, overlapping along it) whose fronts are on
 * the other side. E.g. bs05: T3's right edge VMR and T5's left edge VR3 – one boundary drawn as two lines.
 */
export function twinOf(map: MapSpec, name: string): string | null {
  const l = map.lines[name];
  if (!l || seamPartners(map, name).length) return null;
  const me = usersBySide(map, name);
  const mySide = me.plus.length && !me.minus.length ? 1 : me.minus.length && !me.plus.length ? -1 : 0;
  if (!mySide) return null;
  const qs = quads(map);
  const el = lineExtent(map, name, qs);
  if (!el) return null;
  const u = dir(l);
  const span = (e: Line) => [dot(e[0], u), dot(e[1], u)].sort((a, b) => a - b) as [number, number];
  const [a0, a1] = span(el);
  for (const n of Object.keys(map.lines)) {
    if (n === name || seamPartners(map, n).length) continue;
    const ln = map.lines[n]!;
    const en = lineExtent(map, n, qs);
    if (!en || angleBetween(l, ln) > TWIN_ANGLE_DEG) continue;
    if (maxOffset(en, l) > TWIN_DIST_PX || maxOffset(el, ln) > TWIN_DIST_PX) continue;
    const [b0, b1] = span(en);
    if (Math.min(a1, b1) - Math.max(a0, b0) <= 0) continue;          // end to end, not side by side
    // its fronts, seen from `name`, are all on the other side
    const other = map.fronts.filter((f) => f.sides.includes(n)).map((f) => qs.get(f.id)).filter((q): q is Pt[] => !!q);
    if (other.length && other.every((q) => side(l, centroid(q)) === -mySide)) return n;
  }
  return null;
}

/**
 * A seam edge that fronts on BOTH sides use (owner 12-11, own_075318: N6 was added on the edge of the doors below it).
 * Returns the partner edge and the fronts that belong on it, or null.
 */
function crossed(map: MapSpec, name: string): { partner: string; movers: string[] } | null {
  const s = seamOf(map, name);
  const c = s && map.lines[s.line];
  const l = map.lines[name];
  if (!s || !c || !l || s.line === name) return null;
  const partner = Object.values(s.edges).find((e) => e !== name);
  if (!partner || !map.lines[partner]) return null;
  const off = (dot(sub(l[0], c[0]), normal(c)) + dot(sub(l[1], c[0]), normal(c))) / 2;
  const mine = off > 0 ? 1 : off < 0 ? -1 : s.edges['1'] === name ? 1 : -1;
  const qs = quads(map);
  const movers = map.fronts.filter((f) => {
    const q = f.sides.includes(name) ? qs.get(f.id) : undefined;
    return q ? side(c, centroid(q)) === -mine : false;
  }).map((f) => f.id);
  return movers.length ? { partner, movers } : null;
}

/** A line can become a seam when fronts use it from both sides, or it has a twin; and it is not part of a seam yet. */
export function canSplitSeam(map: MapSpec, name: string): boolean {
  if (crossed(map, name)) return true;
  if (!map.lines[name] || seamPartners(map, name).length) return false;
  return shared(map, name) || twinOf(map, name) !== null;
}

/** Every line that can become a seam (a twin pair counted once). */
export function splittableSeams(map: MapSpec): string[] {
  const out: string[] = [];
  const taken = new Set<string>();
  for (const n of Object.keys(map.lines)) {
    if (taken.has(n) || !canSplitSeam(map, n)) continue;
    out.push(n);
    const t = shared(map, n) ? null : twinOf(map, n);
    if (t) taken.add(t);
  }
  return out;
}

/** Make a seam of two twin lines: a centre line between them; each keeps its fronts (pushed apart if they touch). */
function twinSeam(map: MapSpec, a: string, b: string, gap: number): { map: MapSpec; edges: [string, string] } {
  const la = map.lines[a]!;
  let lb = map.lines[b]!;
  if (dot(dir(la), dir(lb)) < 0) lb = [lb[1], lb[0]];
  const mid = (p: Pt, q: Pt): Pt => [round1((p[0] + q[0]) / 2), round1((p[1] + q[1]) / 2)];
  const c: Line = [mid(la[0], lb[0]), mid(la[1], lb[1])];
  const cName = freeName(map, `${a}~c`);
  // which line is on the + side of the centre: the one whose fronts are there
  const qs = quads(map);
  const fa = map.fronts.find((f) => f.sides.includes(a));
  const aPlus = fa && qs.get(fa.id) ? side(c, centroid(qs.get(fa.id)!)) > 0 : true;
  const [plus, minus] = aPlus ? [a, b] : [b, a];
  const lines = { ...map.lines, [cName]: c };
  const n = normal(c);
  const off = (l: Line) => dot(sub([(l[0][0] + l[1][0]) / 2, (l[0][1] + l[1][1]) / 2], c[0]), n);
  if (off(lines[plus]!) - off(lines[minus]!) < 1) {
    // touching or crossed: start them `gap` apart around the centre, so each can be seen and placed
    const put = (l: Line, d: number): Line => l.map((p) => {
      const q = add(p, mul(n, d - dot(sub(p, c[0]), n)));
      return [round1(q[0]), round1(q[1])] as Pt;
    }) as Line;
    lines[plus] = put(lines[plus]!, gap / 2);
    lines[minus] = put(lines[minus]!, -gap / 2);
  }
  const next: MapSpec = { ...map, lines, seams: [...(map.seams ?? []), { line: cName, edges: { '1': plus, '-1': minus }, gap_px: gap }] };
  return { map: refreshSeamGaps(next), edges: [plus, minus] };
}

function freeName(map: MapSpec, base: string): string {
  if (!(base in map.lines)) return base;
  let k = 2;
  while (`${base}${k}` in map.lines) k++;
  return `${base}${k}`;
}

/**
 * Turn line `name` into a seam: two edge lines `gap` px apart around it, each front taking the edge on its own side.
 * The centre line stays (as the seam's line). Returns null when the line has fronts on one side only, or is a seam.
 */
export function splitSeam(map: MapSpec, name: string, gap = SEAM_GAP_PX): { map: MapSpec; edges: [string, string] } | null {
  if (!canSplitSeam(map, name)) return null;
  const x = crossed(map, name);
  if (x) {
    // repair: the fronts across the seam go to the partner edge (theirs), so the two sides are apart again
    const fronts = map.fronts.map((f) => x.movers.includes(f.id)
      ? { ...f, sides: f.sides.map((n) => (n === name ? x.partner : n)) as typeof f.sides } : f);
    return { map: refreshSeamGaps({ ...map, fronts }), edges: [name, x.partner] };
  }
  if (!shared(map, name)) return twinSeam(map, name, twinOf(map, name)!, gap);
  const l = map.lines[name]!;
  const u = usersBySide(map, name);
  const n = normal(l);
  const shift = (d: number): Line => l.map((p) => {
    const q = add(p, mul(n, d));
    return [round1(q[0]), round1(q[1])] as Pt;
  }) as Line;
  const pName = freeName(map, `${name}~p`);
  const mName = freeName({ ...map, lines: { ...map.lines, [pName]: l } }, `${name}~m`);
  const plus = new Set(u.plus), minus = new Set(u.minus);
  const fronts = map.fronts.map((f) => {
    if (!plus.has(f.id) && !minus.has(f.id)) return f;
    const to = plus.has(f.id) ? pName : mName;
    return { ...f, sides: f.sides.map((s) => (s === name ? to : s)) as [string, string, string, string] };
  });
  const fixed = map.fixed_lines;
  const next: MapSpec = {
    ...map,
    lines: { ...map.lines, [pName]: shift(gap / 2), [mName]: shift(-gap / 2) },
    fronts,
    seams: [...(map.seams ?? []), { line: name, edges: { '1': pName, '-1': mName }, gap_px: gap }],
    ...(fixed?.includes(name) ? { fixed_lines: [...fixed, pName, mName] } : {}),
  };
  return { map: next, edges: [pName, mName] };
}

/** Split every line that can be split (one undo step in the store). */
export function splitAllSeams(map: MapSpec, gap = SEAM_GAP_PX): { map: MapSpec; edges: string[] } {
  let m = map;
  const edges: string[] = [];
  for (const n of splittableSeams(map)) {
    const r = splitSeam(m, n, gap);
    if (r) { m = r.map; edges.push(...r.edges); }
  }
  return { map: m, edges };
}

/** Gap between a seam's two edges at the middle of its centre line (image px), or null. */
export function seamGap(map: MapSpec, name: string): number | null {
  const s = seamOf(map, name);
  if (!s) return null;
  const [a, b] = [s.edges['1'], s.edges['-1']].map((x) => (x ? map.lines[x] : undefined));
  const c = map.lines[s.line];
  if (!a || !b || !c) return null;
  const mid: Pt = [(c[0][0] + c[1][0]) / 2, (c[0][1] + c[1][1]) / 2];
  const off = (l: Line) => dot(sub(mid, l[0]), normal(l));
  return Math.round(Math.abs(off(a) - off(b)) * 10) / 10;
}

/** Keep each seam's gap_px in step with its edges (after a nudge or a one-edge drag). */
export function refreshSeamGaps(map: MapSpec): MapSpec {
  if (!map.seams?.length) return map;
  let changed = false;
  const seams = map.seams.map((s) => {
    const g = seamGap(map, s.line);
    if (g === null || g === s.gap_px) return s;
    changed = true;
    return { ...s, gap_px: g };
  });
  return changed ? { ...map, seams } : map;
}

/** Which way the nudge arrows move line `name`: across a mostly horizontal line = up / down, else left / right. */
export function nudgeAxis(map: MapSpec, name: string): 'y' | 'x' | null {
  const l = map.lines[name];
  if (!l) return null;
  return Math.abs(l[1][0] - l[0][0]) >= Math.abs(l[1][1] - l[0][1]) ? 'y' : 'x';
}

/**
 * A photo-snapped edge is kept only if it stays on its own side of the seam's centre line, at least `minPx` away
 * (two edges snapped onto the same photo line would close the gap the seam is there to keep).
 */
export function keepsSide(map: MapSpec, edgeName: string, snapped: Line, minPx = 0.5): boolean {
  const s = seamOf(map, edgeName);
  if (!s) return true;
  const sign = s.edges['1'] === edgeName ? 1 : s.edges['-1'] === edgeName ? -1 : 0;
  const c = map.lines[s.line];
  if (!sign || !c) return true;
  const mid: Pt = [(snapped[0][0] + snapped[1][0]) / 2, (snapped[0][1] + snapped[1][1]) / 2];
  return dot(sub(mid, c[0]), normal(c)) * sign >= minPx;
}

/**
 * Precise mapping (owner 12-12): a new front drawn against an existing line gets its own edge line `edge`, and the two
 * become a seam. The existing line never moves: if the new edge lies on it (or across it), only the new edge is put
 * `gap` px away on its own front's side. The centre line sits half way between them.
 */
export function pairWithEdge(map: MapSpec, old: string, edge: string, frontId: string, gap = SEAM_GAP_PX): MapSpec {
  const lo = map.lines[old];
  let le = map.lines[edge];
  const f = map.fronts.find((x) => x.id === frontId);
  const q = f && quads(map).get(frontId);
  if (!lo || !le || !q) return map;
  const n = normal(lo);
  const mine = side(lo, centroid(q)) || 1;
  if (dot(dir(lo), dir(le)) < 0) le = [le[1], le[0]];
  const off = (p: Pt) => dot(sub(p, lo[0]), n) * mine;            // > 0 = on the new front's side
  if (Math.min(off(le[0]), off(le[1])) < 1) {
    le = le.map((p) => {
      const r = add(p, mul(n, mine * (gap - off(p))));
      return [round1(r[0]), round1(r[1])] as Pt;
    }) as Line;
  }
  const c: Line = [0, 1].map((i) => [round1((lo[i]![0] + le![i]![0]) / 2), round1((lo[i]![1] + le![i]![1]) / 2)] as Pt) as Line;
  const cName = freeName({ ...map, lines: { ...map.lines, [edge]: le } }, `${old}~c`);
  const edges = mine > 0 ? { '1': edge, '-1': old } : { '1': old, '-1': edge };
  // the centre line's normal follows the old line (same direction), so its sides match
  const next: MapSpec = { ...map, lines: { ...map.lines, [edge]: le, [cName]: c }, seams: [...(map.seams ?? []), { line: cName, edges, gap_px: gap }] };
  return refreshSeamGaps(next);
}

/** True if every front using line `name` lies on the other side of it from point `p` (a new front across the line). */
export function acrossFrom(map: MapSpec, name: string, p: Pt): boolean {
  const l = map.lines[name];
  if (!l) return false;
  const u = usersBySide(map, name);
  const me = side(l, p);
  if (!me) return false;
  return me > 0 ? u.minus.length > 0 && !u.plus.length : u.plus.length > 0 && !u.minus.length;
}
