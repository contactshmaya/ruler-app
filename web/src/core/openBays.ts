// T-160 (D-245, D-69 I23; rulebook a5): open bays the engine's plinth rule carried the plinth under. The photo shows
// plinth there, so a front may be missing: the carpenter confirms. A hint on the map (`open_bay_hints`), never a part:
// answering it changes only the hint's `answer`, no line, front or plinth. Pure logic, no DOM; strings live in
// web/messages (check.openBay, openBay.*).
import { quads } from './geom';
import { frontKind } from './ops';
import type { MapSpec, OpenBayAnswer, OpenBayHint, Pt } from './schema';

/** Hints still to check (no answer yet), in map order. */
export const openBaysToCheck = (map: MapSpec): OpenBayHint[] => (map.open_bay_hints ?? []).filter((h) => h.answer === undefined);

/** The map with hint `id` answered (`null` = back to "to check"). Unknown id or the same answer: the map itself. */
export function setOpenBayAnswer(map: MapSpec, id: string, answer: OpenBayAnswer | null): MapSpec {
  const list = map.open_bay_hints;
  const h = list?.find((x) => x.id === id);
  if (!list || !h || (h.answer ?? null) === answer) return map;
  return {
    ...map,
    open_bay_hints: list.map((x) => {
      if (x.id !== id) return x;
      const next: OpenBayHint = { ...x };
      if (answer === null) delete next.answer; else next.answer = answer;
      return next;
    }),
  };
}

/** Outline of a hint to draw (photo px). */
export const openBayQuad = (h: OpenBayHint): Pt[] => h.quad.map(([x, y]) => [x, y] as Pt);

const FRONT_KINDS = new Set(['door', 'drawer', 'panel', 'glass']);

/** T-160 r2 (owner's eye): the mapped front beside the bay, so each item names its place ("next to front 4", D-312
 * plain number). Among doors / drawers / panels / glass level with the bay: the nearest by side-to-side gap; none level
 * with it: the nearest by centre; a tie in the gap goes to the nearer centre. null on a map with no such front. */
export function openBayNear(map: MapSpec, h: OpenBayHint): string | null {
  const qs = quads(map);
  const xs = h.quad.map((p) => p[0]), ys = h.quad.map((p) => p[1]);
  const bx0 = Math.min(...xs), bx1 = Math.max(...xs), by0 = Math.min(...ys), by1 = Math.max(...ys);
  const cx = (bx0 + bx1) / 2, cy = (by0 + by1) / 2;
  let level: { id: string; d: number; c: number } | null = null, any: { id: string; d: number } | null = null;
  for (const f of map.fronts) {
    const q = qs.get(f.id);
    if (!q || !FRONT_KINDS.has(frontKind(f))) continue;
    const fx = q.map((p) => p[0]), fy = q.map((p) => p[1]);
    const fx0 = Math.min(...fx), fx1 = Math.max(...fx), fy0 = Math.min(...fy), fy1 = Math.max(...fy);
    const fcy = (fy0 + fy1) / 2;
    const gap = Math.max(0, fx0 - bx1, bx0 - fx1);
    const d = Math.hypot((fx0 + fx1) / 2 - cx, fcy - cy);
    // level with the bay: the smallest side gap; a tie (within 2 px, e.g. both touch it) goes to the nearer centre
    if (fcy >= by0 && fcy <= by1 && (!level || gap < level.d - 2 || (Math.abs(gap - level.d) <= 2 && d < level.c))) level = { id: f.id, d: gap, c: d };
    if (!any || d < any.d) any = { id: f.id, d };
  }
  return (level ?? any)?.id ?? null;
}
