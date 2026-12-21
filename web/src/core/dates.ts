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

/** T-030 item 10 (D-13): a clock time (when a daily limit resets, when a pause ends) in the account's time zone (the
 * profile's `tz`), in the account country's style: 00:00 (IL) · 12:00 AM (US). When that zone is not the device's own,
 * the zone's short name is added (00:00 GMT+2), so the time can't be read as local. A zone the browser doesn't know
 * falls back to the device's own zone. Null for a time that can't be read. */
export function formatTime(iso: string, who: Country | string, timeZone?: string | null, deviceZone?: string): string | null {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return null;
  const tag = dateTag(who);
  // 24-hour countries write the hour with two digits (00:00, not 0:00); 12-hour ones don't (9:00 AM)
  const h12 = new Intl.DateTimeFormat(tag, { hour: 'numeric' }).resolvedOptions().hour12 === true;
  const opts: Intl.DateTimeFormatOptions = { hour: h12 ? 'numeric' : '2-digit', minute: '2-digit' };
  let zone: string | undefined;
  if (timeZone) {
    try { new Intl.DateTimeFormat('en-US', { timeZone }); zone = timeZone; } catch { zone = undefined; }
  }
  const device = deviceZone ?? new Intl.DateTimeFormat().resolvedOptions().timeZone;
  const other = !!zone && offsetAt(t, zone) !== offsetAt(t, device);   // same clock time on this device: no zone name
  return new Date(t).toLocaleTimeString(tag, { ...opts, timeZone: zone ?? device, ...(other ? { timeZoneName: 'short' } : {}) })
    .replace(/[  ](?=[AaPp]\.?[Mm])/g, ' ');
}
/** The zone's UTC offset at that moment, as Intl names it ("GMT+2"); used only to tell two zones apart. */
const offsetAt = (t: number, timeZone: string) =>
  new Intl.DateTimeFormat('en-US', { timeZone, timeZoneName: 'shortOffset' }).formatToParts(t).find((p) => p.type === 'timeZoneName')?.value ?? timeZone;

/** Day and time (signed at, measured at): 12/18/2026, 4:22 PM · 18.12.2026, 16:22. The time never breaks before PM. */
export function formatDateTime(iso: string, who: Country | string, timeZone?: string): string {
  return new Date(iso).toLocaleString(dateTag(who), { ...DAY, hour: 'numeric', minute: '2-digit', ...(timeZone ? { timeZone } : {}) })
    // Intl puts a space or a narrow no-break space (U+202F) before AM / PM; both become one no-break space (U+00A0),
    // written as escapes so no invisible character sits in the source
    .replace(/[ \u202f](?=[AaPp]\.?[Mm])/g, '\u00a0');
}
