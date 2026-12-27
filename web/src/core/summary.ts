// T-122 (D-276 b, KTU lessons § Adopt 1 + 3): the always-visible summary and the turn-sideways hint (D-277). No DOM.
import { quotePlan, quoteSkips, type KitchenDoc } from './kitchen';
import { jobFronts, mapCounts, quoteUnits, type JobQuote, type PhotoMap, type QuoteKind, type QuoteStep } from './quoteFlow';

/** The carpenter's bottom bar: the fronts the quote uses, each kitchen front once (the simple quote's own count,
 * mapCounts: no scale needed, so the number shows from the first map on). */
export const summaryCount = (maps: readonly PhotoMap[], kitchen: KitchenDoc | null | undefined): number =>
  mapCounts([...maps], quoteSkips(kitchen, maps)).quoted;

/** T-122 r2 (owner's eye): what the bar shows. Never a number that differs from the quote's own screen without a word:
 *  - simple quote: the simple screen's count (summaryCount = its mapCounts with the kitchen skips), the same number;
 *  - calculated quote, every mapped photo scaled: the price screen's count (jobFronts with the quote's scales, units
 *    and kitchen plan, class 'quoted'), the same number;
 *  - calculated quote with a photo the price screen cannot count yet (no scale, or its scale does not resolve): the
 *    map's count with `beforeScale` (the bar says "before scale"); the price screen only counts scaled photos, and a
 *    bare 0 before the first scale would tell the carpenter his fronts are missing. */
/** `n` counts every quoted part (as the quote's screens); `plinths` (T-137 c): how many of them are plinths, so the bar
 * says "N fronts + P toe kicks" and never counts a plinth as a front. */
export interface SummaryView { n: number; beforeScale: boolean; plinths: number }
export function summaryView(maps: readonly PhotoMap[], kitchen: KitchenDoc | null | undefined, quote: JobQuote, kind: QuoteKind): SummaryView {
  const byMap = () => mapCounts([...maps], quoteSkips(kitchen, maps));
  if (kind === 'simple') { const c = byMap(); return { n: c.quoted, beforeScale: false, plinths: c.plinths }; }
  const plan = quotePlan(kitchen, maps, quote.scales);
  const jf = jobFronts([...maps], quote.scales, quoteUnits(quote), plan.skip, plan.typedW);
  if (jf.unscaled.length) { const c = byMap(); return { n: c.quoted, beforeScale: true, plinths: c.plinths }; }
  const quoted = jf.fronts.filter((f) => f.cls === 'quoted');
  return { n: quoted.length, beforeScale: false, plinths: quoted.filter((f) => f.kind === 'plinth').length };
}

/** The bar is on every carpenter quote step; never on the customer's estimate (no step bar there either, §11.3-6). */
export const summaryOnStep = (step: QuoteStep): boolean => step !== 'estimate';

export interface Viewport { w: number; h: number }

/** A phone held upright: narrower than 600 px (the app's pport / phone breakpoint, index.css) and taller than wide.
 * Tablets (iPad mini 744 px and up) never count, upright or not. 0 × 0 (not known yet) is no phone. */
export const phoneUpright = (v: Viewport): boolean => v.w > 0 && v.w < 600 && v.h > v.w;

/** D-277: the small "turn the phone sideways" hint shows on an upright phone until closed (closed = for this visit). */
export const showTurnHint = (v: Viewport, closed: boolean): boolean => !closed && phoneUpright(v);
