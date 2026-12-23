// T-020 (D-161): the measuring sheet rendered to markup for a US quote (inches, sq ft, «אינץ'» headers in Hebrew) and
// for an Israeli quote (unchanged: whole mm, m², no unit in the headers). Synthetic map and numbers only; no DOM.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { calcQuote, emptyJobQuote, emptySettings, jobFronts, quoteUnits, withQuoteUnits, type JobQuote, type PhotoMap } from './core/quoteFlow';
import { money, rateFrom } from './core/pricing';
import type { MapSpec } from './core/schema';

const mem = new Map<string, string>();
Object.assign(globalThis, { localStorage: {
  getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0,
} });
const { default: i18next } = await import('./ui/i18n');
const { default: Measure } = await import('./ui/quote/Measure');
const { useFmt } = await import('./ui/quote/common');
const { useTranslation } = await import('react-i18next');

const TEXTS = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: [] };
const H = (y: number) => [[0, y], [1800, y]], V = (x: number) => [[x, 0], [x, 1200]];
const MAP = { lines: { T0: H(100), T1: H(800), X0: V(100), X1: V(497), X2: V(894) },
  fronts: [{ id: 'A', type: 'front', kind: 'door', sides: ['T0', 'X1', 'T1', 'X0'] }, { id: 'B', type: 'front', kind: 'door', sides: ['T0', 'X2', 'T1', 'X1'] }] } as unknown as MapSpec;
const PM: PhotoMap = { photo: 'p1', map: MAP, w: 1800, h: 1200 };

async function sheet(country: 'US' | 'IL', lang: 'en' | 'he', stamp = true, measures: JobQuote['measures'] = { 'p1/A': { w: 600, h: 717 } }) {
  await i18next.changeLanguage(lang);
  const q: JobQuote = { ...emptyJobQuote(), country, currency: country === 'US' ? 'USD' : 'ILS', scales: { p1: { frontId: 'A', widthMm: 600 } },
    ...(stamp ? { units: country === 'US' ? 'in' as const : 'mm' as const } : {}), measures,
    signed: { at: '2026-12-18T10:00:00Z', name: 'C', kind: 'calculated', strokes: [], beforeTax: 1, total: 1, package: 1, area: 0.5,
      ...(country === 'US' ? { units: 'in' as const, areaUnit: 'ft2' as const, area: 5.4 } : {}) } };
  const units = quoteUnits(q);
  const s = withQuoteUnits(emptySettings(TEXTS, country), q);
  const fronts = jobFronts([PM], q.scales, units).fronts;
  return renderToStaticMarkup(createElement(Measure, { job: 'j1', s, q, fronts, maps: [PM], photoNo: new Map([['p1', 1]]), update: async () => {} }));
}
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&quot;/g, '"');

describe('measuring sheet units (T-020)', () => {
  it('US in English: inch boxes holding 23 5/8 and 28 1/4 (stored 600 / 717 mm), headers "(in)", area in sq ft', async () => {
    const h = await sheet('US', 'en');
    expect(h).toMatch(/class="inch-field"/);
    expect(h).toMatch(/value="23 5\/8"/);
    expect(h).toMatch(/value="28 1\/4"/);
    expect(text(h)).toMatch(/Real width \(in\)/);
    expect(text(h)).toMatch(/Area \(sq ft\)/);
    expect(text(h)).toMatch(/\b5\.40 → \d+\.\d\d(?!\d)/);                              // sq ft to 2 decimals (r2, CTO A)
    expect(h).toMatch(/≈\u00a0\u2066\d+(\u00a0\d+\/\d+)?″\u2069\u00a0×\u00a0\u2066\d+(\u00a0\d+\/\d+)?″\u2069/);   // inches, isolated, one line
    expect(h).not.toMatch(/class="u"[^>]*>in</);                                       // r2: the unit only in the header
    expect(h).not.toMatch(/ mm\b/);
  });
  it('US in Hebrew: inches too, headers «אינץ\'», each size an isolated left-to-right run', async () => {
    const h = await sheet('US', 'he');
    expect(text(h)).toMatch(/רוחב אמיתי \(אינץ'\)/);
    expect(h).toMatch(/value="23 5\/8"/);
    expect(h).toMatch(/\u2066\d+(\u00a0\d+\/\d+)?″\u2069/);
    expect(h).not.toMatch(/ × /);                                                     // r2 (owner-eye 3): × never at a line end
    expect(text(h)).not.toMatch(/מ״מ/);
  });
  it('IL: unchanged – whole mm boxes, no unit in the headers, m²', async () => {
    const h = await sheet('IL', 'he');
    expect(h).not.toMatch(/inch-field|″/);
    expect(h).toMatch(/value="600"/);
    expect(text(h)).not.toMatch(/אינץ/);
    expect(text(h)).toMatch(/שטח \(מ״ר\)/);
    expect(h).toMatch(/≈ ⁦600⁩ × ⁦1,058⁩/);                       // whole mm, as before
  });
  it('IL regression (r2, CTO B): every size field renders as before – a whole-mm number box per side, no unit, no chips', async () => {
    for (const lang of ['he', 'en'] as const) {
      const h = await sheet('IL', lang, true, { 'p1/A': { w: 603, h: 717 } });   // B not measured yet
      const boxes = [...h.matchAll(/<input[^>]*>/g)].map((m) => m[0]).filter((x) => /inputMode="numeric"|inputmode="numeric"/.test(x));
      expect(boxes.length).toBe(4);                                                   // 2 fronts × width, height
      expect(boxes.map((b) => /value="([^"]*)"/.exec(b)![1])).toEqual(['603', '717', '', '']);
      expect(boxes.every((b) => /width:84px/.test(b))).toBe(true);                    // the box as before (84 px)
      expect(h).not.toMatch(/inch-field|frac-row|″|class="u"/);
      expect(text(h)).not.toMatch(/אינץ|\(in\)|\(mm\)/);
    }
  });
  it('r3/r4/r6 (Vera 8, owner-eye R3-1..3, #3): an out-of-range size – one line per front, the range one LTR run, red box, no "Missing"', async () => {
    const h = await sheet('US', 'en', true, { 'p1/A': { w: 50.8 }, 'p1/B': { w: 600, h: 3500 } });
    const lines = [...h.matchAll(/<span data-front="([^"]+)">(.*?)<\/span><\/span>/g)].map((m) => [m[1], text(m[2]!).replace(/[ \n]+/g, ' ').trim()]);
    expect(lines).toEqual([['p1/A', 'W1 : size must be 3\u00a015/16″ – 118\u00a01/8″'], ['p1/B', 'W2 : size must be 3\u00a015/16″ – 118\u00a01/8″']]);
    expect(h).toMatch(/<bdi dir="ltr">3\u00a015\/16″ – 118\u00a01\/8″<\/bdi>/);      // r6: min – max in one LTR run
    const heIn = await sheet('US', 'he', true, { 'p1/A': { w: 50.8 } });
    expect(heIn).toMatch(/<bdi dir="ltr">3\u00a015\/16″ – 118\u00a01\/8″<\/bdi>/);   // Hebrew: the same run, nothing between
    expect([...h.matchAll(/class="mm bad"/g)].length).toBe(2);                         // W1 width, W2 height
    // r5 (Vera 5): W1 leads its copy group – an out-of-range row still says so (no "Copy" there)
    expect([...h.matchAll(/data-error="ORDER_SIZE_RANGE">Out of range</g)].length).toBe(2);
    expect(h).not.toMatch(/copy-btn/);
    expect(await sheet('US', 'en')).toMatch(/copy-btn/);                                // a good first row keeps "Copy"
    expect(h).not.toMatch(/Missing/);                                                 // both rows: out of range, not missing
    const he = await sheet('IL', 'he', true, { 'p1/A': { w: 600, h: 3500 } });
    expect(text(he).replace(/\s+/g, ' ')).toMatch(/W1 : מידה מותרת 100 – 3,?000 מ״מ/);
    expect(he).toMatch(/<bdi dir="ltr">100 – 3,?000<\/bdi> מ״מ/);                   // the mm word outside the run
    expect(text(await sheet('US', 'en'))).not.toMatch(/size must be/);
  });
  it('a US quote made before T-020 (no stamp) stays in whole mm with its snapping (r2, Vera 2)', async () => {
    const h = await sheet('US', 'en', false);
    expect(h).not.toMatch(/inch-field|″/);
    expect(h).toMatch(/value="600"/);
    expect(text(h)).toMatch(/Area \(m²\)/);
  });
});

// r2 (CTO A): the material line as the price screen prints it – shown area × shown rate = shown line, US and IL, both languages
function Line({ area, ratePerM2, unit, byArea, cur }: { area: number; ratePerM2: number; unit: 'm2' | 'ft2'; byArea: number; cur: 'USD' | 'ILS' }) {
  const { t } = useTranslation();
  const f = useFmt(cur === 'USD' ? 'US' : 'IL');
  const why = t('quote.price.l.materialWhy', { area: f.area(area), unit: t(`quote.unit.${unit}`), rate: f.rate(ratePerM2, unit, cur) });
  return createElement('p', null, createElement('i', null, why), createElement('b', null, f.money(byArea, cur)));
}
const num = (s: string) => Number(s.replace(/[^\d.]/g, ''));
describe('every printed price line adds up (T-020 r2, CTO A)', () => {
  for (const [country, lang] of [['US', 'en'], ['US', 'he'], ['IL', 'he'], ['IL', 'en']] as const) {
    it(`${country} ${lang}: shown area (2 decimals) × shown rate = shown line`, async () => {
      await i18next.changeLanguage(lang);
      const rate = country === 'US' ? rateFrom(12.5, 'ft2') : 487;
      const s = { ...emptySettings(TEXTS, country), materials: [{ id: 'm1', name: 'A', ratePerArea: rate }], activeMaterial: 'm1' };
      const q: JobQuote = { ...emptyJobQuote(), country, units: country === 'US' ? 'in' : 'mm', scales: { p1: { frontId: 'A', widthMm: 601.3 } } };
      const fronts = jobFronts([PM], q.scales, quoteUnits(q)).fronts;
      const r = calcQuote(withQuoteUnits(s, q), fronts, q);
      if (!r.ok) throw new Error(r.errors.join());
      const html = renderToStaticMarkup(createElement(Line, { area: r.internal.area, ratePerM2: rate, unit: r.internal.areaUnit,
        byArea: r.internal.material.byArea, cur: country === 'US' ? 'USD' : 'ILS' }));
      const why = /<i>(.*)<\/i>/.exec(html)![1]!.replace(/&#x27;/g, "'"), line = /<b>(.*)<\/b>/.exec(html)![1]!;
      const [a, x] = why.split(' × ') as [string, string];
      const areaText = a.split(' ')[0]!;
      expect(areaText).toMatch(/^\d{1,3}(,\d{3})*\.\d\d$/);                          // the area to 2 decimals
      expect(num(line)).toBe(money(num(areaText) * num(x)));                         // shown × shown = shown
      expect(num(line)).toBeGreaterThan(0);
    });
  }
});
