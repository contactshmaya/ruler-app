// D-131 / §11.3 guards on the quote screens' sources and texts (no DOM test runner in this repo).
import { describe, expect, it } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';

const src = import.meta.glob(['./ui/quote/*.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const code = (f: string) => src[`./ui/quote/${f}`]!.replace(/\/\/.*$/gm, '');

describe('customer-safe quote screens (D-131)', () => {
  it('the customer estimate reads no margins, floor, allowance or internal breakdown, and has no flow bar', () => {
    const e = code('Estimate.tsx');
    for (const bad of ['.internal', 'buffer', 'profit', 'minProfit', 'allowance', 'warnings', 'quote.price.floor', 'QuoteFlow', 'Stepper', 'oneNumberCheck'])
      expect(e.includes(bad), bad).toBe(false);
    const r = code('QuoteRoute.tsx');
    expect(r).toMatch(/customer = step === 'estimate'/);
    expect(r).toMatch(/!customer && [^\n]*<QuoteFlow/);
    expect(r).toMatch(/!customer && <Stepper/);
  });

  it('the simple quote has no gate on it, no internal figures and no word for "calculated" (§11.3-3)', () => {
    const s = code('Simple.tsx');
    for (const bad of ['.internal', 'profit', 'minProfit', 'buffer', 'quote.settings.calculated', 'warnings']) expect(s.includes(bad), bad).toBe(false);
    expect(s).toMatch(/aria-label=\{t\('quote\.simple\.more'\)\}/);    // the way to the calculated quote: an icon, behind the gate
  });

  it('no decision numbers or how-to text in the quote strings; the terms block has no text yet', () => {
    for (const m of [he, en]) {
      const all = JSON.stringify((m as { quote: unknown }).quote);
      expect(all).not.toMatch(/D-\d/);
      expect(all).not.toMatch(/5 ?%/);
    }
    expect(code('Estimate.tsx')).toMatch(/<div className="terms" data-terms="pending" \/>/);
  });

  it('short internal labels for the floor and the allowance on the protected screen (§11.3-7)', () => {
    expect(he.quote.price.floor.length).toBeLessThanOrEqual(6);
    expect(he.quote.price.allowance.length).toBeLessThanOrEqual(6);
    expect(code('Price.tsx')).toMatch(/t\('quote\.price\.floor'\)/);
  });
});
