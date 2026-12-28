// Front operations: split, join, add, delete, set type. Pure functions returning a new map. No DOM.
import type { Front, Line, MapSpec, Pt } from './schema';
import { add, angleBetween, lineExtent, maxOffset, mul, polygonArea, quad, quads, signedDist, usedLines } from './geom';
import { round1, seamPartners } from './rows';
import { acrossFrom, pairWithEdge, seamOf } from './seams';
import { fillsOf } from './fill';

// opening (I23, D-69): a hole in a run of fronts – a missing front or space for a future built-in appliance; the
// carpenter decides before the render (door = paint it, left out of the quote = leave it)
// appliance (I26, owner 2026-12-05): fridge, oven … never painted; fronts can stand behind it
export type FrontKind = 'door' | 'drawer' | 'panel' | 'glass' | 'plinth' | 'opening' | 'appliance' | 'other';
export const SETTABLE_KINDS: Exclude<FrontKind, 'other'>[] = ['door', 'drawer', 'panel', 'glass', 'plinth', 'opening', 'appliance'];

/** What the editor shows a front as. Glass doors stay as they are unless switched to a front (architecture §8). */
export function frontKind(f: Front): FrontKind {
  const t = f.type ?? 'front';
  if (t === 'glass') return 'glass';
  if (t === 'plinth') return 'plinth';
  if (t === 'opening') return 'opening';
  if (t === 'appliance') return 'appliance';
  if (t === 'panel' || (t === 'front' && f.kind === 'panel')) return 'panel';
  if (t === 'front') return f.kind === 'drawer' ? 'drawer' : 'door';
  return 'other';   // frame, recess … shown, not changed here
}

/** Painted in the quick preview: door, drawer, panel (glass and other parts keep the photo). */
export const isPainted = (f: Front): boolean => ['door', 'drawer', 'panel'].includes(frontKind(f));

export function setFrontKind(map: MapSpec, id: string, k: Exclude<FrontKind, 'other'>): MapSpec {
  const fronts = map.fronts.map((f) => {
    if (f.id !== id) return f;
    if (k === 'glass') return { ...f, type: 'glass', kind: f.kind === 'drawer' ? 'drawer' : 'door' };
    if (k === 'panel') return { ...f, type: 'panel', kind: 'panel' };
    if (k === 'plinth') return { ...f, type: 'plinth', kind: 'plinth' };
    if (k === 'opening') return { ...f, type: 'opening', kind: 'opening' };
    if (k === 'appliance') return { ...f, type: 'appliance', kind: 'appliance' };
    return { ...f, type: 'front', kind: k };
  });
  return { ...map, fronts };
}

export function uniqueName(taken: Iterable<string>, prefix: string): string {
  const s = new Set(taken);
  for (let i = 1; ; i++) if (!s.has(`${prefix}${i}`)) return `${prefix}${i}`;
}

const r = (p: Pt): Pt => [round1(p[0]), round1(p[1])];
const mid = (a: Pt, b: Pt): Pt => mul(add(a, b), 0.5);

/** Split a front in two halves: 'v' = left | right (new upright line), 'h' = top / bottom (new level line). */
export function splitFront(map: MapSpec, id: string, how: 'v' | 'h'): { map: MapSpec; line: string; ids: [string, string] } | null {
  const f = map.fronts.find((x) => x.id === id);
  const q = f && quad(map, f);
  if (!f || !q) return null;
  const [tl, tr, br, bl] = q as [Pt, Pt, Pt, Pt];
  const line = uniqueName(Object.keys(map.lines), 'E');
  const newLine: Line = how === 'v' ? [r(mid(tl, tr)), r(mid(bl, br))] : [r(mid(tl, bl)), r(mid(tr, br))];
  const ids = map.fronts.map((x) => x.id);
  const a = uniqueName(ids, `${id}.`);
  const b = uniqueName([...ids, a], `${id}.`);
  const [T, R, B, L] = f.sides;
  const fa: Front = { ...f, id: a, sides: how === 'v' ? [T, line, B, L] : [T, R, line, L] };
  const fb: Front = { ...f, id: b, sides: how === 'v' ? [T, R, B, line] : [line, R, B, L] };
  const fronts = map.fronts.flatMap((x) => (x.id === id ? [fa, fb] : [x]));
  return { map: pruneCovers({ ...map, lines: { ...map.lines, [line]: newLine }, fronts }, { [id]: [a, b] }), line, ids: [a, b] };
}

/** Two sides are "the same boundary": one line, a seam's edges, or two lines on top of each other (≤ 6 px, ≤ 3°). */
function sameBoundary(map: MapSpec, a: string, b: string, qs = quads(map)): boolean {
  if (a === b || seamPartners(map, a).includes(b)) return true;
  const la = map.lines[a], lb = map.lines[b];
  const ea = lineExtent(map, a, qs), eb = lineExtent(map, b, qs);
  return !!(la && lb && ea && eb && angleBetween(la, lb) <= 3 && maxOffset(eb, la) <= 6 && maxOffset(ea, lb) <= 6);
}

/** Join two neighbouring fronts into one (keeps the first front's id, type and kind). null if not neighbours. */
export function joinFronts(map: MapSpec, idA: string, idB: string): MapSpec | null {
  const A = map.fronts.find((x) => x.id === idA);
  const B = map.fronts.find((x) => x.id === idB);
  if (!A || !B || A === B) return null;
  const qs = quads(map);
  const [aT, aR, aB, aL] = A.sides;
  const [bT, bR, bB, bL] = B.sides;
  let sides: [string, string, string, string] | null = null;
  if (sameBoundary(map, aR, bL, qs)) sides = [aT, bR, aB, aL];        // B right of A
  else if (sameBoundary(map, aL, bR, qs)) sides = [aT, aR, aB, bL];   // B left of A
  else if (sameBoundary(map, aB, bT, qs)) sides = [aT, aR, bB, aL];   // B below A
  else if (sameBoundary(map, aT, bB, qs)) sides = [bT, aR, aB, aL];   // B above A
  if (!sides) return null;
  const fronts = map.fronts.filter((x) => x.id !== idB).map((x) => (x.id === idA ? { ...x, sides } : x));
  return pruneCovers({ ...map, fronts }, { [idB]: [idA] });
}

/** New front from two opposite corners (image px): four new level / upright lines. */
export function addFront(map: MapSpec, p0: Pt, p1: Pt): { map: MapSpec; id: string } {
  const [x0, x1] = [Math.min(p0[0], p1[0]), Math.max(p0[0], p1[0])].map(round1) as [number, number];
  const [y0, y1] = [Math.min(p0[1], p1[1]), Math.max(p0[1], p1[1])].map(round1) as [number, number];
  const taken = Object.keys(map.lines);
  const names: string[] = [];
  for (let i = 0; i < 4; i++) names.push(uniqueName([...taken, ...names], 'E'));
  const [T, R, B, L] = names as [string, string, string, string];
  const lines: Record<string, Line> = {
    ...map.lines,
    [T]: [[x0, y0], [x1, y0]],
    [R]: [[x1, y0], [x1, y1]],
    [B]: [[x0, y1], [x1, y1]],
    [L]: [[x0, y0], [x0, y1]],
  };
  const id = uniqueName(map.fronts.map((f) => f.id), 'N');
  return { map: { ...map, lines, fronts: [...map.fronts, { id, type: 'front', kind: 'door', sides: [T, R, B, L] }] }, id };
}

export const MIN_FRONT_AREA = 64;   // image px²: smaller is a mis-tap

/**
 * Add a front from 4 tapped corners, in any order (for fronts seen at an angle, e.g. a side panel).
 * Each tap within `tol` of an existing front corner lands exactly on it; a side whose two corners both lie
 * within `tol` of a line already in use reuses that line (so it moves with its neighbours). Null if the
 * 4 points don't make a convex shape.
 * `ownEdges` (precise mapping, owner 12-12): such a side gets its own edge line instead, paired with the existing line
 * as a seam; the existing line and its fronts never move.
 */
export function addFrontCorners(map: MapSpec, taps: Pt[], tol: number, ownEdges = false): { map: MapSpec; id: string; reused: string[] } | null {
  if (taps.length !== 4) return null;
  const corners = [...quads(map).values()].flat();
  const pts = taps.map((p) => {
    let best: Pt = p, bd = tol;
    for (const c of corners) {
      const d = Math.hypot(c[0] - p[0], c[1] - p[1]);
      if (d <= bd) { best = c; bd = d; }
    }
    return [round1(best[0]), round1(best[1])] as Pt;
  });
  const q = orderCorners(pts);
  if (!q) return null;
  const taken = Object.keys(map.lines);
  const lines: Record<string, Line> = { ...map.lines };
  const sides: string[] = [];
  const reused: string[] = [];
  const used = usedLines(map);
  const pairs: [string, string][] = [];   // [existing line, new own edge]
  const mid: Pt = [q.reduce((s, p) => s + p[0], 0) / 4, q.reduce((s, p) => s + p[1], 0) / 4];
  for (let i = 0; i < 4; i++) {
    const a = q[i]!, b = q[(i + 1) % 4]!;
    const hit = used
      .map((n) => ({ n, d: Math.max(Math.abs(signedDist(a, map.lines[n]!)), Math.abs(signedDist(b, map.lines[n]!))) }))
      .filter((x) => x.d <= tol && !sides.includes(x.n))
      .sort((x, y) => x.d - y.d)[0];
    if (hit && ownEdges && !seamOf(map, hit.n) && acrossFrom(map, hit.n, mid)) {
      const n = uniqueName([...taken, ...sides], 'E');
      lines[n] = [a, b];
      sides.push(n);
      pairs.push([hit.n, n]);
    } else if (hit) {
      const n = seamEdgeFor(map, hit.n, q);
      sides.push(n);
      reused.push(n);
    } else {
      const n = uniqueName([...taken, ...sides], 'E');
      lines[n] = [a, b];
      sides.push(n);
    }
  }
  const next: MapSpec = { ...map, lines };
  const id = uniqueName(map.fronts.map((f) => f.id), 'N');
  const front: Front = { id, type: 'front', kind: 'door', sides: sides as [string, string, string, string] };
  const qq = quad(next, front);
  if (!qq || polygonArea(qq) < MIN_FRONT_AREA || !isConvex(qq)) return null;
  let out: MapSpec = { ...next, fronts: [...map.fronts, front] };
  for (const [old, edge] of pairs) out = pairWithEdge(out, old, edge, id);
  return { map: out, id, reused };
}

/**
 * A new front that reuses a line of a seam (owner 12-11, own_075318 N6) takes the seam edge on its own side, never
 * the edge of the front across the seam (that left two fronts on one edge line: no gap, nothing to split).
 */
function seamEdgeFor(map: MapSpec, name: string, q: Pt[]): string {
  const s = (map.seams ?? []).find((x) => x.line === name || Object.values(x.edges).includes(name));
  const c = map.lines[s?.line ?? ''];
  if (!s || !c) return name;
  const mid: Pt = [q.reduce((a, v) => a + v[0], 0) / q.length, q.reduce((a, v) => a + v[1], 0) / q.length];
  const mine = Math.sign(signedDist(mid, c));
  for (const e of Object.values(s.edges)) {
    const l = map.lines[e];
    if (!l) continue;
    const off = (signedDist(l[0], c) + signedDist(l[1], c)) / 2;
    if (Math.abs(off) >= 0.25 && Math.sign(off) === mine) return e;
  }
  return name;
}

/** 4 points → [top-left, top-right, bottom-right, bottom-left] (image y points down); null if not convex. */
export function orderCorners(pts: Pt[]): Pt[] | null {
  if (pts.length !== 4) return null;
  const c: Pt = [pts.reduce((s, p) => s + p[0], 0) / 4, pts.reduce((s, p) => s + p[1], 0) / 4];
  const ring = [...pts].sort((a, b) => Math.atan2(a[1] - c[1], a[0] - c[0]) - Math.atan2(b[1] - c[1], b[0] - c[0]));
  if (!isConvex(ring) || polygonArea(ring) < MIN_FRONT_AREA) return null;
  // clockwise on screen; the top side is the one whose middle is highest
  let top = 0;
  for (let i = 1; i < 4; i++) {
    const m = (ring[i]![1] + ring[(i + 1) % 4]![1]) / 2;
    if (m < (ring[top]![1] + ring[(top + 1) % 4]![1]) / 2) top = i;
  }
  return [0, 1, 2, 3].map((k) => ring[(top + k) % 4]!);
}

function isConvex(q: Pt[]): boolean {
  let sign = 0;
  for (let i = 0; i < q.length; i++) {
    const a = q[i]!, b = q[(i + 1) % q.length]!, c = q[(i + 2) % q.length]!;
    const z = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
    if (Math.abs(z) < 1e-9) return false;
    if (sign === 0) sign = Math.sign(z);
    else if (Math.sign(z) !== sign) return false;
  }
  return true;
}

/** Delete a front. Its lines stay in the map (other fronts or seams may use them; unused lines are not drawn). */
export function deleteFront(map: MapSpec, id: string): MapSpec {
  return pruneCovers({ ...map, fronts: map.fronts.filter((f) => f.id !== id) });
}

/** T-149: the underside cover marks name only parts the map still has (`rename`: an id replaced by others, as a split
 * does). A mark left with no front goes; a strip that is gone leaves its mark without a strip. Maps without marks: as is. */
export function pruneCovers(map: MapSpec, rename: Record<string, string[]> = {}): MapSpec {
  if (!map.underside_covers) return map;
  const ids = new Set(map.fronts.map((f) => f.id));
  const list = map.underside_covers.map((c) => {
    const fronts = [...new Set(c.fronts.flatMap((x) => rename[x] ?? [x]).filter((x) => ids.has(x)))];
    const { strip, ...rest } = c;
    return { ...rest, fronts, ...(strip !== undefined && ids.has(strip) ? { strip } : {}) };
  }).filter((c) => c.fronts.length > 0);
  return { ...map, underside_covers: list };
}

/**
 * Copy front `id` so its centre lands on `at` (owner 12-12: "mark a front and copy it – faster than marking each one").
 * Same shape, type, kind and group; corners and sides near existing ones join them exactly as when tapping corners.
 */
/** Copy front `id`, centred on `at`, exactly as it is now (owner 12-12, I42): no corner or line snap, so the copy
 *  keeps the edited shape; it gets its own four lines and can then be moved as a whole (moveFront). */
export function copyFront(map: MapSpec, id: string, at: Pt): { map: MapSpec; id: string } | null {
  const src = map.fronts.find((f) => f.id === id);
  const q = src && quad(map, src);
  if (!src || !q) return null;
  const c: Pt = [q.reduce((s, p) => s + p[0], 0) / 4, q.reduce((s, p) => s + p[1], 0) / 4];
  // tolerance −1: nothing snaps and no existing line is reused, even one lying exactly on a side
  const r = addFrontCorners(map, q.map((p) => [p[0] + at[0] - c[0], p[1] + at[1] - c[1]] as Pt), -1);
  if (!r) return null;
  const keep: Partial<Front> = {};
  for (const k of ['type', 'kind', 'group'] as const) if (src[k] !== undefined) keep[k] = src[k];
  return { map: { ...r.map, fronts: r.map.fronts.map((f) => (f.id === r.id ? { ...f, ...keep } : f)) }, id: r.id };
}

/** A front can move as a whole when its four lines are its own: no other front uses them, no seam holds them and
 *  no "keep from photo" fill sits on it (I42 – e.g. a fresh copy). */
export function movableFront(map: MapSpec, id: string): boolean {
  const f = map.fronts.find((x) => x.id === id);
  if (!f || !f.sides.every((n) => map.lines[n])) return false;
  if (fillsOf(map).some((x) => x.front === id)) return false;
  return f.sides.every((n) => !seamOf(map, n) && map.fronts.every((o) => o.id === id || !o.sides.includes(n)));
}

/** Move front `id` as a whole by `delta` (only when movableFront). */
export function moveFront(map: MapSpec, id: string, delta: Pt): MapSpec | null {
  if (!movableFront(map, id)) return null;
  const f = map.fronts.find((x) => x.id === id)!;
  const lines = { ...map.lines };
  for (const n of new Set(f.sides)) {
    const [a, b] = lines[n]!;
    lines[n] = [[round1(a[0] + delta[0]), round1(a[1] + delta[1])], [round1(b[0] + delta[0]), round1(b[1] + delta[1])]];
  }
  return { ...map, lines };
}
