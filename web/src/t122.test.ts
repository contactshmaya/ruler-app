// T-122 (D-276 b, D-277): the carpenter's summary bar (map, preview, quote), the sim's model / colour chips (also on the
// shared picture), picture first and the turn-sideways hint. Synthetic maps and configs only; static renders in he + en.
// @ts-expect-error -- no Node types in this web project; vitest runs in Node (CSS imports are empty there)
import { readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import he from '../messages/he.json';
import en from '../messages/en.json';
import type { MapSpec } from './core/schema';
import type { KitchenDoc } from './core/kitchen';
import type { JobQuote, PhotoMap } from './core/quoteFlow';
import { phoneUpright, showTurnHint, summaryCount, summaryOnStep, summaryView } from './core/summary';
import { watermarkChips, watermarkLines, type SimConfig } from './core/sim';

const raw = import.meta.glob(['./ui/**/*.tsx', './adapters/orientation.ts'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const file = (f: string) => { const x = raw[`./${f}`]; if (x === undefined) throw new Error(`no ${f}`); return x; };

const mem = new Map<string, string>();
const store = {
  get length() { return mem.size; },
  key: (i: number) => [...mem.keys()][i] ?? null,
  getItem: (k: string) => mem.get(k) ?? null,
  setItem: (k: string, v: string) => void mem.set(k, v),
  removeItem: (k: string) => void mem.delete(k),
  clear: () => mem.clear(),
};
vi.stubGlobal('localStorage', store);
const { default: i18next } = await import('./ui/i18n');
const { TurnHintView } = await import('./ui/TurnHint');
const { BeforeAfter } = await import('./ui/sim/BeforeAfter');

type R = [id: string, x0: number, extra?: Record<string, unknown>];
function mk(rects: R[]): MapSpec {
  const lines: MapSpec['lines'] = {};
  const fronts = rects.map(([id, x0, extra]) => {
    lines[`${id}t`] = [[0, 400], [10, 400]]; lines[`${id}b`] = [[0, 750], [10, 750]];
    lines[`${id}l`] = [[x0, 0], [x0, 10]]; lines[`${id}r`] = [[x0 + 300, 0], [x0 + 300, 10]];
    return { id, type: 'front', kind: 'door', sides: [`${id}t`, `${id}r`, `${id}b`, `${id}l`], ...(extra ?? {}) };
  });
  return { lines, fronts } as MapSpec;
}
const maps = (): PhotoMap[] => [
  { photo: 'p1', w: 1000, h: 800, map: mk([['A', 100], ['B', 500], ['F', 820, { type: 'appliance' }]]) },
  { photo: 'p2', w: 1000, h: 800, map: mk([['A', 100], ['B', 500], ['K', 820, { quote: false, not_quoted: 'paint_only' }]]) },
];

describe('summary count: the fronts the quote uses', () => {
  it('quoted fronts of every mapped photo; appliances and paint-only fronts are not counted', () => {
    expect(summaryCount(maps(), null)).toBe(4);
    expect(summaryCount([], null)).toBe(0);
  });
  it('a front seen in two photos (linked in the kitchen) counts once', () => {
    const doc: KitchenDoc = { v: 1, order: ['p1', 'p2'], pairs: [],
      fronts: [{ gid: 1, sightings: [{ photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' }] }] };
    expect(summaryCount(maps(), doc)).toBe(3);
  });
  it('r2: the bar shows the quote screen\'s own number, or the map\'s marked "before scale" (never two numbers unexplained)', () => {
    const q = (scales: JobQuote['scales']) => ({ scales, units: 'mm' } as unknown as JobQuote);
    const both = { p1: { frontId: 'A', widthMm: 600 }, p2: { frontId: 'A', widthMm: 600 } } as unknown as JobQuote['scales'];
    // simple quote: the simple screen's count, no note
    expect(summaryView(maps(), null, q({}), 'simple')).toEqual({ n: 4, beforeScale: false, plinths: 0 });
    // calculated, nothing scaled: the price screen cannot count yet -> the map's count, said to be before the scale
    expect(summaryView(maps(), null, q({}), 'calculated')).toEqual({ n: 4, beforeScale: true, plinths: 0 });
    // calculated, one of two photos scaled: still before the scale (the price screen would count photo 1 only)
    expect(summaryView(maps(), null, q({ p1: both.p1! } as JobQuote['scales']), 'calculated')).toEqual({ n: 4, beforeScale: true, plinths: 0 });
    // calculated, all scaled: exactly the price screen's count (jobFronts, class quoted), kitchen fronts once
    expect(summaryView(maps(), null, q(both), 'calculated')).toEqual({ n: 4, beforeScale: false, plinths: 0 });
    const doc: KitchenDoc = { v: 1, order: ['p1', 'p2'], pairs: [],
      fronts: [{ gid: 1, sightings: [{ photo: 'p1', front: 'B' }, { photo: 'p2', front: 'A' }] }] };
    expect(summaryView(maps(), doc, q(both), 'calculated')).toEqual({ n: 3, beforeScale: false, plinths: 0 });
    for (const m of [he, en]) expect(m.shell.summary.beforeScale.length).toBeGreaterThan(0);
    expect(file('ui/shell/SummaryBar.tsx')).toMatch(/summaryView\(maps, kitchen, quote, kindOf\(settings, quote\)\)/);
  });
  it('r2: nothing tappable under the bar: the screen ends with the bar\'s full height (safe area included)', () => {
    const css = readFileSync(new URL('./ui/shell/shell.css', import.meta.url), 'utf8') as string;
    expect(css).toMatch(/--sumbar-room: calc\(var\(--sumbar-h\) \+ env\(safe-area-inset-bottom\)\)/);
    // r3 upright phone: the bar is in the page flow after the content, never fixed or sticky (covers nothing, first view too)
    const code = css.replace(/\/\*[\s\S]*?\*\//g, '');
    expect(code).toMatch(/@media \(max-width: 599px\) \{ \.shell \.sumbar \{ position: static; \} \}/);
    expect(code).not.toMatch(/\.sumbar[^{]*\{[^}]*position: (fixed|sticky)/);
    // tablet: the scrolling content ends with that room too
    expect(css).toMatch(/> \.content \{ padding-block-end: calc\(var\(--s-4\) \+ var\(--sumbar-room\)\); \}/);
  });
  it('the bar is on every carpenter quote step, never on the customer estimate', () => {
    expect((['scale', 'price', 'measure', 'openings', 'elevation'] as const).every(summaryOnStep)).toBe(true);
    expect(summaryOnStep('estimate')).toBe(false);
  });
});

describe('bar on exactly the map, preview and quote screens', () => {
  const src = (f: string) => file(`ui/${f}`);
  it('map (editor route), preview and quote route draw it', () => {
    for (const f of ['shell/EditorRoute.tsx', 'shell/Preview.tsx', 'quote/QuoteRoute.tsx']) expect(src(f), f).toMatch(/<SummaryBar\b/);
  });
  it('the map editor\'s (dark) bar stays off phones: the editor keeps its photo-first share there (T-048)', () => {
    expect(src('shell/SummaryBar.tsx')).toMatch(/dark \? 'phone:hidden /);
    expect(src('shell/EditorRoute.tsx')).toMatch(/<SummaryBar job=\{job\} dark load \/>/);
  });
  it('no other screen draws it', () => {
    for (const f of ['shell/Jobs.tsx', 'shell/Photos.tsx', 'shell/Processing.tsx', 'shell/Kitchen.tsx', 'shell/Login.tsx',
      'quote/Estimate.tsx', 'quote/Settings.tsx', 'sim/SimApp.tsx', 'ReviewScreen.tsx']) expect(src(f), f).not.toMatch(/SummaryBar/);
  });
  it('reuses the quote\'s own count text and has its two new words in both languages', () => {
    // T-137 c: through the one count text (countText) the price screen uses too – "N fronts + P toe kicks"
    expect(src('shell/SummaryBar.tsx')).toContain("countText(t, 'quote.price.inQuote', v.n, v.plinths)");
    expect(src('quote/Price.tsx')).toContain("countText(t, 'quote.price.inQuote', quoted.length, n('plinth'))");
    for (const m of [he, en]) {
      expect(m.shell.summary.label.length).toBeGreaterThan(0);
      expect(m.shell.summary.list.length).toBeGreaterThan(0);
    }
  });
});

describe('turn-sideways hint (D-277)', () => {
  it('upright phones only: never a tablet (upright or not), never a sideways phone', () => {
    expect(phoneUpright({ w: 390, h: 844 })).toBe(true);
    expect(phoneUpright({ w: 360, h: 740 })).toBe(true);
    expect(phoneUpright({ w: 844, h: 390 })).toBe(false);
    expect(phoneUpright({ w: 744, h: 1133 })).toBe(false);   // iPad mini upright
    expect(phoneUpright({ w: 1024, h: 1366 })).toBe(false);
    expect(phoneUpright({ w: 1366, h: 1024 })).toBe(false);
    expect(phoneUpright({ w: 0, h: 0 })).toBe(false);
  });
  it('closed = gone', () => {
    expect(showTurnHint({ w: 390, h: 844 }, false)).toBe(true);
    expect(showTurnHint({ w: 390, h: 844 }, true)).toBe(false);
  });
  it('closed once stays closed for the visit, and every open hint hears it', async () => {
    const ss = new Map<string, string>();
    vi.stubGlobal('sessionStorage', { getItem: (k: string) => ss.get(k) ?? null, setItem: (k: string, v: string) => void ss.set(k, v) });
    const { turnHint } = await import('./adapters/orientation');
    expect(turnHint.closed()).toBe(false);
    let heard = 0;
    const off = turnHint.onChange(() => { heard++; });
    turnHint.close();
    off();
    expect([turnHint.closed(), heard, [...ss.values()]]).toEqual([true, 1, ['1']]);
  });
  for (const [lang, m] of [['he', he], ['en', en]] as const) {
    it(`${lang}: the hint text and a named close button, as a note in the flow (never a block over the screen)`, async () => {
      await i18next.changeLanguage(lang);
      const h = renderToStaticMarkup(createElement(TurnHintView, { onClose: () => undefined }));
      expect(h).toContain(m.turnHint.text);
      expect(h).toMatch(new RegExp(`<button[^>]*aria-label="${m.turnHint.close}"`));
      expect(h).toContain('role="note"');
      expect(h).not.toMatch(/\b(fixed|absolute|inset-0)\b/);
      expect(h).not.toMatch(/role="(dialog|alertdialog)"/);
    });
  }
  it('orientation is read in an adapter with the native-migration tag, not in the screens', () => {
    const a = file('adapters/orientation.ts');
    expect(a.split('\n')[0]).toMatch(/^\/\/ @NATIVE_MIGRATION orientation:/);
    const ui = file('ui/TurnHint.tsx');
    expect(ui).not.toMatch(/\b(window|matchMedia|sessionStorage|innerWidth)\b/);
  });
});

describe('sim chips: the chosen model and colour under the picture and on the shared picture', () => {
  const cfg = {
    id: 'demo', name: { he: 'מטבחי דוגמה', en: 'Sample Kitchens' }, theme: { primary: '#2F4858', accent: '#C8A96A', background: '#F6F4EF', text: '#1D232A' },
    models: [{ code: 'Q101', name: { he: 'חלקה', en: 'Flat' }, profile: 'flat' }],
    colours: [{ code: 'P110', name: { he: 'לבן', en: 'White' }, hex: '#F2F1EC' }], lead_colour: 'P110',
    services: { auto_map: true, render: true, capped: false }, gallery: false,
  } as SimConfig;
  it('the shared picture names both chips (the codes line stays as it was)', () => {
    expect(watermarkChips(cfg, 'he', 'Q101', 'P110')).toBe('חלקה · לבן');
    expect(watermarkChips(cfg, 'en', 'Q101', 'P110')).toBe('Flat · White');
    expect(watermarkChips(cfg, 'en', null, 'P110')).toBe('White');
    expect(watermarkChips(cfg, 'en', 'nope', null)).toBe('');
    expect(watermarkLines(cfg, 'en', 'Q101', 'P110')).toEqual(['Sample Kitchens', 'Q101 · P110']);
  });
  it('the result passes the chips to the picture, and the share band gets their names', () => {
    const s = file('ui/sim/SimApp.tsx');
    expect(s).toMatch(/chips=\{<ChosenChips /);
    expect(s).toMatch(/chips: watermarkChips\(cfg, lang, model, colour\)/);
    expect(s).toMatch(/<TurnHint /);
    expect(file('ui/sim/SimFull.tsx')).toMatch(/<TurnHint dark /);
  });
  for (const lang of ['he', 'en'] as const) {
    it(`${lang}: chips sit under the picture and its slider (never over the picture)`, async () => {
      await i18next.changeLanguage(lang);
      const chips = createElement('div', { 'data-testid': 'sim-chips' }, 'X');
      const h = renderToStaticMarkup(createElement(BeforeAfter, { before: 'blob:b', after: 'blob:a', label: 'l', beforeText: 'b', afterText: 'a', rtl: lang === 'he', chips }));
      const pic = h.indexOf('data-testid="sim-picture"'), slider = h.indexOf('data-testid="sim-slider"'), at = h.indexOf('data-testid="sim-chips"');
      expect(pic).toBeGreaterThan(-1);
      expect(at).toBeGreaterThan(slider);
      expect(slider).toBeGreaterThan(pic);
    });
  }
  it('picture first: on an upright phone the picture runs edge to edge', () => {
    const h = renderToStaticMarkup(createElement(BeforeAfter, { before: 'blob:b', after: null, label: 'l', beforeText: 'b', afterText: 'a', rtl: false }));
    expect(/<div[^>]*data-testid="sim-picture"[^>]*>/.exec(h)![0]).toMatch(/pport:-mx-4 pport:w-\[calc\(100%\+2rem\)\]/);
  });
  it('the chip words exist in both languages', () => {
    for (const m of [he, en]) expect(m.sim.result.chosen.length).toBeGreaterThan(0);
  });
});
