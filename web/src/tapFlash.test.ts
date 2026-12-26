// T-121 (D-276 a): the swatch tap flash on the sim result, the editor's colour preview and the carpenter's preview.
// Static markup + source checks; synthetic data only.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
// @ts-expect-error -- no Node types in this web project; vitest runs in Node
import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';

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
const read = (p: string): string => readFileSync(new URL(p, import.meta.url), "utf8");

const quads: [number, number][][] = [[[10, 10], [60, 10], [60, 90], [10, 90]], [[70, 10], [120, 10], [120, 90], [70, 90]]];
const html = (flash: Parameters<typeof BeforeAfter>[0]['flash'], rtl = false) => renderToStaticMarkup(createElement(BeforeAfter, {
  before: 'blob:before', after: 'blob:after', label: 'slider', beforeText: 'before', afterText: 'after', rtl, flash,
}));

describe('sim result: the flash over the picture', () => {
  for (const lang of ['he', 'en'] as const) {
    it(`${lang}: one amber outline per front the choice paints, in work image px, inside the picture`, async () => {
      await i18next.changeLanguage(lang);
      const h = html({ quads, width: 200, height: 100, still: false, key: 'colour:P1' }, lang === 'he');
      const svg = /<div[^>]*data-testid="sim-picture"[\s\S]*?(<svg[^>]*data-testid="tap-flash"[\s\S]*?<\/svg>)/.exec(h);
      expect(svg).not.toBeNull();
      const s = svg![1]!;
      expect(s).toContain('viewBox="0 0 200 100"');
      expect(s).toContain('preserveAspectRatio="xMidYMid meet"');
      expect(s.match(/<polygon /g)).toHaveLength(2);
      expect(s).toContain('points="10,10 60,10 60,90 10,90"');
      expect(s).not.toContain('data-still');
    });
  }
  it('reduced motion: a still outline (no animation class), the same fronts', () => {
    const h = html({ quads, width: 200, height: 100, still: true, key: 'model:Q1' });
    expect(h).toMatch(/<svg[^>]*class="tap-flash still"[^>]*data-still="true"|<svg[^>]*data-still="true"[^>]*class="tap-flash still"/);
  });
  it('no flash, or nothing to flash: no overlay', () => {
    expect(html(null)).not.toContain('tap-flash');
    expect(html({ quads: [], width: 200, height: 100, still: false, key: 'x' })).not.toContain('tap-flash');
  });
});

describe('the flash look: design base amber, reduced motion respected', () => {
  const css = read('./index.css');
  it('uses the selection token (#F5B800, as shell.css --c-select) and lasts FLASH_MS', () => {
    expect(read('./ui/shell/shell.css')).toContain('--c-select: #F5B800');
    expect(css).toMatch(/\.tap-flash polygon \{[^}]*var\(--c-select, #F5B800\)/);
    expect(css).toMatch(/animation: tap-flash 500ms/);
  });
  it('owner\'s eye r1: one amber on top, not mixed – solid outline throughout, light fill (30–40 %) so the front shows', () => {
    const rule = /\.tap-flash polygon \{([^}]*)\}/.exec(css)![1]!;
    expect(rule).toMatch(/stroke: var\(--c-select, #F5B800\)/);
    expect(rule).toMatch(/stroke-opacity: 1;/);
    expect(css).toMatch(/\.tap-flash \{[^}]*mix-blend-mode: normal;/);
    const kf = /@keyframes tap-flash \{([\s\S]*?)\}\s*\}/.exec(css)![1]!;
    expect(kf).not.toMatch(/stroke-opacity/);                                   // the outline never fades
    const fills = [...kf.matchAll(/fill-opacity: ([\d.]+)/g)].map((m) => Number(m[1]));
    expect(Math.max(...fills)).toBeGreaterThanOrEqual(0.3);
    expect(Math.max(...fills)).toBeLessThanOrEqual(0.4);
  });
  it('prefers-reduced-motion: no animation, an outline', () => {
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{ \.tap-flash polygon \{ animation: none;/);
    expect(css).toMatch(/\.tap-flash\.still polygon \{ animation: none;/);
  });
});

describe('every swatch goes through the flash (no hover, no press-and-hold)', () => {
  it('sim result: model and colour strips', () => {
    const s = read('./ui/sim/SimApp.tsx');
    expect(s).toMatch(/testId="sim-models"\s*\n\s*onPick=\{\(c\) => flash\.tap\(`model:/);
    expect(s).toMatch(/testId="sim-colours"\s*\n\s*onPick=\{\(c\) => flash\.tap\(`colour:/);
    expect(s).not.toMatch(/onPick=\{setModel\}|onPick=\{setColour\}/);
  });
  it('editor colour preview and carpenter preview', () => {
    expect(read('./ui/App.tsx')).toMatch(/onClick=\{\(\) => flash\.tap\(c, s\.previewColor, paintTargetIds\(s\.map\)\.length/);
    expect(read('./ui/shell/Preview.tsx')).toMatch(/onClick=\{\(\) => flash\.tap\(c, color, targets\.length, \(\) => setColor\(c\)\)\}/);
  });
  it('no hover or long-press handlers on the swatches', () => {
    for (const f of ['./ui/sim/SimApp.tsx', './ui/App.tsx', './ui/shell/Preview.tsx', './ui/tapFlash.tsx']) {
      expect(read(f), f).not.toMatch(/onPointerEnter|onMouseEnter|onContextMenu|longPress/);
    }
  });
});
