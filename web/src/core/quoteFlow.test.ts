// Quote flow (T-016b): synthetic maps and synthetic numbers only (no real price list).
import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import {
  localizeJobQuote, localizeSettings,
  calcQuote, canSign, copyToIdentical, elevationDrawing, emptyJobQuote, emptySettings, flowSteps, frontLabels, identicalGroups,
  measurerAfter, measurerLock, quoteChrome, MEASURER_KEY, MONEY_STEPS, type QuoteStep,
  jobFronts, kindOf, mapCounts, measuredFronts, oneNumberCheck, pinOk, quoteEntry, quotedArea, signSnapshot, simpleQuote,
  strokesPath, suggestedDays, tileCheck, tileWidth, variance, type JobQuote, type PhotoMap, type QuoteSettings,
} from './quoteFlow';

const TEXTS = { taxLabel: 'VAT', payments: ['deposit', 'delivery', 'end'] as [string, string, string], exclusions: ['worktop', 'plumbing'] };

// px: D1 300×350 and D2 300×350 side by side, W drawer 600×100 under them, K plinth, A appliance, P panel (paint only)
const MAP: MapSpec = {
  lines: {
    T: [[0, 0], [1000, 0]], M: [[0, 350], [1000, 350]], B: [[0, 450], [1000, 450]], F: [[0, 500], [1000, 500]],
    L: [[0, 0], [0, 1000]], C: [[300, 0], [300, 1000]], R: [[600, 0], [600, 1000]], E: [[700, 0], [700, 1000]],
  },
  fronts: [
    { id: 'D2', type: 'front', kind: 'door', sides: ['T', 'R', 'M', 'C'] },
    { id: 'D1', type: 'front', kind: 'door', sides: ['T', 'C', 'M', 'L'] },
    { id: 'W', type: 'front', kind: 'drawer', sides: ['M', 'R', 'B', 'L'] },
    { id: 'K', type: 'plinth', sides: ['B', 'R', 'F', 'L'] },
    { id: 'A', type: 'appliance', sides: ['T', 'E', 'B', 'R'] },
    { id: 'P', type: 'front', kind: 'panel', sides: ['B', 'E', 'F', 'R'], quote: false, not_quoted: 'paint_only' },
  ],
};
const PM: PhotoMap[] = [{ photo: 'p1', map: MAP, w: 1000, h: 1000 }, { photo: 'p2', map: MAP, w: 1000, h: 1000 }];

const S: QuoteSettings = {
  ...emptySettings(TEXTS),
  materials: [{ id: 'm1', name: 'Slot 1', ratePerArea: 1000 }], activeMaterial: 'm1',
  install: { mode: 'daily', dayRate: 1000, frontsPerDay: 10 }, bufferPct: 10, profitPct: 25, minProfit: 500,
};

describe('settings and the job quote', () => {
  it('a new carpenter has no money at all; decided defaults only; payments add up to 100', () => {
    const s = emptySettings(TEXTS);
    expect(s.materials).toEqual([]);
    expect([s.profitPct, s.minProfit, s.perFrontFee, s.hardware.hingesPerDoor]).toEqual([0, 0, null, null]);
    expect(s.bufferPct).toBe(10);                                 // D-150: safety buffer default 10 %
    expect([s.allowancePct, s.roundTo, s.method]).toEqual([5, 10, 'area']);
    expect(s.payments.reduce((a, m) => a + m.pct, 0)).toBe(100);
    expect([s.defaultKind, s.gate, s.exclusions]).toEqual(['calculated', 'pin', ['worktop', 'plumbing']]);
  });

  it('simple vs calculated: the settings default, switched per job (§11.3-3)', () => {
    const q = emptyJobQuote();
    expect(kindOf(S, q)).toBe('calculated');
    expect(kindOf({ ...S, defaultKind: 'simple' }, q)).toBe('simple');
    expect(kindOf({ ...S, defaultKind: 'simple' }, { ...q, kind: 'calculated' })).toBe('calculated');
  });

  it('where the quote step opens and which sub-steps it shows', () => {
    expect(quoteEntry('simple', 0)).toBe('price');
    expect(quoteEntry('calculated', 0)).toBe('scale');
    expect(quoteEntry('calculated', 1)).toBe('price');
    expect(flowSteps('simple')).toEqual(['price', 'estimate', 'measure', 'openings']);
    expect(flowSteps('calculated')).toEqual(['scale', 'price', 'estimate', 'measure', 'openings']);
  });

  it('measurer mode: neither the price step nor the customer estimate is in the bar, for both kinds (D-131, D-146)', () => {
    expect(flowSteps('simple', true)).toEqual(['measure', 'openings']);         // D-159: the measurer sets openings
    expect(flowSteps('calculated', true)).toEqual(['scale', 'measure', 'openings']);
    expect(flowSteps('calculated', false)).toContain('price');
    expect(flowSteps('calculated', false)).toContain('estimate');
  });

  it('measurer mode: no step that shows money is ever shown, whatever is asked (price links open measuring)', () => {
    const all: QuoteStep[] = ['scale', 'price', 'estimate', 'measure', 'openings', 'elevation'];
    for (const kind of ['simple', 'calculated'] as const) {
      for (const asked of all) {
        const c = quoteChrome(kind, true, asked, true);
        expect(MONEY_STEPS.includes(c.show), `${kind} ${asked}`).toBe(false);
        expect(c.steps.some((s) => MONEY_STEPS.includes(s)), `${kind} ${asked}`).toBe(false);
        expect(c.gear).toBe(false);
        expect(c.quoteStep).toBe('measure');
      }
      expect(quoteChrome(kind, true, 'price', true).show).toBe('measure');
      expect(quoteChrome(kind, true, 'estimate', true).show).toBe('measure');
    }
  });

  it('measurer mode walk: from the measuring step through every tab, the price tab and the gear never come back', () => {
    for (const kind of ['simple', 'calculated'] as const) {
      let m = measurerAfter(false, 'measure');
      expect(m).toBe(true);
      // every tab the measurer can tap (flow tabs + drawing), twice round, in every order the bar offers
      const tabs = [...quoteChrome(kind, m, 'measure', true).steps, 'elevation' as const];
      for (const round of [tabs, [...tabs].reverse(), tabs]) {
        for (const tab of round) {
          m = measurerAfter(m, tab);
          const c = quoteChrome(kind, m, tab, true);
          expect(m, `${kind} ${tab}`).toBe(true);
          expect(c.steps, `${kind} ${tab}`).not.toContain('price');
          expect(c.gear, `${kind} ${tab}`).toBe(false);
          expect(c.quoteStep).toBe('measure');
          expect(c.show).not.toBe('price');
        }
      }
      // a typed link to the price step in measurer mode opens measuring instead
      expect(quoteChrome(kind, true, 'price', true).show).toBe('measure');
    }
    // the carpenter's own view (not measurer mode) keeps price and gear
    const c = quoteChrome('calculated', measurerAfter(false, 'elevation'), 'elevation', true);
    expect([c.steps.includes('price'), c.gear, c.quoteStep, c.show]).toEqual([true, true, 'price', 'elevation']);
  });
});

describe('D-159 gate: Openings only after the customer signed (core, not only the tab)', () => {
  it('before signing the tab is locked and asking for it opens measuring; after signing it opens', () => {
    for (const kind of ['simple', 'calculated'] as const) for (const m of [false, true]) {
      const before = quoteChrome(kind, m, 'openings', false);
      expect(before.show).toBe('measure');
      expect(before.locked).toEqual(['measure', 'openings']);
      const after = quoteChrome(kind, m, 'openings', true);
      expect([after.show, after.locked]).toEqual(['openings', []]);
      expect(quoteChrome(kind, m, 'openings', null).show).toBe('openings');   // still loading: no redirect, nothing shown
    }
  });
});

describe('measurer lock: a device lock per login (D-131, D-146, T-016c)', () => {
  // the device store: one Map shared by every "tab" / reload, like localStorage
  const device = () => {
    const m = new Map<string, string>();
    return { m, kv: { get: (k: string) => m.get(k) ?? null, set: (k: string, v: string) => void m.set(k, v), del: (k: string) => void m.delete(k) } };
  };
  const view = (on: boolean, step: QuoteStep) => quoteChrome('calculated', measurerAfter(on, step), step, true);

  it('leaving to the job list and coming back keeps measurer mode', () => {
    const { kv } = device();
    const tab = measurerLock(kv);
    tab.start('u1');                         // the measuring step opened
    // the job list, another job, back again: nothing but the code or the login's end calls end()
    for (const step of ['scale', 'price', 'estimate', 'elevation'] as QuoteStep[]) {
      expect(tab.isOn('u1')).toBe(true);
      const c = view(tab.isOn('u1'), step);
      expect(c.steps).not.toContain('price');
      expect(c.steps).not.toContain('estimate');
      expect(c.show === 'price' || c.show === 'estimate').toBe(false);
    }
  });

  it('a reload or a new tab re-reads the device store and keeps the lock', () => {
    const { kv, m } = device();
    measurerLock(kv).start('u1');
    expect(m.get(MEASURER_KEY)).toBe('u1');
    const newTab = measurerLock(kv);        // a fresh instance = a reload or another tab
    expect(newTab.isOn('u1')).toBe(true);
    expect(view(newTab.isOn('u1'), 'price').show).toBe('measure');
    expect(view(newTab.isOn('u1'), 'estimate').show).toBe('measure');
  });

  it('the carpenter\'s code ends it (end), on every tab', () => {
    const { kv } = device();
    const a = measurerLock(kv), b = measurerLock(kv);
    a.start('u1');
    a.end();                                 // EndMeasuring calls this only after the code passed
    expect(a.isOn('u1')).toBe(false);
    expect(b.isOn('u1')).toBe(false);
    expect(view(b.isOn('u1'), 'price').show).toBe('price');
  });

  it('logout clears it; a new login starts in carpenter mode; another login\'s lock does not apply', () => {
    const { kv } = device();
    const l = measurerLock(kv);
    l.start('u1');
    l.end();                                 // logout (signOutAndForget) and a new login (Shell) both end it
    expect(l.isOn('u1')).toBe(false);
    l.start('u1');
    expect(l.isOn('u2')).toBe(false);
    expect(l.isOn(null)).toBe(true);         // login not known yet: fail closed
    l.start(null);                           // started before the login was known: applies to any login
    expect(l.isOn('u2')).toBe(true);
  });
});

describe('fronts, labels and counts', () => {
  it('the PDF\'s codes (F17): the engine\'s where given, else the same rules on the photo; appliances get none', () => {
    const l = frontLabels(MAP);
    // T-137: a plinth has no code (''); every other part has one
    expect([...l.values()].every((x) => (x.kind === 'plinth' ? x.code === '' : /^[WBTPG]\d+$/.test(x.code)))).toBe(true);
    expect([...l.values()].some((x) => x.kind === 'plinth')).toBe(true);
    expect(l.get('D1')!.kind).toBe('door');
    expect(l.get('P')).toEqual({ kind: 'panel', code: 'P2' });           // the engine counts the appliance A as P1
    expect(l.has('A')).toBe(false);
    const e = frontLabels(MAP, { D1: 'B7', W: 'B9' });                     // the engine's codes win
    expect([e.get('D1'), e.get('W')]).toEqual([{ kind: 'door', code: 'B7' }, { kind: 'drawer', code: 'B9' }]);
  });

  it('only photos with a scale count; sizes come from the typed width (D-111)', () => {
    const r = jobFronts(PM, { p1: { frontId: 'D1', widthMm: 600 } });
    expect([r.scaled, r.unscaled]).toEqual([['p1'], ['p2']]);
    const d1 = r.fronts.find((f) => f.id === 'D1')!;
    expect([d1.widthMm, d1.heightMm, d1.key, d1.photo]).toEqual([600, 700, 'p1/D1', 'p1']);
    // D1 + D2 (0.42 each) + W 1200×200 (0.24) + plinth 1200×100 (0.12); the paint-only panel and the appliance not
    expect(quotedArea(r.fronts, S)).toBeCloseTo(1.2, 9);
    expect(r.fronts.find((f) => f.id === 'A')!.cls).toBe('notFront');
  });

  it('a bad scale is listed as an error and the photo is not counted', () => {
    const r = jobFronts(PM, { p1: { frontId: 'NOPE', widthMm: 600 } });
    expect(r.scaled).toEqual([]);
    expect(r.errors).toEqual(['SCALE_FRONT_MISSING@p1']);
  });

  it('map counts for the simple quote need no scale (§11.3-4)', () => {
    expect(mapCounts(PM)).toEqual({ quoted: 8, doors: 4, drawers: 2, plinths: 2 });   // T-137 c: the plinth K of each photo
  });
});

describe('floor-tile cross-check (D-111)', () => {
  it('agree within the threshold; disagree → the two sizes; "use the tiles" takes the tile size', () => {
    // D1 is 300 px; a 600 mm tile spans 280 px → D1 by tiles = 643 mm
    const sc = { frontId: 'D1', widthMm: 600, tile: { a: [0, 900] as [number, number], b: [280, 900] as [number, number], mm: 600 } };
    const c = tileCheck(MAP, sc)!;
    expect(c.byTile).toBe(643);
    expect(c.agree).toBe(false);
    expect(tileWidth(sc, MAP).widthMm).toBe(643);
    expect(tileCheck(MAP, { ...sc, tile: { ...sc.tile, b: [300, 900] } })!.agree).toBe(true);
    expect(tileCheck(MAP, { frontId: 'D1', widthMm: 600 })).toBeNull();
  });
});

describe('calculated quote and the one-number check', () => {
  const q: JobQuote = { ...emptyJobQuote(), scales: { p1: { frontId: 'D1', widthMm: 600 } } };
  const fronts = jobFronts(PM, q.scales).fronts;

  it('feeds pricing.ts (D-114) with the job\'s fronts', () => {
    const r = calcQuote(S, fronts, q);
    if (!r.ok) throw new Error(r.errors.join(','));
    // material 1.2 m² × 1000 = 1200; install ceil(4 / 10) = 1 day × 1000; base 2200; buffer 220; profit 605 → package 3030
    expect([r.internal.material.amount, r.internal.install, r.internal.base, r.internal.buffer]).toEqual([1200, 1000, 2200, 220]);
    expect(r.internal.package).toBe(3030);
    expect(suggestedDays(S, 4)).toBe(1);
  });

  it('one number: ok, below the floor, below cost', () => {
    const d = calcQuote(S, fronts, q);
    const check = (n: number) => oneNumberCheck(calcQuote(S, fronts, { ...q, calc: { mode: 'oneNumber', oneNumber: n } }), d, S.minProfit)!;
    expect(check(4000).state).toBe('ok');
    expect(check(4000).detailedBeforeTax).toBe(3030);
    expect(check(2800)).toMatchObject({ state: 'belowFloor', profit: 380, cost: 2420 });
    expect(check(2000)).toMatchObject({ state: 'belowCost', costAndExtras: 2200 });
  });
});

describe('simple quote (D-132)', () => {
  it('lines as typed, discount on the lines, tax and payments; no internal figures', () => {
    const r = simpleQuote(S, { lines: [{ label: 'fronts', amount: 13000 }, { label: 'tray', amount: 600 }, { label: 'cornice', amount: 900 }, { label: '', amount: 0 }] });
    if (!r.ok) throw new Error(r.errors.join(','));
    // the design report's example: 14,500 + 18 % = 17,110; 30 / 40 / 30
    expect([r.view.linesTotal, r.view.beforeTax, r.view.tax.amount, r.view.total]).toEqual([14500, 14500, 2610, 17110]);
    expect(r.view.payments.map((p) => p.amount)).toEqual([5133, 6844, 5133]);
    expect(r.view.lines).toHaveLength(3);
    expect(Object.keys(r.view)).not.toContain('internal');
    const d = simpleQuote(S, { lines: [{ label: 'x', amount: 1000 }], discount: { kind: 'percent', value: 10 }, tax: { label: 'VAT', ratePct: 0, mode: 'none' } });
    if (!d.ok) throw new Error();
    expect([d.view.discount, d.view.total]).toEqual([100, 900]);
    expect(d.view.lines.at(-1)).toEqual({ kind: 'discount', amount: -100 });
  });

  it('bad input comes back as codes', () => {
    expect(simpleQuote(S, { lines: [{ label: 'x', amount: -1 }] })).toEqual({ ok: false, errors: ['EXTRA_INVALID'] });
    expect(simpleQuote({ ...S, payments: [{ label: 'a', pct: 50 }, { label: 'b', pct: 40 }] }, { lines: [] }))
      .toEqual({ ok: false, errors: ['PAYMENTS_NOT_100'] });
  });
});

describe('signing and the measurer sheet', () => {
  const base: JobQuote = { ...emptyJobQuote(), scales: { p1: { frontId: 'D1', widthMm: 600 } } };
  const fronts = jobFronts(PM, base.scales).fronts;
  const est = calcQuote(S, fronts, base);
  if (!est.ok) throw new Error();
  const signed: JobQuote = { ...base, signed: signSnapshot('calculated', est.customer, est, quotedArea(fronts, S), ' Customer ', [[[0, 0], [1, 1]]], new Date('2026-12-16T10:00:00Z')) };

  it('sign only with a name, a drawn signature and the tick', () => {
    expect(canSign('', [[[0, 0], [1, 1]]], true)).toBe(false);
    expect(canSign('A', [[[0, 0]]], true)).toBe(false);
    expect(canSign('A', [[[0, 0], [1, 1]]], false)).toBe(false);
    expect(canSign('A', [[[0, 0], [1, 1]]], true)).toBe(true);
    expect(signed.signed).toMatchObject({ name: 'Customer', kind: 'calculated', beforeTax: 3030, package: 3030, at: '2026-12-16T10:00:00.000Z' });
    expect(strokesPath([[[0, 0], [0.5, 1]]], 100, 50)).toBe('M0 0L50 50');
  });

  it('same-size parts group on one photo; copy fills the others and records the source', () => {
    const g = identicalGroups(fronts);
    expect(g).toEqual([['p1/D1', 'p1/D2']]);                       // F20: in code order
    const r = copyToIdentical({ 'p1/D1': { w: 610, h: 705 } }, fronts, 'p1/D1');
    expect(r.copied).toEqual(['p1/D2']);
    expect(r.measures['p1/D2']).toEqual({ w: 610, h: 705, from: 'D1' });
    expect(copyToIdentical({}, fronts, 'p1/D1').copied).toEqual([]);   // nothing measured yet: nothing to copy
  });

  it('measured sizes replace the estimate; the area change against the signed snapshot, no money (D-146)', () => {
    const ms = { 'p1/D1': { w: 600, h: 700 }, 'p1/D2': { w: 600, h: 700 }, 'p1/W': { w: 1200, h: 200 }, 'p1/K': { w: 1200, h: 100 } };
    expect(measuredFronts(fronts, ms).find((f) => f.id === 'D1')!.widthMm).toBe(600);
    const same = variance(S, fronts, { ...signed, measures: ms })!;
    expect([same.measured, same.total]).toEqual([4, 4]);
    expect(same.rows.map((r) => [r.id, Math.round(r.pct * 10) / 10])).toEqual([['area', 0]]);
    // more area: still only the area %, no price rows and no within-limit verdict, even on a calculated quote
    const big = { ...ms, 'p1/W': { w: 1200, h: 440 } };
    const v = variance(S, fronts, { ...signed, measures: big })!;
    expect(signed.signed!.kind).toBe('calculated');
    expect(v.rows.map((r) => r.id)).toEqual(['area']);
    expect(v.rows[0]!.pct).toBeCloseTo(24, 6);
    expect('ok' in v).toBe(false);
    expect(variance(S, fronts, base)).toBeNull();
  });

  it('simple quote: area change only, the carpenter decides the price (§11.3-5)', () => {
    const sv = simpleQuote(S, { lines: [{ label: 'x', amount: 1000 }] });
    if (!sv.ok) throw new Error();
    const q: JobQuote = { ...base, kind: 'simple', signed: signSnapshot('simple', sv.view, null, quotedArea(fronts, S), 'C', [[[0, 0], [1, 1]]], new Date()) };
    const v = variance(S, fronts, { ...q, measures: { 'p1/W': { w: 1200, h: 440 } } })!;
    expect(v.rows.map((r) => r.id)).toEqual(['area']);
    expect('ok' in v).toBe(false);
  });
});

describe('gate and elevation', () => {
  it('the code is 4 digits', () => {
    expect([pinOk('1234'), pinOk('123'), pinOk('12a4'), pinOk('12345')]).toEqual([true, false, false, false]);
  });

  it('elevation fills from the map\'s kinds (drawers white, plinth green); appliances not drawn; no mm anywhere', () => {
    const d = elevationDrawing({
      drawn: true,
      fronts: [
        { id: 'D1', label: 'B1', category: 'B', box: [0, 0, 1, 1.2] }, { id: 'W', label: 'B2', category: 'B', box: [0, 1.2, 2, 1.5] },
        { id: 'K', label: null, category: 'B', box: [0, 1.5, 2, 1.6] }, { id: 'A', label: null, category: 'B', box: [2, 0, 3, 1.5] },
        { id: 'P', label: 'P1', category: 'P', box: [2, 1.5, 2.1, 1.6] },
      ],
      holes: [{ name: 'sink', box: [0, 1, 1, 1.1] }, { name: 'open', box: [0, 0, 1, 1] }],
      base: { ct_y: 1.2, ct_x0: 0, ct_x1: 2, ct_t: 0.05, floor_y: 1.7, hb: 0.4 }, counts: {},
    }, MAP)!;
    expect(d.rects.map((r) => [r.id, r.fill])).toEqual([['D1', 'door'], ['W', 'drawer'], ['K', 'plinth'], ['P', 'panel']]);
    expect(d.counts).toEqual({ door: 1, drawer: 1, plinth: 1, panel: 1 });
    expect(d.rects[0]!.label).toEqual({ kind: 'door', code: 'B1' });   // the engine's code (F17)
    expect(d.holes.map((h) => h.name)).toEqual(['sink']);
    expect(d.counters).toEqual([{ x: 0, y: 1.15, w: 2, h: 0.05 }]);   // an engine without pieces: base.ct_* alone
    expect(JSON.stringify(d)).not.toMatch(/mm/);
  });

  it('T-040: one countertop slab per level – a higher door beside a lowered cooktop section gets its own', () => {
    const d = elevationDrawing({
      drawn: true,
      fronts: [{ id: 'D1', label: 'B1', category: 'B', box: [0, 0, 1, 1.6] }, { id: 'A', label: 'B2', category: 'B', box: [1.2, 0.3, 3, 1.6] }],
      holes: [],
      base: { ct_y: 0.3, ct_x0: 1.2, ct_x1: 3, ct_t: 0.05, floor_y: 1.6, hb: 1.3 }, counts: {},
      counters: [{ x0: 0, x1: 1, y: 0, t: 0.05 }, { x0: 1.2, x1: 3, y: 0.3, t: 0.05 }],
    }, MAP)!;
    expect(d.counters).toEqual([{ x: 0, y: -0.05, w: 1, h: 0.05 }, { x: 1.2, y: 0.25, w: 1.8, h: 0.05 }]);
    expect(d.view[1]).toBeLessThan(-0.05);                                // the higher slab stays in the picture
  });
});

describe('default texts follow the screen language; typed text stays (owner-eye 12-17, D-157)', () => {
  const HE = { taxLabel: 'מע״מ', payments: ['מקדמה בחתימה', 'באספקת החומר', 'בסיום ההתקנה'] as [string, string, string], exclusions: ['משטח עבודה', 'אינסטלציה', 'גופי ארונות'] };
  const EN = { taxLabel: 'Sales tax', payments: ['On signing', 'On delivery', 'On completion'] as [string, string, string], exclusions: ['Countertop', 'Plumbing', 'Cabinet boxes'] };
  const all = [EN, HE];
  it('settings first made in Hebrew read in English on an English screen, and back', () => {
    const he = emptySettings(HE);
    const en = localizeSettings(he, all, EN);
    expect(en.tax.label).toBe('Sales tax');
    expect(en.payments.map((m) => m.label)).toEqual(EN.payments);
    expect(en.exclusions).toEqual(EN.exclusions);
    expect(en.payments.map((m) => m.pct)).toEqual(he.payments.map((m) => m.pct));      // numbers untouched
    expect(localizeSettings(en, all, HE)).toEqual(he);
  });
  it('T-009d r3: the old Hebrew default «משטח עבודה» reads as today\'s countertop word in each language', () => {
    const HE2 = { ...HE, exclusions: ['שיש', 'אינסטלציה', 'גופי ארונות'] };
    const old = { ...emptySettings(HE), exclusions: ['משטח עבודה', 'שלי'] };
    expect(localizeSettings(old, [EN, HE2], HE2).exclusions).toEqual(['שיש', 'שלי']);
    expect(localizeSettings(old, [EN, HE2], EN).exclusions).toEqual(['Countertop', 'שלי']);
    expect(localizeJobQuote({ ...emptyJobQuote(), exclusions: ['משטח עבודה'] }, [EN, HE2], HE2).exclusions).toEqual(['שיש']);
  });
  it('text the carpenter typed is kept exactly as typed, in any language', () => {
    const s = { ...emptySettings(HE), tax: { label: 'VAT IL', ratePct: 17, mode: 'add' as const },
      payments: [{ label: 'מקדמה בחתימה', pct: 50 }, { label: 'שלב שלי', pct: 50 }], exclusions: ['משטח עבודה', 'My own item'] };
    const en = localizeSettings(s, all, EN);
    expect(en.tax.label).toBe('VAT IL');
    expect(en.payments.map((m) => m.label)).toEqual(['On signing', 'שלב שלי']);
    expect(en.exclusions).toEqual(['Countertop', 'My own item']);
  });
  it("the job's own copies (exclusions, simple-quote tax) too; a signed snapshot never changes", () => {
    const signed = { at: '2026-12-17T00:00:00Z' } as unknown as NonNullable<JobQuote['signed']>;
    const q: JobQuote = { ...emptyJobQuote(), exclusions: ['אינסטלציה', 'משהו שלי'], simple: { lines: [], tax: { label: 'מע״מ', ratePct: 18, mode: 'add' } }, signed };
    const en = localizeJobQuote(q, all, EN);
    expect(en.exclusions).toEqual(['Plumbing', 'משהו שלי']);
    expect(en.simple.tax?.label).toBe('Sales tax');
    expect(en.signed).toBe(signed);
    expect(localizeJobQuote(emptyJobQuote(), all, EN).exclusions).toBeUndefined();
  });
});
