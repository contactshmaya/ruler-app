// T-020 (D-161): the measuring sheet rendered to markup for a US quote (inches, sq ft, «אינץ'» headers in Hebrew) and
// for an Israeli quote (unchanged: whole mm, m², no unit in the headers). Synthetic map and numbers only; no DOM.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { emptyJobQuote, emptySettings, jobFronts, withQuoteUnits, type JobQuote, type PhotoMap } from './core/quoteFlow';
import type { MapSpec } from './core/schema';

const mem = new Map<string, string>();
Object.assign(globalThis, { localStorage: {
  getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0,
} });
const { default: i18next } = await import('./ui/i18n');
const { default: Measure } = await import('./ui/quote/Measure');

const TEXTS = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['a', 'b', 'c'] as [string, string, string], exclusions: [] };
const H = (y: number) => [[0, y], [1800, y]], V = (x: number) => [[x, 0], [x, 1200]];
const MAP = { lines: { T0: H(100), T1: H(800), X0: V(100), X1: V(497), X2: V(894) },
  fronts: [{ id: 'A', type: 'front', kind: 'door', sides: ['T0', 'X1', 'T1', 'X0'] }, { id: 'B', type: 'front', kind: 'door', sides: ['T0', 'X2', 'T1', 'X1'] }] } as unknown as MapSpec;
const PM: PhotoMap = { photo: 'p1', map: MAP, w: 1800, h: 1200 };

async function sheet(country: 'US' | 'IL', lang: 'en' | 'he') {
  await i18next.changeLanguage(lang);
  const units = country === 'US' ? 'in' : 'mm';
  const q: JobQuote = { ...emptyJobQuote(), country, currency: country === 'US' ? 'USD' : 'ILS', units, scales: { p1: { frontId: 'A', widthMm: 600 } },
    measures: { 'p1/A': { w: 600, h: 717 } },
    signed: { at: '2026-12-18T10:00:00Z', name: 'C', kind: 'calculated', strokes: [], beforeTax: 1, total: 1, package: 1, area: 0.5,
      ...(country === 'US' ? { units: 'in' as const, areaUnit: 'ft2' as const, area: 5.4 } : {}) } };
  const s = withQuoteUnits(emptySettings(TEXTS, country), q);
  const fronts = jobFronts([PM], q.scales, units).fronts;
  return renderToStaticMarkup(createElement(Measure, { job: 'j1', s, q, fronts, maps: [PM], update: async () => {} }));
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
    expect(text(h)).toMatch(/\b5\.4 → \d+\.\d(?!\d)/);                                  // sq ft to 1 decimal
    expect(h).toMatch(/≈ ⁦\d+( \d+\/\d+)?″⁩ × ⁦\d+( \d+\/\d+)?″⁩/);   // estimate in inches, isolated
    expect(h).not.toMatch(/ mm\b/);
  });
  it('US in Hebrew: inches too, headers «אינץ\'», each size an isolated left-to-right run', async () => {
    const h = await sheet('US', 'he');
    expect(text(h)).toMatch(/רוחב אמיתי \(אינץ'\)/);
    expect(h).toMatch(/value="23 5\/8"/);
    expect(h).toMatch(/⁦\d+( \d+\/\d+)?″⁩/);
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
});
