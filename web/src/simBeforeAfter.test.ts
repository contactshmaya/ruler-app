// T-115 r1 (owner's eye fix 2): on the phone the full-screen button carries its word, and the picture itself opens the
// full-screen view (what the owner tried in his demo). Rendered to static markup in both languages; synthetic data only.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';

const mem = new Map<string, string>();
vi.stubGlobal('localStorage', {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
  clear: () => mem.clear(),
});
const { default: i18next } = await import('./ui/i18n');
const { BeforeAfter } = await import('./ui/sim/BeforeAfter');

const html = (after: string | null) => renderToStaticMarkup(createElement(BeforeAfter, {
  before: 'blob:before', after, label: 'slider', beforeText: 'before', afterText: 'after', rtl: false,
}));

describe('sim before / after: full screen on the phone', () => {
  for (const [lang, m] of [['he', he], ['en', en]] as const) {
    it(`${lang}: the button shows the word at every width (no hidden label)`, async () => {
      await i18next.changeLanguage(lang);
      const h = html('blob:after');
      const btn = /<button[^>]*data-testid="sim-full-open"[^>]*>([\s\S]*?)<\/button>/.exec(h);
      expect(btn).not.toBeNull();
      expect(btn![1]).toContain(m.sim.result.full);
      expect(btn![1]).not.toMatch(/class="[^"]*\bhidden\b/);
    });
    it(`${lang}: the picture is a full-screen target too (named, a button role, focusable)`, async () => {
      await i18next.changeLanguage(lang);
      for (const after of ['blob:after', null]) {
        const pic = /<div[^>]*data-testid="sim-picture"[^>]*>/.exec(html(after));
        expect(pic, String(after)).not.toBeNull();
        expect(pic![0]).toContain('role="button"');
        expect(pic![0]).toContain(`aria-label="${m.sim.result.full}"`);
        expect(pic![0]).toContain('tabindex="0"');
      }
    });
  }
});
