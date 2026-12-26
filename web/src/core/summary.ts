// T-122 (D-276 b, KTU lessons § Adopt 1 + 3): the always-visible summary and the turn-sideways hint (D-277). No DOM.
import { quoteSkips, type KitchenDoc } from './kitchen';
import { mapCounts, type PhotoMap, type QuoteStep } from './quoteFlow';

/** The carpenter's bottom bar: the fronts the quote uses, each kitchen front once (the simple quote's own count,
 * mapCounts: no scale needed, so the number shows from the first map on). */
export const summaryCount = (maps: readonly PhotoMap[], kitchen: KitchenDoc | null | undefined): number =>
  mapCounts([...maps], quoteSkips(kitchen, maps)).quoted;

/** The bar is on every carpenter quote step; never on the customer's estimate (no step bar there either, §11.3-6). */
export const summaryOnStep = (step: QuoteStep): boolean => step !== 'estimate';

export interface Viewport { w: number; h: number }

/** A phone held upright: narrower than 600 px (the app's pport / phone breakpoint, index.css) and taller than wide.
 * Tablets (iPad mini 744 px and up) never count, upright or not. 0 × 0 (not known yet) is no phone. */
export const phoneUpright = (v: Viewport): boolean => v.w > 0 && v.w < 600 && v.h > v.w;

/** D-277: the small "turn the phone sideways" hint shows on an upright phone until closed (closed = for this visit). */
export const showTurnHint = (v: Viewport, closed: boolean): boolean => !closed && phoneUpright(v);
