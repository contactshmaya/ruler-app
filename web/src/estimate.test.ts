// T-019 r3 (Vera 5): the whole customer page (Estimate) rendered to markup, for a US quote. At 0 % the customer sees
// no tax row and the total equals the subtotal; at 7.25 % the tax row shows and total = subtotal + tax. Synthetic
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

function page(ratePct: number): { rows: [string, string][]; html: string } {
  const s = emptySettings(TEXTS, 'US');
  const q: JobQuote = { ...emptyJobQuote(), country: 'US', currency: 'USD', kind: 'simple',
    simple: { lines: [{ label: 'Kitchen fronts', amount: 2810 }], tax: { label: 'Sales tax', ratePct, mode: 'add' } } };
  const html = renderToStaticMarkup(createElement(Estimate, { job: 'j1', title: 'Synthetic kitchen', s, q, kind: 'simple', fronts: [],
    firstPhoto: null, update: async () => {} }));
  // the first ledger (the price table); each row: label cell, value cell
  const ledger = /<table class="ledger big"><tbody>(.*?)<\/tbody><\/table>/.exec(html)![1]!;
  const rows = [...ledger.matchAll(/<tr[^>]*><td>(.*?)<\/td><td class="v"><span class="num">(.*?)<\/span><\/td><\/tr>/g)]
    .map((m) => [m[1]!.replace(/<[^>]+>/g, ''), m[2]!] as [string, string]);
  return { rows, html };
}
const num = (v: string) => Number(v.replace(/[^\d.-]/g, ''));

describe('US customer page, tax 0 % vs 7.25 % (whole screen)', () => {
  it('0 %: no tax row, total = subtotal', async () => {
    await i18next.changeLanguage('en');
    const { rows } = page(0);
    const sub = rows.find(([k]) => k === en.quote.price.l.subtotal)!;
    const total = rows[rows.length - 1]!;
    expect(sub).toBeTruthy();
    expect(rows.some(([k]) => k.startsWith('Sales tax'))).toBe(false);
    expect(num(total[1])).toBe(num(sub[1]));
    expect(num(total[1])).toBe(2810);
    expect(total[1]).toContain('$');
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
  });
});
