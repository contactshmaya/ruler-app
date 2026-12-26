// T-019 r3 (Vera 5) / r6 (Vera #4, owner-eye F2): the whole customer page (Estimate) rendered to markup, for a US
// quote. With the rate not set or at an explicit 0 % the customer sees no tax row and no Subtotal, one total; at
// 7.25 % the Subtotal and tax rows show and total = subtotal + tax; an Israeli quote at 18 % is unchanged. Synthetic
// numbers only; no DOM, no engine (the page's pictures stay empty without a photo).
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import en from '../messages/en.json';
import { emptyJobQuote, emptySettings, type JobQuote, type PhotoMap } from './core/quoteFlow';

// the page's modules make the app's login and engine client on import; the test gives them an empty in-memory
// key-value store (nothing is read or written by the render itself)
const mem = new Map<string, string>();
Object.assign(globalThis, { localStorage: {
  getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0,
} });
const { default: i18next } = await import('./ui/i18n');
const { default: Estimate } = await import('./ui/quote/Estimate');

const TEXTS = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['Deposit', 'Delivery', 'Installed'] as [string, string, string], exclusions: ['Countertop'] };

function page(ratePct: number | null, country: 'US' | 'IL' = 'US', o: { label?: string; mode?: 'add' | 'included' | 'none' } = {}):
  { rows: [string, string][]; html: string; note: string | null; noteAfterTotal: boolean } {
  const s = emptySettings(TEXTS, country);
  const label = o.label ?? (country === 'US' ? 'Sales tax' : 'VAT');
  const q: JobQuote = { ...emptyJobQuote(), country, currency: country === 'US' ? 'USD' : 'ILS', kind: 'simple',
    simple: { lines: [{ label: 'Kitchen fronts', amount: 2810 }], tax: { label, ratePct, mode: o.mode ?? 'add' } } };
  const html = renderToStaticMarkup(createElement(Estimate, { job: 'j1', title: 'Synthetic kitchen', s, q, kind: 'simple', fronts: [],
    maps: [], photos: [], update: async () => {} }));
  // the first ledger (the price table); each row: label cell, value cell
  const ledger = /<table class="ledger big"><tbody>(.*?)<\/tbody><\/table>/.exec(html)![1]!;
  const rows = [...ledger.matchAll(/<tr[^>]*><td>(.*?)<\/td><td class="v"><span class="num">(.*?)<\/span><\/td><\/tr>/g)]
    .map((m) => [m[1]!.replace(/<[^>]+>/g, ''), m[2]!] as [string, string]);
  // T-019 r10 (D-163): the "tax not included" line, and whether it comes right after the total row
  const note = /<tr class="tax-not-included"[^>]*><td colSpan="2">(.*?)<\/td><\/tr>/.exec(ledger)?.[1] ?? null;
  const noteAfterTotal = /<tr class="total-row">.*?<\/tr><tr class="tax-not-included"/.test(ledger);
  return { rows, html, note, noteAfterTotal };
}
const num = (v: string) => Number(v.replace(/[^\d.-]/g, ''));

describe('US customer page: tax not set, explicit 0 %, 7.25 % (whole screen)', () => {
  for (const [name, rate] of [['not set', null], ['explicit 0 %', 0]] as const) {
    it(`${name}: no tax row, no Subtotal row, one total (no number twice)`, async () => {
      await i18next.changeLanguage('en');
      const { rows, html } = page(rate);
      expect(rows.map(([k]) => k)).toEqual(['Kitchen fronts', en.quote.estimate.totalSimple]);
      expect(rows.some(([k]) => k === en.quote.price.l.subtotal || k.startsWith('Sales tax'))).toBe(false);
      expect(rows.filter(([, v]) => num(v) === 2810)).toHaveLength(2);       // the line and the total, nothing else
      expect(num(rows[1]![1])).toBe(2810);
      expect(rows[1]![1]).toContain('$');
      expect(html).not.toMatch(/not set|Set your|null/);                     // the carpenter's note never on this page
    });
  }

  it('T-019 r10 (D-163): not set → "Tax not included" right under the total, no tax row; explicit 0 → no note', async () => {
    await i18next.changeLanguage('en');
    const ns = page(null);
    expect(ns.note).toBe('Tax not included');
    expect(ns.note).toBe(en.quote.estimate.taxNotIncluded);
    expect(ns.noteAfterTotal).toBe(true);
    expect(ns.rows.some(([k]) => k.startsWith('Sales tax'))).toBe(false);
    const zero = page(0);
    expect(zero.note).toBeNull();
    expect(zero.rows.map(([k]) => k)).toEqual(['Kitchen fronts', en.quote.estimate.totalSimple]);
    await i18next.changeLanguage('he');
    expect(page(null, 'US', { label: 'מס מכירה' }).note).toBe('לא כולל מס מכירה');   // r11: one pattern, from the label
    await i18next.changeLanguage('en');
  });

  it('7.25 %: the tax row shows and total = subtotal + tax', async () => {
    await i18next.changeLanguage('en');
    const { rows } = page(7.25);
    const sub = rows.find(([k]) => k === en.quote.price.l.subtotal)!;
    const taxRow = rows.find(([k]) => k.startsWith('Sales tax'))!;
    const total = rows[rows.length - 1]!;
    expect(taxRow[0]).toContain('7.25');
    expect(num(taxRow[1])).toBeCloseTo(203.73, 2);
    expect(num(total[1])).toBeCloseTo(num(sub[1]) + num(taxRow[1]), 2);
    expect(num(total[1])).toBeCloseTo(3013.73, 2);
    expect(rows.map(([k]) => k)).toEqual(['Kitchen fronts', en.quote.price.l.subtotal, taxRow[0], en.quote.estimate.totalSimple]);
    expect(page(7.25).note).toBeNull();                                   // T-019 r10: a set rate: its own line, no note
  });
});

describe('T-019 r11 (Vera): no "not included" note unless the tax is ADDED to the price', () => {
  for (const country of ['US', 'IL'] as const) {
    it(`${country}: "included" with a blank rate → no note (the price includes the tax); "none" + blank → no note`, async () => {
      for (const lang of ['en', 'he']) {
        await i18next.changeLanguage(lang);
        const inc = page(null, country, { mode: 'included' });
        expect(inc.note).toBeNull();
        expect(inc.html).not.toMatch(/not included|לא כולל/);
        expect(inc.rows.map(([, v]) => num(v))).toEqual([2810, 2810]);   // the line and one total
        const none = page(null, country, { mode: 'none' });
        expect(none.note).toBeNull();
        expect(none.html).not.toMatch(/not included|לא כולל/);
      }
      await i18next.changeLanguage('en');
    });
  }
});

describe('Israeli customer page at VAT 18 % (unchanged by T-019 r6)', () => {
  it('Before VAT, VAT 18 %, total', async () => {
    await i18next.changeLanguage('en');
    const { rows } = page(18, 'IL');
    expect(rows.map(([k]) => k)).toEqual(['Kitchen fronts', 'Before VAT', 'VAT 18%', en.quote.estimate.totalSimple]);
    expect(rows.map(([, v]) => num(v))).toEqual([2810, 2810, 505.8, 3315.8]);
    expect(page(18, 'IL').note).toBeNull();                               // T-019 r10: unchanged, no note
  });

  it('T-019 r10: an Israeli quote with the VAT rate blanked (not set) gets the same note in its own words', async () => {
    await i18next.changeLanguage('he');
    expect(page(null, 'IL', { label: 'מע״מ' }).note).toBe('לא כולל מע״מ');   // r11: «לא כולל {{tax}}», as the US
    await i18next.changeLanguage('en');
    expect(page(null, 'IL').note).toBe('VAT not included');
  });
});

describe('T-041 (D-210): the customer page shows every mapped photo, in job order', () => {
  const pics = (photos: string[], mapped: string[]) => {
    const s = emptySettings(TEXTS, 'US');
    const q: JobQuote = { ...emptyJobQuote(), country: 'US', currency: 'USD', kind: 'simple',
      simple: { lines: [{ label: 'Kitchen fronts', amount: 2810 }], tax: { label: 'Sales tax', ratePct: 0, mode: 'add' } } };
    const maps = mapped.map((photo) => ({ photo, map: {}, w: 1800, h: 1200 }) as unknown as PhotoMap);
    const html = renderToStaticMarkup(createElement(Estimate, { job: 'j1', title: 'Synthetic kitchen', s, q, kind: 'simple', fronts: [],
      maps, photos, update: async () => {} }));
    return { html, shown: [...html.matchAll(/<section class="card pics(?: no-print)?" data-photo="([^"]+)"/g)].map((m) => m[1]) };
  };

  it('3 photos, only photo 2 mapped: one pair, photo 2, "no preview yet" (no render made); no photo heading', async () => {
    await i18next.changeLanguage('en');
    const { html, shown } = pics(['p1', 'p2', 'p3'], ['p2']);
    expect(shown).toEqual(['p2']);
    expect(html).toContain(`data-render="none">${en.quote.estimate.noPreview}</div>`);
    expect(html).not.toContain('class="pics-h"');
  });

  it('several mapped: each in job order, named by its number in the job; none mapped: no pictures', async () => {
    await i18next.changeLanguage('en');
    const { html, shown } = pics(['p1', 'p2', 'p3'], ['p3', 'p1']);
    expect(shown).toEqual(['p1', 'p3']);
    expect([...html.matchAll(/<h3 class="pics-h">(.*?)<\/h3>/g)].map((m) => m[1])).toEqual(['Photo 1', 'Photo 3']);
    expect(html.match(/data-render="none"/g)).toHaveLength(2);
    expect(pics(['p1', 'p2'], []).shown).toEqual([]);
    await i18next.changeLanguage('he');
    expect(pics(['p1', 'p2'], ['p2']).html).toContain('אין עדיין הדמיה');
    await i18next.changeLanguage('en');
  });
});
