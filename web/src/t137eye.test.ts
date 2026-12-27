// T-137 owner's eye (12-28): the kitchen view's count uses the bar's split ("16 fronts + 1 toe kick"), the preview's
// seconds say «שנייה אחת» for one, and the colour's name sits above the swatches (under them it fell below a phone's
// edge). Strings and source order only; synthetic, no photos.
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';

const mem = new Map<string, string>();
vi.stubGlobal('localStorage', { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k), clear: () => mem.clear(), key: () => null, length: 0 });
const { default: i18next } = await import('./ui/i18n');
const { countText } = await import('./ui/quote/common');
const src = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8') as string;

describe('owner\'s eye fixes', () => {
  it('kitchen header: the same split as the bar, he + en', async () => {
    const t = i18next.t.bind(i18next);
    await i18next.changeLanguage('en');
    expect(countText(t, 'shell.kitchen.count', 17, 1)).toBe('16 fronts + 1 toe kick in the kitchen');
    expect(countText(t, 'shell.kitchen.count', 18, 2)).toBe('16 fronts + 2 toe kicks in the kitchen');
    expect(countText(t, 'shell.kitchen.count', 16, 0)).toBe('16 fronts in the kitchen');
    await i18next.changeLanguage('he');
    expect(countText(t, 'shell.kitchen.count', 17, 1)).toBe('16 חזיתות + צוקל אחד במטבח');
    expect(countText(t, 'shell.kitchen.count', 18, 2)).toBe('16 חזיתות + 2 צוקלים במטבח');
    expect(countText(t, 'shell.kitchen.count', 16, 0)).toBe('16 חזיתות במטבח');
    const k = src('./ui/shell/Kitchen.tsx');
    expect(k).toContain("countText(t, 'shell.kitchen.count', doc.fronts.length, plinths)");
    expect(k).not.toContain("t('shell.kitchen.count', { n: doc.fronts.length })");
  });

  it('seconds: singular in both languages', async () => {
    const t = i18next.t.bind(i18next);
    await i18next.changeLanguage('he');
    expect(t('shell.preview.seconds', { count: 1 })).toBe('שנייה אחת');
    expect(t('shell.preview.seconds', { count: 2 })).toBe('2 שניות');
    expect(t('shell.preview.seconds', { count: 12 })).toBe('12 שניות');
    await i18next.changeLanguage('en');
    expect(t('shell.preview.seconds', { count: 1 })).toBe('1 s');
    expect(t('shell.preview.seconds', { count: 12 })).toBe('12 s');
    expect(src('./ui/shell/Preview.tsx')).toContain("t('shell.preview.seconds', { count: secs })");
  });

  it('"Preview – not a measurement" stays on while painting, when done and after a reopen (phone + tablet: one stage)', async () => {
    const { previewTag } = await import('./core/previews');
    expect(previewTag(null, true)).toBe(true);              // first render painting: no picture yet
    expect(previewTag('blob:old', true)).toBe(true);        // a second colour painting over the last picture
    expect(previewTag('blob:new', false)).toBe(true);       // done / reopened / back from another photo
    expect(previewTag(null, false)).toBe(false);            // the plain photo, no preview yet: no tag
    const p = src('./ui/shell/Preview.tsx').replace(/\r\n/g, '\n');
    const tags = p.split('\n').filter((l) => l.includes('data-label="preview"'));
    expect(tags).toHaveLength(1);                           // one tag for every size and language
    expect((tags[0] ?? '').trim().startsWith('{previewTag(render.url, busy) && <span')).toBe(true);
    for (const lang of ['en', 'he']) { await i18next.changeLanguage(lang); expect(i18next.t('label.preview')).not.toBe('label.preview'); }
  });

  it('the colour name comes before the swatches, on a line of its own', () => {
    const p = src('./ui/shell/Preview.tsx');
    const label = p.indexOf('data-picture-colour='), sw = p.indexOf('<div className="swatches"');
    expect(label).toBeGreaterThan(0);
    expect(label).toBeLessThan(sw);
    expect(src('./ui/shell/shell.css')).toMatch(/\.preview-colour-name\s*\{\s*flex-basis:\s*100%/);
  });
});
