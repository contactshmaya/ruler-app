// Shared size formatting for every screen (T-009d round 2): whole mm in the app's locale, and "width × height" that
// reads width first in both directions. Pure (Intl only), no DOM.
import { localeOf } from './dates';

const LRI = '⁦';   // left-to-right isolate: a number never joins the text around it
const PDI = '⁩';   // pop directional isolate

const whole = new Map<string, Intl.NumberFormat>();
/** A size in whole mm (an estimate is never shown with decimals: 633.333… → "633"). */
export function formatMm(v: number, lang: string): string {
  const loc = localeOf(lang);
  let f = whole.get(loc);
  if (!f) { f = new Intl.NumberFormat(loc, { maximumFractionDigits: 0 }); whole.set(loc, f); }
  return f.format(Math.round(v));
}

/** "≈ 600 × 717": width first in reading order in both languages. Each number is isolated, so the run follows the
 * page's direction (in Hebrew the width stands on the right, read first) and the digits never reorder. */
export function sizeText(w: number, h: number, lang: string, approx = false): string {
  const n = (v: number) => `${LRI}${formatMm(v, lang)}${PDI}`;
  return `${approx ? '≈ ' : ''}${n(w)} × ${n(h)}`;
}
