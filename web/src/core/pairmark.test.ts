// T-164 (rulebook mismatch a6; D-71, D-72, D-73): the editor's pair mark on a front's label.
// D-71: two doors on either side of one cabinet = "|" (same width, sure); doors / drawers stacked with a larger part =
// "=" (sure); drawers touching in a tower, no larger part = "≈" (probably, check). D-73: labels keep "=" / "≈" / "|".
// Drawing only: the pairs themselves (sizePairs) are unchanged.
import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { pairLabel, pairMark, pairOf, sizePairs } from './rules';

const h = (y: number): [[number, number], [number, number]] => [[0, y], [1200, y]];
const v = (x: number): [[number, number], [number, number]] => [[x, 0], [x, 1000]];

// door pair L | R over a full-width drawer DR (x 0–800); oven column (x 900–1100): oven, drawers A = B;
// a tower without a larger part (x 1200–1400): drawers T1 ≈ T2; a lone door X (x 1500–1700)
const MAP: MapSpec = {
  lines: {
    x0: v(0), x395: v(395), x800: v(800), x900: v(900), x1100: v(1100), x1200: v(1200), x1400: v(1400),
    x1500: v(1500), x1700: v(1700),
    y0: h(0), y100: h(100), y500: h(500), y650: h(650), y700: h(700), y795: h(795), y850: h(850),
  },
  fronts: [
    { id: 'L', type: 'front', kind: 'door', sides: ['y0', 'x395', 'y500', 'x0'] },
    { id: 'R', type: 'front', kind: 'door', sides: ['y0', 'x800', 'y500', 'x395'] },
    { id: 'DR', type: 'front', kind: 'drawer', sides: ['y500', 'x800', 'y700', 'x0'] },
    { id: 'OV', type: 'appliance', kind: 'appliance', sides: ['y100', 'x1100', 'y500', 'x900'] },
    { id: 'A', type: 'front', kind: 'drawer', sides: ['y500', 'x1100', 'y650', 'x900'] },
    { id: 'B', type: 'front', kind: 'drawer', sides: ['y650', 'x1100', 'y795', 'x900'] },
    { id: 'T1', type: 'front', kind: 'drawer', sides: ['y500', 'x1400', 'y650', 'x1200'] },
    { id: 'T2', type: 'front', kind: 'drawer', sides: ['y650', 'x1400', 'y795', 'x1200'] },
    { id: 'X', type: 'front', kind: 'door', sides: ['y100', 'x1700', 'y850', 'x1500'] },
  ],
};

const pairs = sizePairs(MAP);
const mark = (id: string) => { const p = pairOf(pairs, id); return p ? pairMark(p) : null; };

describe('T-164 pair mark (D-71 / D-73)', () => {
  it('two doors side by side of one cabinet show "|" on both labels', () => {
    expect([mark('L'), mark('R')]).toEqual(['|', '|']);
  });

  it('stacked fronts beside a larger part keep "="; touching drawers without one keep "≈"', () => {
    expect([mark('A'), mark('B')]).toEqual(['=', '=']);
    expect([mark('T1'), mark('T2')]).toEqual(['≈', '≈']);
  });

  it('a front with no pair has no mark', () => {
    expect([mark('X'), mark('DR'), mark('OV')]).toEqual([null, null, null]);
  });

  it('the label text: the mark, a no-break space, then the other front\'s name; nothing without a pair', () => {
    const name = (id: string) => `#${id}`;
    expect(pairLabel(pairOf(pairs, 'L'), name)).toBe(' |\u00a0#R');
    expect(pairLabel(pairOf(pairs, 'B'), name)).toBe(' =\u00a0#A');
    expect(pairLabel(pairOf(pairs, 'T2'), name)).toBe(' ≈\u00a0#T1');
    expect(pairLabel(pairOf(pairs, 'X'), name)).toBe('');
  });

  it('r2 (owner\'s eye): the mark never touches the number – "Door | 1", never "Door |1" (read as "11")', () => {
    for (const id of ['L', 'R', 'A', 'B', 'T1', 'T2']) {
      const text = pairLabel(pairOf(pairs, id), (x) => String(x.length + 9));   // two-digit names, e.g. 10 / 11
      expect(text).toMatch(/^ [|=≈]\u00a0\d{2}$/);
    }
  });

  it('drawing only: the pairs found are unchanged', () => {
    expect(pairs).toEqual([
      { a: 'L', b: 'R', diff: 0.02, axis: 'w', sure: true },
      { a: 'A', b: 'B', diff: 0.03, axis: 'h', sure: true },
      { a: 'T1', b: 'T2', diff: 0.03, axis: 'h', sure: false },
    ]);
  });
});
