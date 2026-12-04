// Front operations: split, join, add, delete, set type. Pure functions returning a new map. No DOM.
import type { Front, Line, MapSpec, Pt } from './schema';
import { add, angleBetween, lineExtent, maxOffset, mul, quad, quads } from './geom';
import { round1, seamPartners } from './rows';

export type FrontKind = 'door' | 'drawer' | 'panel' | 'glass' | 'other';
export const SETTABLE_KINDS: Exclude<FrontKind, 'other'>[] = ['door', 'drawer', 'panel', 'glass'];

/** What the editor shows a front as. Glass doors stay as they are unless switched to a front (architecture §8). */
export function frontKind(f: Front): FrontKind {
  const t = f.type ?? 'front';
  if (t === 'glass') return 'glass';
  if (t === 'panel' || (t === 'front' && f.kind === 'panel')) return 'panel';
  if (t === 'front') return f.kind === 'drawer' ? 'drawer' : 'door';
  return 'other';   // plinth, appliance, frame, recess … shown, not changed here
}

/** Painted in the quick preview: door, drawer, panel (glass and other parts keep the photo). */
export const isPainted = (f: Front): boolean => ['door', 'drawer', 'panel'].includes(frontKind(f));

export function setFrontKind(map: MapSpec, id: string, k: Exclude<FrontKind, 'other'>): MapSpec {
  const fronts = map.fronts.map((f) => {
    if (f.id !== id) return f;
    if (k === 'glass') return { ...f, type: 'glass', kind: f.kind === 'drawer' ? 'drawer' : 'door' };
    if (k === 'panel') return { ...f, type: 'panel', kind: 'panel' };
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
  return { map: { ...map, lines: { ...map.lines, [line]: newLine }, fronts }, line, ids: [a, b] };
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
  return { ...map, fronts };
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

/** Delete a front. Its lines stay in the map (other fronts or seams may use them; unused lines are not drawn). */
export function deleteFront(map: MapSpec, id: string): MapSpec {
  return { ...map, fronts: map.fronts.filter((f) => f.id !== id) };
}
