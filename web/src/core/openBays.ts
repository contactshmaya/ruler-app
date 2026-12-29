// T-160 (D-245, D-69 I23; rulebook a5): open bays the engine's plinth rule carried the plinth under. The photo shows
// plinth there, so a front may be missing: the carpenter confirms. A hint on the map (`open_bay_hints`), never a part:
// answering it changes only the hint's `answer`, no line, front or plinth. Pure logic, no DOM; strings live in
// web/messages (check.openBay, openBay.*).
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
