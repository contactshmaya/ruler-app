// D-96: three classes of "not quoted" instead of one switch (backlog I53). No DOM.
//   quoted      – in the quote (and painted if it is a door, drawer or panel)
//   paintOnly   – a real front that can't be quoted from this photo (distortion, cut, quoted from another photo):
//                 painted, not quoted
//   notReplaced – a real front the client keeps: not painted, not quoted
//   notFront    – not a front / panel (appliance etc., D-74): never painted, never quoted – this is the kind, not a mark.
//                 An appliance / other part the carpenter explicitly marked `quote: true` (older maps, the inspector's
//                 "In quote" toggle) keeps that mark and counts as quoted – never painted (QA T-015: no data deleted).
// Stored on the front as `quote: false` + `not_quoted: 'paint_only' | 'not_replaced'` (only on door / drawer / panel).
// The names match pricing.ts (T-014) `QuoteClass`, so `quoteClass` can be passed to it as `classOf`.
import type { Front, MapSpec } from './schema';
import { frontKind, isPainted } from './ops';
import { inQuote } from './quote';

export type QuoteClass = 'quoted' | 'paintOnly' | 'notReplaced' | 'notFront';
export type NotQuoted = 'paint_only' | 'not_replaced';
export const NOT_QUOTED: readonly NotQuoted[] = ['paint_only', 'not_replaced'];

/** The class a front is in. A door / drawer / panel left out of the quote without a reason (old map) = notReplaced. */
export function quoteClass(f: Front): QuoteClass {
  const k = frontKind(f);
  if (k === 'appliance' || k === 'other') return f.quote === true ? 'quoted' : 'notFront';
  if (k === 'opening' && f.quote === undefined) return 'notFront';
  if (inQuote(f)) return 'quoted';
  return isPainted(f) && f.not_quoted === 'paint_only' ? 'paintOnly' : 'notReplaced';
}

/** Painted in the preview and the render: a door, drawer or panel that is quoted or "paint, don't quote". */
export const paintsFront = (f: Front): boolean => isPainted(f) && (inQuote(f) || f.not_quoted === 'paint_only');

/** Classes the carpenter can pick for this front ('notFront' turns it into an appliance, D-74). */
export function classChoices(f: Front): QuoteClass[] {
  return isPainted(f) ? ['quoted', 'paintOnly', 'notReplaced', 'notFront'] : [];
}

/** Put a door / drawer / panel in a class (quoted, paintOnly, notReplaced). 'notFront' is a kind change (setFrontKind). */
export function setQuoteClass(map: MapSpec, id: string, cls: Exclude<QuoteClass, 'notFront'>): MapSpec {
  return {
    ...map,
    fronts: map.fronts.map((f) => {
      if (f.id !== id) return f;
      const out: Front = { ...f };
      if (cls === 'quoted') {
        // painted kinds are in the quote by default: drop the marks
        delete out.quote;
        delete out.not_quoted;
      } else {
        out.quote = false;
        out.not_quoted = cls === 'paintOnly' ? 'paint_only' : 'not_replaced';
      }
      return out;
    }),
  };
}

/**
 * Migrate a map saved before D-96 (idempotent; maps already migrated come back unchanged, same object):
 * - door / drawer / panel with `quote: false` and no class → `not_replaced` (what the old switch did: not painted);
 * - `not_quoted` on a front that is quoted or not a door / drawer / panel → dropped (meaningless there).
 * The `quote` mark itself is never changed or removed (an appliance / other marked in the quote stays so).
 * Returns the ids it changed.
 */
export function migrateMap(map: MapSpec): { map: MapSpec; changed: string[] } {
  const changed: string[] = [];
  const fronts = map.fronts.map((f) => {
    const out: Front = { ...f };
    if (isPainted(f) && out.quote === false) {
      if (!out.not_quoted || !NOT_QUOTED.includes(out.not_quoted)) out.not_quoted = 'not_replaced';
    } else delete out.not_quoted;
    if (out.not_quoted === f.not_quoted) return f;
    changed.push(f.id);
    return out;
  });
  return changed.length ? { map: { ...map, fronts }, changed } : { map, changed };
}
