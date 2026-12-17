// One date format for the app and the PDF (CTO 2026-12-18, owner's eye F16): dates follow the account's language –
// en → en-US (12/18/2026), he → he-IL (18.12.2026). The engine's twin is server/cloud/dates.py; both run the shared
// cases in schema/rules.cases.json ("dates"). Intl only, no DOM.
export const LOCALE: Record<string, string> = { en: 'en-US', he: 'he-IL' };
export const localeOf = (lang: string): string => LOCALE[lang] ?? LOCALE.he!;

const DAY: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'numeric', day: 'numeric' };

/** The day only (PDF date line, sheet headers): 12/18/2026 · 18.12.2026. */
export function formatDay(d: Date, lang: string, timeZone?: string): string {
  return d.toLocaleDateString(localeOf(lang), { ...DAY, ...(timeZone ? { timeZone } : {}) });
}

/** Day and time (signed at, measured at): 12/18/2026, 4:22 PM · 18.12.2026, 16:22. The time never breaks before PM. */
export function formatDateTime(iso: string, lang: string, timeZone?: string): string {
  return new Date(iso).toLocaleString(localeOf(lang), { ...DAY, hour: 'numeric', minute: '2-digit', ...(timeZone ? { timeZone } : {}) })
    .replace(/[ \u202f](?=[AaPp]\.?[Mm])/g, '\u00a0');
}
