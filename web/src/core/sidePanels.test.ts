// T-130: the ready "side panels not in the pictures" line (count × price per side panel). Synthetic numbers only.
import { describe, expect, it } from 'vitest';
import { computeQuote, sidePanelLine, type PricingSettings, type QuotedFront, type QuoteResult } from './pricing';
import { calcQuote, emptySettings, oneNumberCheck, openedQuote, type JobQuote, type QuoteSettings } from './quoteFlow';
import { withDefaults } from './quoteStore';

// the pricing.test.ts worked example: package 5220, extras 700, VAT 18 % added
const S: PricingSettings = {
  method: 'area', areaUnit: 'm2',
  materials: [{ id: 'm1', name: 'Slot 1', ratePerArea: 500 }], activeMaterial: 'm1', perFrontFee: 50,
  delivery: { mode: 'percentOfMaterial', pct: 10 }, install: { mode: 'daily', dayRate: 1000, frontsPerDay: 6 },
  hardware: { hingesPerDoor: 40, handlePerFront: 20 }, bufferPct: 10, profitPct: 25, minProfit: 1000,
  tax: { label: 'VAT', ratePct: 18, mode: 'add' },
  payments: [{ label: 'a', pct: 30 }, { label: 'b', pct: 40 }, { label: 'c', pct: 30 }], allowancePct: 5, roundTo: 10,
};
const fr = (id: string, kind: QuotedFront['kind'], w: number, h: number): QuotedFront => ({ id, kind, widthMm: w, heightMm: h, cls: 'quoted' });
const FRONTS: QuotedFront[] = [
  fr('D1', 'door', 600, 700), fr('D2', 'door', 600, 700), fr('D3', 'door', 600, 700), fr('D4', 'door', 600, 700),
  fr('W1', 'drawer', 600, 200), fr('W2', 'drawer', 600, 200), fr('P', 'plinth', 2400, 100),
];
const EXTRAS = [{ label: 'crown molding', amount: 700 }];
const ok = (r: QuoteResult) => { if (!r.ok) throw new Error(r.errors.join(',')); return r; };
const errs = (r: QuoteResult) => (r.ok ? [] : r.errors);

describe('T-130 side panels line – maths', () => {
  it('count × price, to the cent; a price not set counts 0; no count = 0', () => {
    expect(sidePanelLine({ sidePanelPrice: 180.5 }, { sidePanels: 3 })).toEqual({ count: 3, each: 180.5, amount: 541.5 });
    expect(sidePanelLine({ sidePanelPrice: 0.1 }, { sidePanels: 3 })).toEqual({ count: 3, each: 0.1, amount: 0.3 });
    expect(sidePanelLine({}, {})).toEqual({ count: 0, each: 0, amount: 0 });
    expect(sidePanelLine({ sidePanelPrice: null }, { sidePanels: 0 })).toEqual({ count: 0, each: 0, amount: 0 });
  });

  it('count 0 (or missing): the quote is exactly as before, no customer line', () => {
    const before = ok(computeQuote(S, FRONTS, { extras: EXTRAS }));
    for (const p of [{ sidePanels: 0 }, {}]) {
      const r = ok(computeQuote({ ...S, sidePanelPrice: 250 }, FRONTS, { extras: EXTRAS, ...p }));
      expect(r.customer).toEqual(before.customer);
      expect(r.internal.sidePanels).toEqual({ count: 0, each: 250, amount: 0 });
    }
    expect(before.customer.lines.some((l) => l.kind === 'sidePanels')).toBe(false);
  });

  it('count > 0: its own customer line after the package, a lump sum in the total (no buffer, profit or discount on it)', () => {
    const r = ok(computeQuote({ ...S, sidePanelPrice: 250 }, FRONTS, { extras: EXTRAS, sidePanels: 2, discount: { kind: 'percent', value: 10 } }));
    const { internal: i, customer: c } = r;
    expect(i.sidePanels).toEqual({ count: 2, each: 250, amount: 500 });
    expect([i.base, i.buffer, i.package, i.profit]).toEqual([3798, 379.8, 5220, 1042.2]);   // the package does not change
    expect(i.discount).toBe(522);                                                             // 10 % of the package only
    expect(c.lines).toEqual([
      { kind: 'package', amount: 5220 }, { kind: 'sidePanels', count: 2, each: 250, amount: 500 },
      { kind: 'extra', label: 'crown molding', amount: 700 }, { kind: 'discount', amount: -522 },
    ]);
    expect(c.beforeTax).toBe(5220 - 522 + 700 + 500);
    expect(c.tax.amount).toBe(1061.64);
    expect(c.total).toBe(6959.64);
    expect(c.payments.reduce((a, p) => a + p.amount, 0)).toBeCloseTo(c.total, 9);
  });

  it('the job can change the price per side panel (override), the settings stay', () => {
    const r = ok(computeQuote({ ...S, sidePanelPrice: 250 }, FRONTS, { sidePanels: 1, override: { sidePanelPrice: 300 } }));
    expect(r.internal.sidePanels.amount).toBe(300);
  });

  it('refused: a count that is not a whole number ≥ 0, a negative price, a count without a price', () => {
    expect(errs(computeQuote({ ...S, sidePanelPrice: 250 }, FRONTS, { sidePanels: 1.5 }))).toContain('SIDE_PANELS_INVALID');
    expect(errs(computeQuote({ ...S, sidePanelPrice: 250 }, FRONTS, { sidePanels: -1 }))).toContain('SIDE_PANELS_INVALID');
    expect(errs(computeQuote({ ...S, sidePanelPrice: -5 }, FRONTS, { sidePanels: 1 }))).toContain('SIDE_PANEL_PRICE_INVALID');
    expect(errs(computeQuote(S, FRONTS, { sidePanels: 2 }))).toEqual(['SIDE_PANEL_PRICE_MISSING']);
    expect(errs(computeQuote({ ...S, sidePanelPrice: null }, FRONTS, { sidePanels: 2 }))).toEqual(['SIDE_PANEL_PRICE_MISSING']);
    // the setting is skippable: not set and no count is fine
    expect(computeQuote(S, FRONTS, { sidePanels: 0 }).ok).toBe(true);
  });

  it('one-number mode: inside the number, counted with the extras in the check', () => {
    const p = { mode: 'oneNumber' as const, oneNumber: 6000, extras: EXTRAS, sidePanels: 2 };
    const one = ok(computeQuote({ ...S, sidePanelPrice: 250 }, FRONTS, p));
    expect(one.customer.lines).toEqual([{ kind: 'package', amount: 6000 }]);
    expect(one.customer.beforeTax).toBe(6000);
    expect(one.internal.profit).toBe(6000 - 3798 - 379.8 - 700 - 500);
    const chk = oneNumberCheck(one, computeQuote({ ...S, sidePanelPrice: 250 }, FRONTS, { ...p, mode: 'detailed' }), S.minProfit)!;
    expect([chk.extras, chk.costAndExtras]).toEqual([1200, 3798 + 1200]);
  });
});

describe('T-130 side panels – settings and the saved job', () => {
  const TEXTS = { taxLabel: 'VAT', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: [] };

  it('new settings have no side panel price (skippable); settings saved before T-130 load without one', () => {
    expect(emptySettings(TEXTS).sidePanelPrice).toBeUndefined();
    const { sidePanelPrice: _x, ...old } = { ...emptySettings(TEXTS), sidePanelPrice: 1 };
    expect(withDefaults(old, TEXTS).sidePanelPrice).toBeUndefined();
    expect(withDefaults({ ...old, sidePanelPrice: 120 }, TEXTS).sidePanelPrice).toBe(120);
  });

  it('a job saved before T-130 opens with count 0 and prices as before; the count is kept through save and load', () => {
    const s: QuoteSettings = { ...emptySettings(TEXTS), ...S, sidePanelPrice: 250 };
    const job = [{ ...FRONTS[0]!, photo: 'p1' }];
    const oldJob = JSON.parse(JSON.stringify({ scales: {}, calc: { extras: EXTRAS }, simple: { lines: [] }, measures: {} })) as JobQuote;
    const opened = openedQuote(oldJob, 'IL');
    expect(opened.calc.sidePanels).toBeUndefined();
    const r = ok(calcQuote(s, job as never, opened));
    expect(r.internal.sidePanels.count).toBe(0);
    expect(r.customer.lines.some((l) => l.kind === 'sidePanels')).toBe(false);

    const withSide: JobQuote = { ...opened, calc: { ...opened.calc, sidePanels: 3 } };
    const reloaded = openedQuote(JSON.parse(JSON.stringify(withSide)) as JobQuote, 'IL');
    expect(reloaded.calc.sidePanels).toBe(3);
    const r2 = ok(calcQuote(s, job as never, reloaded));
    expect(r2.internal.sidePanels).toEqual({ count: 3, each: 250, amount: 750 });
    expect(r2.customer.beforeTax).toBe(money2(r.customer.beforeTax + 750));
  });
});

const money2 = (x: number) => Math.round(x * 100) / 100;
