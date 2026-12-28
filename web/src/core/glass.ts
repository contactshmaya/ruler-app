// T-024 (D-178): glass fronts – not painted and not quoted by default; the carpenter includes one by hand. No DOM.
// The truth is the map's existing fields (CTO 2026-12-19: no new `glass` / `include` field):
//   glass    = `type: 'glass'` or `kind: 'glass'` (old maps and the agent write either)
//   included = glass with `quote: true` (the carpenter's "Include (paint and quote)") – quoted like a solid front
//   not_quoted (D-96) belongs to door / drawer / panel only; on glass it means nothing (migrateMap drops it)
// Engine hint: `glass_hint: {glass, score, why}` = the engine's suggest_glass answer for this front (Ruler T10
// RESULT.md: per door / drawer {id, glass, score, why}). Read-only: glass true is shown to the carpenter, applied only by
// their tap, never automatically. Paint (engine contract 12-19): glass is painted with quote true, or quote false +
// not_quoted paint_only; not with no quote or not_replaced.
//
// Feature flag `glass` (off by default): off = today's behaviour exactly (a `kind: 'glass'` front on a `type: 'front'`
// stays a painted, quoted door; no glass controls; every field is kept on save). The app turns it on from build config
// (dev and local test builds), tests turn it on and off here.
import { GlassSuggestionSchema, type Front, type MapSpec } from './schema';
import { frontKind, type FrontKind } from './ops';

let glassFlag = false;
/** Feature flag `glass` (T-024). */
export const glassOn = (): boolean => glassFlag;
export function setGlassFlag(on: boolean): void { glassFlag = on; }

/** Glass by the map's fields (type or kind), flag or not. */
export const isGlass = (f: Front): boolean => f.type === 'glass' || f.kind === 'glass';

/** Flag on: glass the carpenter has not included – kept out of the quote and never painted (D-178). */
export const glassOut = (f: Front): boolean => glassFlag && isGlass(f) && f.quote !== true;

/** Flag on: glass the carpenter included (`quote: true`) – quoted. */
export const glassIncluded = (f: Front): boolean => glassFlag && isGlass(f) && f.quote === true;

/** Flag on, engine contract: glass painted = quote true, or quote false + not_quoted paint_only. */
export const glassPainted = (f: Front): boolean =>
  glassFlag && isGlass(f) && (f.quote === true || (f.quote === false && f.not_quoted === 'paint_only'));

/** Fronts the Glass toggle is offered on: door, drawer, panel, or a front already marked glass. */
export const glassToggleFor = (f: Front): boolean => isGlass(f) || ['door', 'drawer', 'panel'].includes(frontKind(f));

/** The engine suggests glass here and the front is not glass yet (shown as a hint, never applied by itself). */
export const glassHintOpen = (f: Front): boolean =>
  f.glass_hint?.glass === true && !isGlass(f) && glassToggleFor(f);

/** Ids of the fronts with an open glass hint (reading order of the map). */
export const glassHints = (map: MapSpec): string[] => map.fronts.filter(glassHintOpen).map((f) => f.id);

export interface GlassSuggestion { id: string; glass: boolean; score: number; why?: Record<string, unknown> }

/** Read the engine's suggest_glass answer (a list of {id, glass, score, why}); a malformed item is left out. */
export function readGlassSuggestions(raw: unknown): GlassSuggestion[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((x) => {
    const r = GlassSuggestionSchema.safeParse(x);
    return r.success ? [r.data as GlassSuggestion] : [];
  });
}

/**
 * Put the engine's suggestions on the map as read-only hints (`glass_hint`, without the id). Only the hint field is
 * written: type, kind and quote never change (a hint is never applied by itself). Unknown ids and fronts the Glass
 * toggle is not offered on are skipped; a front without a suggestion keeps what it had.
 */
export function withGlassSuggestions(map: MapSpec, list: GlassSuggestion[]): MapSpec {
  const by = new Map(list.map((s) => [s.id, s] as const));
  let changed = false;
  const fronts = map.fronts.map((f) => {
    const s = by.get(f.id);
    if (!s || !glassToggleFor(f)) return f;
    changed = true;
    const { id: _id, ...hint } = s;
    return { ...f, glass_hint: hint };
  });
  return changed ? { ...map, fronts } : map;
}

function dropMarks(f: Front): Front {
  const out: Front = { ...f };
  delete out.quote;
  delete out.not_quoted;
  return out;
}

/**
 * Glass toggle: only the glass marker changes (r2, CTO 12-19). On = `type: 'glass'` with the kind kept (door, drawer or
 * panel), out of the quote by default; off = the solid front of that kind back (door / drawer: type front; panel:
 * type panel), in the quote by default. A front marked glass by its kind only (`kind: 'glass'`) becomes a door.
 * Both drop the old quote marks, so the default of the new state applies.
 */
export function setGlass(map: MapSpec, id: string, on: boolean): MapSpec {
  const f = map.fronts.find((x) => x.id === id);
  if (!f || isGlass(f) === on || !glassToggleFor(f)) return map;
  const kind = f.kind === 'drawer' || f.kind === 'panel' ? f.kind : frontKind(f) === 'panel' ? 'panel' : 'door';
  const type = on ? 'glass' : kind === 'panel' ? 'panel' : 'front';
  return { ...map, fronts: map.fronts.map((x) => (x.id === id ? { ...dropMarks(x), type, kind } : x)) };
}

/** The kind a glass front is (door, drawer or panel); any other front: its own kind (flag on, kind row, owner-eye r3). */
export function shownKind(f: Front): FrontKind {
  if (!isGlass(f)) return frontKind(f);
  return f.kind === 'drawer' || f.kind === 'panel' ? f.kind : 'door';
}

/** Flag on: Door / Drawer / Panel on a glass front change only its kind; it stays glass (with its quote mark). */
export function setGlassKind(map: MapSpec, id: string, k: 'door' | 'drawer' | 'panel'): MapSpec {
  const f = map.fronts.find((x) => x.id === id);
  if (!f || !isGlass(f) || (f.type === 'glass' && f.kind === k)) return map;
  return { ...map, fronts: map.fronts.map((x) => (x.id === id ? { ...x, type: 'glass', kind: k } : x)) };
}

/** The message key of a front's kind name: painted glass is not "kept" (r2) – included (quote true) or paint only (r4). */
export const kindKey = (f: Front): string =>
  (f.type ?? 'front') === 'underside' ? 'kind.underside'   // T-149
    : glassIncluded(f) ? 'glass.kindIncluded' : glassPainted(f) ? 'glass.kindPaintOnly' : `kind.${frontKind(f)}`;

/** "Include (paint and quote)": on = `quote: true`; off = no mark (glass default: out). Only on glass. */
export function setGlassInclude(map: MapSpec, id: string, on: boolean): MapSpec {
  const f = map.fronts.find((x) => x.id === id);
  if (!f || !isGlass(f) || (f.quote === true) === on) return map;
  return {
    ...map,
    fronts: map.fronts.map((x) => {
      if (x.id !== id) return x;
      const out = dropMarks(x);
      if (on) out.quote = true;
      return out;
    }),
  };
}
