import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import {
  computeQuote, defaultClass, frontsFromMap, paintedNotPricedCount, money, worktopTrimmedCount, worktopTrimmedFronts, WORKTOP_NAMES_MAX, QUOTE_METHODS, withinAllowance,
  type PricingSettings, type QuotedFront, type QuoteResult,
} from './pricing';
import { quoteClass } from './classes';

// Synthetic numbers only (no real price list). Worked example, by hand:
//   area: 4 doors 600×700 (0.42 m²) + 2 drawers 600×200 (0.12) + plinth 2400×100 (0.24) = 2.16 m²
//   material = 2.16 × 500 = 1080 + per-front fee 6 doors/drawers × 50 = 300 → 1380
//   hardware = 4 doors × 40 hinges + 6 × 20 handles = 280
//   delivery = 10 % of the whole material line 1380 = 138 (D-114.2)
//   install  = ceil(7 fronts / 6 per day) = 2 days × 1000 = 2000
//   base 3798 · buffer 10 % = 379.8 · profit 25 % × 4177.8 = 1044.45 · package 5222.25 → 5220 (D-114.3)
const S: PricingSettings = {
  method: 'area',
  areaUnit: 'm2',
  materials: [{ id: 'm1', name: 'Slot 1', ratePerArea: 500 }, { id: 'm2', name: 'Slot 2', ratePerArea: 800 }],
  activeMaterial: 'm1',
  perFrontFee: 50,
  delivery: { mode: 'percentOfMaterial', pct: 10 },
  install: { mode: 'daily', dayRate: 1000, frontsPerDay: 6 },
  hardware: { hingesPerDoor: 40, handlePerFront: 20 },
  bufferPct: 10,
  profitPct: 25,
  minProfit: 1000,
  tax: { label: 'VAT', ratePct: 18, mode: 'add' },
  payments: [{ label: 'deposit', pct: 30 }, { label: 'delivery', pct: 40 }, { label: 'completion', pct: 30 }],
  allowancePct: 5,
  roundTo: 10,
};

const fr = (id: string, kind: QuotedFront['kind'], w: number, h: number, cls: QuotedFront['cls'] = 'quoted'): QuotedFront =>
  ({ id, kind, widthMm: w, heightMm: h, cls });
const FRONTS: QuotedFront[] = [
  fr('D1', 'door', 600, 700), fr('D2', 'door', 600, 700), fr('D3', 'door', 600, 700), fr('D4', 'door', 600, 700),
  fr('W1', 'drawer', 600, 200), fr('W2', 'drawer', 600, 200), fr('P', 'plinth', 2400, 100),
  fr('X', 'door', 600, 700, 'paintOnly'), fr('K', 'door', 600, 700, 'notReplaced'), fr('A', 'door', 600, 900, 'notFront'),
];
const EXTRAS = [{ label: 'crown molding', amount: 700 }];

function ok(r: QuoteResult) {
  if (!r.ok) throw new Error(r.errors.join(','));
  return r;
}

describe('computeQuote – detailed (D-89 §2.3, D-114)', () => {
  it('worked example: breakdown, package rounded to 10, tax added, schedule adds up', () => {
    const { internal: i, customer: c } = ok(computeQuote(S, FRONTS, { extras: EXTRAS }));
    expect(i.area).toBeCloseTo(2.16, 9);
    expect(i.fronts).toEqual({ quoted: 7, doors: 4, drawers: 2, panels: 0, plinths: 1, paintOnly: 1 });
    expect(i.material).toMatchObject({ byArea: 1080, feeFronts: 6, fees: 300, amount: 1380 });
    expect([i.hardware, i.delivery, i.installDays, i.install]).toEqual([280, 138, 2, 2000]);
    expect([i.base, i.buffer, i.profitByPct, i.floorApplied]).toEqual([3798, 379.8, 1044.45, false]);
    expect([i.package, i.rounding, i.profit]).toEqual([5220, -2.25, 1042.2]);
    expect(i.warnings).toEqual([]);
    expect(c.lines).toEqual([{ kind: 'package', amount: 5220 }, { kind: 'extra', label: 'crown molding', amount: 700 }]);
    expect(c.beforeTax).toBe(5920);
    expect(c.tax).toEqual({ label: 'VAT', ratePct: 18, mode: 'add', amount: 1065.6 });
    expect(c.total).toBe(6985.6);
    expect(c.payments.map((p) => p.amount)).toEqual([2095.68, 2794.24, 2095.68]);
    expect(c.payments.reduce((a, p) => a + p.amount, 0)).toBeCloseTo(c.total, 9);
    expect(c.allowancePct).toBe(5);
  });

  it('customer view has no internal figures', () => {
    const { customer } = ok(computeQuote(S, FRONTS, { extras: EXTRAS }));
    const keys = JSON.stringify(customer);
    for (const k of ['buffer', 'profit', 'base', 'material', 'hardware', 'install', 'delivery']) expect(keys).not.toContain(`"${k}":`);
    for (const v of [3798, 379.8, 1042.2, 1380, 280, 138, 2000]) expect(keys).not.toContain(`:${v},`);
  });

  it('D-114.2: delivery % is taken on the material line including the per-front fee', () => {
    const { internal: i } = ok(computeQuote(S, FRONTS));
    expect(i.delivery).toBe(138);              // not 108 (= 10 % of 1080 by area only)
    const noFee = ok(computeQuote(S, FRONTS, { override: { perFrontFee: null } })).internal;
    expect([noFee.material.amount, noFee.material.feeFronts, noFee.delivery]).toEqual([1080, 0, 108]);
  });

  it('D-114.3: the package is rounded to the nearest 10 (unit is a setting)', () => {
    expect(ok(computeQuote(S, FRONTS)).internal.package).toBe(5220);   // 5222.25
    const up = ok(computeQuote(S, FRONTS, { override: { delivery: { mode: 'flat', amount: 141 } } })).internal;
    // base 3801 · buffer 380.1 · profit 1045.28 → 5226.38 → 5230
    expect([up.base, up.package]).toEqual([3801, 5230]);
    expect(ok(computeQuote(S, FRONTS, { override: { roundTo: 100 } })).internal.package).toBe(5200);
  });

  it('D-114.1: a percent discount applies to the package only, not to the extras', () => {
    const { internal: i, customer: c } = ok(computeQuote(S, FRONTS, { extras: EXTRAS, discount: { kind: 'percent', value: 10 } }));
    expect(i.discount).toBe(522);                // 10 % of 5220, the 700 extra untouched
    expect(c.lines).toContainEqual({ kind: 'discount', amount: -522 });
    expect(c.beforeTax).toBe(5220 - 522 + 700);
  });

  it('no discount line when the discount is 0', () => {
    const { customer: c } = ok(computeQuote(S, FRONTS, { discount: { kind: 'amount', value: 0 } }));
    expect(c.lines.map((l) => l.kind)).toEqual(['package']);
  });

  it('D-114.4: a discount below the profit floor is allowed with a carpenter-only warning', () => {
    const r = ok(computeQuote(S, FRONTS, { extras: EXTRAS, discount: { kind: 'percent', value: 10 } }));
    expect(r.internal.profitAfterDiscount).toBe(520.2);   // 1042.2 − 522 < 1000
    expect(r.internal.warnings).toEqual(['belowMinProfit']);
    expect(JSON.stringify(r.customer)).not.toContain('belowMinProfit');
    expect(r.customer.total).toBeGreaterThan(0);
  });

  it('a discount down to below cost warns belowCost too; over the package it is capped', () => {
    const r = ok(computeQuote(S, FRONTS, { discount: { kind: 'amount', value: 1500 } }));
    // profit after discount −457.8, buffer 379.8 → price below base cost
    expect(r.internal.warnings).toEqual(['belowMinProfit', 'belowCost']);
    const big = ok(computeQuote(S, FRONTS, { extras: EXTRAS, discount: { kind: 'amount', value: 99999 } }));
    expect(big.internal.discount).toBe(5220);
    expect(big.internal.warnings).toContain('discountOverPackage');
    expect(big.customer.beforeTax).toBe(700);
  });

  it('minimum profit floor lifts profit on a small kitchen', () => {
    const r = ok(computeQuote(S, FRONTS, { override: { minProfit: 2000 } })).internal;
    expect([r.profitByPct, r.floorApplied]).toEqual([1044.45, true]);
    expect(r.package).toBe(6180);                // 3798 + 379.8 + 2000 = 6177.8 → 6180
    expect(r.profit).toBe(2002.2);
  });

  it('extras are outside buffer and profit', () => {
    const a = ok(computeQuote(S, FRONTS)).internal;
    const b = ok(computeQuote(S, FRONTS, { extras: [{ label: 'x', amount: 10000 }] })).internal;
    expect([b.base, b.buffer, b.profit, b.package]).toEqual([a.base, a.buffer, a.profit, a.package]);
  });

  it('tax modes: add / included / none', () => {
    const inc = ok(computeQuote(S, FRONTS, { extras: EXTRAS, override: { tax: { label: 'VAT', ratePct: 18, mode: 'included' } } })).customer;
    expect([inc.beforeTax, inc.total, inc.tax.amount]).toEqual([5920, 5920, 903.05]);   // 5920 − 5920 / 1.18
    const none = ok(computeQuote(S, FRONTS, { extras: EXTRAS, override: { tax: { label: 'Tax', ratePct: 18, mode: 'none' } } })).customer;
    expect([none.total, none.tax.amount]).toEqual([5920, 0]);
  });

  it('project overrides change only this job (material swap, install per front, given days, hardware reuse)', () => {
    const r = ok(computeQuote(S, FRONTS, { override: {
      activeMaterial: 'm2', install: { mode: 'perFront', rate: 100 }, hardware: { hingesPerDoor: null, handlePerFront: null },
    } })).internal;
    expect([r.material.byArea, r.install, r.installDays, r.hardware]).toEqual([1728, 700, null, 0]);
    const days = ok(computeQuote(S, FRONTS, { override: { install: { mode: 'daily', dayRate: 1000, frontsPerDay: 6, days: 3 } } })).internal;
    expect([days.installDays, days.install]).toEqual([3, 3000]);
  });

  it('area in ft² when the unit is ft²', () => {
    const r = ok(computeQuote(S, FRONTS, { override: { areaUnit: 'ft2' } })).internal;
    expect(r.area).toBeCloseTo(2.16 / 0.09290304, 6);
  });

  it('D-96: only quoted fronts are priced (paint-only, not-replaced, not-a-front are not)', () => {
    const only = ok(computeQuote(S, FRONTS.filter((f) => f.cls === 'quoted'))).internal;
    expect(only.package).toBe(ok(computeQuote(S, FRONTS)).internal.package);
  });

  it('settings errors come back as codes', () => {
    const bad = computeQuote({ ...S, activeMaterial: 'nope', payments: [{ label: 'a', pct: 50 }] }, FRONTS);
    expect(bad).toEqual({ ok: false, errors: ['MATERIAL_MISSING', 'PAYMENTS_COUNT', 'PAYMENTS_NOT_100'] });
    expect(computeQuote(S, FRONTS, { discount: { kind: 'percent', value: 120 } })).toEqual({ ok: false, errors: ['DISCOUNT_INVALID'] });
    expect(computeQuote(S, FRONTS, { mode: 'oneNumber' })).toEqual({ ok: false, errors: ['ONE_NUMBER_MISSING'] });
  });
});

describe('one-number mode (D-91)', () => {
  it('the carpenter\'s number is the whole job before tax; tax per settings; no warning when it covers cost + floor', () => {
    const r = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 7000 }));
    expect(r.customer.mode).toBe('oneNumber');
    expect(r.customer.lines).toEqual([{ kind: 'package', amount: 7000 }]);
    expect([r.customer.beforeTax, r.customer.tax.amount, r.customer.total]).toEqual([7000, 1260, 8260]);
    expect(r.internal.profit).toBe(2822.2);      // 7000 − 3798 − 379.8
    expect(r.internal.warnings).toEqual([]);
  });

  it('below the floor or below cost: warning to the carpenter only, still allowed', () => {
    const low = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 4500 }));
    expect(low.internal.warnings).toEqual(['belowMinProfit']);      // profit 322.2
    const under = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 3500, extras: EXTRAS }));
    expect(under.internal.warnings).toEqual(['belowMinProfit', 'belowCost']);
    expect(under.customer.lines).toEqual([{ kind: 'package', amount: 3500 }]);   // extras are inside the number
    expect(JSON.stringify(under.customer)).not.toContain('below');
  });

  it('the one number is not rounded and ignores the discount', () => {
    const r = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 6123.45, discount: { kind: 'percent', value: 10 } }));
    expect([r.customer.beforeTax, r.internal.discount, r.internal.rounding]).toEqual([6123.45, 0, 0]);
  });
});

describe('methods are pluggable (D-99)', () => {
  it('per unit is not built yet', () => {
    expect(computeQuote({ ...S, method: 'perUnit' }, FRONTS)).toEqual({ ok: false, errors: ['METHOD_NOT_AVAILABLE'] });
  });

  it('a new method plugs in without changing computeQuote', () => {
    QUOTE_METHODS.perUnit = {
      id: 'perUnit',
      check: () => [],
      material: (fs) => ({ amount: fs.length * 100, area: 0, feeFronts: 0, fees: 0, byArea: 0 }),
    };
    try {
      const r = ok(computeQuote({ ...S, method: 'perUnit' }, FRONTS)).internal;
      expect([r.method, r.material.amount, r.delivery]).toEqual(['perUnit', 700, 70]);
    } finally {
      delete QUOTE_METHODS.perUnit;
    }
  });
});

describe('allowance (D-112)', () => {
  it('the estimate binds while the final total stays within 5 %', () => {
    expect(withinAllowance(10000, 10500, 5)).toBe(true);
    expect(withinAllowance(10000, 10500.01, 5)).toBe(false);
    expect(withinAllowance(10000, 9000, 5)).toBe(true);
  });
});

describe('frontsFromMap – scale from one front (D-111) and classes (D-96)', () => {
  // px: D1 300×350, D2 same size as D1 (drawn smaller), W drawer 300×100, G glass, A appliance, N left out
  const MAP: MapSpec = {
    lines: {
      T: [[0, 0], [1000, 0]], M: [[0, 350], [1000, 350]], B: [[0, 450], [1000, 450]], S: [[0, 300], [1000, 300]],
      L: [[0, 0], [0, 1000]], C: [[300, 0], [300, 1000]], R: [[600, 0], [600, 1000]], E: [[500, 0], [500, 1000]],
    },
    fronts: [
      { id: 'D1', type: 'front', kind: 'door', sides: ['T', 'C', 'M', 'L'] },
      { id: 'D2', type: 'front', kind: 'door', sides: ['T', 'E', 'S', 'C'], size_like: 'D1' },
      { id: 'W', type: 'front', kind: 'drawer', sides: ['M', 'C', 'B', 'L'] },
      { id: 'G', type: 'glass', kind: 'door', sides: ['M', 'R', 'B', 'C'] },
      { id: 'A', type: 'appliance', sides: ['T', 'R', 'S', 'E'] },
      { id: 'N', type: 'front', kind: 'door', sides: ['S', 'R', 'B', 'E'], quote: false },
    ],
  };

  it('one known width sets every size; same-size fronts take the other\'s size', () => {
    const r = frontsFromMap(MAP, { frontId: 'D1', widthMm: 600 });
    if (!r.ok) throw new Error(r.errors.join(','));
    expect(r.mmPerPx).toBe(2);
    const by = Object.fromEntries(r.fronts.map((f) => [f.id, f]));
    expect([by.D1!.widthMm, by.D1!.heightMm]).toEqual([600, 700]);
    expect([by.D2!.widthMm, by.D2!.heightMm]).toEqual([600, 700]);
    expect([by.W!.kind, by.W!.widthMm, by.W!.heightMm]).toEqual(['drawer', 600, 200]);
    expect(Object.fromEntries(r.fronts.map((f) => [f.id, f.cls]))).toEqual({
      D1: 'quoted', D2: 'quoted', W: 'quoted', G: 'notReplaced', A: 'notFront', N: 'notReplaced',
    });
  });

  it('a class override (I53) and glass switched to replacement', () => {
    const r = frontsFromMap(MAP, { frontId: 'D1', widthMm: 600 }, (f) => (f.id === 'D2' ? 'paintOnly' : f.type === 'glass' ? 'quoted' : 'notFront'));
    if (!r.ok) throw new Error();
    const g = r.fronts.find((f) => f.id === 'G')!;
    expect([g.cls, g.kind]).toEqual(['quoted', 'door']);
    expect(r.fronts.find((f) => f.id === 'D2')!.cls).toBe('paintOnly');
  });

  it('a classOf override can never quote an appliance or other part (D-119, T-015 QA)', () => {
    const m: MapSpec = { ...MAP, fronts: [...MAP.fronts, { id: 'O', type: 'frame', sides: ['S', 'R', 'B', 'E'] }] };
    const r = frontsFromMap(m, { frontId: 'D1', widthMm: 600 }, () => 'quoted');
    if (!r.ok) throw new Error(r.errors.join(','));
    const cls = Object.fromEntries(r.fronts.map((f) => [f.id, f.cls]));
    expect([cls.A, cls.O]).toEqual(['notFront', 'notFront']);
    expect([cls.D1, cls.G, cls.N]).toEqual(['quoted', 'quoted', 'quoted']);   // real fronts still follow the override
    const q = ok(computeQuote({ ...S, perFrontFee: null, hardware: { hingesPerDoor: null, handlePerFront: null } }, r.fronts));
    expect(q.internal.fronts.quoted).toBe(5);                                 // D1, D2, W, G, N – never A or O
  });

  it('by default the quote counts exactly the editor\'s D-96 classes (quoteClass is classOf); D-119 appliances never', () => {
    const m: MapSpec = {
      ...MAP,
      fronts: [
        ...MAP.fronts.filter((f) => f.id !== 'N' && f.id !== 'A'),
        { id: 'N', type: 'front', kind: 'door', sides: ['S', 'R', 'B', 'E'], quote: false, not_quoted: 'paint_only' },
        { id: 'A', type: 'appliance', sides: ['T', 'R', 'S', 'E'], quote: true },           // old mark: still not quoted
      ],
    };
    expect(defaultClass).toBe(quoteClass);
    const r = frontsFromMap(m, { frontId: 'D1', widthMm: 600 });
    if (!r.ok) throw new Error(r.errors.join(','));
    const cls = Object.fromEntries(r.fronts.map((f) => [f.id, f.cls]));
    expect(cls).toEqual(Object.fromEntries(m.fronts.map((f) => [f.id, quoteClass(f)])));
    expect(cls).toEqual({ D1: 'quoted', D2: 'quoted', W: 'quoted', G: 'notReplaced', N: 'paintOnly', A: 'notFront' });
    const q = ok(computeQuote({ ...S, perFrontFee: null, hardware: { hingesPerDoor: null, handlePerFront: null } }, r.fronts));
    expect(q.internal.area).toBeCloseTo(0.42 * 2 + 0.12, 9);              // D1, D2, W only
    expect([q.internal.fronts.quoted, q.internal.fronts.paintOnly]).toEqual([3, 1]);
  });

  it('the typed width of a "same size as" front sets the scale through the front it copies', () => {
    // D2 is drawn 200 px wide but quoted at D1's 300 px: typing 600 mm on D2 means 2 mm / px
    const r = frontsFromMap(MAP, { frontId: 'D2', widthMm: 600 });
    if (!r.ok) throw new Error(r.errors.join(','));
    expect(r.mmPerPx).toBe(2);
    const d2 = r.fronts.find((f) => f.id === 'D2')!;
    expect([d2.widthMm, d2.heightMm]).toEqual([600, 700]);
  });

  it('bad scale input is refused with a code', () => {
    expect(frontsFromMap(MAP, { frontId: 'ZZ', widthMm: 600 })).toEqual({ ok: false, errors: ['SCALE_FRONT_MISSING'] });
    expect(frontsFromMap(MAP, { frontId: 'D1', widthMm: 0 })).toEqual({ ok: false, errors: ['SCALE_WIDTH_INVALID'] });
  });

  it('map → fronts → quote end to end', () => {
    const r = frontsFromMap(MAP, { frontId: 'D1', widthMm: 600 });
    if (!r.ok) throw new Error();
    const q = ok(computeQuote({ ...S, perFrontFee: null, hardware: { hingesPerDoor: null, handlePerFront: null } }, r.fronts));
    expect(q.internal.area).toBeCloseTo(0.42 * 2 + 0.12, 9);
    expect(q.internal.material.byArea).toBe(480);
  });
});

describe('money rounding: exact half-agora, half up (QA T-014)', () => {
  it('money() rounds decimal halves up, away from zero', () => {
    expect([money(2.385), money(1.005), money(0.015), money(1.115), money(-2.385), money(2.3849), money(-0)]).toEqual(
      [2.39, 1.01, 0.02, 1.12, -2.39, 2.38, 0]);
    expect(money(13.25 * 18 / 100)).toBe(2.39);
  });

  it('VAT added on 13.25 at 18 % is 2.39', () => {
    const c = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 13.25 })).customer;
    expect([c.tax.amount, c.total]).toEqual([2.39, 15.64]);
  });

  it('VAT included: a half-agora tax share rounds up', () => {
    // synthetic 100 % rate so the tax share is exactly half the price: 0.03 → 0.015 → 0.02
    const c = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 0.03, override: { tax: { label: 'T', ratePct: 100, mode: 'included' } } })).customer;
    expect([c.total, c.tax.amount]).toEqual([0.03, 0.02]);
    const v = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 15.64, override: { tax: { label: 'VAT', ratePct: 18, mode: 'included' } } })).customer;
    expect(v.tax.amount).toBe(2.39);             // 15.64 − 13.254… = 2.3857
  });

  it('a percent discount of an exact half agora rounds up', () => {
    const i = ok(computeQuote(S, FRONTS, { override: { roundTo: 0 }, discount: { kind: 'percent', value: 18 } })).internal;
    expect([i.package, i.discount]).toEqual([5222.25, 940.01]);   // 940.005
  });

  it('the payment schedule adds up to the agora on half-agora splits', () => {
    const c = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 13.25, override: {
      tax: { label: 'Tax', ratePct: 0, mode: 'none' }, payments: [{ label: 'a', pct: 50 }, { label: 'b', pct: 50 }],
    } })).customer;
    expect(c.payments.map((p) => p.amount)).toEqual([6.63, 6.62]);
    const t = ok(computeQuote(S, FRONTS, { mode: 'oneNumber', oneNumber: 13.25 })).customer;   // 15.64 at 30/40/30
    expect(t.payments.map((p) => p.amount)).toEqual([4.69, 6.26, 4.69]);
    expect(money(t.payments.reduce((a, p) => a + p.amount, 0))).toBe(t.total);
  });
});

describe('package rounding never drops profit under the floor (QA T-014)', () => {
  it('floor applied: rounds up instead of down', () => {
    const i = ok(computeQuote(S, FRONTS, { override: { minProfit: 1996 } })).internal;
    // 3798 + 379.8 + 1996 = 6173.8 → nearest 6170 would leave 1992.2; rounded up to 6180
    expect([i.floorApplied, i.package, i.profit, i.warnings]).toEqual([true, 6180, 2002.2, []]);
  });

  it('profit by % just over the floor: rounds up too, no false warning', () => {
    const i = ok(computeQuote(S, FRONTS, { override: { minProfit: 1043 } })).internal;
    // profit by % 1044.45 ≥ 1043; 5222.25 → 5220 would leave 1042.2
    expect([i.floorApplied, i.package, i.warnings]).toEqual([false, 5230, []]);
  });

  it('otherwise the nearest 10 still applies', () => {
    expect(ok(computeQuote(S, FRONTS, { override: { minProfit: 1040 } })).internal.package).toBe(5220);
  });
});

describe('T-131 part 1: painted but not priced', () => {
  it('counts the paint-only fronts only, and the price does not change with them', () => {
    expect(paintedNotPricedCount(FRONTS)).toBe(1);
    expect(paintedNotPricedCount([])).toBe(0);
    const more = [...FRONTS, fr('X2', 'drawer', 600, 200, 'paintOnly'), fr('X3', 'panel', 600, 700, 'paintOnly')];
    expect(paintedNotPricedCount(more)).toBe(3);
    const a = ok(computeQuote(S, FRONTS, { extras: EXTRAS }));
    const b = ok(computeQuote(S, more, { extras: EXTRAS }));
    expect(b.internal.package).toBe(a.internal.package);              // never priced
    expect(b.customer.total).toBe(a.customer.total);
    expect(b.internal.fronts.quoted).toBe(a.internal.fronts.quoted);
  });
});

describe('T-145: fronts trimmed under the worktop in the picture (carpenter reminder)', () => {
  const on = (photo: string) => FRONTS.map((f) => ({ ...f, photo }));
  it('N = 0 when no render trimmed anything, no render yet, or an old render without the list', () => {
    expect(worktopTrimmedCount(on('p1'), {})).toBe(0);
    expect(worktopTrimmedCount(on('p1'), { p1: [] })).toBe(0);
    expect(worktopTrimmedCount(on('p1'), { p1: null })).toBe(0);
    expect(worktopTrimmedCount(on('p1'), { p1: undefined })).toBe(0);
    expect(worktopTrimmedCount([], { p1: ['D1'] })).toBe(0);
  });
  it('counts the quoted fronts the latest render of their own photo trimmed', () => {
    expect(worktopTrimmedCount(on('p1'), { p1: ['D1', 'W2'] })).toBe(2);
    expect(worktopTrimmedCount(on('p1'), { p2: ['D1', 'W2'] })).toBe(0);            // another photo's front D1
    expect(worktopTrimmedCount([...on('p1'), ...on('p2')], { p1: ['D1'], p2: ['D1', 'D2'] })).toBe(3);
  });
  it('a front not priced (paint only, not ours, not a front) or gone from the map is not counted', () => {
    expect(worktopTrimmedCount(on('p1'), { p1: ['X', 'K', 'A', 'GONE'] })).toBe(0);
  });
  it('r2: the trimmed fronts themselves (for their names), in the job order; names up to 3, the count alone from 4', () => {
    expect(worktopTrimmedFronts(on('p1'), { p1: ['W2', 'D1', 'X'] }).map((f) => f.id)).toEqual(['D1', 'W2']);
    expect(worktopTrimmedFronts(on('p1'), {})).toEqual([]);
    expect(WORKTOP_NAMES_MAX).toBe(3);
  });
});
