// Shared size formatting for every screen (T-009d round 2): whole mm in the app's locale, and "width × height" that
// reads width first in both directions. Pure (Intl only), no DOM.
// T-020 (D-161): US quotes show and take inches with fractions to 1/16 (23 5/8″); stored sizes stay mm. Display
// rounds to the nearest 1/16; typed inches are stored to 0.01 mm (23 5/8″ → 600.08 mm → 23 5/8″ again); a field
// writes only on a real edit (`sizeToSave`), so a stored 600 mm never drifts to 600.08 by being shown in inches.
// The engine's PDF formats inches the same way (server/cloud/sizes.py `inches_text`; shared cases in
// schema/rules.cases.json "units").
import { localeOf } from './dates';
import type { Units } from './locale';

export type { Units } from './locale';

const LRI = '⁦';   // left-to-right isolate: a number never joins the text around it
const PDI = '⁩';   // pop directional isolate

const whole = new Map<string, Intl.NumberFormat>();
const wholeFmt = (lang: string): Intl.NumberFormat => {
  const loc = localeOf(lang);
  let f = whole.get(loc);
  if (!f) { f = new Intl.NumberFormat(loc, { maximumFractionDigits: 0 }); whole.set(loc, f); }
  return f;
};
/** A size in whole mm (an estimate is never shown with decimals: 633.333… → "633"). */
export function formatMm(v: number, lang: string): string {
  return wholeFmt(lang).format(Math.round(v));
}

// ---------------------------------------------------------------- inches (T-020)

export const MM_PER_IN = 25.4;
/** Sizes in inches are shown and typed to 1/16″ (US cabinet makers' tapes); the PDF's chains use 1/8″. */
export const IN_STEP = 16;
/** The inch mark (double prime) on each number. The PDF writes an ASCII " instead (its font has no U+2033). */
export const INCH = '″';
const NBSP = '\u00A0';
/** Read a float back at 12 significant digits (what the sum meant), so 377.99999999 rounds as 378. */
const exact = (x: number): number => Number(x.toPrecision(12));

/** A size in mm as a whole number of 1/`step` inches (nearest). */
export const inchSteps = (mm: number, step: number = IN_STEP): number => Math.round(exact((mm / MM_PER_IN) * step));

/** mm to 0.01 (how typed inches are stored: 23 5/8″ → 600.075 → 600.08). */
export const mm2 = (mm: number): number => Math.round(exact(mm * 100)) / 100;

/**
 * A size in mm as inches, reduced fraction to 1/`step`: 600 → "23 5/8″", 609.6 → "24″", 15.9 → "5/8″". The whole
 * number and its fraction are joined by a no-break space, so a line never breaks inside one size.
 */
export function formatInches(mm: number, lang: string, step: number = IN_STEP, mark: string = INCH): string {
  if (!Number.isFinite(mm)) return '';
  const n = inchSteps(mm, step);
  const a = Math.abs(n);
  const w = Math.floor(a / step);
  let num = a % step, den = step;
  while (num && num % 2 === 0 && den % 2 === 0) { num /= 2; den /= 2; }
  const body = num === 0 ? wholeFmt(lang).format(w) : w === 0 ? `${num}/${den}` : `${wholeFmt(lang).format(w)}${NBSP}${num}/${den}`;
  return `${n < 0 ? '-' : ''}${body}${mark}`;
}

/** One size in the quote's units: whole mm, or inches to 1/16. */
export const formatSize = (mm: number, units: Units, lang: string): string =>
  (units === 'in' ? formatInches(mm, lang) : formatMm(mm, lang));

/** "≈ 600 × 717" (mm) or "≈ 23 5/8″ × 28 1/4″" (inches): width first in reading order in both languages. Each number
 * (with its fraction and its ″) is isolated, so the run follows the page's direction (in Hebrew the width stands on
 * the right, read first) and the digits never reorder. */
export function sizeText(w: number, h: number, lang: string, approx = false, units: Units = 'mm'): string {
  const n = (v: number) => `${LRI}${formatSize(v, units, lang)}${PDI}`;
  // T-020 r2 (owner-eye 7): an inch pair is longer; no-break spaces keep "≈ W × H" on one line (never a hanging ×)
  const sp = units === 'in' ? NBSP : ' ';
  return `${approx ? `≈${sp}` : ''}${n(w)}${sp}×${sp}${n(h)}`;
}

// ---------------------------------------------------------------- typed sizes (T-020)

/** What a size box holds. `metric`: typed with its mm unit ("600mm"); `mm` null = the box was cleared. */
export type SizeInput = { ok: true; mm: number | null; metric: boolean } | { ok: false };

const METRIC = /^(\d+(?:\.\d+)?)\s*(?:mm|מ["״]מ)$/i;
const MIXED = /^(\d+)(?:\s+|\s*-\s*)(\d+)\/(\d+)$/;      // 23 5/8 · 23-5/8
const FRACTION = /^(\d+)\/(\d+)$/;                         // 5/8
const DECIMAL = /^(\d+(?:\.\d*)?|\.\d+)$/;                 // 23 · 23.625 · .5

/**
 * A size typed in a box. Inches ('in'): "23 5/8", "23-5/8", "23 5/8"", "23.625", "23", "5/8", rounded to the nearest
 * 1/16″ and stored to 0.01 mm; a metric value with its unit ("600mm", "600 mm", "600 מ״מ") is taken as mm. mm boxes
 * ('mm'): a plain number of mm. Empty = cleared. Anything else, zero or a fraction like 9/8 is not a size.
 */
export function parseSize(text: string, units: Units): SizeInput {
  const t = text.trim().replace(/(\d),(?=\d{3}\b)/g, '$1').replace(/\s+/g, ' ');
  if (t === '') return { ok: true, mm: null, metric: false };
  const m = METRIC.exec(t);
  if (m) { const v = mm2(Number(m[1])); return v > 0 ? { ok: true, mm: v, metric: true } : { ok: false }; }
  if (units === 'mm') {
    const v = DECIMAL.exec(t) ? Number(t) : NaN;
    return Number.isFinite(v) && v > 0 ? { ok: true, mm: v, metric: true } : { ok: false };
  }
  const s = t.replace(/\s*(?:″|"|''|in|inch|inches|אינץ['׳]?)$/i, '').trim();
  let inches = NaN;
  let g: RegExpExecArray | null;
  const frac = (a: string, b: string) => { const n = Number(a), d = Number(b); return d > 0 && n < d ? n / d : NaN; };
  if ((g = MIXED.exec(s))) inches = Number(g[1]) + frac(g[2]!, g[3]!);
  else if ((g = FRACTION.exec(s))) inches = frac(g[1]!, g[2]!);
  else if (DECIMAL.exec(s)) inches = Number(s);
  if (!Number.isFinite(inches)) return { ok: false };
  const steps = Math.round(exact(inches * IN_STEP));   // finer than 1/16 (e.g. 1/32) rounds to 1/16
  return steps > 0 ? { ok: true, mm: mm2((steps / IN_STEP) * MM_PER_IN), metric: false } : { ok: false };
}

/** The text a size box starts with: the stored mm in the box's units, without the ″ and with a plain space. */
export function sizeBoxText(mm: number | null | undefined, units: Units): string {
  if (mm == null || !Number.isFinite(mm)) return '';
  if (units === 'mm') return String(mm);
  return formatInches(mm, 'en', IN_STEP, '').replace(/,/g, '').replace(NBSP, ' ');
}

/**
 * What a size box writes when its text changes: nothing while the text is not a size yet, or when it shows the value
 * already stored (an inch box over a stored 600 mm reads 23 5/8″; typing 23 5/8 again keeps 600, never 600.08);
 * else the new mm (null = cleared). A metric value typed with its unit writes whenever it differs by 0.01 mm.
 */
export type SizeSave = { write: false; invalid: boolean } | { write: true; mm: number | null };
export function sizeToSave(current: number | null | undefined, text: string, units: Units): SizeSave {
  const p = parseSize(text, units);
  if (!p.ok) return { write: false, invalid: true };
  const cur = current != null && Number.isFinite(current) && current > 0 ? current : null;
  if (p.mm === null) return cur === null ? { write: false, invalid: false } : { write: true, mm: null };
  if (cur !== null) {
    const same = p.metric || units === 'mm' ? Math.abs(p.mm - cur) < 0.005 : inchSteps(p.mm) === inchSteps(cur);
    if (same) return { write: false, invalid: false };
  }
  return { write: true, mm: p.mm };
}

/** T-020 r2 (Vera 5): the text a size box shows after the stored value changed: the value's text when the box's
 * text no longer stands for it (another value, or not a size at all – a half-typed "23 5/" is dropped when the value
 * changes from outside); else the text as typed. */
export function syncSizeBox(value: number | null | undefined, text: string, units: Units): string {
  const r = sizeToSave(value, text, units);
  return r.write || r.invalid ? sizeBoxText(value, units) : text;
}

/** The fraction chips under an inch box (1/8 steps, and the odd sixteenths behind the "1/16" chip). */
export const FRACTIONS_8 = ['1/8', '1/4', '3/8', '1/2', '5/8', '3/4', '7/8'] as const;
export const FRACTIONS_16 = ['1/16', '3/16', '5/16', '7/16', '9/16', '11/16', '13/16', '15/16'] as const;

/** One tap on a fraction chip: the box keeps its whole inches and takes this fraction ("23" or "23 1/4" + 5/8 →
 * "23 5/8"; an empty box → "5/8"). */
export function withFraction(text: string, frac: string): string {
  const w = /^\s*(\d+)/.exec(text.replace(/(\d),(?=\d{3}\b)/g, '$1'));
  return w && !/^\s*\d+\s*\/\s*\d+\s*$/.test(text) ? `${Number(w[1])} ${frac}` : frac;
}
