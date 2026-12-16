// Front names the carpenter sees (owner's eye 12-16, rule B2: no Latin letters inside a Hebrew line).
// The map keeps its own ids (F1, U3, F1.2 …); the screen shows numbers only. Pure logic, no DOM.
import type { MapSpec } from './schema';

const LETTERS_THEN_NUMBER = /^[A-Za-z]+(?=\d)/;
const NUMBER_ONLY = /^\d+(\.\d+)*$/;

/**
 * Screen name per front id: the id without its leading letters ("F1" → "1", "F1.2" → "1.2"), when that gives a plain
 * number for every front and no two fronts share one. Otherwise every front is numbered by its place in the map (1, 2 …),
 * so the names are always numbers and always unique.
 */
export function displayIds(map: Pick<MapSpec, 'fronts'> | null | undefined): Map<string, string> {
  const out = new Map<string, string>();
  if (!map) return out;
  const stripped = map.fronts.map((f) => f.id.replace(LETTERS_THEN_NUMBER, ''));
  const plain = stripped.every((x) => NUMBER_ONLY.test(x)) && new Set(stripped).size === stripped.length;
  map.fronts.forEach((f, i) => out.set(f.id, plain ? stripped[i]! : String(i + 1)));
  return out;
}
