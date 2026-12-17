// @NATIVE_MIGRATION navigation: window resize + ResizeObserver + requestAnimationFrame + scrollLeft keep the open quote step in view in the scrolling step bar, window.matchMedia tells a phone width (short titles); native: ScrollView.scrollTo on layout, useWindowDimensions.
// Shared pieces of the quote screens: the job's quote hook, money / size formatting, number field, segmented
// control, the quote flow bar (carpenter screens only, never on the customer's estimate) and the action bar.
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { useStore } from 'zustand';
import { Coins, LayoutTemplate, PenLine, Ruler } from 'lucide-react';
import { go } from '../../adapters/nav';
import {
  flowSteps, jobFronts, kindOf, localizeJobQuote, localizeSettings, type Currency, type DefaultTexts, type FrontLabel, type QuoteKind, type QuoteStep,
} from '../../core/quoteFlow';
import { quoteStore } from './deps';

export function defaultTexts(t: TFunction): DefaultTexts {
  return {
    taxLabel: t('quote.defaults.taxLabel'),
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
  const fronts = useMemo(() => (q ? jobFronts(st.maps, q.scales) : null), [q, st.maps]);
  return {
    s: settings, q, title: mine ? st.title : '', maps: mine ? st.maps : [], photos: mine ? st.photos : [], fronts,
    loading: st.loading || !q || !settings, error: st.error,
    kind: (settings && q ? kindOf(settings, q) : 'calculated') as QuoteKind,
    update: st.update,
  };
}

const locale = (lang: string) => (lang === 'en' ? 'en-US' : 'he-IL');

/** Money with 2 decimals; `sym` adds the currency sign (totals). Figures are estimates: screens label them so. */
const PHONE = '(max-width: 599px)';
/** Phone width (the shell's phone breakpoint), for texts that need a shorter form there. */
export function usePhone(): boolean {
  const [on, setOn] = useState(() => window.matchMedia(PHONE).matches);
  useEffect(() => {
    const m = window.matchMedia(PHONE);
    const f = () => setOn(m.matches);
    m.addEventListener('change', f);
    return () => m.removeEventListener('change', f);
  }, []);
  return on;
}

const DAY: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'numeric', day: 'numeric' };

export function useFmt() {
  const { i18n } = useTranslation();
  const lang = i18n.language;
  return useMemo(() => {
    const n2 = new Intl.NumberFormat(locale(lang), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const n0 = new Intl.NumberFormat(locale(lang), { maximumFractionDigits: 0 });
    const n1 = new Intl.NumberFormat(locale(lang), { minimumFractionDigits: 1, maximumFractionDigits: 2 });
    // the sign comes from Intl (no literal currency sign in the repo: the privacy scan treats one as cost-sheet text)
    const sign = (c: Currency) => new Intl.NumberFormat(locale(lang), { style: 'currency', currency: c, currencyDisplay: 'narrowSymbol' })
      .formatToParts(0).find((x) => x.type === 'currency')?.value ?? c;
    return {
      money: (v: number, c?: Currency) => `${c ? sign(c) : ''}${n2.format(v)}`.replace(/^(.)-/, '-$1'),
      whole: (v: number, c?: Currency) => `${c ? sign(c) : ''}${n0.format(v)}`,
      area: (v: number) => n1.format(v),
      mm: (v: number) => n0.format(Math.round(v)),
      pct: (v: number) => `${v > 0 ? '+' : ''}${n1.format(Math.round(v * 10) / 10)}%`,
      sign,
      // one date format on every quote screen: the full year (en-US 12/16/2026, 4:22 PM; he-IL 16.12.2026, 16:22)
      // the time stays on one line ("4:47 PM" never breaks before PM)
      date: (iso: string) => new Date(iso).toLocaleString(locale(lang), { ...DAY, hour: 'numeric', minute: '2-digit' }).replace(/[ \u202f](?=[AaPp]\.?[Mm])/g, '\u00a0'),
      day: (d: Date) => d.toLocaleDateString(locale(lang), DAY),
    };
  }, [lang]);
}

export const labelText = (t: TFunction, l: FrontLabel | null | undefined, fallback = '') =>
  l ? `${t(`quote.kindShort.${l.kind}`)}${l.n}` : fallback;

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
  elevation: <LayoutTemplate size={18} />,
};

/** D-154: the simple quote has its own words for "estimate" (Hebrew «הצעת מחיר», not «אומדן»): the key's `…Simple`
 * twin for a simple quote, else the key itself. */
export const quoteWord = (key: string, kind: QuoteKind): string => (kind === 'simple' ? `${key}Simple` : key);

/** The quote's sub-steps (neutral words only, D-131). Measuring opens after the customer signed. */
export function QuoteFlow({ job, kind, on, signed, measurer = false }:
  { job: string; kind: QuoteKind; on: QuoteStep; signed: boolean; measurer?: boolean }) {
  const { t } = useTranslation();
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
  }, [on, steps.length]);
  // tab words: the simple quote's own words (D-154); measurer mode has no estimate tab at all (D-146, flowSteps)
  const label = (s: QuoteStep) => (s !== 'estimate' ? `quote.flow.${s}` : quoteWord('quote.flow.estimate', kind));
  return (
    <nav ref={nav} className="qflow no-select" aria-label={t('quote.flow.title')}>
      {steps.map((s, i) => (
        <button key={s} type="button" className={s === on ? 'on' : idx >= 0 && i < idx ? 'done' : ''}
          aria-current={s === on ? 'step' : undefined} disabled={s === 'measure' && !signed}
          onClick={() => go({ name: 'quote', job, step: s })}>{ICON[s]}{t(label(s))}</button>
      ))}
      <span className="spacer" />
      <button type="button" className={on === 'elevation' ? 'on' : ''} aria-current={on === 'elevation' ? 'step' : undefined}
        onClick={() => go({ name: 'quote', job, step: 'elevation' })}>{ICON.elevation}{t('quote.flow.elevation')}</button>
    </nav>
  );
}

export function ActionBar({ children }: { children: ReactNode }) {
  return <footer className="actionbar no-select">{children}</footer>;
}

/** Form error codes from core (pricing.ts / quoteFlow.ts) → their texts (carpenter screens only). */
export function ErrorList({ codes }: { codes: string[] }) {
  const { t } = useTranslation();
  const known = ['MATERIAL_MISSING', 'MATERIAL_RATE_INVALID', 'TOO_MANY_MATERIALS', 'PAYMENTS_COUNT', 'PAYMENTS_NOT_100',
    'ONE_NUMBER_MISSING', 'DISCOUNT_INVALID', 'EXTRA_INVALID'];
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
