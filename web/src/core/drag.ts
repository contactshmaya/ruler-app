// Line drag maths. A drag is always computed from the map as it was when the finger went down (no drift).
import type { Line, MapSpec, Pt } from './schema';
import { add, dir, dot, lineExtent, mul, normal, quads, sub } from './geom';
import { carry, detachAt, detachFronts, detachSeamEdge, moveGroup, round1, seamPartners, type MoveGroup } from './rows';

/** Old grab rule, kept only when no mode is given: the outer 10 % at each end tilts, the middle shifts. */
export const END_ZONE = 0.1;

export interface DragStart {
  map: MapSpec;         // the map the drag works on (with the pressed fronts' own copy of a shared line, if split off)
  orig: MapSpec;        // the map before the press: undo and cancel go back to this
  detachedFrom: string | null;   // the shared line `name` was split off from, if any
  name: string;
  t: number;            // grab position 0..1 along the visible extent
  extent: Line;
  group: MoveGroup;
  mode: DragMode;       // shift = the whole line moves; tilt-start / tilt-end = that end moves, the other stays
}

export type DragMode = 'shift' | 'tilt-start' | 'tilt-end';
export const dragMode = (t: number): DragMode => (t < END_ZONE ? 'tilt-start' : t > 1 - END_ZONE ? 'tilt-end' : 'shift');

export function startDrag(
  map: MapSpec, name: string, t: number, rowMode: boolean, mode?: DragMode, at?: { p: Pt; tol: number }, edgeOnly = false,
  prefer?: string | null,
): DragStart | null {
  const orig = map;
  let detachedFrom: string | null = null;
  if ((!rowMode || edgeOnly) && at) {
    // "move whole row" off: only the fronts at the pressed spot move, not others further along the same line;
    // edge only: also only the fronts on one side of it (the selected front's side, else the finger's)
    const d = detachAt(map, name, at.p, at.tol, edgeOnly, prefer);
    ({ map, name } = d);
    detachedFrom = d.from;
  } else if (edgeOnly && prefer) {
    // nudge (no finger): the selected front gets its own copy of the line
    const ids = new Set([prefer]);
    const d = seamPartners(map, name).length ? detachSeamEdge(map, name, ids) : detachFronts(map, name, ids);
    ({ map, name } = d);
    detachedFrom = d.from;
  }
  const extent = lineExtent(map, name);
  if (!extent) return null;
  return { map, orig, detachedFrom, name, t, extent, group: moveGroup(map, name, rowMode, edgeOnly), mode: mode ?? dragMode(t) };
}

/**
 * Visible handles: pressing within `tol` (image px) of a line's end moves that end only; anywhere else moves the
 * whole line. On a short line the handles shrink to a third of it each, so the middle stays reachable.
 */
export function grabMode(extent: Line, p: Pt, tol: number): DragMode {
  const [A, B] = extent;
  const r = Math.min(tol, Math.hypot(B[0] - A[0], B[1] - A[1]) / 3);
  const dA = Math.hypot(p[0] - A[0], p[1] - A[1]);
  const dB = Math.hypot(p[0] - B[0], p[1] - B[1]);
  if (dA <= r && dA <= dB) return 'tilt-start';
  if (dB <= r) return 'tilt-end';
  return 'shift';
}

/** Map after dragging by `delta` (image px). Every moved line keeps its own ends; moves are across the grabbed line. */
export function applyDrag(d: DragStart, delta: Pt): MapSpec {
  const n = normal(d.map.lines[d.name]!);
  const s = dot(delta, n);
  const mode = d.mode;
  const d0 = mode === 'tilt-end' ? 0 : s;
  const d1 = mode === 'tilt-start' ? 0 : s;
  const [A, B] = d.extent;
  const u = dir([A, B]);
  const L = Math.max(1e-9, dot(sub(B, A), u));
  const move = (p: Pt): Pt => {
    const w = dot(sub(p, A), u) / L;
    return add(p, mul(n, d0 + (d1 - d0) * w));
  };
  const qs = quads(d.map);
  const lines = { ...d.map.lines };
  for (const name of [...d.group.snap, ...d.group.follow]) {
    const l = d.map.lines[name];
    if (!l) continue;
    const e = lineExtent(d.map, name, qs) ?? l;
    lines[name] = [roundPt(move(e[0])), roundPt(move(e[1]))];
  }
  return { ...d.map, lines };
}

/** After the photo snap: put the snapped lines in, and carry the followers with the grabbed line. */
export function applySnap(afterDrag: MapSpec, d: DragStart, snapped: Record<string, Line>): MapSpec {
  const lines = { ...afterDrag.lines };
  for (const [n, l] of Object.entries(snapped)) if (n in lines) lines[n] = [roundPt(l[0]), roundPt(l[1])];
  const from = afterDrag.lines[d.name]!;
  const to = lines[d.name]!;
  for (const n of d.group.follow) {
    const l = afterDrag.lines[n];
    if (l) lines[n] = [roundPt(carry(l[0], from, to)), roundPt(carry(l[1], from, to))];
  }
  return { ...afterDrag, lines };
}

const roundPt = (p: Pt): Pt => [round1(p[0]), round1(p[1])];
