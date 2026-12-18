// T-009d round 2: one size formatter for every screen – whole mm, width first in both reading directions.
import { describe, expect, it } from 'vitest';
import { formatMm, sizeText } from './numbers';

const plain = (s: string) => s.replace(/[⁦-⁩]/g, '');

describe('size formatting', () => {
  it('whole mm, never a long fraction (633.3333333333334 → 633)', () => {
    expect(formatMm(633.3333333333334, 'en')).toBe('633');
    expect(formatMm(633.3333333333334, 'he')).toBe('633');
    expect(formatMm(716.6, 'en')).toBe('717');
    expect(formatMm(1200, 'en')).toBe('1,200');
    expect(plain(sizeText(600, 633.3333333333334, 'en', true))).toBe('≈ 600 × 633');
  });

  it('width × height in reading order: each number isolated, the width first in the text in both languages', () => {
    for (const lang of ['en', 'he']) {
      const s = sizeText(600, 717, lang, true);
      // logical order = reading order: in an RTL run the first number stands on the right and is read first
      expect(s).toBe('≈ ⁦600⁩ × ⁦717⁩');
      expect(s.indexOf('600')).toBeLessThan(s.indexOf('717'));
    }
    expect(plain(sizeText(600, 717, 'he'))).toBe('600 × 717');   // measured: no ≈
  });
});
