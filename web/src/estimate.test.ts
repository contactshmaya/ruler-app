// T-019 r3 (Vera 5) / r6 (Vera #4, owner-eye F2): the whole customer page (Estimate) rendered to markup, for a US
// quote. With the rate not set or at an explicit 0 % the customer sees no tax row and no Subtotal, one total; at
// 7.25 % the Subtotal and tax rows show and total = subtotal + tax; an Israeli quote at 18 % is unchanged. Synthetic
// numbers only; no DOM, no engine (the page's pictures stay empty without a photo).
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import en from '../messages/en.json';
import { emptyJobQuote, emptySettings, type JobQuote } from './core/quoteFlow';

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

function page(ratePct: number | null, country: 'US' | 'IL' = 'US'): { rows: [string, string][]; html: string } {
  const s = emptySettings(TEXTS, country);
  const label = country === 'US' ? 'Sales tax' : 'VAT';
  const q: JobQuote = { ...emptyJobQuote(), country, currency: country === 'US' ? 'USD' : 'ILS', kind: 'simple',
    simple: { lines: [{ label: 'Kitchen fronts', amount: 2810 }], tax: { label, ratePct, mode: 'add' } } };
  const html = renderToStaticMarkup(createElement(Estimate, { job: 'j1', title: 'Synthetic kitchen', s, q, kind: 'simple', fronts: [],
    firstPhoto: null, update: async () => {} }));
  // the first ledger (the price table); each row: label cell, value cell
  const ledger = /<table class="ledger big"><tbody>(.*?)<\/tbody><\/table>/.exec(html)![1]!;
  const rows = [...ledger.matchAll(/<tr[^>]*><td>(.*?)<\/td><td class="v"><span class="num">(.*?)<\/span><\/td><\/tr>/g)]
    .map((m) => [m[1]!.replace(/<[^>]+>/g, ''), m[2]!] as [string, string]);
  return { rows, html };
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
  });
});

describe('Israeli customer page at VAT 18 % (unchanged by T-019 r6)', () => {
  it('Before VAT, VAT 18 %, total', async () => {
    await i18next.changeLanguage('en');
    const { rows } = page(18, 'IL');
    expect(rows.map(([k]) => k)).toEqual(['Kitchen fronts', 'Before VAT', 'VAT 18%', en.quote.estimate.totalSimple]);
    expect(rows.map(([, v]) => num(v))).toEqual([2810, 2810, 505.8, 3315.8]);
  });
});
