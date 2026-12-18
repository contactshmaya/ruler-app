// T-020 (D-161): US quotes in inches and sq ft. Stored sizes stay mm, rates per m² (unrounded); display rounds to 1/16″
// and to cents; a box writes only on a real edit. Shared cases: schema/rules.cases.json "units" (format also run by the
// engine, server/tests/test_units.py). Synthetic numbers only.
import { describe, expect, it } from 'vitest';
import cases from '../../../schema/rules.cases.json';
import {
  formatInches, formatSize, inchSteps, parseSize, sizeBoxText, sizeText, sizeToSave, syncSizeBox, withFraction, FRACTIONS_16, FRACTIONS_8,
} from './numbers';
import {
  computeQuote, FT2_PER_M2, migrateRates, money, rateBoxText, rateFrom, rateIn, rateToSave, shownArea, shownRate, type PricingSettings, type QuotedFront,
} from './pricing';
import {
  areaUnitOf, calcQuote, emptyJobQuote, emptySettings, jobFronts, openedQuote, orderSheetAsk, outOfOrderRange, photoSizes, quoteIsSigned,
  quoteUnits, settingsForCountry, signSnapshot, variance, withQuoteUnits, type JobFront, type JobQuote, type OrderSheetAsk, type PhotoMap,
} from './quoteFlow';
import { createCloudClient } from './cloud';
import { localeFor } from './locale';
import type { MapSpec } from './schema';

const U = cases.units;
const plain = (s: string) => s.replace(/[\u2066-\u2069]/g, '');

describe('inch text (shared cases)', () => {
  it('formats stored mm to the nearest 1/16 (and 1/8), reduced, one no-break unit per size', () => {
    for (const c of U.format) expect(formatInches(c.mm, 'en', c.step), `${c.mm} /${c.step}`).toBe(c.text);
    for (const c of U.format) expect(formatInches(c.mm, 'he', c.step), `he ${c.mm}`).toBe(c.text);   // same digits in Hebrew
  });
  it('the design note examples: 600 → 23 5/8″, 797 → 31 3/8″, 794 → 31 1/4″; never 10/16', () => {
    expect(formatInches(600, 'en')).toBe('23 5/8″');
    expect(formatInches(797, 'en')).toBe('31 3/8″');
    expect(formatInches(794, 'en')).toBe('31 1/4″');
    for (let n = 1; n < 16 * 40; n++) expect(formatInches((n / 16) * 25.4, 'en')).not.toMatch(/\b(2|4|6|8|10|12|14)\/16|\b(2|4|6)\/8|\b2\/4/);
  });
  it('size pair: width first, each size (with its fraction and ″) isolated, in both languages; mm unchanged', () => {
    for (const lang of ['en', 'he']) {
      // r2 (owner-eye 3): no-break spaces around × keep an inch pair on one line (no hanging ×)
      expect(sizeText(600, 717, lang, true, 'in')).toBe('≈\u00a0\u206623\u00a05/8″\u2069\u00a0×\u00a0\u206628\u00a01/4″\u2069');
    }
    expect(sizeText(600, 717, 'he', true)).toBe('≈ \u2066600\u2069 × \u2066717\u2069');                     // IL: as before
    expect(plain(sizeText(600, 717, 'en', false, 'mm'))).toBe('600 × 717');
    expect(formatSize(600, 'mm', 'en')).toBe('600');
    expect(formatSize(600, 'in', 'en')).toBe('23 5/8″');
  });
});

describe('typed sizes', () => {
  it('parses every accepted form (shared cases)', () => {
    for (const c of U.parse) {
      const r = parseSize(c.text, 'in');
      if (c.mm === false) expect(r.ok, c.text).toBe(false);
      else expect(r.ok && r.mm, c.text).toBe(c.mm);
    }
  });
  it('typed inches are stored to 0.01 mm and read back as typed (every 1/16 up to 120″)', () => {
    for (let n = 1; n <= 16 * 120; n++) {
      const inches = n / 16;
      const w = Math.floor(inches), f = n % 16;
      const typed = f ? `${w ? `${w} ` : ''}${f / gcd(f, 16)}/${16 / gcd(f, 16)}` : String(w);
      const r = parseSize(typed, 'in');
      expect(r.ok, typed).toBe(true);
      const mm = (r as { mm: number }).mm;
      expect(Math.round(mm * 100) / 100).toBe(mm);                                        // 0.01 mm
      expect(inchSteps(mm)).toBe(n);
      expect(sizeBoxText(mm, 'in'), typed).toBe(typed);                                   // shows what was typed
      expect(parseSize(sizeBoxText(mm, 'in'), 'in')).toEqual({ ok: true, mm, metric: false });   // and stays
    }
  });
  it('23 5/8″ → 600.08 mm → 23 5/8″; a stored 600 mm shows 23 5/8″ and is NOT rewritten (no drift)', () => {
    expect(parseSize('23 5/8', 'in')).toEqual({ ok: true, mm: 600.08, metric: false });
    expect(formatInches(600.08, 'en')).toBe('23 5/8″');
    expect(sizeBoxText(600, 'in')).toBe('23 5/8');
    // the box opened over a stored 600 and left, or the same value typed again: nothing is written
    expect(sizeToSave(600, sizeBoxText(600, 'in'), 'in')).toEqual({ write: false, invalid: false });
    expect(sizeToSave(600, '23-5/8', 'in')).toEqual({ write: false, invalid: false });
    expect(sizeToSave(600, '23.625', 'in')).toEqual({ write: false, invalid: false });
    // a real edit writes
    expect(sizeToSave(600, '23 3/4', 'in')).toEqual({ write: true, mm: 603.25 });
    expect(sizeToSave(undefined, '23 5/8', 'in')).toEqual({ write: true, mm: 600.08 });
    expect(sizeToSave(600, '', 'in')).toEqual({ write: true, mm: null });                 // cleared
    expect(sizeToSave(undefined, '', 'in')).toEqual({ write: false, invalid: false });
    expect(sizeToSave(600, '23 5/', 'in')).toEqual({ write: false, invalid: true });       // typing: not a size yet
    // a metric value with its unit is exact: 600mm over 600.08 writes 600
    expect(sizeToSave(600.08, '600mm', 'in')).toEqual({ write: true, mm: 600 });
    expect(sizeToSave(600, '600 mm', 'in')).toEqual({ write: false, invalid: false });
  });
  it('round trip of stored mm values through the box never changes the stored value', () => {
    for (let mm = 50; mm <= 2500; mm += 0.37) {
      const v = Math.round(mm * 100) / 100;
      expect(sizeToSave(v, sizeBoxText(v, 'in'), 'in').write, String(v)).toBe(false);
    }
  });
  it('mm boxes (IL) take a plain number, as before', () => {
    expect(parseSize('600', 'mm')).toEqual({ ok: true, mm: 600, metric: true });
    expect(parseSize('23 5/8', 'mm').ok).toBe(false);
    expect(sizeBoxText(600, 'mm')).toBe('600');
  });
  it('fraction chips: whole inches kept, the fraction replaced; 1/8 row and the odd sixteenths', () => {
    expect(withFraction('23', '5/8')).toBe('23 5/8');
    expect(withFraction('23 1/4', '5/8')).toBe('23 5/8');
    expect(withFraction('23-1/4', '3/16')).toBe('23 3/16');
    expect(withFraction('23.5', '1/8')).toBe('23 1/8');
    expect(withFraction('', '5/8')).toBe('5/8');
    expect(withFraction('3/8', '1/2')).toBe('1/2');
    expect(FRACTIONS_8).toEqual(['1/8', '1/4', '3/8', '1/2', '5/8', '3/4', '7/8']);
    expect(FRACTIONS_16.every((f) => Number(f.split('/')[0]) % 2 === 1)).toBe(true);
  });
});

const gcd = (a: number, b: number): number => (b ? gcd(b, a % b) : a);

// ---------------------------------------------------------------- area and price

const S: PricingSettings = {
  method: 'area', areaUnit: 'm2', rateBasis: 'm2', materials: [{ id: 'm1', name: 'Slot 1', ratePerArea: rateFrom(12.5, 'ft2') }], activeMaterial: 'm1',
  perFrontFee: null, delivery: { mode: 'flat', amount: 0 }, install: { mode: 'perFront', rate: 0 }, hardware: { hingesPerDoor: null, handlePerFront: null },
  bufferPct: 0, profitPct: 0, minProfit: 0, tax: { label: 'Sales tax', ratePct: null, mode: 'add' },
  payments: [{ label: 'a', pct: 50 }, { label: 'b', pct: 50 }], allowancePct: 5, roundTo: 0,
};
const fr = (id: string, w: number, h: number): QuotedFront => ({ id, kind: 'door', widthMm: w, heightMm: h, cls: 'quoted' });
// 2.16 m² (the pricing worked example): 4 × 600×700 + 2 × 600×200 + 2400×100
const FRONTS = [fr('D1', 600, 700), fr('D2', 600, 700), fr('D3', 600, 700), fr('D4', 600, 700), fr('W1', 600, 200), fr('W2', 600, 200), fr('P', 2400, 100)];

describe('size box follows the stored value (r2, Vera 5)', () => {
  it('an outside change replaces the text, also while the text is not a size; what is typed for the value stays', () => {
    expect(syncSizeBox(600, '23 5/', 'in')).toBe('23 5/8');                    // half-typed, then the value changes
    expect(syncSizeBox(762, '23 5/8', 'in')).toBe('30');                       // another value
    expect(syncSizeBox(600, '23 5/8', 'in')).toBe('23 5/8');                   // the text stands for the value
    expect(syncSizeBox(600.08, '23.625', 'in')).toBe('23.625');                // typed in another form: kept
    expect(syncSizeBox(null, 'abc', 'in')).toBe('');
  });
});

describe('sq ft prices (rates stored per m², unrounded)', () => {
  it('$12.50 per sq ft is stored as 134.548880… per m² and shown back as 12.50', () => {
    const r = rateFrom(12.5, 'ft2');
    expect(r).toBeCloseTo(134.54888, 5);
    expect(r).not.toBe(money(r));                                         // unrounded
    expect(money(rateIn(r, 'ft2'))).toBe(12.5);
    expect(rateBoxText(r, 'ft2')).toBe('12.50');
    expect(rateBoxText(500, 'm2')).toBe('500');                            // IL: as typed
  });
  it('the design check: 2.16 m² = 23.25 sq ft; 2.16 × 134.548880 = 290.6256 → $290.63 = 23.25 × 12.50', () => {
    const us = computeQuote({ ...S, areaUnit: 'ft2' }, FRONTS);
    if (!us.ok) throw new Error(us.errors.join());
    expect(us.internal.area).toBeCloseTo(23.25, 2);                        // shown in sq ft
    expect(us.internal.material.byArea).toBe(290.63);
    expect(money(23.25 * 12.5)).toBe(290.63);
    // here both units give the same line (2.16 m² × 134.55 = 290.63); in general the line follows its shown parts (r2)
    const m2 = computeQuote({ ...S, areaUnit: 'm2' }, FRONTS);
    expect(m2.ok && m2.internal.material.byArea).toBe(290.63);
    expect(m2.ok && m2.internal.area).toBeCloseTo(2.16, 9);
  });
  it('a rate box writes only on a real edit (no drift), and per m² unrounded', () => {
    const r = rateFrom(12.5, 'ft2');
    expect(rateToSave(r, '12.50', 'ft2')).toEqual({ write: false });
    expect(rateToSave(r, '12.5', 'ft2')).toEqual({ write: false });
    expect(rateToSave(r, '12.75', 'ft2')).toEqual({ write: true, ratePerM2: 12.75 * FT2_PER_M2 });
    expect(rateToSave(r, 'x', 'ft2')).toEqual({ write: false, error: 'RATE_INVALID' });
    expect(rateToSave(500, '600', 'm2')).toEqual({ write: true, ratePerM2: 600 });
  });
  it('r2 (Vera 6): a comma only as a thousands sign – "12,5" is refused (never read as 125), "1,250.00" is 1250', () => {
    const r = rateFrom(12.5, 'ft2');
    expect(rateToSave(r, '12,5', 'ft2')).toEqual({ write: false, error: 'RATE_COMMA' });
    expect(rateToSave(r, '1,25', 'ft2')).toEqual({ write: false, error: 'RATE_COMMA' });
    expect(rateToSave(r, '1,2500', 'ft2')).toEqual({ write: false, error: 'RATE_COMMA' });
    expect(rateToSave(r, '12,', 'ft2')).toEqual({ write: false, error: 'RATE_COMMA' });
    expect(rateToSave(r, '1,250.00', 'ft2')).toEqual({ write: true, ratePerM2: 1250 * FT2_PER_M2 });
    expect(rateToSave(r, '12,500', 'ft2')).toEqual({ write: true, ratePerM2: 12500 * FT2_PER_M2 });
    expect(rateToSave(r, '1,250,000.5', 'ft2')).toEqual({ write: true, ratePerM2: 1250000.5 * FT2_PER_M2 });
  });
  it('r2 (CTO A): every material line adds up on the page – shown area (2 decimals) × shown rate = shown line, both countries', () => {
    // US: 3 fronts → 25.833… sq ft, shown 25.83; $12.50/sq ft → 25.83 × 12.50 = 322.875 → $322.88 (exact area: $322.92)
    const us = computeQuote({ ...S, areaUnit: 'ft2' }, [fr('a', 600, 720), fr('b', 600, 720), fr('c', 1000, 1536)]);
    if (!us.ok) throw new Error(us.errors.join());
    expect(shownArea(us.internal.area)).toBe(25.83);
    expect(shownRate(rateFrom(12.5, 'ft2'), 'ft2')).toBe(12.5);
    expect(us.internal.material.byArea).toBe(money(25.83 * 12.5));
    expect(us.internal.material.byArea).toBe(322.88);
    // IL: 2.4 m² exactly would not show the rule, so 2.3994 m² → shown 2.40 × 500 ILS = 1,200.00 ILS (before: 1,199.70 ILS)
    const il = computeQuote({ ...S, areaUnit: 'm2', materials: [{ id: 'm1', name: 'A', ratePerArea: 500 }], activeMaterial: 'm1' },
      [fr('a', 1999.5, 1200)]);
    if (!il.ok) throw new Error(il.errors.join());
    expect(shownArea(il.internal.area)).toBe(2.4);
    expect(il.internal.material.byArea).toBe(1200);
    for (const q of [us, il]) {                                                 // a line on the page = its shown parts
      const m = q.internal.material;
      expect(m.byArea).toBe(money(shownArea(q.internal.area) * shownRate(q === us ? rateFrom(12.5, 'ft2') : 500, q.internal.areaUnit)));
      expect(m.amount).toBe(money(m.byArea + m.fees));
    }
  });
  it('migration: a rate saved per ft² converts once; per m² (all IL / test data) stays; running it twice changes nothing', () => {
    const oldFt2 = { areaUnit: 'ft2' as const, materials: [{ id: 'm1', name: 'A', ratePerArea: 12.5 }] };
    const once = migrateRates(oldFt2);
    expect(once.rateBasis).toBe('m2');
    expect(once.materials![0]!.ratePerArea).toBeCloseTo(134.54888, 5);
    expect(migrateRates(once)).toBe(once);                                  // idempotent
    expect(migrateRates(migrateRates(once))).toEqual(once);
    const il = { areaUnit: 'm2' as const, materials: [{ id: 'm1', name: 'A', ratePerArea: 500 }], minProfit: 300 };
    expect(migrateRates(il)).toEqual({ ...il, rateBasis: 'm2' });           // the numbers never change
    expect(migrateRates({})).toEqual({ rateBasis: 'm2' });
    expect(oldFt2.materials[0]!.ratePerArea).toBe(12.5);                    // the saved object is not mutated
  });
  it('new settings are canonical; the shown area unit follows the country; IL settings unchanged', () => {
    const T = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: [] };
    expect(emptySettings(T, 'US')).toMatchObject({ areaUnit: 'ft2', rateBasis: 'm2' });
    expect(emptySettings(T, 'IL')).toMatchObject({ areaUnit: 'm2', rateBasis: 'm2' });
    const il = emptySettings(T, 'IL');
    expect(settingsForCountry(il, 'IL')).toBe(il);
    expect(localeFor('US').units).toBe('in');
    expect(localeFor('IL').units).toBe('mm');
    expect(areaUnitOf('in')).toBe('ft2');
  });
});

// ---------------------------------------------------------------- the quote keeps its units

const H = (y: number) => [[0, y], [1800, y]], V = (x: number) => [[x, 0], [x, 1200]];
// two doors close to a standard width (snapped on a metric quote) – synthetic map, photo px
const MAP = { lines: { T0: H(100), T1: H(800), X0: V(100), X1: V(497), X2: V(894) },
  fronts: [{ id: 'A', type: 'front', kind: 'door', sides: ['T0', 'X1', 'T1', 'X0'] }, { id: 'B', type: 'front', kind: 'door', sides: ['T0', 'X2', 'T1', 'X1'] }] } as unknown as MapSpec;
const PM: PhotoMap = { photo: 'p1', map: MAP, w: 1800, h: 1200 };

describe('a quote keeps the units it was made in', () => {
  it('new quotes are stamped with the account country\'s units; unstamped ones (before T-020, US too) are mm', () => {
    expect(openedQuote(null, 'US')).toMatchObject({ country: 'US', currency: 'USD', units: 'in' });
    expect(openedQuote(null, 'IL')).toMatchObject({ country: 'IL', currency: 'ILS', units: 'mm' });
    expect(quoteUnits(emptyJobQuote())).toBe('mm');                                       // unmarked = IL
    expect(openedQuote(emptyJobQuote(), 'US').units).toBe('mm');                          // an old IL quote after a switch
    // r2 (Vera 2): a US quote made before T-020 has no stamp – it was made in mm and stays mm
    expect(openedQuote({ ...emptyJobQuote(), country: 'US', currency: 'USD' }, 'IL').units).toBe('mm');
    expect(openedQuote({ ...emptyJobQuote(), country: 'US', currency: 'USD' }, 'US').units).toBe('mm');
    expect(quoteUnits({ ...emptyJobQuote(), country: 'US', currency: 'USD' })).toBe('mm');
    expect(quoteUnits({ ...emptyJobQuote(), country: 'US', units: 'in' })).toBe('in');
    expect(openedQuote({ ...emptyJobQuote(), country: 'US', units: 'mm' }, 'US').units).toBe('mm');   // its own stamp wins
  });
  it('the signed copy keeps the units and the area unit', () => {
    const view = { mode: 'detailed' as const, lines: [], beforeTax: 10, tax: { label: 't', ratePct: null, mode: 'add' as const, amount: 0 }, total: 10, payments: [], allowancePct: 5 };
    const sg = signSnapshot('simple', view, null, 23.3, 'C', [], new Date('2026-12-18T10:00:00Z'), 'in');
    expect([sg.units, sg.areaUnit, sg.area]).toEqual(['in', 'ft2', 23.3]);
    expect(signSnapshot('simple', view, null, 2.2, 'C', [], new Date()).units).toBeUndefined();   // as before when not given
  });
  it('no snapping for inch quotes (CTO 12-18): the estimate as measured; IL snapping unchanged', () => {
    const sc = { p1: { frontId: 'A', widthMm: 600 } };
    const mm = jobFronts([PM], sc, 'mm').fronts, inch = jobFronts([PM], sc, 'in').fronts;
    const b = (l: JobFront[]) => l.find((f) => f.id === 'B')!;
    expect(b(inch).snapWidthMm).toBe(b(inch).widthMm);
    expect(b(inch).snapHeightMm).toBe(b(inch).heightMm);
    expect(jobFronts([PM], sc).fronts).toEqual(mm);                                       // default = metric, as before
    expect(b(mm).widthMm).toBe(b(inch).widthMm);                                          // the raw estimate is the same
    expect(photoSizes('p1', MAP, sc.p1, 'in').get('B')).toEqual({ w: b(inch).widthMm, h: b(inch).heightMm });
  });
  it('job screens show the area in the quote\'s unit; a signed m² area (before T-020) compares right in sq ft', () => {
    const T = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: [] };
    const s = { ...emptySettings(T, 'IL'), materials: [{ id: 'm1', name: 'A', ratePerArea: 100 }], activeMaterial: 'm1' };
    const q: JobQuote = { ...emptyJobQuote(), country: 'US', currency: 'USD', units: 'in', scales: { p1: { frontId: 'A', widthMm: 600 } } };
    expect(withQuoteUnits(s, q).areaUnit).toBe('ft2');
    expect(withQuoteUnits(s, { ...q, units: 'mm' })).toBe(s);
    const fronts = jobFronts([PM], q.scales, 'in').fronts;
    const r = calcQuote(s, fronts, { ...q, calc: { override: { areaUnit: 'm2' } } });      // an override never changes the unit
    expect(r.ok && r.internal.areaUnit).toBe('ft2');
    const m2 = fronts.reduce((a, f) => a + (f.widthMm * f.heightMm) / 1e6, 0);
    const signed = { at: '', name: 'C', kind: 'calculated' as const, strokes: [], beforeTax: 1, total: 1, package: 1, area: m2 };
    const v = variance(withQuoteUnits(s, q), fronts, { ...q, signed });
    expect(v!.rows[0]!.est).toBeCloseTo(m2 * FT2_PER_M2, 9);
    expect(v!.rows[0]!.pct).toBeCloseTo(0, 9);
  });
});

describe('settings migration when they load (store)', () => {
  const backend = (saved: unknown) => {
    const writes: unknown[] = [];
    let cur = saved;
    const b = {
      loadSettings: async () => cur, saveSettings: async (s: unknown) => { writes.push(s); cur = s; },
      loadJob: async () => null, saveJob: async () => {}, hasPin: async () => false, setPin: async () => {},
      checkPin: async () => ({ ok: true }), pinWait: async () => 0, clearPin: async () => {}, forgetJobs: async () => {},
    };
    return { b, writes };
  };
  const T = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: [] };
  it('old per-ft² rates load per m² (in memory, no write on load); the next save stores the canonical form; loading again is the same', async () => {
    const { createQuoteStore } = await import('./quoteStore');
    const old = { ...emptySettings(T, 'US'), areaUnit: 'ft2', rateBasis: undefined, materials: [{ id: 'm1', name: 'A', ratePerArea: 12.5 }], activeMaterial: 'm1' };
    const { b, writes } = backend(old);
    const st = createQuoteStore({ client: {} as never, backend: b as never, country: () => 'US' });
    const s1 = await st.getState().loadSettings(T);
    expect(s1.materials[0]!.ratePerArea).toBeCloseTo(134.54888, 5);
    expect(s1.rateBasis).toBe('m2');
    expect(writes).toEqual([]);                                                   // nothing written by loading
    await st.getState().saveSettings({ ...s1, business: 'Synthetic' });
    expect((writes[0] as { rateBasis: string; materials: { ratePerArea: number }[] }).materials[0]!.ratePerArea).toBeCloseTo(134.54888, 5);
    const s2 = await st.getState().loadSettings(T);                               // idempotent: no second conversion
    expect(s2.materials[0]!.ratePerArea).toBe(s1.materials[0]!.ratePerArea);
  });
  it('IL settings (per m²) load with the same numbers', async () => {
    const { createQuoteStore } = await import('./quoteStore');
    const il = { ...emptySettings(T, 'IL'), rateBasis: undefined, materials: [{ id: 'm1', name: 'A', ratePerArea: 500 }], activeMaterial: 'm1' };
    const { b, writes } = backend(il);
    const st = createQuoteStore({ client: {} as never, backend: b as never, country: () => 'IL' });
    const s = await st.getState().loadSettings(T);
    expect(s.materials).toEqual(il.materials);
    expect(s.areaUnit).toBe('m2');
    expect(writes).toEqual([]);
  });
});

// ---------------------------------------------------------------- the ordering sheet request (T-020 r2/r3)

describe('ordering sheet request (orderSheetAsk, elevationMmPdf)', () => {
  const client = createCloudClient({ http: (async () => { throw new Error('no network in tests'); }) as never, root: '/cloud/api/v1',
    token: async () => 't', lang: () => 'en' });
  const signed = { at: '2026-12-18T10:00:00Z', name: 'C', kind: 'calculated' as const, strokes: [], beforeTax: 1, total: 1, package: 1, area: 1 };
  const base: JobQuote = { ...emptyJobQuote(), country: 'US', units: 'in', scales: { p1: { frontId: 'A', widthMm: 600.08 } },
    measures: { 'p1/A': { w: 600.08, h: 762 }, 'p1/B': { w: 603.25 }, 'p2/C': { w: 500, h: 700 } } };
  it('the request: scale, the quote\'s units stamp, typed sizes of that photo only (both sides typed), the real signed state', () => {
    const r = orderSheetAsk({ ...base, signed }, 'p1');
    expect(r).toEqual({ ok: true, ask: { final_quote_signed: true, scale: { front_id: 'A', width_mm: 600.08 }, units: 'in',
      measures: { A: { w_mm: 600.08, h_mm: 762 } } } });
    expect(orderSheetAsk(base, 'p9')).toBeNull();                                         // no scale on that photo
    const { path, body } = client.elevationMmPdf('ph 1', 'he', (r as { ask: OrderSheetAsk }).ask, 'US');
    expect(path).toBe('/cloud/api/v1/photos/ph%201/elevation/pdf-mm');
    expect(JSON.parse(body)).toEqual({ lang: 'he', final_quote_signed: true, scale: { front_id: 'A', width_mm: 600.08 }, units: 'in',
      measures: { A: { w_mm: 600.08, h_mm: 762 } }, country: 'US' });
  });
  it('Vera 7: final_quote_signed follows the signing gate – false before signing, never a fixed true', () => {
    const r = orderSheetAsk(base, 'p1');
    expect((r as { ask: OrderSheetAsk }).ask.final_quote_signed).toBe(false);
    expect(quoteIsSigned(base)).toBe(false);
    expect(quoteIsSigned({ ...base, signed })).toBe(true);
    const body = JSON.parse(client.elevationMmPdf('p', 'en', (r as { ask: OrderSheetAsk }).ask).body);
    expect(body.final_quote_signed).toBe(false);
    expect('country' in body).toBe(false);
  });
  it('units from the stamp: no stamp (made before T-020, a US quote too) = mm; an IL account\'s quote stamped in = in', () => {
    const old = { ...base, units: undefined, signed };
    const r = orderSheetAsk(old, 'p1');
    expect((r as { ask: OrderSheetAsk }).ask.units).toBe('mm');
    expect(orderSheetAsk({ ...base, country: 'IL', units: 'in' }, 'p1')!.ok && (orderSheetAsk({ ...base, country: 'IL', units: 'in' }, 'p1') as { ask: OrderSheetAsk }).ask.units).toBe('in');
  });
  it('Vera 8: a typed size outside 100–3000 mm is named and nothing is sent; the scale too', () => {
    const q = { ...base, signed, measures: { ...base.measures, 'p1/B': { w: 603.25, h: 3200 }, 'p1/D': { w: 50, h: 700 } } };
    expect(orderSheetAsk(q, 'p1')).toEqual({ ok: false, error: 'ORDER_SIZE_RANGE', out: ['B', 'D'] });
    expect(outOfOrderRange(q)).toEqual(['p1/B', 'p1/D']);
    expect(orderSheetAsk({ ...base, scales: { p1: { frontId: 'A', widthMm: 3001 } } }, 'p1')).toEqual({ ok: false, error: 'ORDER_SIZE_RANGE', out: ['A'] });
    expect(orderSheetAsk({ ...q, measures: { 'p1/A': { w: 100, h: 3000 } } }, 'p1')!.ok).toBe(true);   // the ends are in
    expect(outOfOrderRange(base)).toEqual([]);                                             // an empty side is not out of range
    expect(orderSheetAsk({ ...base, measures: { 'p1/B': { w: 50.8 } } }, 'p1')).toEqual({ ok: false, error: 'ORDER_SIZE_RANGE', out: ['B'] });   // one side typed
  });
});
