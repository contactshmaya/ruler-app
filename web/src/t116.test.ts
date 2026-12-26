// T-116 (D-268 point 4): the customer's page (Estimate) rendered to markup. Before signing: next to the screen pad, "Print
// to sign by hand" and "Mark as signed on paper", and the printed sign-by-hand lines (name, signature, date) that only
// the print sheet shows. After a paper signature: "Signed on paper · day", the customer's name, no drawn signature, and
// the same "Measuring" step a screen signature opens. Print CSS: the paper page hides the pad, name box and tick.
// Synthetic numbers and name only; no DOM, no engine.
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import en from '../messages/en.json';
import he from '../messages/he.json';
import { emptyJobQuote, emptySettings, paperSnapshot, signSnapshot, simpleQuote, type JobQuote, type Signed } from './core/quoteFlow';

const mem = new Map<string, string>();
Object.assign(globalThis, { localStorage: {
  getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0,
} });
const { default: i18next } = await import('./ui/i18n');
const { default: Estimate } = await import('./ui/quote/Estimate');

const TEXTS = { taxLabel: 'VAT', salesTaxLabel: 'Sales tax', payments: ['Deposit', 'Delivery', 'Installed'] as [string, string, string], exclusions: ['Countertop'] };
const s = emptySettings(TEXTS, 'US');
const lines = { lines: [{ label: 'Kitchen fronts', amount: 2810 }] };
const view = (() => { const r = simpleQuote(s, lines); if (!r.ok) throw new Error(); return r.view; })();
const NAME = 'Synthetic Customer';

function page(signed: Signed | null): string {
  const q: JobQuote = { ...emptyJobQuote(), country: 'US', currency: 'USD', kind: 'simple', simple: lines, signed };
  return renderToStaticMarkup(createElement(Estimate, { job: 'j1', title: 'Synthetic kitchen', s, q, kind: 'simple', fronts: [],
    maps: [], photos: [], update: async () => {} }));
}
const esc = (x: string) => x.replace(/&/g, '&amp;').replace(/'/g, '&#x27;').replace(/"/g, '&quot;');

describe('T-116: print to sign by hand, then signed on paper (whole page)', () => {
  it('before signing: the paper buttons sit with the screen signature; the printed lines are there for the print sheet', async () => {
    await i18next.changeLanguage('en');
    const html = page(null);
    expect(html).toContain(en.quote.estimate.paperBtn);
    expect(html).toContain(esc(en.quote.estimate.paperMark));
    expect(html).toContain(en.quote.estimate.signBtn);                    // the screen signature stays
    expect(html).toMatch(/class="paper-sign vstack no-print" data-paper-sign=""/);
    const lines = html.slice(html.indexOf('<div class="paper-print" data-paper-lines="" aria-hidden="true">'));
    expect(lines.length).toBeLessThan(html.length);
    for (const k of ['paperName', 'paperSignature', 'paperDate'] as const) expect(lines).toContain(en.quote.estimate[k]);
    expect(html).not.toContain('data-paper-print');                       // only after "Print to sign by hand" is tapped
  });

  it('signed on paper: "Signed on paper", the name, no drawn signature, and the Measuring step opens as after a screen signature', async () => {
    await i18next.changeLanguage('en');
    const paper = page(paperSnapshot('simple', view, null, null, NAME, '2026-12-24', new Date(2026, 11, 26, 15)));
    expect(paper).toContain('data-signed-method="paper"');
    expect(paper).toContain(en.quote.estimate.signedPaper.replace(' · {{at}}', ''));
    expect(paper).toContain('12/24/2026');
    expect(paper).toContain(NAME);
    expect(paper).not.toContain('sig-done');
    expect(paper).not.toContain(en.quote.estimate.paperBtn);
    const screen = page(signSnapshot('simple', view, null, null, NAME, [[[0, 0], [1, 1]]], new Date('2026-12-24T10:00:00Z')));
    expect(screen).toContain('data-signed-method="screen"');
    expect(screen).toContain('sig-done');
    for (const h of [paper, screen]) expect(h).toContain(en.quote.flow.measure);
    expect(page(null)).not.toContain(`</svg>${en.quote.flow.measure}</button>`);
  });

  it('Hebrew: the same blocks in Hebrew', async () => {
    await i18next.changeLanguage('he');
    const html = page(null);
    for (const k of ['paperBtn', 'paperMark', 'paperName', 'paperSignature', 'paperDate'] as const) expect(html).toContain(he.quote.estimate[k]);
    const paper = page(paperSnapshot('simple', view, null, null, NAME, '2026-12-24', new Date(2026, 11, 26, 15)));
    expect(paper).toContain(he.quote.estimate.signedPaper.replace(' · {{at}}', ''));
    await i18next.changeLanguage('en');
  });

  it('print CSS: the paper page shows the lines and hides the pad, the name box and the tick; the screen never shows the lines', () => {
    const css = readFileSync(new URL('./ui/quote/quote.css', import.meta.url), 'utf8');
    const print = css.slice(css.indexOf('@media print'));
    expect(css.slice(0, css.indexOf('@media print'))).toMatch(/\.shell \.paper-print \{ display: none; \}/);
    expect(print).toMatch(/html body \.shell \[data-paper-print\] \.paper-print \{ display: block;/);
    expect(print).toMatch(/html body \.shell \[data-paper-print\] \.field, html body \.shell \[data-paper-print\] \.sigpad,\s*html body \.shell \[data-paper-print\] \.check \{ display: none; \}/);
    // T-108 stays: printed figures in normal digits
    expect(print).toMatch(/html body \.shell \.quote-screen \* \{ font-variant-numeric: normal; \}/);
    const est = readFileSync(new URL('./ui/quote/Estimate.tsx', import.meta.url), 'utf8');
    expect(est).toMatch(/flushSync\(\(\) => setPaperPrint\(true\)\);\s*printPage\(\(\) => setPaperPrint\(false\)\);/);
    expect(est).toMatch(/flushSync\(\(\) => setPaperPrint\(false\)\);\s*printPage\(\);/);
  });

  it('r2 (Vera 6, owner 1): the printed date line is empty; a reference line names the estimate, its date and its total', async () => {
    await i18next.changeLanguage('en');
    const html = page(null);
    const date = /<div class="paper-line" data-paper-date=""><span>Date<\/span><span class="paper-fill"><\/span><\/div>/;
    expect(html).toMatch(date);
    const ref = /<p class="paper-ref" data-paper-ref=""><b>(.*?)<\/b><\/p>/.exec(html)?.[1]?.replace(/[\u2066-\u2069]/g, '') ?? '';
    expect(ref).toMatch(/^Price quote – Synthetic kitchen · \d{1,2}\/\d{1,2}\/\d{4} · Total \$2,810\.00$/);
    await i18next.changeLanguage('he');
    expect(page(null)).toMatch(/data-paper-date=""><span>תאריך<\/span><span class="paper-fill"><\/span>/);
    await i18next.changeLanguage('en');
  });

  it('r2 (owner 4): every amount the customer pays carries the currency; the schedule says whether the tax is in it', async () => {
    await i18next.changeLanguage('en');
    const html = page(null);
    const ledgers = [...html.matchAll(/<table class="ledger big"><tbody>(.*?)<\/tbody><\/table>/g)].map((m) => m[1]!);
    const amounts = ledgers.flatMap((l) => [...l.matchAll(/<td class="v"><span class="num">(.*?)<\/span>/g)].map((m) => m[1]!));
    expect(amounts.length).toBeGreaterThanOrEqual(5);                       // line, total, 3 payments
    for (const a of amounts) expect(a, a).toMatch(/^\$/);
    // US, the rate not set: the total says "Tax not included", so the schedule is before tax
    expect(html).toMatch(/<span class="pay-note" data-pay-note="before"> \(before tax\)<\/span>/);
  });

  it('r2 (owner 1): the page footer is "Page n of N" from the messages, as print counters', async () => {
    const { pageFooter } = await import('./ui/quote/Estimate');
    expect(pageFooter('Page \u0001n\u0001 of \u0001t\u0001', 'ltr')).toBe('@bottom-center { content: "Page " counter(page) " of " counter(pages); font-size: 9pt; color: #57534e; direction: ltr; }');
    expect(pageFooter('עמוד \u0001n\u0001 מתוך \u0001t\u0001', 'rtl')).toContain('content: "עמוד " counter(page) " מתוך " counter(pages); ');
    expect(pageFooter('a"b\\ \u0001n\u0001', 'ltr')).toContain('content: "a\\"b\\\\ " counter(page);');
    const est = readFileSync(new URL('./ui/quote/Estimate.tsx', import.meta.url), 'utf8');
    expect(est).toMatch(/pageFooter\(t\('quote\.estimate\.pageOf', \{ n: PAGE_N, total: PAGE_T \}\), i18n\.dir\(\)\)/);
    for (const m of [en, he]) expect(m.quote.estimate.pageOf).toMatch(/\{\{n\}\}.*\{\{total\}\}/);
  });

  it('r2 (owner 2, 3): no empty preview box and no ticked boxes on paper', () => {
    const est = readFileSync(new URL('./ui/quote/Estimate.tsx', import.meta.url), 'utf8');
    expect(est).toMatch(/className=\{`card pics\$\{shownJob \? '' : ' no-print'\}`\}/);
    const css = readFileSync(new URL('./ui/quote/quote.css', import.meta.url), 'utf8');
    const print = css.slice(css.indexOf('@media print'));
    expect(print).toMatch(/html body \.shell \.excl-ro \.check input \{ display: none; \}/);
    expect(print).toMatch(/html body \.shell \.excl-ro \.check > span::before \{ content: "\\2013";/);
    expect(readFileSync(new URL('./ui/quote/Simple.tsx', import.meta.url), 'utf8')).toMatch(/className=\{readOnly \? 'vstack excl-ro' : 'vstack'\}/);
    expect(page(null)).toContain('class="vstack excl-ro"');
  });
});

describe('T-116 r2 (Vera 7): the print adapter ends a one-print mode when that print ends', () => {
  it('after() runs once on afterprint, then the listener is gone; a print without after() adds nothing', async () => {
    const { printPage } = await import('./adapters/download');
    const ls = new Set<() => void>();
    let prints = 0;
    const w = { print: () => { prints++; }, addEventListener: (e: string, f: () => void) => { if (e === 'afterprint') ls.add(f); },
      removeEventListener: (e: string, f: () => void) => { if (e === 'afterprint') ls.delete(f); } };
    const had = (globalThis as { window?: unknown }).window;
    (globalThis as { window?: unknown }).window = w;
    try {
      let after = 0;
      printPage(() => { after++; });
      expect(prints).toBe(1);
      expect(ls.size).toBe(1);
      expect(after).toBe(0);                                                 // not before the print ends
      for (const f of [...ls]) f();                                          // the browser's afterprint
      expect(after).toBe(1);
      expect(ls.size).toBe(0);
      for (const f of [...ls]) f();
      expect(after).toBe(1);
      printPage();
      expect(prints).toBe(2);
      expect(ls.size).toBe(0);
    } finally { (globalThis as { window?: unknown }).window = had; }
  });
});
