// T-111 r2 (owner's eye): "1 edits" / "1 undo steps" – counts are pluralised (i18next _one keys, `count` passed).
import { describe, expect, it, vi } from 'vitest';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';

vi.stubGlobal('document', { documentElement: { lang: 'he', dir: 'rtl' } });
const { default: i18next } = await import('./ui/i18n');

describe('plurals by count (T-111 r2)', () => {
  it('English: 1 edit / 2 edits, 1 undo step / 0 undo steps', async () => {
    await i18next.changeLanguage('en');
    const t = i18next.t.bind(i18next);
    expect(t('top.edits', { n: 1, count: 1 })).toBe('1 edit');
    expect(t('top.edits', { n: 2, count: 2 })).toBe('2 edits');
    expect(t('top.edits', { n: 0, count: 0 })).toBe('0 edits');
    expect(t('undoSteps', { n: 1, count: 1 })).toBe('1 undo step');
    expect(t('undoSteps', { n: 0, count: 0 })).toBe('0 undo steps');
  });

  it('Hebrew: one, two and many', async () => {
    await i18next.changeLanguage('he');
    const t = i18next.t.bind(i18next);
    expect(t('top.edits', { n: 1, count: 1 })).toBe('תיקון אחד');
    expect(t('top.edits', { n: 2, count: 2 })).toBe('2 תיקונים');
    expect(t('top.edits', { n: 7, count: 7 })).toBe('7 תיקונים');
    expect(t('undoSteps', { n: 1, count: 1 })).toBe('צעד ביטול אחד');
    expect(t('undoSteps', { n: 3, count: 3 })).toBe('3 צעדי ביטול');
  });

  it('every count call in the editor passes count', async () => {
    const src = readFileSync(new URL('./ui/App.tsx', import.meta.url), 'utf8') as string;
    const calls = [...src.matchAll(/t\('(top\.edits|undoSteps)', \{([^}]*)\}/g)];
    expect(calls.length).toBe(4);
    for (const c of calls) expect(c[2]).toMatch(/count:/);
  });
});
