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
export interface SummaryView { n: number; beforeScale: boolean }
export function summaryView(maps: readonly PhotoMap[], kitchen: KitchenDoc | null | undefined, quote: JobQuote, kind: QuoteKind): SummaryView {
  if (kind === 'simple') return { n: summaryCount(maps, kitchen), beforeScale: false };
  const plan = quotePlan(kitchen, maps, quote.scales);
  const jf = jobFronts([...maps], quote.scales, quoteUnits(quote), plan.skip, plan.typedW);
  if (jf.unscaled.length) return { n: summaryCount(maps, kitchen), beforeScale: true };
  return { n: jf.fronts.filter((f) => f.cls === 'quoted').length, beforeScale: false };
}

/** The bar is on every carpenter quote step; never on the customer's estimate (no step bar there either, §11.3-6). */
export const summaryOnStep = (step: QuoteStep): boolean => step !== 'estimate';

export interface Viewport { w: number; h: number }

/** A phone held upright: narrower than 600 px (the app's pport / phone breakpoint, index.css) and taller than wide.
 * Tablets (iPad mini 744 px and up) never count, upright or not. 0 × 0 (not known yet) is no phone. */
export const phoneUpright = (v: Viewport): boolean => v.w > 0 && v.w < 600 && v.h > v.w;

/** D-277: the small "turn the phone sideways" hint shows on an upright phone until closed (closed = for this visit). */
export const showTurnHint = (v: Viewport, closed: boolean): boolean => !closed && phoneUpright(v);
