// Quote engine core (T-014): carpenter settings + the project's quoted fronts → internal breakdown (carpenter only)
// and the customer view, or the one-number mode. Pure maths, no DOM, no strings shown to users (codes only; the UI
// translates them from web/messages). Decisions: D-89 (spec), D-91 (one number), D-96 (3 not-quoted classes),
// D-99 (method pluggable, area first), D-111 (scale from one front), D-112 (allowance 5 %), D-114 (formula + 4 answers).
//
// Formula (D-89 §2.3, approved D-114):
//   material = Σ area × rate of the active material  (+ per-front fee × doors / drawers, if on)
//   base     = material + hardware + delivery + installation      (delivery % is taken on the whole material line, D-114.2)
//   buffer   = base × buffer %
//   profit   = max((base + buffer) × profit %, minimum profit)
//   package  = base + buffer + profit, rounded to the nearest 10   (D-114.3; the rounding goes to profit)
//   extras   = Σ manual lump sums (no buffer, no profit)
//   side     = side panels not in the pictures × price per side panel (T-130): a lump sum like the extras
//   covers   = wall-cabinet underside covers (T-149, D-295): width × typed depth, in the material line by area
//              (no per-front fee); a cover with no depth has no price and stays out. Lighting / cornice work on a
//              cover = a lump sum as typed (CTO call 2: no buffer, no profit), like the side panels line
//   discount = on the package only, never on the extras            (D-114.1)
//   before tax = package − discount + extras + side;  tax by mode (add / included / none);  schedule = % of the total
//   A discount that takes profit below the floor is allowed, with a carpenter-only warning (D-114.4).
//
// No prices are built in: every money figure comes from the carpenter's settings.
import type { Front, MapSpec, Pt } from './schema';
import { len, quad, sub } from './geom';
import { frontKind } from './ops';
import { quoteClass, type QuoteClass } from './classes';
import { neverQuoted } from './quote';
import { glassOn } from './glass';

// ---------- settings ----------

export type AreaUnit = 'm2' | 'ft2';
export const FT2_PER_M2 = 1 / 0.09290304;

/** T-020 (D-161, CTO 12-18): `ratePerArea` is stored per m², unrounded, whatever unit the screens show (a US carpenter
 * types it per sq ft: $12.50/sq ft is stored as 134.548880… per m²). Rounding happens only on screen (cents) and on
 * each money line (`money`), never on the stored rate. */
export interface MaterialSlot { id: string; name: string; ratePerArea: number }

/** T-020 r2 (CTO A): an area as every screen shows it and as the material line multiplies it: 2 decimals (sq ft or m²). */
export const shownArea = (area: number): number => money(area);
/** An area rate (stored per m²) as the screens show it and the material line uses it: per m² or per sq ft, to the cent. */
export const shownRate = (ratePerM2: number, unit: AreaUnit): number => money(rateIn(ratePerM2, unit));

/** A rate per m² as the screens show it: per m², or per sq ft. */
export const rateIn = (ratePerM2: number, unit: AreaUnit): number => (unit === 'm2' ? ratePerM2 : ratePerM2 / FT2_PER_M2);
/** A rate typed per `unit` as it is stored (per m², unrounded). */
export const rateFrom = (rate: number, unit: AreaUnit): number => (unit === 'm2' ? rate : rate * FT2_PER_M2);

/** The text a rate box starts with: per m² as stored (as typed), or per sq ft to the cent ("12.50"). '' = no rate. */
export function rateBoxText(ratePerM2: number | null | undefined, unit: AreaUnit): string {
  if (ratePerM2 == null || !Number.isFinite(ratePerM2) || ratePerM2 === 0) return '';
  return unit === 'm2' ? String(ratePerM2) : money(rateIn(ratePerM2, unit)).toFixed(2);
}
/**
 * What a rate box writes when its text changes (T-020): nothing while it is not a number, or when it shows the rate
 * already stored to the cent (a stored 134.548880… per m² reads 12.50 per sq ft; typing 12.50 again keeps it exact);
 * else the typed rate per m², unrounded. Empty = 0 (no rate), as the m² box.
 */
export type RateSave = { write: false; error?: 'RATE_COMMA' | 'RATE_INVALID' } | { write: true; ratePerM2: number };
export function rateToSave(current: number, text: string, unit: AreaUnit): RateSave {
  const t = text.trim();
  // T-020 r2 (Vera 6): a comma is a thousands sign only before exactly 3 digits ("1,250.00"); "12,5" is ambiguous
  // (12.5 or 125?) and is refused with its own message, never read as 125
  if (/,(?!\d{3}(?!\d))/.test(t)) return { write: false, error: 'RATE_COMMA' };
  const v = t.replace(/,/g, '');
  const n = v === '' ? 0 : Number(v);
  if (!Number.isFinite(n) || n < 0) return { write: false, error: 'RATE_INVALID' };
  const shown = unit === 'm2' ? current : money(rateIn(current, unit));
  if (Math.abs(n - shown) < (unit === 'm2' ? 1e-12 : 0.005)) return { write: false };
  return { write: true, ratePerM2: rateFrom(n, unit) };
}

/**
 * T-020: settings saved before the rates were canonical kept `ratePerArea` per their own `areaUnit` (always m² in
 * practice: every account was Israeli or a test account). They load per m²: a rate per ft² is converted once, and the
 * settings are marked `rateBasis: 'm2'`, so running it again changes nothing (idempotent). In memory only: the next
 * save stores the converted form, as any other edit. Settings already marked are returned as they are.
 */
export function migrateRates<T extends Partial<PricingSettings>>(s: T): T & { rateBasis: 'm2' } {
  if (s.rateBasis === 'm2') return s as T & { rateBasis: 'm2' };
  const perFt2 = s.areaUnit === 'ft2';
  const materials = s.materials && perFt2
    ? s.materials.map((m) => ({ ...m, ratePerArea: Number.isFinite(m.ratePerArea) ? rateFrom(m.ratePerArea, 'ft2') : m.ratePerArea }))
    : s.materials;
  return { ...s, ...(materials ? { materials } : {}), rateBasis: 'm2' };
}
export const MAX_MATERIALS = 10;

export type DeliveryRule = { mode: 'flat'; amount: number } | { mode: 'percentOfMaterial'; pct: number };
/** Installation: a day rate × days (given, or estimated from the front count), or a rate per quoted front. */
export type InstallRule =
  | { mode: 'daily'; dayRate: number; frontsPerDay: number; days?: number }
  | { mode: 'perFront'; rate: number };
/** Hardware: null = reuse the existing ones. Hinges are per door, handles per door / drawer. */
export interface HardwareRule { hingesPerDoor: number | null; handlePerFront: number | null }

export type TaxMode = 'add' | 'included' | 'none';
/** `ratePct` null = not set yet (T-019 r5, CTO 12-18): the totals count it as 0 and the carpenter's screens warn
 * (core taxDisplay); 0 is a real, set rate. */
export interface TaxRule { label: string; ratePct: number | null; mode: TaxMode }
export interface Milestone { label: string; pct: number }

export type QuoteMethodId = 'area' | 'perUnit';

export interface PricingSettings {
  method: QuoteMethodId;
  /** The unit the computed area is shown in (`internal.area`); T-020: it follows the quote's units (m² / sq ft) and
   * never changes a rate (rates are per m², `MaterialSlot`). */
  areaUnit: AreaUnit;
  /** T-020: 'm2' = the rates are canonical per m² (`migrateRates`); missing = saved before T-020. */
  rateBasis?: 'm2';
  materials: MaterialSlot[];
  activeMaterial: string;
  perFrontFee: number | null;         // null = area only
  delivery: DeliveryRule;
  install: InstallRule;
  hardware: HardwareRule;
  bufferPct: number;
  profitPct: number;
  minProfit: number;
  tax: TaxRule;
  payments: Milestone[];              // 2–4, adding up to 100 %
  allowancePct: number;               // measurement-error allowance (D-112)
  roundTo: number;                    // package rounding unit (D-114.3)
  /** T-130: the price of one side panel the photos do not show (straight-on photos miss the end panels). Optional and
   * skippable: missing / null = not set (settings saved before T-130 have none). */
  sidePanelPrice?: number | null;
}

/** Defaults decided by the owner; everything else (all money) is the carpenter's. */
/** D-150: the safety buffer starts at 10 % (covers the photo-measure error; the carpenter changes it in settings or per job). */
export const DECIDED_DEFAULTS = { allowancePct: 5, roundTo: 10, method: 'area', bufferPct: 10 } as const satisfies Partial<PricingSettings>;

export interface ExtraLine { label: string; amount: number }
export type Discount = { kind: 'amount'; value: number } | { kind: 'percent'; value: number };

/** Per-job changes on the carpenter-only screen: overrides of the defaults + extras, discount, mode. */
export interface ProjectQuote {
  override?: Partial<PricingSettings>;
  extras?: ExtraLine[];
  discount?: Discount | null;
  mode?: 'detailed' | 'oneNumber';
  oneNumber?: number;                 // D-91: the price before tax for the whole job (open default, see oneNumber below)
  /** T-130: side panels not in the pictures, counted by the carpenter; missing = 0 (jobs saved before T-130). */
  sidePanels?: number;
  /** T-149: the amount typed for the lighting / cornice work of an underside cover, by the cover's key (CoverQuote.key);
   *  missing = not typed yet (no price). */
  undersideExtra?: Record<string, number>;
}

/** T-149 (D-295): one wall-cabinet underside cover of the job: width = Σ its fronts' widths on the quote's scale, depth =
 * the carpenter's measured depth (null = not typed: no price). extra = lighting / cornice work (its own line). */
export interface CoverQuote { key: string; label: string | null; widthMm: number; depthMm: number | null; extra: boolean }
/** A priced cover (depth typed, width > 0) as the material line takes it: a panel (no per-front fee). */
export const coverPriced = (c: CoverQuote): boolean => c.depthMm !== null && c.depthMm > 0 && c.widthMm > 0;
export interface CoverResult { key: string; label: string | null; area: number; amount: number | null }
export interface UndersideSummary {
  covers: CoverResult[];       // every cover; amount = its share of the material line (null = no price)
  noDepth: number;             // covers on with no depth: not in the price (the send step warns, CTO call 1)
  extras: { key: string; label: string | null; amount: number | null }[];   // lighting / cornice lines
  extraAmount: number;         // their typed sum (lump sum, outside buffer and profit)
  extraMissing: number;        // lighting / cornice lines with no amount typed yet
}

/** T-130: the "side panels not in the pictures" line: count × price per side panel (the job's price, else the
 * settings'). A price not set counts as 0 here; computeQuote refuses a count above 0 without a price. */
export interface SidePanelLine { count: number; each: number; amount: number }
export const sidePanelCount = (p: Pick<ProjectQuote, 'sidePanels'>): number => p.sidePanels ?? 0;
export function sidePanelLine(s: Pick<PricingSettings, 'sidePanelPrice'>, p: Pick<ProjectQuote, 'sidePanels'>): SidePanelLine {
  const count = sidePanelCount(p);
  const each = s.sidePanelPrice ?? 0;
  return { count, each, amount: money(count * each) };
}

// ---------- fronts ----------

/**
 * D-96: (1) quoted; (2) paintOnly – a real front that can't be quoted from this photo; (3) notReplaced – the client
 * keeps it; (4) notFront – appliance etc., never painted or quoted (D-119). Only 'quoted' fronts are priced.
 * The class of each front is classes.ts `quoteClass` (the editor's own marks); `classOf` can override it, except that an appliance / other part is never quoted (D-119).
 */
export type { QuoteClass };
export type PricedKind = 'door' | 'drawer' | 'panel' | 'plinth';
export interface QuotedFront { id: string; kind: PricedKind; widthMm: number; heightMm: number; cls: QuoteClass }

/** T-131 part 1 (CTO 12-27): how many fronts are painted but not priced (paint-only: cut by the photo edge / can't be
 *  measured in their photo). The carpenter's price step shows a reminder when > 0; never priced, never in the total,
 *  and not on the customer's estimate until T-131 part 2 links the same front across photos. */
export const paintedNotPricedCount = (fronts: readonly { cls: QuoteClass }[]): number => fronts.filter((f) => f.cls === 'paintOnly').length;

/** T-145: how many priced fronts the newest preview of their own photo trimmed under the worktop (T-144 keeps the photo
 *  over the worktop's lip, but the map's top line - and so the quoted size - is still too high). `trimmed` = per photo id,
 *  the front ids of its latest render (engine `latest_render.worktop_trimmed`; none / missing = 0). The carpenter's price
 *  step shows a reminder when > 0; never on the customer's estimate. */
export const worktopTrimmedFronts = <F extends { id: string; photo: string; cls: QuoteClass }>(fronts: readonly F[],
  trimmed: Readonly<Record<string, readonly string[] | null | undefined>>): F[] =>
  fronts.filter((f) => f.cls === 'quoted' && (trimmed[f.photo] ?? []).includes(f.id));
export const worktopTrimmedCount = (fronts: readonly { id: string; photo: string; cls: QuoteClass }[],
  trimmed: Readonly<Record<string, readonly string[] | null | undefined>>): number => worktopTrimmedFronts(fronts, trimmed).length;
/** T-145 r2 (owner's eye): the note names the fronts (job order) when there are at most this many; from one more on,
 *  the count alone. */
export const WORKTOP_NAMES_MAX = 3;

/** The class the quote uses by default: the editor's D-96 class of the front (classes.ts). */
export const defaultClass: (f: Front) => QuoteClass = quoteClass;

function pricedKind(f: Front): PricedKind {
  const k = frontKind(f);
  if (k === 'drawer' || k === 'panel' || k === 'plinth') return k;
  // glass switched to a solid front; T-024 (flag on, Vera r2): a glass panel is priced as a panel
  if (k === 'glass') return f.kind === 'drawer' ? 'drawer' : glassOn() && f.kind === 'panel' ? 'panel' : 'door';
  return 'door';                                                         // door, opening filled with a front
}

/** Width = mean of top and bottom sides, height = mean of left and right sides (photo px). */
export function pixelSize(q: Pt[]): { w: number; h: number } {
  const [tl, tr, br, bl] = q as [Pt, Pt, Pt, Pt];
  return { w: (len(sub(tr, tl)) + len(sub(br, bl))) / 2, h: (len(sub(bl, tl)) + len(sub(br, tr))) / 2 };
}

/** D-111 scale: the carpenter types the real width of one front. */
export interface Scale { frontId: string; widthMm: number }

export type FrontsResult = { ok: true; fronts: QuotedFront[]; mmPerPx: number } | { ok: false; errors: string[] };

/**
 * Real sizes of every front from the map and one known width (D-111). A front "same size as" another takes that
 * front's size. Photo perspective is not corrected: figures are an estimate (CLAUDE §6).
 */
export function frontsFromMap(map: MapSpec, scale: Scale, classOf: (f: Front) => QuoteClass = defaultClass): FrontsResult {
  const byId = new Map(map.fronts.map((f) => [f.id, f] as const));
  // a front "same size as" another is drawn at that other's size, so the typed width belongs to the one it copies
  const sizeSource = (f: Front): Front => {
    let src = f;
    for (let n = 0; src.size_like && byId.has(src.size_like) && n < map.fronts.length; n++) src = byId.get(src.size_like)!;
    return src;
  };
  const typed = byId.get(scale.frontId);
  const ref = typed && sizeSource(typed);
  const rq = ref && quad(map, ref);
  if (!ref || !rq) return { ok: false, errors: ['SCALE_FRONT_MISSING'] };
  if (!(scale.widthMm > 0)) return { ok: false, errors: ['SCALE_WIDTH_INVALID'] };
  const rw = pixelSize(rq).w;
  if (!(rw > 0)) return { ok: false, errors: ['SCALE_FRONT_EMPTY'] };
  const mmPerPx = scale.widthMm / rw;
  const errors: string[] = [];
  const fronts: QuotedFront[] = [];
  for (const f of map.fronts) {
    // D-119 (T-015 QA): an appliance / other part is never quoted, whatever `classOf` says
    const own = classOf(f);
    const cls: QuoteClass = neverQuoted(f) && own === 'quoted' ? 'notFront' : own;
    const q = quad(map, sizeSource(f));
    if (!q) { if (cls === 'quoted') errors.push(`FRONT_SHAPE:${f.id}`); continue; }
    const s = pixelSize(q);
    fronts.push({ id: f.id, kind: pricedKind(f), widthMm: s.w * mmPerPx, heightMm: s.h * mmPerPx, cls });
  }
  return errors.length ? { ok: false, errors } : { ok: true, fronts, mmPerPx };
}

export function areaOf(f: QuotedFront, unit: AreaUnit): number {
  const m2 = (f.widthMm * f.heightMm) / 1e6;
  return unit === 'm2' ? m2 : m2 * FT2_PER_M2;
}

// ---------- methods (D-99) ----------

export interface MaterialResult { amount: number; area: number; feeFronts: number; fees: number; byArea: number }
/** A quote method prices the material line; everything after it (base, buffer, profit …) is shared. */
export interface QuoteMethod {
  id: QuoteMethodId;
  check(s: PricingSettings): string[];
  material(fronts: QuotedFront[], s: PricingSettings): MaterialResult;
}

const isDoorOrDrawer = (f: QuotedFront) => f.kind === 'door' || f.kind === 'drawer';

export const areaMethod: QuoteMethod = {
  id: 'area',
  check: (s) => {
    const m = s.materials.find((x) => x.id === s.activeMaterial);
    const e: string[] = [];
    if (!m) e.push('MATERIAL_MISSING');
    else if (!(m.ratePerArea >= 0)) e.push('MATERIAL_RATE_INVALID');
    if (s.materials.length > MAX_MATERIALS) e.push('TOO_MANY_MATERIALS');
    if (s.perFrontFee !== null && !(s.perFrontFee >= 0)) e.push('PER_FRONT_FEE_INVALID');
    return e;
  },
  material: (fronts, s) => {
    const rate = s.materials.find((x) => x.id === s.activeMaterial)!.ratePerArea;   // per m² (T-020)
    const area = fronts.reduce((a, f) => a + areaOf(f, s.areaUnit), 0);              // in the quote's unit
    // T-020 r2 (CTO A): every printed line adds up – the line is the SHOWN area (2 decimals, sq ft or m²) × the SHOWN
    // rate (to the cent), rounded to the cent. Israel too (before: the exact area × rate; a difference of agorot).
    const byArea = money(shownArea(area) * shownRate(rate, s.areaUnit));
    const feeFronts = s.perFrontFee === null ? 0 : fronts.filter(isDoorOrDrawer).length;
    const fees = money(feeFronts * (s.perFrontFee ?? 0));
    return { amount: money(byArea + fees), area, feeFronts, fees, byArea };
  },
};

/** Registry: add 'perUnit' (or cuts …) here without touching computeQuote or the screens. */
export const QUOTE_METHODS: Partial<Record<QuoteMethodId, QuoteMethod>> = { area: areaMethod };

// ---------- result ----------

export type Warning = 'belowMinProfit' | 'belowCost' | 'discountOverPackage';

export interface InternalBreakdown {
  undersides: UndersideSummary;   // T-149: wall-cabinet underside covers (empty when the job has none)
  method: QuoteMethodId;
  areaUnit: AreaUnit;
  area: number;
  fronts: { quoted: number; doors: number; drawers: number; panels: number; plinths: number; paintOnly: number };
  material: MaterialResult;
  hardware: number;
  delivery: number;
  install: number;
  installDays: number | null;
  base: number;
  buffer: number;
  profitByPct: number;
  floorApplied: boolean;
  rounding: number;            // package rounding, part of profit
  profit: number;              // before discount, incl. rounding
  package: number;
  discount: number;
  profitAfterDiscount: number;
  extras: number;
  sidePanels: SidePanelLine;   // T-130: a lump sum like the extras (amount 0 when the count is 0)
  warnings: Warning[];         // carpenter only
}

export type CustomerLine =
  | { kind: 'package'; amount: number }
  | { kind: 'extra'; label: string; amount: number }
  | { kind: 'sidePanels'; count: number; each: number; amount: number }   // T-130, only when the count is > 0
  | { kind: 'undersideExtra'; key: string; label: string | null; amount: number }   // T-149, only when typed
  | { kind: 'discount'; amount: number };   // negative, only when > 0

export interface CustomerView {
  mode: 'detailed' | 'oneNumber';
  lines: CustomerLine[];
  beforeTax: number;
  tax: { label: string; ratePct: number | null; mode: TaxMode; amount: number };
  total: number;
  payments: { label: string; pct: number; amount: number }[];
  allowancePct: number;        // D-112: the estimate binds while the final total stays within this
}

export type QuoteResult = { ok: true; internal: InternalBreakdown; customer: CustomerView } | { ok: false; errors: string[] };

// ---------- maths ----------

/**
 * Money to 2 decimals (cents / agorot), exact decimal half-up (away from zero), no -0. Binary floats store 2.385 as
 * 2.38499…; reading the value back at 15 significant digits (all a double holds exactly) gives the decimal the sum
 * meant, and shifting by the exponent in the string avoids a second float multiply.
 */
export function money(x: number): number {
  if (!Number.isFinite(x)) return x;
  const a = Math.abs(x);
  const r = Number(`${Math.round(Number(`${Number(a.toPrecision(15))}e2`))}e-2`);
  return (x < 0 ? -r : r) || 0;
}
const exact = (x: number): number => Number(x.toPrecision(15));
/** Nearest multiple of `unit` (half up); unit 0 = to the cent. */
export const roundTo = (x: number, unit: number): number => (unit > 0 ? Math.round(exact(x / unit)) * unit : money(x));
const pct = (x: number, p: number) => money((x * p) / 100);

function checkSettings(s: PricingSettings, p: ProjectQuote): string[] {
  const e: string[] = [];
  const nonNeg: [string, number][] = [
    ['BUFFER_PCT', s.bufferPct], ['PROFIT_PCT', s.profitPct], ['MIN_PROFIT', s.minProfit], ['TAX_RATE', s.tax.ratePct ?? 0],   // not set = 0 (T-019 r5)
    ['ALLOWANCE_PCT', s.allowancePct], ['ROUND_TO', s.roundTo],
    ['DELIVERY', s.delivery.mode === 'flat' ? s.delivery.amount : s.delivery.pct],
    ...(s.install.mode === 'daily'
      ? ([['INSTALL_DAY_RATE', s.install.dayRate], ['INSTALL_DAYS', s.install.days ?? 0]] as [string, number][])
      : ([['INSTALL_RATE', s.install.rate]] as [string, number][])),
    ['HINGES', s.hardware.hingesPerDoor ?? 0], ['HANDLES', s.hardware.handlePerFront ?? 0],
  ];
  for (const [k, v] of nonNeg) if (!(v >= 0)) e.push(`${k}_INVALID`);
  if (s.install.mode === 'daily' && s.install.days === undefined && !(s.install.frontsPerDay > 0)) e.push('FRONTS_PER_DAY_INVALID');
  if (s.payments.length < 2 || s.payments.length > 4) e.push('PAYMENTS_COUNT');
  if (s.payments.some((m) => !(m.pct >= 0))) e.push('PAYMENTS_PCT_INVALID');
  if (Math.abs(s.payments.reduce((a, m) => a + m.pct, 0) - 100) > 1e-9) e.push('PAYMENTS_NOT_100');
  for (const x of p.extras ?? []) if (!(x.amount >= 0)) e.push('EXTRA_INVALID');
  for (const v of Object.values(p.undersideExtra ?? {})) if (!(v >= 0)) e.push('UNDERSIDE_EXTRA_INVALID');   // T-149
  // T-130: a whole count ≥ 0; a price, when set, ≥ 0; a count above 0 needs a price
  const sp = sidePanelCount(p);
  if (!(Number.isInteger(sp) && sp >= 0)) e.push('SIDE_PANELS_INVALID');
  if (s.sidePanelPrice != null && !(s.sidePanelPrice >= 0)) e.push('SIDE_PANEL_PRICE_INVALID');
  else if (sp > 0 && s.sidePanelPrice == null) e.push('SIDE_PANEL_PRICE_MISSING');
  const d = p.discount;
  if (d && (!(d.value >= 0) || (d.kind === 'percent' && d.value > 100))) e.push('DISCOUNT_INVALID');
  if (p.mode === 'oneNumber' && !(p.oneNumber !== undefined && p.oneNumber >= 0)) e.push('ONE_NUMBER_MISSING');
  return e;
}

/** Defaults copied into the job, then the job's own overrides (D-89 §2 "copied into the project"). */
export const projectSettings = (s: PricingSettings, p: ProjectQuote): PricingSettings => ({ ...s, ...(p.override ?? {}) });

export function computeQuote(defaults: PricingSettings, fronts: QuotedFront[], project: ProjectQuote = {}, covers: readonly CoverQuote[] = []): QuoteResult {
  const s = projectSettings(defaults, project);
  const method = QUOTE_METHODS[s.method];
  if (!method) return { ok: false, errors: ['METHOD_NOT_AVAILABLE'] };
  const errors = [...method.check(s), ...checkSettings(s, project)];
  if (errors.length) return { ok: false, errors };

  const quoted = fronts.filter((f) => f.cls === 'quoted');
  const count = (k: PricedKind) => quoted.filter((f) => f.kind === k).length;
  const doors = count('door'), drawers = count('drawer');

  // T-149: a cover with a depth joins the material line as a panel by area (no per-front fee, not in the counts)
  const coverFronts: QuotedFront[] = covers.filter(coverPriced)
    .map((c) => ({ id: c.key, kind: 'panel', widthMm: c.widthMm, heightMm: c.depthMm!, cls: 'quoted' }));
  const material = method.material([...quoted, ...coverFronts], s);
  const rate = s.materials.find((x) => x.id === s.activeMaterial)?.ratePerArea ?? 0;
  const undersides: UndersideSummary = {
    covers: covers.map((c) => {
      const a = coverPriced(c) ? areaOf({ id: c.key, kind: 'panel', widthMm: c.widthMm, heightMm: c.depthMm!, cls: 'quoted' }, s.areaUnit) : 0;
      return { key: c.key, label: c.label, area: a, amount: coverPriced(c) ? money(shownArea(a) * shownRate(rate, s.areaUnit)) : null };
    }),
    noDepth: covers.filter((c) => !coverPriced(c)).length,
    extras: covers.filter((c) => c.extra).map((c) => {
      const v = project.undersideExtra?.[c.key];
      return { key: c.key, label: c.label, amount: v !== undefined && v >= 0 ? money(v) : null };
    }),
    extraAmount: 0, extraMissing: 0,
  };
  undersides.extraAmount = money(undersides.extras.reduce((a, x) => a + (x.amount ?? 0), 0));
  undersides.extraMissing = undersides.extras.filter((x) => x.amount === null).length;
  const hardware = money(doors * (s.hardware.hingesPerDoor ?? 0) + (doors + drawers) * (s.hardware.handlePerFront ?? 0));
  const delivery = s.delivery.mode === 'flat' ? money(s.delivery.amount) : pct(material.amount, s.delivery.pct);
  let install: number, installDays: number | null = null;
  if (s.install.mode === 'daily') {
    installDays = s.install.days ?? (quoted.length ? Math.ceil(quoted.length / s.install.frontsPerDay) : 0);
    install = money(installDays * s.install.dayRate);
  } else install = money(quoted.length * s.install.rate);

  const base = money(material.amount + hardware + delivery + install);
  const buffer = pct(base, s.bufferPct);
  const profitByPct = pct(base + buffer, s.profitPct);
  const floorApplied = profitByPct < s.minProfit;
  const profitRaw = floorApplied ? money(s.minProfit) : profitByPct;
  const packageRaw = money(base + buffer + profitRaw);
  const extrasList = project.extras ?? [];
  const extras = money(extrasList.reduce((a, x) => a + x.amount, 0));
  const side = sidePanelLine(s, project);
  const warnings: Warning[] = [];
  const oneNumber = project.mode === 'oneNumber';

  let pkg: number, discount = 0, beforeTax: number;
  const lines: CustomerLine[] = [];
  if (oneNumber) {
    // D-91 open default: the one number is the whole job before tax (extras and discount inside it); tax per settings.
    pkg = money(project.oneNumber!);
    beforeTax = pkg;
    lines.push({ kind: 'package', amount: pkg });
  } else {
    pkg = roundTo(packageRaw, s.roundTo);
    // rounding must not take the profit under the floor it was lifted to (or just cleared): round up instead
    if (s.roundTo > 0 && money(pkg - base - buffer) < s.minProfit && profitRaw >= s.minProfit) {
      pkg = Math.ceil(exact(packageRaw / s.roundTo)) * s.roundTo;
    }
    const d = project.discount;
    if (d) discount = d.kind === 'amount' ? money(d.value) : pct(pkg, d.value);
    if (discount > pkg) { discount = pkg; warnings.push('discountOverPackage'); }
    beforeTax = money(pkg - discount + extras + side.amount + undersides.extraAmount);
    lines.push({ kind: 'package', amount: pkg });
    if (side.count > 0) lines.push({ kind: 'sidePanels', ...side });
    for (const x of undersides.extras) if (x.amount !== null) lines.push({ kind: 'undersideExtra', key: x.key, label: x.label, amount: x.amount });
    for (const x of extrasList) lines.push({ kind: 'extra', label: x.label, amount: money(x.amount) });
    if (discount > 0) lines.push({ kind: 'discount', amount: -discount });
  }
  // profit left for the carpenter on the package (extras are lump sums outside buffer and profit)
  // T-130: in one-number mode the side panels are inside the number, as the extras
  const profit = money(pkg - base - buffer - (oneNumber ? extras + side.amount + undersides.extraAmount : 0));
  const profitAfterDiscount = money(profit - discount);
  if (profitAfterDiscount < s.minProfit) warnings.push('belowMinProfit');
  if (profitAfterDiscount + buffer < 0) warnings.push('belowCost');

  const { tax, total, payments } = taxAndPayments(beforeTax, s.tax, s.payments);

  return {
    ok: true,
    internal: {
      method: s.method, areaUnit: s.areaUnit, area: material.area,
      fronts: { quoted: quoted.length, doors, drawers, panels: count('panel'), plinths: count('plinth'),
        paintOnly: fronts.filter((f) => f.cls === 'paintOnly').length },
      material, hardware, delivery, install, installDays, base, buffer, profitByPct, floorApplied,
      rounding: oneNumber ? 0 : money(pkg - packageRaw), profit, package: pkg, discount, profitAfterDiscount, extras, sidePanels: side, undersides, warnings,
    },
    customer: { mode: oneNumber ? 'oneNumber' : 'detailed', lines, beforeTax,
      tax: { label: s.tax.label, ratePct: s.tax.ratePct, mode: s.tax.mode, amount: tax }, total, payments,
      allowancePct: s.allowancePct },
  };
}

/** Tax by mode (add / included / none) and the payment schedule as % of the total; the last payment takes the cents. */
export function taxAndPayments(beforeTax: number, t: TaxRule, ms: Milestone[]): { tax: number; total: number; payments: CustomerView['payments'] } {
  let tax = 0, total: number;
  const rate = t.ratePct ?? 0;   // T-019 r5: a rate not set yet counts as 0
  if (t.mode === 'add') { tax = pct(beforeTax, rate); total = money(beforeTax + tax); }
  else if (t.mode === 'included') { tax = money(beforeTax - beforeTax / (1 + rate / 100)); total = beforeTax; }
  else total = beforeTax;
  const payments = ms.map((m) => ({ label: m.label, pct: m.pct, amount: pct(total, m.pct) }));
  const last = payments[payments.length - 1];
  if (last) last.amount = money(total - payments.slice(0, -1).reduce((a, m) => a + m.amount, 0));   // cents add up exactly
  return { tax, total, payments };
}

/** D-112 / D-90: the estimate still binds when the final total is at most `allowancePct` above it. */
export const withinAllowance = (estimate: number, final: number, allowancePct: number): boolean =>
  final <= money(estimate * (1 + allowancePct / 100));
