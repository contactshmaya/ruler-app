// @NATIVE_MIGRATION navigation: window resize + ResizeObserver + requestAnimationFrame + scrollLeft keep the open quote step in view in the scrolling step bar, window.matchMedia tells a phone width (short titles); native: ScrollView.scrollTo on layout, useWindowDimensions.
// @NATIVE_MIGRATION layout: window scroll / resize + getBoundingClientRect place the inch box's fraction chips under the box (fixed, so a scrolling table never clips them), and window pointer events keep their room until the tap that closed them has ended (T-060); native: a keyboard accessory view (InputAccessoryView) or onLayout + Modal.
// Shared pieces of the quote screens: the job's quote hook, money / size formatting, number field, segmented
// control, the quote flow bar (carpenter screens only, never on the customer's estimate) and the action bar.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useStore } from 'zustand';
import { AlertTriangle, Coins, DoorOpen, LayoutTemplate, PenLine, Ruler } from 'lucide-react';
import { go } from '../../adapters/nav';
import {
  flowSteps, jobFronts, kindOf, localizeJobQuote, quoteUnits, localizeSettings, type Currency, type DefaultTexts, type FrontLabel, type QuoteKind, type QuoteStep,
  type TaxDisplay, taxRateOf, type TaxRateInput, type JobQuote, type SaveState, type SaveFailReason,
  CODE_ROWS,
} from '../../core/quoteFlow';
import { ROW_TYPES, type RowGuess, type RowType } from '../../core/openings';
import { rateBoxText, rateToSave, shownArea, shownRate, type AreaUnit, type TaxMode } from '../../core/pricing';
import { quoteStore } from './deps';
import { quotePlan, unchecked, withKitchenNumbers } from '../../core/kitchen';
import { shellStore } from '../shell/deps';
import { photoNumbers } from '../../core/photoPick';
import { formatDateTime, formatDay, localeOf } from '../../core/dates';
import { countryOfLang, type Country } from '../../core/locale';
import {
  formatMm, formatSize, FRACTIONS_16, FRACTIONS_8, sizeBoxText, sizeText, sizeToSave, syncSizeBox, withFraction, type Units,
} from '../../core/numbers';

export function defaultTexts(t: TFunction): DefaultTexts {
  return {
    taxLabel: t('quote.defaults.taxLabel'),
    salesTaxLabel: t('quote.defaults.salesTax'),
    payments: [t('quote.defaults.pay1'), t('quote.defaults.pay2'), t('quote.defaults.pay3')],
    exclusions: [t('quote.defaults.ex1'), t('quote.defaults.ex2'), t('quote.defaults.ex3')],
  };
}

/** The default texts in every app language and in the current one (for `localizeSettings` / `localizeJobQuote`). */
export function useDefaultTexts() {
  const { i18n } = useTranslation();
  return useMemo(() => ({
    all: (['en', 'he'] as const).map((l) => defaultTexts(i18n.getFixedT(l))),
    cur: defaultTexts(i18n.getFixedT(i18n.language)),
  }), [i18n, i18n.language]);
}

/** The pricing settings as the screens show them: untouched default texts in the current language. */
export function useLocalSettings<S extends Parameters<typeof localizeSettings>[0] | null>(s: S): S {
  const d = useDefaultTexts();
  return useMemo(() => (s ? localizeSettings(s, d.all, d.cur) : s) as S, [s, d]);
}

/** The open job's quote: settings, the job's quote, its maps and the fronts with real-size estimates. */
export function useJobQuote(job: string) {
  const { t } = useTranslation();
  const st = useStore(quoteStore);
  const d = useDefaultTexts();
  useEffect(() => { void quoteStore.getState().openJob(job, defaultTexts(t)); }, [job]);   // the texts only seed new settings
  const mine = st.job === job;
  const settings = useLocalSettings(st.settings);
  const q = useMemo(() => (mine && st.quote ? localizeJobQuote(st.quote, d.all, d.cur) : null), [mine, st.quote, d]);
  // T-020: the fronts' sizes follow the quote's units (no snapping on an inch quote); the screens get the settings with
  // the area in the quote's unit (QuoteRoute, core withQuoteUnits)
  // T-042 P1: each kitchen front once – a front linked across photos is sized from its main photo (core/kitchen.ts)
  const kitchen = mine ? st.kitchen : null;
  // T-042 P1b (D-211): once the job has a kitchen every quote screen names a front by its kitchen number ("7 · B2")
  const maps = useMemo(() => withKitchenNumbers(st.maps, kitchen, st.kitchenVersion), [st.maps, kitchen, st.kitchenVersion]);
  // T-044: "Photo N" is the photo's number in the job's photo list (every photo counts, mapped or not), as the engine's PDF
  const photoNo = useMemo(() => photoNumbers(mine ? st.photos.map((x) => x.photo_id) : []), [mine, st.photos]);
  const fronts = useMemo(() => {
    if (!q) return null;
    const plan = quotePlan(kitchen, maps, q.scales);
    return jobFronts(maps, q.scales, quoteUnits(q), plan.skip, plan.typedW);
  }, [q, maps, kitchen]);
  return {
    s: settings, q, title: mine ? st.title : '', maps: mine ? maps : [], photos: mine ? st.photos : [], photoNo, fronts,
    loading: st.loading || !q || !settings, error: st.error, codesError: mine ? st.codesError : null,
    kind: (settings && q ? kindOf(settings, q) : 'calculated') as QuoteKind,
    // T-019 r7: a failed save is shown by JobSaveBanner (store jobSave, with its reason), so it is not thrown on here
    update: (f: (q: JobQuote) => JobQuote) => st.update(f).catch(() => undefined),
    // T-019 r8 (Vera a): only this job's own save state; a late answer for another job never shows here
    jobSave: mine && st.jobSave.job === job ? st.jobSave : { job, state: 'idle' as const, reason: null },
    /** T-042: links not checked yet (a warning only, D-212 answer 4) and why the kitchen could not be read. */
    kitchenUnchecked: unchecked(kitchen), kitchenError: mine ? st.kitchenError : null,
  };
}

/** T-019 r9: the banner's "Try again": saves the quote as it is on screen, through the screens' own update (the same
 * save path; a failure shows on the banner again). */
export const retryJobSave = (update: (f: (q: JobQuote) => JobQuote) => Promise<unknown>) => () => void update((q) => q);

/** T-019 r7/r8/r9: a job save the device did not keep: one short amber line with the reason and its one action
 * (CLAUDE.md §6), as wide as the cards, never printed. "Try again" only where it can help (not in a window that
 * cannot save at all). Nothing while the saves go through. */
export function JobSaveBanner({ save, onRetry }: { save: { state: SaveState; reason: SaveFailReason | null }; onRetry?: () => void }) {
  const { t } = useTranslation();
  if (save.state !== 'failed') return null;
  const reason = save.reason ?? 'SAVE_FAILED';
  return (
    <div className="no-print job-save-err">
      <div className="banner banner-warn" role="alert" data-save="failed" data-reason={reason}><AlertTriangle size={20} />
        <div className="banner-text">{t(`quote.jobSave.${reason}`)}</div>
        {onRetry && reason !== 'STORAGE_BLOCKED' && <button type="button" className="btn btn-outline" onClick={onRetry}>{t('quote.jobSave.retry')}</button>}
      </div>
    </div>
  );
}

const locale = localeOf;   // core/dates.ts: numbers by app language, en → en-US, he → he-IL

/** T-018: the account's country (GET /me). Not read (engine unreachable): the app language's home country. */
export function useCountry(): Country {
  const { i18n } = useTranslation();
  return useStore(shellStore, (x) => x.country) ?? countryOfLang(i18n.language);
}

/** Money with 2 decimals; `sym` adds the currency sign (totals). Figures are estimates: screens label them so. */
const PHONE = '(max-width: 599px)';
/** Phone width (the shell's phone breakpoint), for texts that need a shorter form there. */
export function usePhone(): boolean {
  const [on, setOn] = useState(() => typeof window !== 'undefined' && window.matchMedia(PHONE).matches);   // no window: markup tests
  useEffect(() => {
    const m = window.matchMedia(PHONE);
    const f = () => setOn(m.matches);
    m.addEventListener('change', f);
    return () => m.removeEventListener('change', f);
  }, []);
  return on;
}


/** `quoteCountry`: dates in a job quote's own locale (T-019: an old dollar quote keeps US dates after the account's
 * country changes); without it, the account's country. */
export function useFmt(quoteCountry?: Country) {
  const { i18n } = useTranslation();
  const lang = i18n.language;
  const account = useCountry();
  const country = quoteCountry ?? account;
  return useMemo(() => {
    const n2 = new Intl.NumberFormat(locale(lang), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const n0 = new Intl.NumberFormat(locale(lang), { maximumFractionDigits: 0 });
    const n1 = new Intl.NumberFormat(locale(lang), { minimumFractionDigits: 1, maximumFractionDigits: 2 });
    const d2 = new Intl.NumberFormat(locale(lang), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const r2 = new Intl.NumberFormat(locale(lang), { minimumFractionDigits: 0, maximumFractionDigits: 2 });
    // the sign comes from Intl (no literal currency sign in the repo: the privacy scan treats one as cost-sheet text)
    const sign = (c: Currency) => new Intl.NumberFormat(locale(lang), { style: 'currency', currency: c, currencyDisplay: 'narrowSymbol' })
      .formatToParts(0).find((x) => x.type === 'currency')?.value ?? c;
    return {
      money: (v: number, c?: Currency) => `${c ? sign(c) : ''}${n2.format(v)}`.replace(/^(.)-/, '-$1'),
      whole: (v: number, c?: Currency) => `${c ? sign(c) : ''}${n0.format(v)}`,
      /** An area, sq ft or m², to 2 decimals – the number the material line multiplies (T-020 r2, CTO A). */
      area: (v: number) => d2.format(shownArea(v)),
      /** A ratio with 1–2 decimals (the scale's mm per pixel / px per inch), as before. */
      ratio: (v: number) => n1.format(v),
      mm: (v: number) => formatMm(v, lang),   // the shared size formatter (core/numbers.ts)
      /** T-020: an area rate (stored per m²) as shown: per m² (whole as before, cents if it has them), per sq ft with cents. */
      // r2 (CTO A): the rate the line multiplies, to the cent (per m²: a whole rate reads as before, "500")
      rate: (ratePerM2: number, unit: AreaUnit, c?: Currency) => `${c ? sign(c) : ''}${(unit === 'm2' ? r2 : n2).format(shownRate(ratePerM2, unit))}`,
      pct: (v: number) => `${v > 0 ? '+' : ''}${n1.format(Math.round(v * 10) / 10)}%`,
      sign,
      // one date format for every screen and the PDF (core/dates.ts, F16), by the ACCOUNT'S COUNTRY (T-018), not the
      // app language: US 12/16/2026, 4:22 PM; IL 16.12.2026, 16:22
      // isolated left-to-right (LRI … PDI, written as escapes): a US time ("4:22 PM") in a Hebrew line keeps its order
      date: (iso: string) => `\u2066${formatDateTime(iso, country)}\u2069`,
      day: (d: Date) => formatDay(d, country),
    };
  }, [lang, country]);
}

/** T-020 (D-161): sizes in a quote's units. `sizeText` is the shared formatter (core/numbers.ts) bound to the units
 * (whole mm, or inches to 1/16 with ″); `size` one size; `word` the unit word after a size (mm only: an inch size
 * carries its ″); `head` the unit for column headers and labels ("in" / «אינץ'»; nothing for mm, as before). */
export function useSizes(units: Units) {
  const { t } = useTranslation();
  return useMemo(() => ({
    units,
    sizeText: (w: number, h: number, lang: string, approx = false) => sizeText(w, h, lang, approx, units),
    size: (mm: number, lang: string) => formatSize(mm, units, lang),
    word: units === 'in' ? '' : t('quote.mm'),
    head: units === 'in' ? t('quote.inch') : '',
  }), [units, t]);
}

/** "Real width (in)": a header or label with the inch unit; unchanged for mm. */
export const withHead = (label: string, head: string, t: TFunction) => (head ? t('quote.withUnit', { label, unit: head }) : label);

/**
 * T-020: a size box in inches (US quotes). The keyboard is the numeric pad (whole inches and decimals); while the box
 * has focus a layer of fraction chips (1/8 … 7/8, and "1/16" for the odd sixteenths) sits under it: one tap sets the
 * fraction. Takes 23 5/8, 23-5/8, 23.625 and 600mm (core parseSize). Writes only on a real edit (core sizeToSave), so a
 * stored 600 mm shown as 23 5/8 never becomes 600.08 by being opened and left. r2 (owner-eye 5): a bare number – the
 * unit is in the header or the label. r2 (owner-eye 2): the chips are one row on a tablet and a 2-row grid on a phone,
 * and the box keeps the layer's height free under itself, so the content below moves down and stays reachable.
 */
export function InchField({ value, onChange, label, width = 80 }:
  { value: number | null | undefined; onChange: (mm: number | null) => void; label: string; width?: number }) {
  const { t } = useTranslation();
  const phone = usePhone();
  const [text, setText] = useState(() => sizeBoxText(value, 'in'));
  const [open, setOpen] = useState(false);
  const [odd, setOdd] = useState(false);
  const [bad, setBad] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const layer = useRef<HTMLSpanElement>(null);
  // the chips sit under the box in a fixed layer (a table that scrolls sideways would clip them), kept under the box
  // while the page scrolls, inside the screen; in Hebrew they line up with the box's right edge
  const [at, setAt] = useState<{ top: number; left?: number; right?: number } | null>(null);
  const [room, setRoom] = useState(0);
  // T-060: the room stays while the tap that took the focus away is still going on. The blur comes on that tap's press
  // (a finger: on the tap itself, after the finger is up; a mouse / pen: on the press), and dropping the room at once
  // moved what was under the finger up by the layer's height before its release, so the tap missed ("Mark a tile"
  // needed a second tap on an inch quote). The room goes once that tap's click has been handled.
  const [keep, setKeep] = useState(false);
  const down = useRef(0);
  useEffect(() => {
    if (!open) return;
    const d = () => { down.current += 1; };
    const u = () => { down.current = Math.max(0, down.current - 1); };
    window.addEventListener('pointerdown', d, true);
    window.addEventListener('pointerup', u, true);
    window.addEventListener('pointercancel', u, true);
    return () => { window.removeEventListener('pointerdown', d, true); window.removeEventListener('pointerup', u, true); window.removeEventListener('pointercancel', u, true); };
  }, [open]);
  const release = () => {
    // after the tap: a press still held ends with its pointerup / pointercancel (its click comes in the same task);
    // a finger's tap (already up) dispatches its click in the same task as the blur; both run before this timer
    const later = () => {
      window.removeEventListener('pointerup', later, true);
      window.removeEventListener('pointercancel', later, true);
      setTimeout(() => setKeep(false), 0);
    };
    if (down.current > 0) {
      window.addEventListener('pointerup', later, true);
      window.addEventListener('pointercancel', later, true);
    } else later();
  };
  const place = () => {
    const el = input.current?.parentElement;
    if (!el) return;
    const r = el.getBoundingClientRect(), vw = window.innerWidth;
    const lw = layer.current?.offsetWidth ?? 0;
    const rtl = getComputedStyle(el).direction === 'rtl';
    setAt(rtl ? { top: r.bottom + 4, right: Math.max(8, Math.min(vw - r.right, vw - 8 - lw)) }
      : { top: r.bottom + 4, left: Math.max(8, Math.min(r.left, vw - 8 - lw)) });
  };
  useEffect(() => {
    if (!open) return;
    place();
    window.addEventListener('scroll', place, true);
    window.addEventListener('resize', place);
    return () => { window.removeEventListener('scroll', place, true); window.removeEventListener('resize', place); };
  }, [open]);
  // the room under the box = the layer's height (measured once it is drawn), then placed again with its real width
  useLayoutEffect(() => {
    const h = open && layer.current ? layer.current.offsetHeight + 8 : keep ? room : 0;
    if (h !== room) setRoom(h);
    if (open && layer.current) place();
  }, [open, odd, phone, at === null, keep]);
  useEffect(() => {
    // Vera 5: a change from outside replaces the box's text, also while that text is not a size (core syncSizeBox)
    const next = syncSizeBox(value, text, 'in');
    if (next !== text) { setText(next); setBad(false); }
  }, [value]);
  const apply = (next: string) => {
    setText(next);
    const r = sizeToSave(value, next, 'in');
    setBad(!r.write && r.invalid);
    if (r.write) onChange(r.mm);
  };
  const fr = odd ? FRACTIONS_16 : FRACTIONS_8;
  return (
    <span className={`inch-field${open ? ' open' : ''}`} style={room ? { paddingBlockEnd: room } : undefined}
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) { setKeep(true); setOpen(false); setOdd(false); setAt(null); release(); } }}>
      <span className="unit-input">
        <input ref={input} aria-label={label} inputMode="decimal" dir="ltr" value={text} style={{ width }} aria-invalid={bad || undefined}
          onFocus={() => { setKeep(false); setOpen(true); }} onChange={(e) => apply(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
      </span>
      {open && (
        <span ref={layer} className={`frac-row${phone ? ' grid' : ''}`} role="group" aria-label={t('quote.fractions')} dir="ltr"
          style={{ ...(at ?? { top: -9999, left: 0 }), ...(phone ? { gridTemplateColumns: `repeat(${Math.ceil((fr.length + 1) / 2)}, 1fr)` } : {}) }}>
          {fr.map((x) => (
            <button key={x} type="button" className="frac" tabIndex={-1} onPointerDown={(e) => e.preventDefault()}
              onClick={() => { apply(withFraction(text, x)); input.current?.focus(); }}>{x}</button>
          ))}
          <button type="button" className="frac frac-more" tabIndex={-1} aria-pressed={odd} onPointerDown={(e) => e.preventDefault()}
            onClick={() => { setOdd(!odd); input.current?.focus(); }}>{odd ? t('quote.fractionsEighths') : t('quote.fractionsSixteenths')}</button>
        </span>
      )}
    </span>
  );
}

/** T-020: a material's rate box. Per m² it is the plain number box (as before); per sq ft it shows cents and stores per
 * m², unrounded, only on a real edit (core rateToSave), so a stored rate never drifts by being shown. r2 (Vera 6): an
 * ambiguous comma ("12,5") or a non-number is not saved and the box says why; the settings chip says "Not saved". */
export function RateField({ value, onChange, unit, label, unitText, field, width = 72 }:
  { value: number; onChange: (ratePerM2: number) => void; unit: AreaUnit; label: string; unitText: string; field: string; width?: number }) {
  const { t } = useTranslation();
  const [text, setText] = useState(() => rateBoxText(value, unit));
  const [err, setErr] = useState<'RATE_COMMA' | 'RATE_INVALID' | null>(null);
  useEffect(() => { if (unit !== 'm2') quoteStore.getState().setFieldInvalid(field, !!err); }, [field, err, unit]);
  useEffect(() => () => quoteStore.getState().setFieldInvalid(field, false), [field]);
  useEffect(() => {
    const r = rateToSave(value, text, unit);
    if (r.write || r.error) { setText(rateBoxText(value, unit)); setErr(null); }
  }, [value, unit]);   // follow outside changes, keep what is being typed
  if (unit === 'm2') return <NumField label={label} unit={unitText} width={width} value={value || null} onChange={(v) => onChange(v ?? 0)} />;
  // the box and, when refused, its message on its own line of the material's row (.mat-err spans the row)
  return (
    <>
      <span className="unit-input">
        <input aria-label={label} inputMode="decimal" value={text} style={{ width }} aria-invalid={err ? true : undefined}
          onChange={(e) => {
            const v = e.target.value.replace(/[^\d.,]/g, '');
            setText(v);
            const r = rateToSave(value, v, unit);
            setErr(r.write ? null : r.error ?? null);
            if (r.write) onChange(r.ratePerM2);
          }} />
        <span className="u"><CurText text={unitText} /></span>
      </span>
      {err && <span className="field-err mat-err" role="alert" data-error={err}>{t(`quote.settings.rateErr.${err}`)}</span>}
    </>
  );
}

/** T-019 r10 (D-163): the customer's "Tax not included" line right under the total, while the rate is not set (core
 * taxDisplay.customerNotIncluded). Plain small text; it prints with the estimate. Nothing otherwise. */
export function TaxNotIncludedRow({ d, tax }: { d: TaxDisplay; tax: string }) {
  const { t } = useTranslation();
  if (!d.customerNotIncluded) return null;
  return (
    <tr className="tax-not-included" data-note="tax-not-included">
      <td colSpan={2}>{d.customerNotIncluded === 'sales' ? t('quote.estimate.taxNotIncluded', { tax }) : t('quote.estimate.vatNotIncluded', { tax })}</td>
    </tr>
  );
}

/** The row before the tax: "Subtotal" in a sales-tax country (US), else "Before <tax>" (core taxDisplay, T-019). */
export const beforeTaxText = (t: TFunction, d: TaxDisplay, tax: string) =>
  (d.subtotal ? t('quote.price.l.subtotal') : t('quote.price.l.beforeTax', { tax }));

/** T-019 r5 (CTO 12-18): the carpenter's soft note while the tax rate is NOT SET (core taxDisplay); an explicit 0 % gets
 * none. US: "Set your sales tax rate (0% if none)"; a VAT country names its own tax. Warns only, never blocks. */
export function SetTaxRateNote({ d, tax }: { d: TaxDisplay; tax: string }) {
  const { t } = useTranslation();
  if (!d.setRateNote) return null;
  return <span className="chip chip-warn" role="status" data-note="set-tax-rate">
    {d.setRateNote === 'sales' ? t('quote.price.setTaxRate') : t('quote.price.setVatRate', { tax })}</span>;
}

/** The carpenter's tax row: "Sales tax 7.25%", "VAT 18% (included)", or "Sales tax (not set)" while no rate is set
 * (T-019 r5; the total counts it as 0). */
export const taxRowText = (t: TFunction, tax: { ratePct: number | null; mode: TaxMode }, label: string) =>
  (tax.ratePct === null ? t('quote.price.l.taxNotSet', { tax: label })
    : tax.mode === 'included' ? t('quote.price.l.taxIncl', { tax: label, pct: tax.ratePct }) : t('quote.price.l.tax', { tax: label, pct: tax.ratePct }));

/** A front's name on every screen: the PDF's code (W1, B1 …; F17), Latin in both languages. */
/** O3 (interim) + owner's eye F22: in Hebrew the Latin codes get a key, one code per row with its word (a letter is
 * never split from its word), only the codes on this screen. Nothing in English (quote.codesNote is empty there). */
export function CodesKey({ codes }: { codes: Iterable<string> }) {
  const { t } = useTranslation();
  const intro = t('quote.codesNote');
  const all = [...codes];
  const letters = CODE_ROWS.split('').filter((c) => all.some((x) => x.startsWith(c)));
  if (!intro || !letters.length) return null;
  return (
    <div className="codes-note">
      <p>{intro}</p>
      <ul className="codes-key">{letters.map((c) => <li key={c}><b dir="ltr">{c}</b><span>{t(`quote.codeName.${c}`)}</span></li>)}</ul>
    </div>
  );
}

/** A front's name as plain text (lists, messages, aria labels): its code (B2), or with a kitchen (T-042 P1b, D-211) its
 * kitchen number and the code, "7 · B2", isolated left to right (LRI … PDI) so a Hebrew line never turns it round. */
export const labelText = (_t: TFunction, l: FrontLabel | null | undefined, fallback = '') =>
  (!l ? fallback : l.gid !== undefined ? `\u2066${l.gid} · ${l.code}\u2069` : l.code);

/** T-042 P1b: a front's name on screen – the kitchen number, with the photo's code small beside it; the code alone
 * without a kitchen (as before). Left to right in both languages. */
export function FrontName({ l, fallback = '' }: { l: FrontLabel | null | undefined; fallback?: string }) {
  if (!l) return <>{fallback}</>;
  if (l.gid === undefined) return <>{l.code}</>;
  return <bdi dir="ltr" className="fname" data-gid={l.gid}><b>{l.gid}</b><small className="fcode"> · {l.code}</small></bdi>;
}

/** The same inside an SVG <text>: the number, then the code in a smaller tspan. `small`: the code's size against the
 * number (the drawing 0.6; the photo canvas 0.8, owner's eye P1b FIX 2: the code stays ≥ 12 px there). */
export function SvgFrontName({ l, small = 0.6 }: { l: FrontLabel; small?: number }) {
  if (l.gid === undefined) return <>{l.code}</>;
  return <>{l.gid}<tspan className="fcode" fontSize={`${small}em`}> · {l.code}</tspan></>;
}

/** T-009d: the row the app guessed with no floor cue (core rowGuess): a soft note while nobody set it (warns only,
 * never blocks) and W / B in one tap (core setRowType through the editor store). Nothing when no row was guessed. */
export function RowGuessBar({ guess, onSet }: { guess: RowGuess | null; onSet: (t: RowType) => void }) {
  const { t } = useTranslation();
  if (!guess) return null;
  return (
    <div className="row-guess hstack">
      {!guess.set && <span className="chip chip-warn" role="status">{t('quote.rowGuess.note')}</span>}
      <div role="radiogroup" aria-label={t('quote.rowGuess.switch')} className="seg">
        {ROW_TYPES.map((r) => (
          <button key={r} type="button" role="radio" aria-checked={guess.type === r} className={guess.type === r ? 'on' : ''}
            onClick={() => onSet(r)}><b dir="ltr">{r}</b>&nbsp;{t(`quote.codeName.${r}`)}</button>
        ))}
      </div>
    </div>
  );
}

/** Number input with a unit box; empty = null. Accepts "1,000" and "12.5". */
/** Text with the currency sign drawn readable: at small sizes the UI font's shekel sign is a tiny glyph (owner's eye 12-17). */
export function CurText({ text }: { text: string }) {
  // any currency sign by its Unicode class (no currency glyph in the sources or the bundle: the privacy scan forbids it)
  const parts = text.split(/(\p{Sc})/u);
  // one inline box, so a grid / flex parent (the field's unit cell) keeps the sign and its words on one line
  return <span className="cur-text">{parts.map((x, i) => (/^\p{Sc}$/u.test(x) ? <span key={i} className="cur">{x}</span> : x))}</span>;
}

export function NumField({ value, onChange, unit, label, width = 88, step }:
  { value: number | null | undefined; onChange: (v: number | null) => void; unit?: string; label: string; width?: number; step?: 'int' }) {
  const [text, setText] = useState(value == null ? '' : String(value));
  useEffect(() => {
    const cur = Number(text.replace(/,/g, ''));
    if (value == null ? text !== '' : cur !== value) setText(value == null ? '' : String(value));
  }, [value]);   // follow outside changes, keep what is being typed
  return (
    <span className="unit-input">
      <input aria-label={label} inputMode={step === 'int' ? 'numeric' : 'decimal'} value={text} style={{ width }}
        onChange={(e) => {
          const v = e.target.value.replace(/[^\d.,]/g, '');
          setText(v);
          const n = Number(v.replace(/,/g, ''));
          onChange(v.trim() === '' || !Number.isFinite(n) ? null : n);
        }} />
      {unit && <span className="u"><CurText text={unit} /></span>}
    </span>
  );
}

/** T-019 r3/r5: the tax-rate box. A blank box is NOT SET (null); "0" is a real 0 %; a negative or unreadable rate is
 * not passed on (never saved) and the field says why under the box. */
export function TaxRateField({ value, onChange, label, field }:
  { value: number | null; onChange: (ratePct: number | null) => void; label: string; field: string }) {
  const { t } = useTranslation();
  const shown = (v: number | null) => (v === null ? '' : String(v));
  const [text, setText] = useState(shown(value));
  const [err, setErr] = useState<Extract<TaxRateInput, { ok: false }>['error'] | null>(null);
  // T-019 r4: the store knows a field holds an unsaved, invalid value (the settings chip says "Not saved"); leaving the
  // screen drops the typed text, so the mark goes with it
  useEffect(() => { quoteStore.getState().setFieldInvalid(field, !!err); }, [field, err]);
  useEffect(() => () => quoteStore.getState().setFieldInvalid(field, false), [field]);
  useEffect(() => {
    const r = taxRateOf(text);
    if (!(r.ok && r.ratePct === value)) { setText(shown(value)); setErr(null); }
  }, [value]);   // follow outside changes, keep what is being typed
  return (
    <span className="vstack tax-rate">
      <span className="unit-input">
        {/* T-019 r8: numbers read left to right in Hebrew too ("-3", not "3-") */}
        <input aria-label={label} inputMode="decimal" dir="ltr" value={text} style={{ width: 56 }} aria-invalid={err ? true : undefined}
          onChange={(e) => {
            const v = e.target.value.replace(/[^\d.,-]/g, '');
            setText(v);
            const r = taxRateOf(v);
            setErr(r.ok ? null : r.error);
            if (r.ok) onChange(r.ratePct);
          }} />
        <span className="u">%</span>
      </span>
      {err && <span className="field-err" role="alert" data-error={err}>{t(`quote.settings.taxRateErr.${err}`)}</span>}
    </span>
  );
}

export function Seg<T extends string>({ value, options, onChange, label, dark }:
  { value: T; options: { id: T; label: string }[]; onChange: (v: T) => void; label: string; dark?: boolean }) {
  return (
    <div className={`seg${dark ? ' seg-dark' : ''}`} role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button key={o.id} type="button" role="radio" aria-checked={o.id === value} className={o.id === value ? 'on' : ''}
          onClick={() => onChange(o.id)}><CurText text={o.label} /></button>
      ))}
    </div>
  );
}

const ICON: Record<QuoteStep, ReactNode> = {
  scale: <Ruler size={18} />, price: <Coins size={18} />, estimate: <PenLine size={18} />, measure: <Ruler size={18} />,
  openings: <DoorOpen size={18} />, elevation: <LayoutTemplate size={18} />,
};

/** D-154: the simple quote has its own words for "estimate" (Hebrew «הצעת מחיר», not «אומדן»): the key's `…Simple`
 * twin for a simple quote, else the key itself. */
export const quoteWord = (key: string, kind: QuoteKind): string => (kind === 'simple' ? `${key}Simple` : key);

/** The quote's sub-steps (neutral words only, D-131). `locked` (core quoteChrome): measuring and openings before the
 * customer signed; a tab may carry an orange count (Openings: still on the default, D-159). */
export function QuoteFlow({ job, kind, on, locked, measurer = false, badge = {} }:
  { job: string; kind: QuoteKind; on: QuoteStep; locked: readonly QuoteStep[]; measurer?: boolean; badge?: Partial<Record<QuoteStep, number>> }) {
  const { t, i18n } = useTranslation();
  const steps = flowSteps(kind, measurer);   // measurer mode: no price and no estimate tab at all (D-131, D-146)
  const idx = steps.indexOf(on);
  const nav = useRef<HTMLElement>(null);
  // a narrow screen scrolls the bar: keep the open step fully in view, with a margin (after layout, and again when
  // the bar changes size: screen turned, fonts loaded). Works in RTL too (only relative scrolling).
  useEffect(() => {
    let raf = 0;
    const show = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const n = nav.current;
        const el = n?.querySelector<HTMLElement>('[aria-current]');
        if (!n || !el) return;
        const r = el.getBoundingClientRect(), nr = n.getBoundingClientRect(), pad = 12;
        if (r.left < nr.left + pad) n.scrollLeft -= nr.left + pad - r.left;
        else if (r.right > nr.right - pad) n.scrollLeft += r.right - (nr.right - pad);
      });
    };
    show();
    const ro = new ResizeObserver(show);
    if (nav.current) ro.observe(nav.current);
    window.addEventListener('resize', show);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); window.removeEventListener('resize', show); };
  }, [on, steps.length, i18n.language]);   // F16: a language switch flips the bar's start side: show the tab again
  // tab words: the simple quote's own words (D-154); measurer mode has no estimate tab at all (D-146, flowSteps)
  const label = (s: QuoteStep) => (s !== 'estimate' ? `quote.flow.${s}` : quoteWord('quote.flow.estimate', kind));
  return (
    <nav ref={nav} className="qflow no-select" aria-label={t('quote.flow.title')}>
      {steps.map((s, i) => (
        <button key={s} type="button" className={s === on ? 'on' : idx >= 0 && i < idx ? 'done' : ''}
          aria-current={s === on ? 'step' : undefined} disabled={locked.includes(s)}
          onClick={() => go({ name: 'quote', job, step: s })}>{ICON[s]}{t(label(s))}
          {!locked.includes(s) && !!badge[s] && <span className="qbadge num">{badge[s]}</span>}</button>
      ))}
      <span className="spacer" />
      <button type="button" className={on === 'elevation' ? 'on' : ''} aria-current={on === 'elevation' ? 'step' : undefined}
        onClick={() => go({ name: 'quote', job, step: 'elevation' })}>{ICON.elevation}{t('quote.flow.elevation')}</button>
    </nav>
  );
}

/** D-159 / owner's eye F13–F14: the openings left to do, one short line; a part at 0 is left out, nothing at 0 + 0.
 * A warning only – Finish and the PDF never wait for it (Q13). */
export function OpeningsWarn({ toCheck, noHandle }: { toCheck: number; noHandle: number }) {
  const { t } = useTranslation();
  const parts = [toCheck > 0 ? t('openings.warnToCheck', { n: toCheck }) : '', noHandle > 0 ? t('openings.handlesNotSet', { n: noHandle }) : ''].filter(Boolean);
  return parts.length ? <span className="warnline" role="status">{parts.join(' · ')}</span> : null;
}

export function ActionBar({ children }: { children: ReactNode }) {
  return <footer className="actionbar no-select">{children}</footer>;
}

/** Form error codes from core (pricing.ts / quoteFlow.ts) → their texts (carpenter screens only). */
export function ErrorList({ codes }: { codes: string[] }) {
  const { t } = useTranslation();
  const known = ['MATERIAL_MISSING', 'MATERIAL_RATE_INVALID', 'TOO_MANY_MATERIALS', 'PAYMENTS_COUNT', 'PAYMENTS_NOT_100',
    'ONE_NUMBER_MISSING', 'DISCOUNT_INVALID', 'EXTRA_INVALID', 'SIDE_PANELS_INVALID', 'SIDE_PANEL_PRICE_INVALID', 'SIDE_PANEL_PRICE_MISSING'];
  const keys = [...new Set(codes.map((c) => {
    const base = c.split(/[:@]/)[0]!;
    if (known.includes(base)) return base;
    if (base.startsWith('SCALE_')) return 'SCALE';
    if (base === 'FRONT_SHAPE') return 'FRONT_SHAPE';
    return 'OTHER';
  }))];
  if (!keys.length) return null;
  return (
    <div className="banner banner-warn" role="status">
      <div className="banner-text vstack" style={{ gap: 4 }}>{keys.map((k) => <span key={k}>{t(`quote.err.${k}`)}</span>)}</div>
    </div>
  );
}
