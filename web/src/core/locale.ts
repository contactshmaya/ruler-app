// The account's country and what follows from it (T-018, D-157: US first, Israel second): currency, date format, the
// default texts and tax of NEW quote settings, the PDF paper size and the units of sizes (mm, or inches in the US: T-020). The app
// language is separate: a US account can use Hebrew and still get US dates and dollars. Data: schema/locales.json,
// read the same way by the engine (server/cloud/locale.py); shared cases in schema/rules.cases.json "locale".
// Pure logic, no DOM: the browser's languages come in from adapters/locale.ts.
import data from '../../../schema/locales.json';

export type Country = 'US' | 'IL';
export type Currency = 'USD' | 'ILS';
export type Paper = 'letter' | 'a4';
/** How sizes are shown and typed (T-020, D-161): mm (Israel) or inches with fractions to 1/16 (US). Stored sizes stay
 * mm and area rates per m² whatever the units; a job quote keeps the units it was made in (quoteFlow `quoteUnits`). */
export type Units = 'mm' | 'in';
/** The default tax of new quote settings: VAT (Israel) or sales tax (US; the carpenter sets the rate). */
export type TaxKind = 'vat' | 'sales';

export interface Locale {
  country: Country;
  currency: Currency;
  /** The Intl tag dates are written with (en-US 12/18/2026 · he-IL 18.12.2026). */
  dateTag: string;
  paper: Paper;
  units: Units;
  /** `ratePct` null = not set (T-019 r5: the US starts with no rate until the carpenter types one; 0 is a real rate). */
  tax: { kind: TaxKind; ratePct: number | null };
}

interface Row { currency: string; date: string; paper: string; units: string; tax: { kind: string; rate_pct: number | null }; languages: string[] }
const ROWS = data.countries as Record<string, Row>;

/** Every country an account can choose, in the file's order (US first). */
export const COUNTRIES = Object.keys(ROWS) as Country[];
export const DEFAULT_COUNTRY = data.default as Country;

export const isCountry = (x: unknown): x is Country => typeof x === 'string' && Object.prototype.hasOwnProperty.call(ROWS, x);

export function localeFor(c: Country): Locale {
  const r = isCountry(c) ? ROWS[c]! : ROWS[DEFAULT_COUNTRY]!;
  return {
    country: isCountry(c) ? c : DEFAULT_COUNTRY, currency: r.currency as Currency, dateTag: r.date, paper: r.paper as Paper,
    units: r.units as Units, tax: { kind: r.tax.kind as TaxKind, ratePct: r.tax.rate_pct },
  };
}

/** A language alone (no stored country yet, e.g. the engine could not be read): its home country, else the default. */
export function countryOfLang(lang: string): Country {
  const l = lang.toLowerCase().split('-')[0] === 'iw' ? 'he' : lang.toLowerCase().split('-')[0]!;
  return COUNTRIES.find((c) => ROWS[c]!.languages.includes(l)) ?? DEFAULT_COUNTRY;
}

/**
 * The first-sign-in default from the browser's languages (most preferred first): the first tag whose region is a
 * known country wins, else the first whose language belongs to one (he → IL, en → US), else the default (US).
 * The carpenter confirms it with one tap or picks the other.
 */
export function guessCountry(tags: readonly string[]): Country {
  for (const tag of tags) {
    const parts = tag.split(/[-_]/);
    const region = parts.slice(1).find((p) => /^[A-Za-z]{2}$/.test(p))?.toUpperCase();
    if (isCountry(region)) return region;
  }
  for (const tag of tags) {
    const l = tag.split(/[-_]/)[0]!.toLowerCase();
    const lang = l === 'iw' ? 'he' : l;
    const c = COUNTRIES.find((x) => ROWS[x]!.languages.includes(lang));
    if (c) return c;
  }
  return DEFAULT_COUNTRY;
}
