// T-141 owner's eye FIX (D-301): a design's made-up code is not shown (show_code false), a light colour chip gets a
// visible ring, and the model / colour rows wrap so every chip is in view. Synthetic configs only.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { lightChip, shownModelCode, watermarkLines, type SimColour, type SimConfig, type SimModel } from './core/sim';

const raw = import.meta.glob(['./ui/sim/SimApp.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const app = raw['./ui/sim/SimApp.tsx']!;
const { ChosenChips } = await import('./ui/sim/SimApp');

const flat: SimModel = { code: 'CT-ACRYL', name: { he: 'אקריל', en: 'Acryl' }, profile: 'flat' };
const shaker: SimModel = { code: 'SHAKER', name: { he: 'שייקר', en: 'Shaker' }, profile: 'frame', show_code: false };
const greige: SimColour = { code: 'AC18', name: { he: "גרייז'", en: 'Greige' }, hex: '#F3E9D4' };
const cfg = { name: { he: 'יצרן', en: 'Maker' }, models: [flat, shaker], colours: [greige] } as unknown as SimConfig;

describe('T-141 model codes', () => {
  it('a model with show_code false shows no code; the default and true show it', () => {
    expect(shownModelCode(shaker)).toBeNull();
    expect(shownModelCode(flat)).toBe('CT-ACRYL');
    expect(shownModelCode({ ...flat, show_code: true })).toBe('CT-ACRYL');
  });

  it('the saved picture band leaves the hidden code out, keeps the colour code and a shown model code', () => {
    expect(watermarkLines(cfg, 'en', 'SHAKER', 'AC18')).toEqual(['Maker', 'AC18']);
    expect(watermarkLines(cfg, 'en', 'CT-ACRYL', 'AC18')).toEqual(['Maker', 'CT-ACRYL · AC18']);
  });

  it('the chosen-design pill reads "Shaker", not "Shaker SHAKER"', () => {
    const html = renderToStaticMarkup(createElement(ChosenChips, {
      model: shaker, colour: greige, lang: 'en', swatch: () => ({}), label: { group: 'g', model: 'm', colour: 'c' } }));
    expect(html).toContain('Shaker');
    expect(html).not.toContain('>SHAKER<');
    expect(html).toContain('>AC18<');
  });

  it('the strips show a code only through shownModelCode (colours keep theirs)', () => {
    expect(app).toMatch(/codeOf/);
    expect(app).not.toMatch(/>\{x\.code\}</);
  });
});

describe('T-141 light chips and wrapping rows', () => {
  it('light colours (Greige, Antique white) get the stronger ring; mid and dark ones do not', () => {
    expect(lightChip('#F3E9D4')).toBe(true);
    expect(lightChip('#F6F6F7')).toBe(true);
    expect(lightChip('#BEA795')).toBe(false);
    expect(lightChip('#414D43')).toBe(false);
    expect(lightChip('bad')).toBe(false);
  });

  it('the model and colour strips wrap into rows instead of scrolling sideways', () => {
    const strip = app.slice(app.indexOf('function Strip'), app.indexOf('export function ChosenChips'));
    expect(strip).toMatch(/flex flex-wrap gap-2/);
    expect(strip).not.toMatch(/overflow-x-auto/);
  });
});

describe('T-141 owner\'s eye r2: the result fits the landscape tablet', () => {
  it('the picture is a little lower on a landscape tablet, so the two buttons stay in view', () => {
    const ba = (import.meta.glob(['./ui/sim/BeforeAfter.tsx'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>)['./ui/sim/BeforeAfter.tsx']!;
    expect(ba).toMatch(/big:landscape:max-h-\[50dvh\]/);
  });
});
