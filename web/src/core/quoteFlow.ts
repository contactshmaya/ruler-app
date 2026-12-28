// Quote flow (T-016b): carpenter quote settings, the per-job quote (simple or calculated), scale per photo with the
// floor-tile cross-check (D-111), front labels, the simple quote (D-132), the measurer sheet (D-90 stage 2, D-112),
// the signed snapshot and the elevation shapes (D-91, D-113). Pure logic, no DOM; all prices come from the carpenter.
// Formulas stay in pricing.ts (D-114); this file only feeds them and reads their results.
import type { Front, MapSpec, Pt } from './schema';
import { centroid, quad } from './geom';
import { quoteClass } from './classes';
import { frontKind, type FrontKind } from './ops';
import {
  areaOf, computeQuote, DECIDED_DEFAULTS, frontsFromMap, FT2_PER_M2, money, pixelSize, taxAndPayments,
  type CustomerView, type Discount, type ExtraLine, type Milestone, type PricingSettings, type ProjectQuote,
  type AreaUnit, type CoverQuote, type QuotedFront, type QuoteResult, type TaxRule,
} from './pricing';
import { coverLines } from './underside';
import { snapSizes } from './sizes';
import { handlesNotSet, inferRows, rowOverride, toConfirm, type RowType } from './openings';
import { COUNTRIES, localeFor, type Country, type Currency, type TaxKind, type Units } from './locale';

export type { Currency, Units } from './locale';

/** T-020 (D-161): the area unit that goes with a quote's units (mm → m², inches → sq ft). */
export const areaUnitOf = (u: Units): AreaUnit => (u === 'in' ? 'ft2' : 'm2');

// ---------------------------------------------------------------- settings

export type QuoteKind = 'simple' | 'calculated';
/** How the protected price screen opens (undecided: code or a plain confirm; code is the default). */
export type GateMode = 'pin' | 'confirm';

export interface QuoteSettings extends PricingSettings {
  defaultKind: QuoteKind;        // §11.3-3: the default is set here; each job can switch on the protected screen
  business: string;              // shown at the top of the customer estimate
  currency: Currency;            // T-018: the account country's (core/locale.ts); stamped on each NEW job quote
  exclusions: string[];          // "not included", ticked by default on each new job
  gate: GateMode;
  /** T-123: 'pending' = made by this build and the first-run steps not finished yet; missing = saved before T-123 (its
   * carpenter filled the form already) or finished. */
  setup?: 'pending' | 'done';
}

/** Texts the defaults need, in the carpenter's language (the UI passes them from web/messages). `taxLabel` = VAT;
 * `salesTaxLabel` = the US sales tax (T-018; when missing, the VAT label is used). */
export interface DefaultTexts { taxLabel: string; salesTaxLabel?: string; payments: [string, string, string]; exclusions: string[] }

/** Before T-018 every account was Israeli: settings were ILS and job quotes stored no currency (always ILS). */
export const LEGACY_COUNTRY: Country = 'IL';
export const LEGACY_CURRENCY: Currency = 'ILS';

/**
 * A new carpenter's settings: no money at all (every price is the carpenter's), the decided defaults (allowance 5 %,
 * rounding to 10, area method, safety buffer 10 % D-150) and editable starting points for tax and the payment split.
 * T-018: the account's country sets the currency and the starting tax (IL: VAT 18 %; US: sales tax with the rate
 * NOT SET, null, for the carpenter to set: T-019 r5). Without a country: the pre-T-018 Israeli defaults.
 */
export function emptySettings(t: DefaultTexts, country: Country = LEGACY_COUNTRY): QuoteSettings {
  const loc = localeFor(country);
  const taxLabel = loc.tax.kind === 'sales' ? t.salesTaxLabel ?? t.taxLabel : t.taxLabel;
  return {
    method: DECIDED_DEFAULTS.method, areaUnit: areaUnitOf(loc.units), rateBasis: 'm2', materials: [], activeMaterial: '', perFrontFee: null,
    delivery: { mode: 'flat', amount: 0 }, install: { mode: 'daily', dayRate: 0, frontsPerDay: FRONTS_PER_DAY },
    hardware: { hingesPerDoor: null, handlePerFront: null },
    bufferPct: DECIDED_DEFAULTS.bufferPct, profitPct: 0, minProfit: 0,
    tax: { label: taxLabel, ratePct: loc.tax.ratePct, mode: 'add' },
    payments: [{ label: t.payments[0], pct: 30 }, { label: t.payments[1], pct: 40 }, { label: t.payments[2], pct: 30 }],
    allowancePct: DECIDED_DEFAULTS.allowancePct, roundTo: DECIDED_DEFAULTS.roundTo,
    defaultKind: 'calculated', business: '', currency: loc.currency, exclusions: [...t.exclusions], gate: 'pin',
  };
}

/** The settings as the account's country has them now: the currency of NEW quotes follows the country (T-018). The
 * carpenter's numbers are never changed; job quotes keep the currency they were made in (`quoteCurrency`). */
export const settingsForCountry = (s: QuoteSettings, country: Country): QuoteSettings => {
  const c = localeFor(country).currency;
  const a = areaUnitOf(localeFor(country).units);   // T-020: rates shown per m² or per sq ft (stored per m²)
  return s.currency === c && s.areaUnit === a ? s : { ...s, currency: c, areaUnit: a };
};
/**
 * Owner-eye 12-17 (D-157, English first): the default texts were kept as text in the language the settings were first
 * made in, so an English screen showed «מע״מ» and Hebrew payment stages. Any text that is still one of the app's
 * defaults (in ANY language, same place in its list) is shown in the current language; text the carpenter typed is
 * kept exactly as typed. Applied on display, so settings saved earlier in Hebrew read right in English too.
 */
function swapDefault(text: string, all: DefaultTexts[], cur: DefaultTexts, pick: (d: DefaultTexts) => readonly string[]): string {
  for (const d of all) {
    const i = pick(d).indexOf(text);
    if (i >= 0 && pick(cur)[i] !== undefined) return pick(cur)[i]!;
  }
  return text;
}
// VAT and sales tax keep their place in the list, so a default label is only ever swapped for the same tax in another
// language (never VAT for sales tax: the rate the carpenter set stays with its own label)
const taxOf = (d: DefaultTexts) => (d.salesTaxLabel === undefined ? [d.taxLabel] : [d.taxLabel, d.salesTaxLabel]);
const payOf = (d: DefaultTexts) => d.payments;
const exOf = (d: DefaultTexts) => d.exclusions;
/** Earlier default texts that are still the app's default (T-009d r3: «שיש» everywhere for the countertop, it was
 * «משטח עבודה»): kept settings and job quotes with the old default show the current one, like any default. */
const LEGACY_EXCLUSIONS: Record<string, number> = { 'משטח עבודה': 0 };
const swapEx = (x: string, all: DefaultTexts[], cur: DefaultTexts): string =>
  LEGACY_EXCLUSIONS[x] !== undefined && cur.exclusions[LEGACY_EXCLUSIONS[x]!] !== undefined ? cur.exclusions[LEGACY_EXCLUSIONS[x]!]! : swapDefault(x, all, cur, exOf);

export function localizeSettings(s: QuoteSettings, all: DefaultTexts[], cur: DefaultTexts): QuoteSettings {
  return {
    ...s,
    tax: { ...s.tax, label: swapDefault(s.tax.label, all, cur, taxOf) },
    payments: s.payments.map((m) => ({ ...m, label: swapDefault(m.label, all, cur, payOf) })),
    exclusions: s.exclusions.map((x) => swapEx(x, all, cur)),
  };
}

/** The job's own copies of default texts (its exclusions list, its simple-quote tax). A signed snapshot is never
 * changed: it stays as the customer signed it. */
export function localizeJobQuote(q: JobQuote, all: DefaultTexts[], cur: DefaultTexts): JobQuote {
  return {
    ...q,
    exclusions: q.exclusions?.map((x) => swapEx(x, all, cur)),
    simple: q.simple.tax ? { ...q.simple, tax: { ...q.simple.tax, label: swapDefault(q.simple.tax.label, all, cur, taxOf) } } : q.simple,
  };
}

/** Install days are suggested from the front count (one day per this many quoted fronts; the carpenter changes it). */
export const FRONTS_PER_DAY = 10;
export const MIN_PAYMENTS = 2;
export const MAX_PAYMENTS = 4;
export const paymentsTotal = (ms: Milestone[]) => money(ms.reduce((a, m) => a + (Number.isFinite(m.pct) ? m.pct : 0), 0));

// ---------------------------------------------------------------- the job's quote

/** D-111: one known width per photo, optionally checked against a floor tile. */
export interface PhotoScale { frontId: string; widthMm: number; tile?: TileMark | null }
/** T-040 item 2: the scale's first step is done – a front chosen and its real width typed. Only then can a floor tile
 * be marked (the tile only checks that width). */
export const scaleMeasured = (sc: PhotoScale | null | undefined): boolean =>
  !!sc && !!sc.frontId && Number.isFinite(sc.widthMm) && sc.widthMm > 0;
/** A floor tile marked on the photo: two taps across one whole tile (photo px) and its real size along that line. */
export interface TileMark { a: Pt; b: Pt; mm: number }

export interface SimpleQuote {
  lines: ExtraLine[];
  discount?: Discount | null;
  tax?: TaxRule;                 // the job's own tax, else the settings'
}

export interface Measure { w?: number; h?: number; from?: string }   // mm; `from` = copied from this front
export interface Signed {
  at: string;                    // ISO time
  name: string;
  kind: QuoteKind;
  strokes: Pt[][];               // the signature (pad coordinates 0..1)
  beforeTax: number;
  total: number;
  package: number | null;        // calculated only
  area: number | null;           // estimated area (in `areaUnit`) when the scale was known
  /** T-020: the units the customer signed in (sizes) and the unit of `area`; missing = signed before T-020: m². */
  units?: Units;
  areaUnit?: AreaUnit;
  /** T-116 (D-268 point 4): how the customer signed – on the screen (the pad) or by hand on the printed estimate, which
   * the carpenter then marks here. Missing = signed on the screen before T-116. Either way the quote counts as signed. */
  method?: SignMethod;
  /** T-116: paper only – the day written on the signed paper (YYYY-MM-DD, as the carpenter typed it). */
  paperDay?: string;
  /** T-116: paper only – when the carpenter marked it signed on paper (ISO time). */
  markedAt?: string;
}
export type SignMethod = 'screen' | 'paper';

export interface JobQuote {
  kind?: QuoteKind;              // undefined = the settings' default
  scales: Record<string, PhotoScale>;           // photo id → scale
  calc: ProjectQuote;
  simple: SimpleQuote;
  exclusions?: string[];         // undefined = the settings' list
  signed?: Signed | null;
  measures: Record<string, Measure>;            // `${photo}/${front}` → measured mm
  siteNote?: string;
  measuredAt?: string | null;
  /** T-018: the currency the quote was made in, stamped when it is first made (the account country's then). Changing
   * the country later never changes it: only new quotes get the new currency. Missing = made before T-018 = ILS. */
  currency?: Currency;
  /** T-019: the country (locale) the quote was made in, stamped with the currency: its dates and its PDF paper keep it
   * after the account's country changes, as the currency does. Missing = before T-019: from the stamped currency, and
   * an unmarked quote (before T-018) is Israeli. */
  country?: Country;
  /** T-020 (D-161, CTO 12-18): the units the quote was made in (mm / inches), stamped with the country: its sizes and
   * area keep them after the account's country changes. Missing = made before T-020 = mm (r2, Vera 2). */
  units?: Units;
}

export const emptyJobQuote = (): JobQuote => ({ scales: {}, calc: {}, simple: { lines: [] }, measures: {} });
/** The country a job quote was made in: its own stamp, else the country of its stamped currency, else IL (unmarked). */
export function quoteCountry(q: JobQuote): Country {
  if (q.country && COUNTRIES.includes(q.country)) return q.country;
  return COUNTRIES.find((c) => q.currency && localeFor(c).currency === q.currency) ?? LEGACY_COUNTRY;
}
/** The units a job quote's sizes are shown and typed in: its own stamp; no stamp (made before T-020) = mm. */
// T-020 r2 (Vera 2): only a quote stamped 'in' is in inches. A quote made before T-020 (no stamp, a US one too) was
// made in mm: it keeps mm and its old snapping.
export const quoteUnits = (q: JobQuote): Units => (q.units === 'in' ? 'in' : 'mm');
/** The settings as a job's screens use them: the area shown in the quote's unit (rates stay per m²). */
export const withQuoteUnits = (s: QuoteSettings, q: JobQuote): QuoteSettings => {
  const a = areaUnitOf(quoteUnits(q));
  return s.areaUnit === a ? s : { ...s, areaUnit: a };
};
/** The currency a job quote's money is shown in. */
export const quoteCurrency = (q: JobQuote): Currency => q.currency ?? localeFor(quoteCountry(q)).currency;
/** The job quote as it opens: a new one (nothing saved) gets the account's country and currency now; a saved one keeps
 * its own (an older one without a stamp was made in Israel, ILS, the only locale before T-018). Amounts never change. */
export function openedQuote(saved: JobQuote | null, accountCountry: Country): JobQuote {
  if (!saved) {
    const loc = localeFor(accountCountry);
    return { ...emptyJobQuote(), country: accountCountry, currency: loc.currency, units: loc.units };
  }
  const country = quoteCountry(saved);
  const simple = saved.simple?.tax ? { ...saved.simple, tax: fixTaxRate(saved.simple.tax) } : saved.simple;   // T-019 r4
  return { ...emptyJobQuote(), ...saved, ...(simple ? { simple } : {}), country, currency: saved.currency ?? localeFor(country).currency,
    units: quoteUnits(saved) };
}

// ---------------------------------------------------------------- how the tax shows (T-019; r5 CTO 12-18: a rate
// can be NOT SET, null, apart from 0; this is the one place)

/** Hide the tax row from the CUSTOMER (estimate and its PDF) while the rate is an explicit 0: a "Sales tax 0 %" row
 * reads as a forgotten tax. Subtotal then equals the total. A rate not set never shows a customer row either. */
export const HIDE_ZERO_TAX_FOR_CUSTOMER = true;

/** T-019 r5: a tax whose rate the carpenter has not set yet (null). Totals count it as 0. */
export const taxNotSet = (tax: Pick<TaxRule, 'ratePct'>): boolean => tax.ratePct === null;

export interface TaxDisplay {
  /** The customer sees the tax row: the tax is on and its rate is set and above 0. */
  customerRow: boolean;
  /** T-019 r6 (owner-eye F2): the customer sees the row before the tax (Subtotal / Before <tax>) only beside a tax row;
   * without one it would repeat the total. The estimate, its print and the Price screen's preview all use this. */
  customerSubtotal: boolean;
  /** The carpenter sees the tax row (always, unless the tax is off; a rate not set reads "not set"). */
  carpenterRow: boolean;
  /** The row before the tax is called "Subtotal" (sales-tax countries, US) instead of "Before <tax>". */
  subtotal: boolean;
  /** T-019 r5: the carpenter's own screens show a soft "Set your … rate (0% if none)" note while the rate is NOT SET
   * (null); its wording follows the country's kind of tax. An explicit 0 is a set rate: no note. Warns only and never
   * blocks (saving, signing and the PDF all still work). null = no note. */
  setRateNote: TaxKind | null;
  /** T-019 r10 (D-163, owner): the CUSTOMER copy says the price does not include the tax while the rate is NOT SET
   * (tax added to the price, rate null; r11: never for "included" or "none"): US "Tax not included"; a VAT country with a blanked rate the same in its own words. Shown
   * right under the total (estimate, its print, the Price screen's preview). An explicit 0 % or a set rate: none.
   * null = no note. */
  customerNotIncluded: TaxKind | null;
}

export function taxDisplay(tax: Pick<TaxRule, 'mode' | 'ratePct'>, country: Country): TaxDisplay {
  const on = tax.mode !== 'none';
  const notSet = taxNotSet(tax);
  const zero = tax.ratePct === 0;
  const kind = localeFor(country).tax.kind;
  const customerRow = on && !notSet && !(HIDE_ZERO_TAX_FOR_CUSTOMER && zero);
  return {
    customerRow, customerSubtotal: customerRow, carpenterRow: on, subtotal: kind === 'sales',
    setRateNote: on && notSet ? kind : null,
    // T-019 r11 (Vera): only when the tax is ADDED to the price; "included" with a blank rate is included, and "none"
    // has no tax: no note in either
    customerNotIncluded: tax.mode === 'add' && notSet ? kind : null,
  };
}
/** What the carpenter typed in a tax-rate field. T-019 r5: a blank field is NOT SET (null; the note asks for a rate)
 * and "0" is a real 0 % (no note). A negative or unreadable rate is invalid: it is not saved and the field says why. */
export type TaxRateInput = { ok: true; ratePct: number | null } | { ok: false; error: 'TAX_RATE_NEGATIVE' | 'TAX_RATE_INVALID' };
export function taxRateOf(text: string): TaxRateInput {
  const v = text.trim().replace(/,/g, '');
  if (v === '') return { ok: true, ratePct: null };
  const n = Number(v);
  if (!Number.isFinite(n)) return { ok: false, error: 'TAX_RATE_INVALID' };
  if (n < 0) return { ok: false, error: 'TAX_RATE_NEGATIVE' };
  return { ok: true, ratePct: n };
}
/** A tax rate that may be saved: not set (null), or a finite number 0 or more. */
export const taxRateOk = (ratePct: unknown): ratePct is number | null =>
  ratePct === null || (typeof ratePct === 'number' && Number.isFinite(ratePct) && ratePct >= 0);
/** Saved data as it loads. A stored 0 stays an explicit 0 (quotes from before r5 are not reinterpreted); null stays
 * not set. T-019 r4 → r5: a rate saved before the check that is negative, unreadable or missing loads as NOT SET
 * (r4 loaded it as 0, which was then "no rate": same totals, no customer row, the carpenter's note), and the next
 * edit saves normally. */
export const fixTaxRate = <T extends { ratePct: unknown }>(tax: T): T & { ratePct: number | null } =>
  (taxRateOk(tax.ratePct) ? tax as T & { ratePct: number | null } : { ...tax, ratePct: null });

/** T-019 r7: why a save on the device failed (the storage adapter throws these codes; anything else is SAVE_FAILED).
 * Each has its own text in web/messages (quote.jobSave.STORAGE_FULL / STORAGE_BLOCKED / SAVE_FAILED). */
export type SaveFailReason = 'STORAGE_FULL' | 'STORAGE_BLOCKED' | 'SAVE_FAILED';
export const saveFailReason = (e: unknown): SaveFailReason => {
  const m = e instanceof Error ? e.message : '';
  return m === 'STORAGE_FULL' || m === 'STORAGE_BLOCKED' ? m : 'SAVE_FAILED';
};

/** T-019 r7: a writer for one stored value that keeps the writes in the order they were asked for and drops a waiting
 * write once a newer one is asked for: the last edit always wins, even when the storage answers out of order. */
export function lastWriteWins(): (write: () => Promise<void>) => Promise<void> {
  let chain: Promise<void> = Promise.resolve();
  let latest = 0;
  return (write) => {
    const n = ++latest;
    const run = chain.then(() => (n === latest ? write() : undefined));
    chain = run.then(() => undefined, () => undefined);
    return run;
  };
}

/** T-019 r4: the settings screen's save chip, from the store's real state. `idle` = nothing changed since opening. */
export type SaveState = 'idle' | 'saving' | 'saved' | 'failed';
export type SaveChip = SaveState | 'invalid';
/** A failed save wins (a change may be lost), then a field still invalid (its value was not saved), then the last save. */
export const saveChip = (save: SaveState, invalid: readonly string[]): SaveChip =>
  (save === 'failed' ? 'failed' : invalid.length ? 'invalid' : save);

export const kindOf = (s: QuoteSettings, q: JobQuote): QuoteKind => q.kind ?? s.defaultKind;
export const exclusionsOf = (s: QuoteSettings, q: JobQuote): string[] => q.exclusions ?? s.exclusions;

export type QuoteStep = 'scale' | 'price' | 'estimate' | 'measure' | 'openings' | 'elevation';
/** Where the job's quote step opens: the simple quote has no scale step; the calculated one needs a scale first. */
export function quoteEntry(kind: QuoteKind, scaled: number): QuoteStep {
  if (kind === 'simple') return 'price';
  return scaled > 0 ? 'price' : 'scale';
}
/** Steps that show money (the price screen, the customer's estimate with its totals). Never shown in measurer mode. */
export const MONEY_STEPS: readonly QuoteStep[] = ['price', 'estimate'];

/** Steps opened only after the customer signed: measuring and, from it, the openings (D-159). */
export const SIGNED_STEPS: readonly QuoteStep[] = ['measure', 'openings'];

/** The sub-steps the flow bar shows (no bar on the customer's estimate, §11.3-6). In measurer mode the price step and
 * the customer's estimate are not shown at all, not even locked: the measurer sees measurements only, never money, and
 * must not learn that a price screen exists (D-131, D-146). */
export const flowSteps = (kind: QuoteKind, measurer = false): QuoteStep[] => {
  const all: QuoteStep[] = kind === 'simple' ? ['price', 'estimate', 'measure', 'openings'] : ['scale', 'price', 'estimate', 'measure', 'openings'];
  return measurer ? all.filter((s) => !MONEY_STEPS.includes(s)) : all;
};

/** Measurer mode (D-131, D-146, T-016c): opening the measuring step turns on a device lock for this login. It stays on
 * across every screen (job list included), route changes, new tabs and reloads, until the carpenter's code ends it
 * (`measurerLock().end` behind the code gate) or the login ends (logout, a new login). */
export const measurerAfter = (was: boolean, step: QuoteStep): boolean => was || step === 'measure';

/** What the quote screens offer in measurer mode or not: the flow tabs, the pricing-settings gear, where the job's
 * "quote" step goes, and the step actually shown for a requested one (a money step asked for opens measuring).
 * D-159 gate: Openings only after the customer signed – before that the tab is locked and asking for it opens measuring
 * (which says the estimate is not signed yet). `signed` null = the job's quote is still loading: nothing is shown then,
 * so the asked step stays (no redirect on a slow load). */
export function quoteChrome(kind: QuoteKind, measurer: boolean, step: QuoteStep, signed: boolean | null) {
  let show: QuoteStep = measurer && MONEY_STEPS.includes(step) ? 'measure' : step;
  if (show === 'openings' && signed === false) show = 'measure';
  return {
    steps: flowSteps(kind, measurer),
    gear: !measurer,
    quoteStep: (measurer ? 'measure' : 'price') as QuoteStep,
    show,
    /** Tabs shown but not usable yet (before signing: measuring and openings). */
    locked: (signed ? [] : SIGNED_STEPS) as readonly QuoteStep[],
  };
}

/** The device's measurer lock store (string key/value, no DOM): the storage adapter gives localStorage on the web. */
export interface LockKv { get(k: string): string | null; set(k: string, v: string): void; del(k: string): void }
export const MEASURER_KEY = 'ruler.measurer';
const ANY_LOGIN = '*';   // started before the login was known: applies to whoever is logged in (fail closed)

/** Measurer lock per login, kept on the device: the value is the login's user id. Every read goes to the store, so a
 * reload or a new tab sees the same lock. Unknown login (null) with a lock present = locked (fail closed); a lock left
 * by another login does not apply (a new login starts in carpenter mode; the shell also clears it at login). */
export function measurerLock(kv: LockKv) {
  return {
    isOn: (user: string | null): boolean => {
      const v = kv.get(MEASURER_KEY);
      return !!v && (user === null || v === user || v === ANY_LOGIN);
    },
    start: (user: string | null) => kv.set(MEASURER_KEY, user ?? ANY_LOGIN),
    /** Only after the carpenter's code (the UI's end-measuring gate) or when the login ends. */
    end: () => kv.del(MEASURER_KEY),
  };
}

// ---------------------------------------------------------------- fronts and labels

export type LabelKind = 'door' | 'drawer' | 'panel' | 'plinth' | 'glass' | 'other';
/** A front's kind (the sheet's colour chip) and its code – the PDF's codes (W1, B1, T1, P1, G1; owner's eye F17, CTO:
 * one naming everywhere, the one the factory and Yuval read). */
export interface FrontLabel {
  kind: LabelKind; code: string;
  /** T-042 P1b (D-211), T-137: the front's kitchen-wide number – its one name on every screen (core/kitchen.ts
   * withKitchenNumbers); `code` (W1, B2 …, '' for a plinth) is only the row it sits in, never shown as its name. */
  gid?: number;
}

const labelKind = (k: FrontKind): LabelKind =>
  k === 'door' || k === 'drawer' || k === 'panel' || k === 'plinth' || k === 'glass' ? k : 'other';

/**
 * The engine's codes when it could not give them (server/cloud/elevation.py `classify` + `number`, ported on the photo's
 * boxes instead of the straightened ones, one wall): W = wall row (group U, or inferred when the map has none, F19),
 * G glass, P panel / appliance, T tall (a base column more than 2.6 × its width high, or reaching up to the wall row),
 * B base; numbered per letter left to right, then top down. The engine's own codes (PhotoMap.codes) win wherever it
 * drew the wall.
 */
export function rowCodes(map: MapSpec): Map<string, string> {
  const box: Record<string, CodeBox> = {};
  for (const f of map.fronts) {
    if (f.type === 'underside') continue;   // T-149: an underside strip takes no row code (as the engine's elevation)
    const q = quad(map, f);
    if (!q) continue;
    const xs = q.map((p) => p[0]), ys = q.map((p) => p[1]);
    box[f.id] = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }
  const meta = Object.fromEntries(map.fronts.map((f) => [f.id, f] as const));
  return frontCodes([{ boxes: box }], meta, !map.fronts.some((f) => f.group !== undefined), rowOverride(map));
}

type CodeBox = [number, number, number, number];
type CodeMeta = { kind?: string; type?: string; group?: string };

/** The engine's classify + number (cloud/elevation.py) on boxes [x0, y0, x1, y1], y down, one entry per wall; the
 * numbers run on across walls as the engine's do. `infer`: the map has no row groups, so they are inferred first
 * (F19); `override` = the map's row_override for a row guessed with no floor cue (T-009d). Shared cases:
 * schema/rules.cases.json "codes" (Vera T-009c, so the two cannot drift). */
export function frontCodes(walls: { boxes: Record<string, CodeBox> }[], fronts: Record<string, CodeMeta>, infer: boolean,
  override?: RowType): Map<string, string> {
  let meta = fronts;
  if (infer) {
    const up = inferRows(walls.flatMap((w) => Object.entries(w.boxes)), (k) => fronts[k]?.kind, override).up;
    meta = Object.fromEntries(Object.entries(fronts).map(([k, f]) => [k, { ...f, group: up.has(k) ? 'U' : 'B' }]));
  }
  const n: Record<string, number> = {};
  const out = new Map<string, string>();
  for (const w of walls) {
    const cat = classifyWall(new Map(Object.entries(w.boxes)), meta);
    const r3 = (v: number) => Math.floor(v * 1000 + 0.5);
    const bx = (id: string) => w.boxes[id]!;
    const order = [...cat.keys()].sort((a, b) => r3(bx(a)[0]) - r3(bx(b)[0]) || bx(a)[1] - bx(b)[1]);
    for (const id of order) {
      // T-137 (CTO go): a plinth takes no row code and never pushes the base fronts' numbers (it kept its B before)
      if (isPlinthMeta(meta[id])) { out.set(id, ''); continue; }
      const c = cat.get(id)!; n[c] = (n[c] ?? 0) + 1; out.set(id, `${c}${n[c]}`);
    }
  }
  return out;
}

const isPlinthMeta = (f: CodeMeta | undefined) => f?.kind === 'plinth' || f?.type === 'plinth';

function classifyWall(box: Map<string, CodeBox>, byId: Record<string, CodeMeta>): Map<string, string> {
  type B = CodeBox;
  const upper = (id: string) => byId[id]?.group === 'U';
  const base = [...box].filter(([id]) => !upper(id));
  const hasU = [...box.keys()].some(upper);
  const cat = new Map<string, string>();
  for (const [id, b] of box) {
    const f = byId[id] ?? {};
    const kind = f.kind ?? 'door', typ = f.type ?? 'front';
    if (typ === 'glass' || kind === 'glass') { cat.set(id, 'G'); continue; }
    if (kind === 'panel' || typ === 'appliance') { cat.set(id, 'P'); continue; }
    if (upper(id)) { cat.set(id, 'W'); continue; }
    const wid = b[2] - b[0];
    let col = base.map(([, bb]) => bb).filter((bb) => Math.min(b[2], bb[2]) - Math.max(b[0], bb[0]) > 0.6 * Math.min(wid, bb[2] - bb[0]));
    if (!col.length) col = [b];
    const top = Math.min(...col.map((bb) => bb[1])), bot = Math.max(...col.map((bb) => bb[3]));
    // ours (Vera T-009c), as the engine: with a wall row, T only for a full-height part (its column rises above the
    // wall fronts' middle bottom, or meets the wall front over it); without one, Yuval's ratio rule
    let tall = !hasU && (bot - top) / Math.max(wid, 1e-6) > 2.6;
    if (hasU) {
      const ubs = [...box].filter(([k]) => upper(k)).map(([, u]) => u[3]).sort((x, y) => x - y);
      tall = top < ubs[Math.floor(ubs.length / 2)]!;
      const ub = [...box].filter(([k, u]) => upper(k) && Math.min(b[2], u[2]) - Math.max(b[0], u[0]) > 0.3 * wid).map(([, u]) => u);
      if (ub.length && top - Math.max(...ub.map((u) => u[3])) < 0.08 * (bot - top)) tall = true;
    }
    cat.set(id, tall ? 'T' : 'B');
  }
  return cat;
}

/** Each front's kind and code: the engine's code (`codes`, from its elevation) where it has one, else rowCodes.
 * Appliances and openings get no label (they are not parts of the quote). */
export function frontLabels(map: MapSpec, codes?: Record<string, string> | null, gids?: Record<string, number> | null): Map<string, FrontLabel> {
  const fallback = rowCodes(map);
  const out = new Map<string, FrontLabel>();
  for (const f of map.fronts) {
    const k = frontKind(f);
    if (k === 'appliance' || k === 'opening' || f.type === 'underside' || !quad(map, f)) continue;   // T-149: no label on a strip
    const gid = gids?.[f.id];
    // T-137: a plinth has no code ('' – the engine sends none for it either)
    const code = k === 'plinth' ? '' : codes?.[f.id] ?? fallback.get(f.id) ?? f.id;
    out.set(f.id, { kind: labelKind(k), code, ...(gid !== undefined ? { gid } : {}) });
  }
  return out;
}

/** `codes`: the engine's front codes for this photo (its elevation's labels), when it gave them. `gids` (T-042 P1b):
 * the kitchen-wide number of each front (front id → number) once the job has a kitchen (core/kitchen.ts
 * withKitchenNumbers); none = the codes alone, as before. */
export interface PhotoMap { photo: string; map: MapSpec; w: number; h: number; codes?: Record<string, string>; gids?: Record<string, number> }
/**
 * `widthMm` / `heightMm` stay the raw estimate from the photo (the quote's area uses them, unchanged); `snapWidthMm` /
 * `snapHeightMm` are the same estimate snapped to the standard sizes (sizes.ts, Yuval 8(a)) – what the screens show.
 */
export interface JobFront extends QuotedFront {
  photo: string; label: FrontLabel | null; key: string; sizeLike?: string;
  snapWidthMm: number; snapHeightMm: number;
}
/** `covers` (T-149): the wall-cabinet underside covers of the scaled photos (mark on), width = Σ their fronts' snapped
 * widths (a typed width exact), key = photo/first front. */
export interface JobFronts { fronts: JobFront[]; scaled: string[]; unscaled: string[]; errors: string[]; covers: CoverQuote[] }

export const measureKey = (photo: string, front: string) => `${photo}/${front}`;

/**
 * Every front of the job's photos that have a scale (D-111), with real-size estimates. A front already counted in
 * another photo is marked "paint, don't quote" in the editor (D-96), so photos simply add up. Photos without a scale
 * are listed and not counted.
 */
/** Owner's eye F20: lists follow one row order, W (wall) → T (tall) → B (base) → P → G, then the number – on screen
 * as in the PDF (cloud/elevation_pdf.py `label_order`). Fronts without a code come last, in map order. */
export const CODE_ROWS = 'WTBPG';
export function labelOrder(code: string | null): [number, number] {
  const m = code ? /^([A-Z])(\d+)$/.exec(code) : null;
  if (!m) return [99, 0];
  const i = CODE_ROWS.indexOf(m[1]!);
  return [i < 0 ? 98 : i, Number(m[2])];
}

/** `units`: the quote's units. T-020 (CTO 12-18): sizes snap to Yuval's metric standard list only on a metric quote;
 * an inch quote keeps the estimate as measured from the photo (no US standard list yet). */
/** `skip`: T-042 – sightings (`photo/front`) of a kitchen front already counted from another photo (core/kitchen.ts
 * quotePlan): the quote counts each kitchen front once; `typedW`: a width typed on another sighting of the front. */
export function jobFronts(maps: PhotoMap[], scales: Record<string, PhotoScale>, units: Units = 'mm',
  skip: ReadonlySet<string> = new Set(), typedW: ReadonlyMap<string, number> = new Map()): JobFronts {
  const out: JobFronts = { fronts: [], scaled: [], unscaled: [], errors: [], covers: [] };
  const typed = new Set<string>();
  for (const pm of maps) {
    const sc = scales[pm.photo];
    if (!sc) { out.unscaled.push(pm.photo); continue; }
    const r = frontsFromMap(pm.map, { frontId: sc.frontId, widthMm: sc.widthMm });
    if (!r.ok) { out.errors.push(...r.errors.map((e) => `${e}@${pm.photo}`)); out.unscaled.push(pm.photo); continue; }
    out.scaled.push(pm.photo);
    typed.add(measureKey(pm.photo, sc.frontId));
    const labels = frontLabels(pm.map, pm.codes, pm.gids);
    const byId = new Map(pm.map.fronts.map((f) => [f.id, f] as const));
    // T-042 P1b: with a kitchen the list follows the kitchen numbers (a front without one after them, in code order)
    const rank = (id: string): [number, number, number] => {
      const l = labels.get(id);
      return l?.gid !== undefined ? [0, l.gid, 0] : [1, ...labelOrder(l?.code ?? null)];
    };
    const sorted = [...r.fronts].sort((a, b) => { const x = rank(a.id), y = rank(b.id); return x[0] - y[0] || x[1] - y[1] || x[2] - y[2]; });
    for (const f of sorted) {
      const k = measureKey(pm.photo, f.id);
      if (skip.has(k)) continue;
      // T-042 (finding 3): a width typed in another photo of this kitchen front moves with the size photo (exact)
      const w = typedW.get(k);
      if (w !== undefined) typed.add(k);
      out.fronts.push({ ...f, ...(w !== undefined ? { widthMm: w } : {}), photo: pm.photo, label: labels.get(f.id) ?? null, key: k,
        snapWidthMm: w ?? f.widthMm, snapHeightMm: f.heightMm,
        ...(byId.get(f.id)?.size_like ? { sizeLike: byId.get(f.id)!.size_like } : {}) });
    }
  }
  if (units !== 'mm') return withCovers(out, maps, skip);   // T-020: no snapping for inch quotes (snap sizes = the estimate)
  // Yuval 8(a): standard sizes minus the gap, identical fronts one size; the typed width stays exact (D-111)
  const snap = snapSizes(out.fronts.map((f) => ({ ...f, typedW: typed.has(f.key) })));
  for (const f of out.fronts) {
    const s = snap.get(f.key);
    if (s) { f.snapWidthMm = s.w; f.snapHeightMm = s.h; }
  }
  return withCovers(out, maps, skip);
}

/** T-149: the covers of the scaled photos. A cover whose first front is counted from another photo (T-042 skip) is
 * that kitchen cabinet again: left out, as the front. */
function withCovers(out: JobFronts, maps: PhotoMap[], skip: ReadonlySet<string>): JobFronts {
  for (const pm of maps) {
    if (!out.scaled.includes(pm.photo)) continue;
    const w = new Map(out.fronts.filter((f) => f.photo === pm.photo).map((f) => [f.id, f.snapWidthMm] as const));
    const labels = frontLabels(pm.map, pm.codes, pm.gids);
    for (const c of coverLines(pm.map, (id) => w.get(id))) {
      if (skip.has(measureKey(pm.photo, c.key))) continue;
      const codes = c.fronts.map((id) => labels.get(id)?.code).filter((x): x is string => !!x);
      out.covers.push({ key: measureKey(pm.photo, c.key), label: codes.length ? codes.join('+') : null,
        widthMm: c.widthMm, depthMm: c.depthMm, extra: c.extra });
    }
  }
  return out;
}

/** Elevation (b): one photo's front sizes as the measure sheet shows them (snapped, the typed width exact), by front
 * id – so the editor's Openings mode and the measure sheet show the same numbers. */
/** D-159: the Openings tab's counts over the job's maps – openings still on the guess (the tab's orange badge) and
 * opening fronts without a handle. Both are warnings, never a block (Q13). */
export function openingCounts(maps: PhotoMap[]): { toCheck: number; noHandle: number; toCheckIds: string[][]; noHandleIds: string[][] } {
  const toCheckIds = maps.map((m) => toConfirm(m.map));
  const noHandleIds = maps.map((m) => handlesNotSet(m.map));
  return { toCheck: toCheckIds.flat().length, noHandle: noHandleIds.flat().length, toCheckIds, noHandleIds };
}

export function photoSizes(photo: string, map: MapSpec, sc: PhotoScale, units: Units = 'mm'): Map<string, { w: number; h: number }> {
  const r = jobFronts([{ photo, map, w: 0, h: 0 }], { [photo]: sc }, units);
  return new Map(r.fronts.map((f) => [f.id, { w: f.snapWidthMm, h: f.snapHeightMm }] as const));
}

/** Counts from the map for the carpenter (simple quote, §11.3-4): quoted fronts, without needing a scale. `plinths`
 * (T-137 c): how many of the quoted ones are plinths – the screens say "N fronts + P toe kicks" (the count itself is
 * unchanged: plinths are priced). */
export function mapCounts(maps: PhotoMap[], skip: ReadonlySet<string> = new Set()): { quoted: number; doors: number; drawers: number; plinths: number } {
  let quoted = 0, doors = 0, drawers = 0, plinths = 0;
  for (const pm of maps) {
    for (const f of pm.map.fronts) {
      if (quoteClass(f) !== 'quoted' || skip.has(measureKey(pm.photo, f.id))) continue;   // T-042: once per kitchen front
      quoted++;
      const k = frontKind(f);
      if (k === 'door') doors++;
      if (k === 'drawer') drawers++;
      if (k === 'plinth') plinths++;
    }
  }
  return { quoted, doors, drawers, plinths };
}

export const quotedArea = (fs: QuotedFront[], s: PricingSettings) =>
  fs.filter((f) => f.cls === 'quoted').reduce((a, f) => a + areaOf(f, s.areaUnit), 0);

// ---------------------------------------------------------------- scale and the floor tile (D-111)

/** Warn when the tile and the typed width disagree by more than this (TENTATIVE: the threshold is not decided). */
export const TILE_WARN_PCT = 3;

export interface TileCheck { byWidth: number; byTile: number; diffPct: number; agree: boolean }

/** The scale front's width worked out from the tile, against the typed width. Null when it can't be measured. */
export function tileCheck(map: MapSpec, sc: PhotoScale): TileCheck | null {
  const t = sc.tile;
  if (!t || !(t.mm > 0) || !(sc.widthMm > 0)) return null;
  const px = Math.hypot(t.b[0] - t.a[0], t.b[1] - t.a[1]);
  const f = map.fronts.find((x) => x.id === sc.frontId);
  const src = f?.size_like ? map.fronts.find((x) => x.id === f.size_like) ?? f : f;
  const q = src && quad(map, src);
  if (!q || !(px > 0)) return null;
  const byTile = (pixelSize(q).w * t.mm) / px;
  const diffPct = ((byTile - sc.widthMm) / sc.widthMm) * 100;
  return { byWidth: sc.widthMm, byTile: Math.round(byTile), diffPct, agree: Math.abs(diffPct) <= TILE_WARN_PCT };
}

/** "Use the tiles": the width the tile gives becomes the typed width. */
export function tileWidth(sc: PhotoScale, map: MapSpec): PhotoScale {
  const c = tileCheck(map, sc);
  return c ? { ...sc, widthMm: c.byTile } : sc;
}

/** mm per photo px of the scale (for the scale screen's summary). */
export function mmPerPx(map: MapSpec, sc: PhotoScale): number | null {
  const r = frontsFromMap(map, { frontId: sc.frontId, widthMm: sc.widthMm });
  return r.ok ? r.mmPerPx : null;
}

// ---------------------------------------------------------------- the calculated quote

export function calcQuote(s: QuoteSettings, fronts: JobFront[], q: JobQuote, covers: readonly CoverQuote[] = []): QuoteResult {
  // T-020: the area is shown in the quote's unit; a job override never changes it (rates are per m² anyway)
  const { areaUnit: _a, ...override } = q.calc.override ?? {};
  return computeQuote(withQuoteUnits(s, q), fronts, { ...q.calc, ...(q.calc.override ? { override } : {}), mode: q.calc.mode ?? 'detailed' }, covers);
}

/** One-number mode check (carpenter only): what the number leaves as profit against the floor and the cost. */
export interface OneCheck { cost: number; extras: number; costAndExtras: number; profit: number; floor: number;
  state: 'ok' | 'belowFloor' | 'belowCost'; detailedBeforeTax: number | null }
export function oneNumberCheck(one: QuoteResult, detailed: QuoteResult, minProfit: number): OneCheck | null {
  if (!one.ok) return null;
  const i = one.internal;
  const cost = money(i.base + i.buffer);
  const w = i.warnings;
  return {
    // T-130: the side panels line counts with the extras (a lump sum inside the one number)
    // T-149: the underside covers' lighting / cornice lines too
    cost, extras: money(i.extras + i.sidePanels.amount + i.undersides.extraAmount), costAndExtras: money(i.base + i.extras + i.sidePanels.amount + i.undersides.extraAmount), profit: i.profitAfterDiscount, floor: minProfit,
    state: w.includes('belowCost') ? 'belowCost' : w.includes('belowMinProfit') ? 'belowFloor' : 'ok',
    detailedBeforeTax: detailed.ok ? detailed.customer.beforeTax : null,
  };
}

/** Suggested install days from the front count (shown beside the job's own number). */
export function suggestedDays(s: PricingSettings, quoted: number): number | null {
  if (s.install.mode !== 'daily' || !(s.install.frontsPerDay > 0)) return null;
  return quoted ? Math.ceil(quoted / s.install.frontsPerDay) : 0;
}

// ---------------------------------------------------------------- the simple quote (D-132)

export interface SimpleView extends CustomerView { linesTotal: number; discount: number }

/** The carpenter's own lines: no cost, buffer, profit, floor, suggestion or warning. Discount on the lines' total. */
export function simpleQuote(s: QuoteSettings, sq: SimpleQuote): { ok: true; view: SimpleView } | { ok: false; errors: string[] } {
  const errors: string[] = [];
  const lines = sq.lines.filter((l) => l.label.trim() || l.amount);
  if (lines.some((l) => !(l.amount >= 0))) errors.push('EXTRA_INVALID');
  const d = sq.discount;
  if (d && (!(d.value >= 0) || (d.kind === 'percent' && d.value > 100))) errors.push('DISCOUNT_INVALID');
  const tax = sq.tax ?? s.tax;
  if (!taxRateOk(tax.ratePct)) errors.push('TAX_RATE_INVALID');   // not set (null) is fine: tax 0 (T-019 r5)
  if (Math.abs(paymentsTotal(s.payments) - 100) > 1e-9) errors.push('PAYMENTS_NOT_100');
  if (errors.length) return { ok: false, errors };
  const linesTotal = money(lines.reduce((a, l) => a + l.amount, 0));
  let discount = d ? (d.kind === 'amount' ? money(d.value) : money((linesTotal * d.value) / 100)) : 0;
  discount = Math.min(discount, linesTotal);
  const beforeTax = money(linesTotal - discount);
  const tp = taxAndPayments(beforeTax, tax, s.payments);
  return {
    ok: true,
    view: {
      mode: 'detailed', linesTotal, discount,
      lines: [...lines.map((l) => ({ kind: 'extra' as const, label: l.label, amount: money(l.amount) })),
        ...(discount > 0 ? [{ kind: 'discount' as const, amount: -discount }] : [])],
      beforeTax, tax: { label: tax.label, ratePct: tax.ratePct, mode: tax.mode, amount: tp.tax }, total: tp.total,
      payments: tp.payments, allowancePct: s.allowancePct,
    },
  };
}

// ---------------------------------------------------------------- signing

/** `units` (T-020, CTO 12-18): the quote's units, written into the signed copy with the unit of `area`, so a later
 * change of the locale data never changes what the customer signed. */
export function signSnapshot(kind: QuoteKind, view: CustomerView, calc: QuoteResult | null, area: number | null,
  name: string, strokes: Pt[][], at: Date, units?: Units): Signed {
  return {
    at: at.toISOString(), name: name.trim(), kind, strokes, beforeTax: view.beforeTax, total: view.total,
    package: calc?.ok ? calc.internal.package : null, area,
    ...(units ? { units, areaUnit: areaUnitOf(units) } : {}),
    method: 'screen',
  };
}
/** T-116 (D-268 point 4): the customer signed the printed estimate by hand and the carpenter marks it here. The same
 * snapshot as a screen signature (price, area, units), with no strokes, `method: 'paper'`, the day on the paper
 * (`paperDay`, YYYY-MM-DD) and the moment it was marked. `at` = noon of that day on this device's clock, so every date
 * shown from it is the paper's day. Null when the name or the day is not usable (paperMissing). */
export function paperSnapshot(kind: QuoteKind, view: CustomerView, calc: QuoteResult | null, area: number | null,
  name: string, paperDay: string, now: Date, units?: Units): Signed | null {
  const at = dayAtNoon(paperDay);
  if (!at || paperMissing(name, paperDay, now).length) return null;
  return { ...signSnapshot(kind, view, calc, area, name, [], at, units), method: 'paper', paperDay, markedAt: now.toISOString() };
}
/** How a signed copy was signed (a copy from before T-116 has no mark: it was signed on the screen). */
export const signMethod = (s: Signed): SignMethod => (s.method === 'paper' ? 'paper' : 'screen');
/** A YYYY-MM-DD day as noon of that day on this device's clock; null for anything else or a day that does not exist. */
export function dayAtNoon(day: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) return null;
  const y = Number(m[1]), mo = Number(m[2]) - 1, d = Number(m[3]);
  const at = new Date(y, mo, d, 12);
  return at.getFullYear() === y && at.getMonth() === mo && at.getDate() === d ? at : null;
}
/** A date as YYYY-MM-DD on this device's clock (the paper form's first value: today). */
export const dayOf = (d: Date): string =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
/** T-116: what the carpenter still has to give before "signed on paper" can be saved: the customer's name and the day
 * on the paper (a real day, not after today). */
export type PaperStep = 'name' | 'date';
export function paperMissing(name: string, paperDay: string, now: Date): PaperStep[] {
  const out: PaperStep[] = [];
  if (!name.trim().length) out.push('name');
  if (!dayAtNoon(paperDay) || paperDay > dayOf(now)) out.push('date');
  return out;
}
/** T-116 r2 (owner's eye 5): the paper form's day field in the quote's country order, typed and shown the same on every
 * device (not the browser's own date picker, which follows the device language): US MM/DD/YYYY, else DD/MM/YYYY. */
export function dayInputText(day: string, country: Country): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) return '';
  return country === 'US' ? `${m[2]}/${m[3]}/${m[1]}` : `${m[3]}/${m[2]}/${m[1]}`;
}
/** What was typed in that field as YYYY-MM-DD (null when it is not a real day): one or two digits for the day and the
 * month, four for the year, separated by "/", "." or "-", in the country's order. */
export function parseDayInput(text: string, country: Country): string | null {
  const m = /^\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\s*$/.exec(text);
  if (!m) return null;
  const [a, b, y] = [m[1]!, m[2]!, m[3]!];
  const [mo, d] = country === 'US' ? [a, b] : [b, a];
  const day = `${y}-${mo.padStart(2, '0')}-${d.padStart(2, '0')}`;
  return dayAtNoon(day) ? day : null;
}
/** T-116 r2 (owner's eye 4): what the customer's payment schedule says about the tax. The schedule splits the total, so
 * it says "including" when the tax is in that total (added at a set rate above 0, or included in the prices) and "before"
 * when the rate is not set (the total carries the "not included" note). An explicit 0 % or no tax: nothing to say.
 * `kind`: the country's kind of tax, for the wording (sales tax / VAT). */
export function paymentsTaxNote(tax: Pick<TaxRule, 'mode' | 'ratePct'>, country: Country): { note: 'incl' | 'before'; kind: TaxKind } | null {
  const kind = localeFor(country).tax.kind;
  if (tax.mode === 'none') return null;
  if (tax.mode === 'included') return { note: 'incl', kind };          // in the prices, a rate set or not (as taxDisplay)
  if (taxNotSet(tax)) return { note: 'before', kind };
  return (tax.ratePct ?? 0) > 0 ? { note: 'incl', kind } : null;
}
/** The day a signed copy shows: the paper's day for a paper signature, else the day it was signed on the screen. */
export const signedDay = (s: Signed): Date => (signMethod(s) === 'paper' && s.paperDay && dayAtNoon(s.paperDay)) || new Date(s.at);
/** A signed area in another unit (a copy signed before T-020 holds m²). */
export const areaInUnit = (area: number, from: AreaUnit, to: AreaUnit): number =>
  (from === to ? area : from === 'm2' ? area * FT2_PER_M2 : area / FT2_PER_M2);
/** T-040 item 7: what the customer still has to do before "Approve and sign" opens, in screen order (shown under it). */
export type SignStep = 'name' | 'signature' | 'agree';
export function signMissing(name: string, strokes: Pt[][], agreed: boolean): SignStep[] {
  const out: SignStep[] = [];
  if (!name.trim().length) out.push('name');
  if (!strokes.some((s) => s.length > 1)) out.push('signature');
  if (!agreed) out.push('agree');
  return out;
}
export const canSign = (name: string, strokes: Pt[][], agreed: boolean) => signMissing(name, strokes, agreed).length === 0;

/** Signature strokes (0..1 pad coordinates) as an SVG path in a w × h box. */
export function strokesPath(strokes: Pt[][], w: number, h: number): string {
  const r = (x: number) => Math.round(x * 10) / 10;
  return strokes.filter((s) => s.length).map((s) =>
    s.map((p, i) => `${i ? 'L' : 'M'}${r(p[0] * w)} ${r(p[1] * h)}`).join('')).join('');
}

// ---------------------------------------------------------------- the measurer sheet

/** Fronts with the measured sizes in place of the photo estimate; unmeasured ones stay estimated. */
export function measuredFronts(fronts: JobFront[], ms: Record<string, Measure>): JobFront[] {
  return fronts.map((f) => {
    const m = ms[f.key];
    return m ? { ...f, widthMm: m.w && m.w > 0 ? m.w : f.widthMm, heightMm: m.h && m.h > 0 ? m.h : f.heightMm } : f;
  });
}

export const isMeasured = (m: Measure | undefined) => !!m && !!m.w && m.w > 0 && !!m.h && m.h > 0;

/** The signing gate (D-159, D-113): the customer signed this quote's estimate – the same test as the tabs (QuoteRoute
 * `!!jq.q.signed`) and the estimate screen; it gives the ordering sheet's `final_quote_signed` (T-020 r3, Vera 7: never
 * a hard-coded true). */
export const quoteIsSigned = (q: JobQuote): boolean => !!q.signed;

/** The sizes the engine's ordering sheet takes, per side (server/cloud/api.py MeasureIn, elevation_pdf MIN_MM/MAX_MM). */
export const ORDER_MM = { min: 100, max: 3000 } as const;
const inOrderRange = (mm: number) => mm >= ORDER_MM.min && mm <= ORDER_MM.max;
const sideOut = (mm: number | null | undefined) => mm != null && mm > 0 && !inOrderRange(mm);   // typed and out of range
/** One typed side the order sheet cannot take (the measuring sheet marks its box). */
export const sideOutOfRange = sideOut;

/** T-020 r2: what the ordering sheet of one photo needs from its quote (engine ElevationMmPdfIn): the signed state, the
 * scale, the quote's units STAMP (never the account's country; no stamp = mm, Vera 1–2) and the sizes typed on the
 * measuring sheet (front id → mm), which the sheet orders instead of the photo's (owner-eye 6).
 * r3 (Vera 8): a typed size or the scale outside 100–3000 mm would make the engine refuse the whole sheet (422) – such
 * fronts are named (`out`) and nothing is sent. null = no scale on that photo yet. */
export interface OrderSheetAsk {
  final_quote_signed: boolean;
  scale: { front_id: string; width_mm: number }; units: Units; measures: Record<string, { w_mm: number; h_mm: number }>;
}
export type OrderSheet = { ok: true; ask: OrderSheetAsk } | { ok: false; error: 'ORDER_SIZE_RANGE'; out: string[] };
export function orderSheetAsk(q: JobQuote, photo: string): OrderSheet | null {
  const sc = q.scales[photo];
  if (!sc) return null;
  const measures: OrderSheetAsk['measures'] = {};
  const out: string[] = [];
  if (!inOrderRange(sc.widthMm)) out.push(sc.frontId);
  for (const [key, m] of Object.entries(q.measures)) {
    const cut = key.indexOf('/');
    if (key.slice(0, cut) !== photo) continue;
    const id = key.slice(cut + 1);
    // one rule with the measuring sheet's warning (outOfOrderRange): any typed side out of range blocks the sheet
    if (sideOut(m.w) || sideOut(m.h)) { if (!out.includes(id)) out.push(id); continue; }
    if (isMeasured(m)) measures[id] = { w_mm: m.w as number, h_mm: m.h as number };
  }
  if (out.length) return { ok: false, error: 'ORDER_SIZE_RANGE', out };
  return { ok: true, ask: { final_quote_signed: quoteIsSigned(q), scale: { front_id: sc.frontId, width_mm: sc.widthMm }, units: quoteUnits(q), measures } };
}

/** The typed sizes on the measuring sheet the ordering sheet cannot take (keys `${photo}/${front}`), for the warning. */
export function outOfOrderRange(q: JobQuote): string[] {
  return Object.entries(q.measures).filter(([, m]) => sideOut(m.w) || sideOut(m.h)).map(([k]) => k);
}

/** Fronts to measure: the quoted ones (the sheet lists only what the job prices). */
export const sheetFronts = (fronts: JobFront[]) => fronts.filter((f) => f.cls === 'quoted');

/** Same-size groups on one photo: "same size as" links, or the same kind within SAME_MM on both sides. */
export const SAME_MM = 10;
export function identicalGroups(fronts: JobFront[]): string[][] {
  const fs = sheetFronts(fronts);
  const parent = new Map(fs.map((f) => [f.key, f.key] as const));
  const find = (k: string): string => { let r = k; while (parent.get(r) !== r) r = parent.get(r)!; return r; };
  const join = (a: string, b: string) => { const ra = find(a), rb = find(b); if (ra !== rb) parent.set(rb, ra); };
  for (let i = 0; i < fs.length; i++) {
    for (let j = i + 1; j < fs.length; j++) {
      const a = fs[i]!, b = fs[j]!;
      if (a.photo !== b.photo) continue;
      const linked = a.sizeLike === b.id || b.sizeLike === a.id;
      const near = a.kind === b.kind && Math.abs(a.widthMm - b.widthMm) <= SAME_MM && Math.abs(a.heightMm - b.heightMm) <= SAME_MM;
      if (linked || near) join(a.key, b.key);
    }
  }
  const groups = new Map<string, string[]>();
  for (const f of fs) { const r = find(f.key); groups.set(r, [...(groups.get(r) ?? []), f.key]); }
  return [...groups.values()].filter((g) => g.length > 1);
}

/** Copy one front's measured size to the others of its group; returns the new measures and the keys it filled. */
export function copyToIdentical(ms: Record<string, Measure>, fronts: JobFront[], key: string): { measures: Record<string, Measure>; copied: string[] } {
  const src = ms[key];
  const g = identicalGroups(fronts).find((x) => x.includes(key));
  if (!g || !isMeasured(src)) return { measures: ms, copied: [] };
  const from = key.split('/')[1]!;
  const out = { ...ms };
  const copied: string[] = [];
  for (const k of g) if (k !== key) { out[k] = { w: src!.w, h: src!.h, from }; copied.push(k); }
  return { measures: out, copied };
}

export interface VarianceRow { id: 'area'; est: number; now: number; pct: number }
/** The measurer sheet's comparison: sizes only, never money (D-146). */
export interface Variance { rows: VarianceRow[]; measured: number; total: number }

const pctChange = (a: number, b: number) => (a ? ((b - a) / a) * 100 : 0);

/**
 * Estimate (the signed snapshot) against the measured sizes: the area change in % only, for the simple and the
 * calculated quote alike (D-146 "measurements only"). No money and no within-limit verdict on the measurer sheet;
 * the carpenter decides any price difference on the protected price screen.
 */
export function variance(s: QuoteSettings, fronts: JobFront[], q: JobQuote): Variance | null {
  const sg = q.signed;
  const list = sheetFronts(fronts);
  const measured = list.filter((f) => isMeasured(q.measures[f.key])).length;
  if (!sg) return null;
  const mf = measuredFronts(fronts, q.measures);
  const rows: VarianceRow[] = [];
  const areaNow = quotedArea(mf, s);
  // T-020: the signed area in the unit shown now (a copy signed before T-020 holds m²)
  const est = sg.area === null ? null : areaInUnit(sg.area, sg.areaUnit ?? 'm2', s.areaUnit);
  if (est !== null) rows.push({ id: 'area', est, now: areaNow, pct: pctChange(est, areaNow) });
  return { rows, measured, total: list.length };
}

// ---------------------------------------------------------------- PIN gate

export const PIN_LENGTH = 4;
export const pinOk = (pin: string) => new RegExp(`^\\d{${PIN_LENGTH}}$`).test(pin);

/** Wrong codes: the first PIN_FREE_TRIES are free, then each wrong code makes the next try wait longer (30 s, 1 min,
 * 2 min, ... up to PIN_MAX_WAIT_MS). The count survives a reload; a right code clears it. */
export const PIN_FREE_TRIES = 5;
export const PIN_FIRST_WAIT_MS = 30 * 1000;
export const PIN_MAX_WAIT_MS = 15 * 60 * 1000;
export interface PinTries { fails: number; until: number }   // until: epoch ms before which no code is checked
export const NO_TRIES: PinTries = { fails: 0, until: 0 };
export const pinWaitMs = (fails: number): number =>
  fails < PIN_FREE_TRIES ? 0 : Math.min(PIN_FIRST_WAIT_MS * 2 ** (fails - PIN_FREE_TRIES), PIN_MAX_WAIT_MS);
/** How long the pad stays shut now (0 = a code may be tried). */
export const pinBlockedMs = (t: PinTries, now: number): number => Math.max(0, t.until - now);
/** The count after one checked code. */
export const afterPinTry = (t: PinTries, ok: boolean, now: number): PinTries => {
  if (ok) return NO_TRIES;
  const fails = t.fails + 1;
  const wait = pinWaitMs(fails);
  return { fails, until: wait ? now + wait : 0 };
};
/** What the gate shows. A code is only ever set right after the carpenter's own email login (first-login setup,
 * "forgot", or changing it in settings after the old code): with no code yet the protected screens stay locked
 * and send to the login, so whoever first opens them can never set the code. */
export type GateView = 'set' | 'enter' | 'confirm' | 'locked';
export const gateView = (o: { mode: GateMode; hasPin: boolean; setting: boolean }): GateView =>
  o.setting ? 'set' : !o.hasPin ? 'locked' : o.mode === 'confirm' ? 'confirm' : 'enter';
/** checkPin's answer: open, or wrong / not checked with the wait before the next try. */
export type PinCheck = { ok: true } | { ok: false; waitMs: number };
/** The protected screen locks again after this long without a touch (proposal, not decided). */
export const GATE_IDLE_MS = 2 * 60 * 1000;

// ---------------------------------------------------------------- elevation drawing (no mm, D-91 / D-113)

/** `gid` (T-042 P1b): the engine's kitchen number of the front (null / missing without a kitchen). */
export interface ElevationFrontIn { id: string; label: string | null; category: string; box: number[]; gid?: number | null }
export interface ElevationWallIn {
  drawn: boolean; fronts: ElevationFrontIn[]; holes: { name: string; box: number[] }[];
  base: Record<string, number | null> | null; counts: Record<string, number>;
  /** T-040: countertop pieces, one per level (a lowered cooktop section steps); an older engine sends none. */
  counters?: { x0: number; x1: number; y: number; t: number }[];
}
/** Legend fills (§11.3-1): doors light blue, drawers white, plinth green, side panel pink; the editor's colours stay. */
export type Fill = 'door' | 'drawer' | 'plinth' | 'panel' | 'glass' | 'other';
export interface ElevRect { id: string; x: number; y: number; w: number; h: number; fill: Fill; label: FrontLabel | null }
export interface ElevDrawing {
  view: [number, number, number, number];
  rects: ElevRect[];
  /** T-040: one slab per countertop level (`base.ct_*` alone when the engine sent no pieces). */
  counters: { x: number; y: number; w: number; h: number }[];
  holes: { name: string; x: number; y: number; w: number; h: number }[];
  counts: Partial<Record<Fill, number>>;
}

/** Shapes of one wall from the engine's relative boxes, coloured by the map's own front kinds. */
export function elevationDrawing(wall: ElevationWallIn, map: MapSpec, gids?: Record<string, number> | null): ElevDrawing | null {
  const byId = new Map<string, Front>(map.fronts.map((f) => [f.id, f] as const));
  const labels = frontLabels(map, Object.fromEntries(wall.fronts.filter((f) => f.label).map((f) => [f.id, f.label!])), gids);
  const rects: ElevRect[] = [];
  const counts: Partial<Record<Fill, number>> = {};
  for (const f of wall.fronts) {
    const [x0, y0, x1, y1] = f.box as [number, number, number, number];
    if (![x0, y0, x1, y1].every(Number.isFinite)) continue;
    const mf = byId.get(f.id);
    const k = mf ? frontKind(mf) : f.category === 'P' ? 'panel' : f.category === 'G' ? 'glass' : 'door';
    if (k === 'appliance' || k === 'opening') continue;
    const fill: Fill = k === 'door' || k === 'drawer' || k === 'plinth' || k === 'panel' || k === 'glass' ? k : 'other';
    counts[fill] = (counts[fill] ?? 0) + 1;
    rects.push({ id: f.id, x: x0, y: y0, w: x1 - x0, h: y1 - y0, fill, label: labels.get(f.id) ?? null });
  }
  if (!rects.length) return null;
  const b = wall.base;
  const pieces = wall.counters?.length ? wall.counters
    : b && b.ct_y != null && b.ct_x0 != null && b.ct_x1 != null ? [{ x0: b.ct_x0, x1: b.ct_x1, y: b.ct_y, t: b.ct_t ?? 0 }] : [];
  const counters = b ? pieces.filter((p) => p.t > 0 && [p.x0, p.x1, p.y, p.t].every(Number.isFinite))
    .map((p) => ({ x: p.x0, y: p.y - p.t, w: p.x1 - p.x0, h: p.t })) : [];
  const holes = wall.holes.filter((h) => h.box.length === 4 && h.name !== 'open')
    .map((h) => ({ name: h.name, x: h.box[0]!, y: h.box[1]!, w: h.box[2]! - h.box[0]!, h: h.box[3]! - h.box[1]! }));
  const xs = rects.flatMap((r) => [r.x, r.x + r.w]).concat(counters.flatMap((c) => [c.x, c.x + c.w]));
  const ys = rects.flatMap((r) => [r.y, r.y + r.h]).concat(counters.map((c) => c.y));
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = Math.max(maxX - minX, maxY - minY) * 0.04;
  return { view: [minX - pad, minY - pad, maxX - minX + 2 * pad, maxY - minY + 2 * pad], rects, counters, holes, counts };
}
