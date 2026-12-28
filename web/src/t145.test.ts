// T-145: the carpenter's price step reminds him when the newest preview trimmed priced fronts under the worktop (T-144
// keeps the photo over the worktop's lip; the map's top line, and so the quoted size, is still too high). Shown only
// when N > 0, with the count, in Hebrew and English; never on the customer's estimate. Both pages rendered to markup;
// synthetic fronts only, no engine, no DOM.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import en from '../messages/en.json';
import he from '../messages/he.json';
import { emptyJobQuote, emptySettings, type JobFront, type JobQuote } from './core/quoteFlow';

const mem = new Map<string, string>();
Object.assign(globalThis, { localStorage: {
  getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0,
} });
const { default: i18next } = await import('./ui/i18n');
const { default: Price } = await import('./ui/quote/Price');
const { default: Estimate } = await import('./ui/quote/Estimate');

const TEXTS = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['Deposit', 'Delivery', 'Installed'] as [string, string, string], exclusions: ['Countertop'] };
const fr = (id: string, cls: JobFront['cls'] = 'quoted', kind: JobFront['kind'] = 'door'): JobFront =>
  ({ id, kind, widthMm: 600, heightMm: 700, cls, photo: 'p1', label: null, key: `p1/${id}`, snapWidthMm: 600, snapHeightMm: 700 });
const FRONTS = [fr('F5'), fr('F6', 'quoted', 'drawer'), fr('F7'), fr('F8', 'quoted', 'drawer'), fr('X', 'paintOnly')];
const s = { ...emptySettings(TEXTS, 'IL'), materials: [{ id: 'm1', name: 'Synthetic board', ratePerArea: 500 }], activeMaterial: 'm1' };
const q: JobQuote = { ...emptyJobQuote(), country: 'IL', currency: 'ILS', kind: 'calculated', scales: { p1: { frontId: 'F5', widthMm: 600 } } };
type Trim = Record<string, string[] | undefined>;

const price = (trimmed?: Trim) => renderToStaticMarkup(createElement(Price,
  { job: 'j1', s, q, fronts: FRONTS, maps: [], ...(trimmed ? { trimmed } : {}), update: async () => {} }));
const estimate = (trimmed: Trim) => renderToStaticMarkup(createElement(Estimate, { job: 'j1', title: 'Synthetic kitchen', s, q,
  kind: 'calculated', fronts: FRONTS, maps: [], photos: ['p1'],
  latest: { p1: { job_id: 'r1', color: '#3B536B', finished_at: '2026-12-28T10:00:00Z', map_version: 1, worktop_trimmed: trimmed.p1 } },
  update: async () => {} }));
const note = (html: string) => /<div class="banner banner-info" role="note" data-worktop-trimmed="(\d+)">.*?<div class="banner-text">(.*?)<\/div>/.exec(html);
const MSG = { en: en.quote, he: he.quote };

for (const lang of ['he', 'en'] as const) {
  describe(`T-145 worktop-trimmed reminder (${lang})`, () => {
    it('N = 0: nothing (no render, an old render without the list, an empty list, only unpriced fronts trimmed)', async () => {
      await i18next.changeLanguage(lang);
      for (const tr of [undefined, {}, { p1: undefined }, { p1: [] }, { p1: ['X', 'GONE'] }, { p2: ['F5'] }] as (Trim | undefined)[]) {
        const html = price(tr);
        expect(html).toContain('data-quote-list');                          // the price step did render
        expect(html).not.toContain('data-worktop-trimmed');
        expect(html).not.toContain(MSG[lang].worktopTrimmed.split(' ').slice(1, 3).join(' '));
      }
    });

    it('N = 1: the one-front text', async () => {
      await i18next.changeLanguage(lang);
      const m = note(price({ p1: ['F7'] }))!;
      expect(m[1]).toBe('1');
      expect(m[2]).toBe(MSG[lang].worktopTrimmed_one);
    });

    it('N > 1: the count in the text, a note and not a line of the price list', async () => {
      await i18next.changeLanguage(lang);
      const html = price({ p1: ['F5', 'F6', 'F7', 'X'] });
      const m = note(html)!;
      expect(m[1]).toBe('3');
      expect(m[2]).toBe(MSG[lang].worktopTrimmed.replace('{{n}}', '3'));
      expect(/data-quote-list="">.*data-worktop-trimmed/.test(html)).toBe(false);
    });

    it("the customer's estimate never shows it, whatever was trimmed", async () => {
      await i18next.changeLanguage(lang);
      for (const tr of [{ p1: [] }, { p1: ['F5', 'F6', 'F7'] }, { p1: ['F7'] }] as Trim[]) {
        const html = estimate(tr);
        expect(html).toContain('total-row');                                // the estimate did render
        expect(html).not.toContain('data-worktop-trimmed');
        for (const k of ['worktopTrimmed', 'worktopTrimmed_one'] as const) {
          expect(html).not.toContain(MSG[lang][k].replace('{{n}}', '3').slice(-20));
        }
      }
    });
  });
}
