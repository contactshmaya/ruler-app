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
      expect(s.match(/<polygon class="mark"/g)).toHaveLength(2);
      expect(s).toContain('points="10,10 60,10 60,90 10,90"');
      expect(s).not.toContain('data-still');
    });
  }
  it('r2: an opaque white layer under each flashed front only (same points, drawn before the amber), nothing else white', () => {
    const svg = /<svg[^>]*data-testid="tap-flash"[\s\S]*?<\/svg>/.exec(html({ quads, width: 200, height: 100, still: false, key: 'k' }))![0];
    const polys = [...svg.matchAll(/<polygon class="(under|mark)" points="([^"]+)"/g)].map((m) => [m[1]!, m[2]!] as const);
    expect(polys.map(([c]) => c)).toEqual(['under', 'under', 'mark', 'mark']);   // white first, amber on top
    const want = ['10,10 60,10 60,90 10,90', '70,10 120,10 120,90 70,90'];
    expect(polys.filter(([c]) => c === 'under').map(([, p]) => p)).toEqual(want);
    expect(polys.filter(([c]) => c === 'mark').map(([, p]) => p)).toEqual(want);
    expect(svg.match(/<(rect|path|circle|image)\b/g)).toBeNull();               // no full-picture white sheet
    // a third front not flashed gets no white: the layer follows the flashed list exactly
    const one = /<svg[\s\S]*?<\/svg>/.exec(html({ quads: [quads[0]!], width: 200, height: 100, still: false, key: 'k' }))![0];
    expect(one.match(/class="under"/g)).toHaveLength(1);
  });
  it('reduced motion: a still outline (no animation class), the same fronts', () => {
    const h = html({ quads, width: 200, height: 100, still: true, key: 'model:Q1' });
    expect(h).toMatch(/<svg[^>]*class="tap-flash still"[^>]*data-still="true"|<svg[^>]*data-still="true"[^>]*class="tap-flash still"/);
    expect(h).not.toContain('class="under"');                                     // outline only: no white layer
    expect(h.match(/class="mark"/g)).toHaveLength(2);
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
    expect(css).toMatch(/\.tap-flash \.mark \{[^}]*var\(--c-select, #F5B800\)/);
    expect(css).toMatch(/animation: tap-flash 500ms/);
  });
  it('owner\'s eye r1: one amber on top, not mixed – solid outline throughout, light fill (30–40 %) so the front shows', () => {
    const rule = /\.tap-flash \.mark \{([^}]*)\}/.exec(css)![1]!;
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
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{ \.tap-flash \.mark \{ animation: none;[^}]*\} \.tap-flash \.under \{ display: none; \} \}/);
    expect(css).toMatch(/\.tap-flash\.still \.mark \{ animation: none;/);
    expect(css).toMatch(/\.tap-flash\.still \.under \{ display: none; \}/);
  });
  it('r2: the white layer is opaque white and pulses with the amber fill (same 500 ms)', () => {
    const under = /\.tap-flash \.under \{([^}]*)\}/.exec(css)![1]!;
    expect(under).toMatch(/fill: #FFFFFF; fill-opacity: 1;/);
    expect(under).toMatch(/animation: tap-flash-under 500ms/);
    expect(css).toMatch(/@keyframes tap-flash-under \{ 0% \{ opacity: 0; \} 30%, 70% \{ opacity: 1; \} 100% \{ opacity: 0; \} \}/);
  });
});

describe('every swatch goes through the flash (no hover, no press-and-hold)', () => {
  it('sim result: model and colour strips', () => {
    const s = read('./ui/sim/SimApp.tsx');
    expect(s).toMatch(/testId="sim-models"\s*\n\s*onPick=\{\(c\) => flash\.tap\(`model:/);
    // T-134 (stack fix): the colour pick may first clear a failed colour (`retry`, so a tap on the selected failed colour asks
    // again - flash.tap applies nothing then); the pick itself still goes through flash.tap, and retry only clears `failed`
    expect(s).toMatch(/testId="sim-colours"\s*\n\s*onPick=\{\(c\) => (?:\{ retry\(c\); )?flash\.tap\(`colour:/);
    expect(s).toMatch(/const retry = \(c: string\) => setFailed\(\(f\) => \{[^\n]*\}\);/);
    expect(/const retry = [^\n]*/.exec(s)![0]).not.toMatch(/setColour|setModel|flash\./);
    expect(s).not.toMatch(/onPick=\{setModel\}|onPick=\{setColour\}/);
  });
  it('editor colour preview and carpenter preview', () => {
    expect(read('./ui/App.tsx')).toMatch(/onClick=\{\(\) => flash\.tap\(c, s\.previewColor, paintTargetIds\(s\.map\)\.length/);
    // T-137 (d) (stack fix): the carpenter preview's swatch goes through tapSwatch (one tap, one render): every colour
    // change flashes first via flash.tap(c, sw.tick, targets.length, ...) and only then sets the colour (and starts its
    // render); the one path without a flash is the ticked colour itself (nothing changes on the picture, its render starts)
    const pv = read('./ui/shell/Preview.tsx');
    expect(pv).toMatch(/onClick=\{\(\) => tapSwatch\(c\)\}/);
    const tap = /const tapSwatch = \(c: string\) => \{[\s\S]*?\n  \};/.exec(pv.replace(/\r\n/g, '\n'))![0];
    expect(tap).toMatch(/what === 'render' && c\.toUpperCase\(\) === sw\.tick\) \{ setColor\(c\); makePreview\(c\); \}/);
    expect(tap).toMatch(/else if \(what === 'render'\) flash\.tap\(c, sw\.tick, targets\.length, \(\) => \{ setColor\(c\); makePreview\(c\); \}\);/);
    expect(tap).toMatch(/else if \(what === 'pick'\) flash\.tap\(c, sw\.tick, targets\.length, \(\) => setColor\(c\)\);/);
    expect(tap.match(/setColor\(c\)/g)).toHaveLength(3);
  });
  it('no hover or long-press handlers on the swatches', () => {
    const noHold = /onPointerEnter|onMouseEnter|onContextMenu|longPress/;
    for (const f of ['./ui/sim/SimApp.tsx', './ui/shell/Preview.tsx', './ui/tapFlash.tsx']) {
      expect(read(f), f).not.toMatch(noHold);
    }
    // T-135 (stack fix): App.tsx's generic Btn shows a tool's name on a long press, only with `iconOnPhone` (the snap and
    // row-move toggles). The rest of App.tsx keeps the whole-file rule, the colour swatches are plain buttons (never Btn)
    // and no swatch takes iconOnPhone.
    const app = read('./ui/App.tsx');
    const btn = /\nfunction Btn\([\s\S]*?\n\}\n/.exec(app.replace(/\r\n/g, '\n'))![0];
    expect(btn).toMatch(/const press = p\.iconOnPhone \? \{/);
    expect(app.replace(/\r\n/g, '\n').replace(btn, '\n'), './ui/App.tsx without Btn').not.toMatch(noHold);
    const swatches = /SWATCHES\.map\([\s\S]*?\n\s*\)\)\}/.exec(app)![0];
    expect(swatches).toMatch(/onClick=\{\(\) => flash\.tap\(c,/);
    expect(swatches).not.toMatch(/<Btn|iconOnPhone/);
    expect(swatches).not.toMatch(noHold);
  });
});
