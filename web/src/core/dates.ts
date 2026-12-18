// One date format for the app and the PDF (CTO 2026-12-18, owner's eye F16). T-018: dates follow the ACCOUNT'S COUNTRY
// (core/locale.ts): US → en-US (12/18/2026), IL → he-IL (18.12.2026), whatever the app language. Passing a language
// instead of a country (no stored country known) uses that language's home country: en → US, he → IL, as before.
// The engine's twin is server/cloud/dates.py; both run the shared cases in schema/rules.cases.json ("dates", "locale").
// Intl only, no DOM.
import { countryOfLang, isCountry, localeFor, type Country } from './locale';

/** Number formatting by app language (sizes, amounts): en → en-US, he → he-IL. Dates use `dateTag` below. */
export const LOCALE: Record<string, string> = { en: 'en-US', he: 'he-IL' };
export const localeOf = (lang: string): string => LOCALE[lang] ?? LOCALE.he!;

/** The Intl tag for dates: a country's own, or a language's home country's. */
export const dateTag = (who: Country | string): string => localeFor(isCountry(who) ? who : countryOfLang(who)).dateTag;

const DAY: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'numeric', day: 'numeric' };

/** The day only (PDF date line, sheet headers, job list): 12/18/2026 · 18.12.2026. `who`: the account's country. */
export function formatDay(d: Date, who: Country | string, timeZone?: string): string {
  return d.toLocaleDateString(dateTag(who), { ...DAY, ...(timeZone ? { timeZone } : {}) });
}

/** Day and time (signed at, measured at): 12/18/2026, 4:22 PM · 18.12.2026, 16:22. The time never breaks before PM. */
export function formatDateTime(iso: string, who: Country | string, timeZone?: string): string {
  return new Date(iso).toLocaleString(dateTag(who), { ...DAY, hour: 'numeric', minute: '2-digit', ...(timeZone ? { timeZone } : {}) })
    // Intl puts a space or a narrow no-break space (U+202F) before AM / PM; both become one no-break space (U+00A0),
    // written as escapes so no invisible character sits in the source
    .replace(/[ \u202f](?=[AaPp]\.?[Mm])/g, '\u00a0');
}
