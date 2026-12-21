// T-029: line names the editor did not create. The engine's plinth rule (Ruler engine/plinth.py T9e, copied to
// server/engine/plinth.py) adds plinth parts PLn with their own lines PLn_t (top), PLn_b (floor), PLn_l / PLn_r (ends).
// Where two plinths meet at a corner they share ONE end line, named after the plinth that made it (e.g. PL2's left side
// is "PL1_r"). The editor keeps these names as they are: it never renames or joins them. Pure logic, no DOM.
import type { MapSpec } from './schema';

export const PLINTH_RULE_LINE = /^PL\d+_[tblr]$/;

export const isPlinthRuleLine = (name: string): boolean => PLINTH_RULE_LINE.test(name);

/** The engine plinth lines a map uses as a side of some part, sorted. */
export function plinthRuleLines(map: Pick<MapSpec, 'fronts' | 'lines'>): string[] {
  const s = new Set<string>();
  for (const f of map.fronts) for (const n of f.sides) if (isPlinthRuleLine(n) && n in map.lines) s.add(n);
  return [...s].sort();
}
