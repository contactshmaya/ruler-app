// T-137 (c) (CTO go 12-27, Yuval: plinths counted as "fronts in the quote"): the count stays (plinths are priced), the
// wording names them: "N fronts + P toe kicks in the quote" / «N חזיתות + P צוקלים בהצעה» – the word each language
// already uses for the part. No plinth: the old text. Synthetic maps only.
import { describe, expect, it, vi } from 'vitest';
import type { MapSpec } from './core/schema';
import { mapCounts, type JobQuote, type PhotoMap } from './core/quoteFlow';
import { summaryView } from './core/summary';

const mem = new Map<string, string>();
vi.stubGlobal('localStorage', { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0 });
const { default: i18next } = await import('./ui/i18n');
const { countText } = await import('./ui/quote/common');

function mk(n: number, plinths: number): MapSpec {
  const lines: MapSpec['lines'] = {};
  const fronts = Array.from({ length: n + plinths }, (_, i) => {
    const x0 = 100 * i, x1 = x0 + 90, pl = i >= n, y0 = pl ? 700 : 300, y1 = pl ? 760 : 690;
    lines[`t${i}`] = [[x0, y0], [x1, y0]]; lines[`b${i}`] = [[x0, y1], [x1, y1]];
    lines[`l${i}`] = [[x0, y0], [x0, y1]]; lines[`r${i}`] = [[x1, y0], [x1, y1]];
    return { id: `F${i}`, sides: [`t${i}`, `r${i}`, `b${i}`, `l${i}`], ...(pl ? { type: 'plinth', kind: 'plinth' } : { type: 'front', kind: 'door' }) };
  });
  return { lines, fronts } as MapSpec;
}
const pm = (n: number, p: number): PhotoMap[] => [{ photo: 'a', w: 1000, h: 800, map: mk(n, p) }];

describe('"N fronts + P toe kicks in the quote"', () => {
  it('English and Hebrew, one and several plinths; no plinth = the old text', async () => {
    const t = i18next.t.bind(i18next);
    await i18next.changeLanguage('en');
    expect(countText(t, 'quote.price.inQuote', 6, 1)).toBe('5 fronts + 1 toe kick in the quote');
    expect(countText(t, 'quote.price.inQuote', 7, 2)).toBe('5 fronts + 2 toe kicks in the quote');
    expect(countText(t, 'quote.price.inQuote', 5, 0)).toBe('5 fronts in the quote');
    expect(countText(t, 'quote.simple.fromMap', 6, 1)).toBe('From the map: 5 fronts + 1 toe kick');
    expect(countText(t, 'quote.simple.fromMapArea', 6, 3, { area: '2.1', unit: 'm²' })).toBe('From the map: 3 fronts + 3 toe kicks · ≈ 2.1 m²');
    await i18next.changeLanguage('he');
    expect(countText(t, 'quote.price.inQuote', 6, 1)).toBe('5 חזיתות + צוקל אחד בהצעה');
    expect(countText(t, 'quote.price.inQuote', 7, 2)).toBe('5 חזיתות + 2 צוקלים בהצעה');
    expect(countText(t, 'quote.price.inQuote', 8, 3)).toBe('5 חזיתות + 3 צוקלים בהצעה');
    expect(countText(t, 'quote.price.inQuote', 5, 0)).toBe('5 חזיתות בהצעה');
    expect(countText(t, 'quote.simple.fromMap', 6, 1)).toBe('מהמפה: 5 חזיתות + צוקל אחד');
    // the word is the one each language already uses for the part (editor kinds, legend)
    expect(t('kind.plinth')).toBe('צוקל');
    await i18next.changeLanguage('en');
    expect(t('kind.plinth')).toBe('Toe kick');
  });

  it('the counts stay as they are (plinths priced); the plinths are counted beside them', () => {
    expect(mapCounts(pm(5, 1))).toEqual({ quoted: 6, doors: 5, drawers: 0, plinths: 1 });
    const q = { scales: {}, units: 'mm' } as unknown as JobQuote;
    expect(summaryView(pm(5, 1), null, q, 'simple')).toEqual({ n: 6, beforeScale: false, plinths: 1 });
    expect(summaryView(pm(5, 1), null, q, 'calculated')).toEqual({ n: 6, beforeScale: true, plinths: 1 });
    const scaled = { scales: { a: { frontId: 'F0', widthMm: 600 } }, units: 'mm' } as unknown as JobQuote;
    expect(summaryView(pm(5, 2), null, scaled, 'calculated')).toEqual({ n: 7, beforeScale: false, plinths: 2 });
  });
});
