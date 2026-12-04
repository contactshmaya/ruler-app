// Line drag maths. A drag is always computed from the map as it was when the finger went down (no drift).
import type { Line, MapSpec, Pt } from './schema';
import { add, dir, dot, lineExtent, mul, normal, quads, sub } from './geom';
import { carry, moveGroup, round1, type MoveGroup } from './rows';

/** Grab zone: the outer 10 % at each end tilts the line about its other end; the middle shifts it. */
export const END_ZONE = 0.1;   // rows are mostly off by a parallel shift (fix plan §10), so shifting is the big zone

export interface DragStart {
  map: MapSpec;
  name: string;
  t: number;            // grab position 0..1 along the visible extent
  extent: Line;
  group: MoveGroup;
}

export function startDrag(map: MapSpec, name: string, t: number, rowMode: boolean): DragStart | null {
  const extent = lineExtent(map, name);
  if (!extent) return null;
  return { map, name, t, extent, group: moveGroup(map, name, rowMode) };
}

export type DragMode = 'shift' | 'tilt-start' | 'tilt-end';
export const dragMode = (t: number): DragMode => (t < END_ZONE ? 'tilt-start' : t > 1 - END_ZONE ? 'tilt-end' : 'shift');

/** Map after dragging by `delta` (image px). Every moved line keeps its own ends; moves are across the grabbed line. */
export function applyDrag(d: DragStart, delta: Pt): MapSpec {
  const n = normal(d.map.lines[d.name]!);
  const s = dot(delta, n);
  const mode = dragMode(d.t);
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
