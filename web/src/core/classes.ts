// D-96: three classes of "not quoted" instead of one switch (backlog I53). No DOM.
//   quoted      – in the quote (and painted if it is a door, drawer or panel)
//   paintOnly   – a real front that can't be quoted from this photo (distortion, cut, quoted from another photo):
//                 painted, not quoted
//   notReplaced – a real front the client keeps: not painted, not quoted
//   notFront    – not a front / panel (appliance etc., D-74): never painted, never quoted – this is the kind, not a mark.
//                 D-119: an appliance / other part (frame, recess) is never quoted, whatever its mark. An old
//                 `quote: true` there is removed by migrateMap and its id written to the map's `quote_moved_out`
//                 note, so the carpenter sees it and adds the work as an extra line (D-89); nothing goes silently.
// Stored on the front as `quote: false` + `not_quoted: 'paint_only' | 'not_replaced'` (only on door / drawer / panel).
// pricing.ts (T-014) uses `quoteClass` as its `classOf`, so the quote counts exactly these classes.
import type { Front, MapSpec } from './schema';
import { frontKind, isPainted } from './ops';
import { inQuote, neverQuoted } from './quote';
import { glassOn, glassPainted, isGlass } from './glass';

export type QuoteClass = 'quoted' | 'paintOnly' | 'notReplaced' | 'notFront';
export type NotQuoted = 'paint_only' | 'not_replaced';
export const NOT_QUOTED: readonly NotQuoted[] = ['paint_only', 'not_replaced'];

/** The class a front is in. A door / drawer / panel left out of the quote without a reason (old map) = notReplaced. */
export function quoteClass(f: Front): QuoteClass {
  const k = frontKind(f);
  if (k === 'appliance' || k === 'other') return 'notFront';                 // D-119: whatever the mark
  if (k === 'opening' && f.quote === undefined) return 'notFront';
  if (inQuote(f)) return 'quoted';
  // T-024 (flag on, engine contract 12-19): glass with quote false + paint_only is "paint, don't quote" too
  return (isPainted(f) || (glassOn() && isGlass(f))) && f.not_quoted === 'paint_only' ? 'paintOnly' : 'notReplaced';
}

/** Painted in the preview and the render: a door, drawer or panel that is quoted or "paint, don't quote". */
// T-024 (flag on, D-178, engine contract RESULT.md 12-19): glass is painted only with quote true or quote false +
// paint_only (core/glass.ts glassPainted), as a whole solid front, like the render (server
// providers.included_glass_painted); with no quote or not_replaced it is never painted.
// Eddie's frame-only glass paint (pane mask) will replace the whole-front paint of included glass.
export const paintsFront = (f: Front): boolean =>
  glassPainted(f) || (isPainted(f) && !(glassOn() && isGlass(f)) && (inQuote(f) || f.not_quoted === 'paint_only'));

/** Classes the carpenter can pick for this front ('notFront' turns it into an appliance, D-74). */
export function classChoices(f: Front): QuoteClass[] {
  // T-024 (flag on): glass has its own Glass / Include controls instead
  return isPainted(f) && !(glassOn() && isGlass(f)) ? ['quoted', 'paintOnly', 'notReplaced', 'notFront'] : [];
}

// T-131 part 1 (D-289): the editor shows the classes as "in quote" / "not in quote" / "not a front", and for a front out of
// the quote a two-choice reason: "not our work" (notReplaced: not painted) or "can't be measured in this photo"
// (paintOnly: painted, not priced, listed in the quote as "fronts to measure on site"). Stored as before (D-96).
export type QuoteChoice = 'quoted' | 'notQuoted' | 'notFront';
export type NotQuotedReason = 'notReplaced' | 'paintOnly';
export const NOT_QUOTED_REASONS: readonly NotQuotedReason[] = ['notReplaced', 'paintOnly'];

/** The top-level choice a class shows under. */
export const quoteChoice = (cls: QuoteClass): QuoteChoice => (cls === 'paintOnly' || cls === 'notReplaced' ? 'notQuoted' : cls);

/** The class "not in quote" puts a front in: its reason if it already has one, else "not our work" (old maps' look). */
export const notQuotedClass = (cls: QuoteClass | null): NotQuotedReason => (cls === 'paintOnly' ? 'paintOnly' : 'notReplaced');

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
 * - `not_quoted` on a front that is quoted or not a door / drawer / panel → dropped (meaningless there);
 * - D-119: `quote: true` on an appliance / other part → removed, and the id added to the map's `quote_moved_out`
 *   note (shown to the carpenter: add them as extra lines; dismissing it clears the note). `quote: false` there is
 *   kept (it already means "not quoted").
 * Same rules as server cloud/mapdoc.py `migrate_map`. Returns the ids it changed.
 */
export function migrateMap(map: MapSpec): { map: MapSpec; changed: string[] } {
  const changed: string[] = [];
  const moved: string[] = [];
  const fronts = map.fronts.map((f) => {
    const out: Front = { ...f };
    if (isPainted(f) && out.quote === false) {
      if (!out.not_quoted || !NOT_QUOTED.includes(out.not_quoted)) out.not_quoted = 'not_replaced';
    } else if (!(isGlass(f) && out.quote === false && out.not_quoted && NOT_QUOTED.includes(out.not_quoted))) {
      delete out.not_quoted;   // T-024 (engine contract 12-19): a valid class on glass with quote false is kept
    }
    if (neverQuoted(f) && out.quote === true) {
      delete out.quote;
      moved.push(f.id);
    }
    if (out.not_quoted === f.not_quoted && out.quote === f.quote) return f;
    changed.push(f.id);
    return out;
  });
  if (!changed.length) return { map, changed };
  const next: MapSpec = { ...map, fronts };
  if (moved.length) next.quote_moved_out = [...new Set([...(map.quote_moved_out ?? []), ...moved])];
  return { map: next, changed };
}
