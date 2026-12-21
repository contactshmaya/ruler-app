import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { hitFront, quad } from './geom';
import { cornersOutside, inQuote, partsToCheck, setFront, squareFront, toggleBehind } from './quote';
import { addFrontCorners } from './ops';

const PHOTO = { w: 1000, h: 800 };
const WIDE = { w: 1200, h: 740 };   // only S's bottom-right corner (y 760) is outside

// F1 is a wide door; R is a drawer column in front of part of it; S sticks out past the right photo edge
const MAP: MapSpec = {
  lines: {
    T: [[0, 100], [1200, 100]], B: [[0, 500], [1200, 500]],
    A: [[100, 0], [100, 800]], C: [[500, 0], [500, 800]],
    RT: [[0, 200], [1200, 200]], RB: [[0, 450], [1200, 450]], RL: [[300, 0], [300, 800]], RR: [[400, 0], [400, 800]],
    ST: [[900, 300], [1100, 300]], SB: [[900, 700], [1100, 760]], SL: [[900, 0], [900, 800]], SR: [[1100, 0], [1100, 800]],
  },
  fronts: [
    { id: 'F1', type: 'front', kind: 'door', sides: ['T', 'C', 'B', 'A'] },
    { id: 'R', type: 'front', kind: 'drawer', sides: ['RT', 'RR', 'RB', 'RL'] },
    { id: 'S', type: 'panel', kind: 'panel', sides: ['ST', 'SR', 'SB', 'SL'] },
    { id: 'OV', type: 'appliance', sides: ['RT', 'SL', 'RB', 'C'] },
  ],
};

describe('quote marks (owner feedback 2026-12-05, I6–I9)', () => {
  it('I6: door / drawer / panel are in the quote unless left out; appliances are not', () => {
    expect(MAP.fronts.map(inQuote)).toEqual([true, true, true, false]);
    const m = setFront(MAP, 'F1', { quote: false });
    expect(inQuote(m.fronts[0]!)).toBe(false);
  });

  it('I7: squaring moves the corner outside the photo so opposite sides are parallel; neighbours untouched', () => {
    const m = squareFront(MAP, 'S', WIDE)!;
    const q = quad(m, m.fronts.find((f) => f.id === 'S')!)!;
    // bottom-right was (1100, 760), outside; parallelogram from TL(900,300) TR(1100,300) BL(900,700) → (1100,700)
    expect(q[2]![0]).toBeCloseTo(1100, 1);
    expect(q[2]![1]).toBeCloseTo(700, 1);
    // SR was S's own line (unshared) → updated in place; OV's line SL unchanged
    expect(m.lines.SL).toEqual(MAP.lines.SL);
  });

  it('I7: a shared side gets its own line, so the neighbour does not move', () => {
    const base: MapSpec = structuredClone(MAP);
    base.fronts.push({ id: 'X', type: 'front', kind: 'door', sides: ['SB', 'SR', 'B', 'SL'] });   // uses SB, SR
    const m = squareFront(base, 'S', WIDE)!;
    const s = m.fronts.find((f) => f.id === 'S')!;
    expect(s.sides[1]).not.toBe('SR');
    expect(m.lines.SR).toEqual(base.lines.SR);
    expect(m.lines.SB).toEqual(base.lines.SB);
  });

  it('I7: 4 corner taps reaching past the photo give parallel sides (store squares them)', () => {
    const r = addFrontCorners(MAP, [[600, 600], [1050, 600], [1050, 790], [600, 730]], 2)!;
    const q = quad(r.map, r.map.fronts.find((f) => f.id === r.id)!)!;
    expect(cornersOutside(q, WIDE)).toBe(1);
    const sq = squareFront(r.map, r.id, WIDE)!;
    const p = quad(sq, sq.fronts.find((f) => f.id === r.id)!)!;
    // opposite sides parallel: p0 + p2 = p1 + p3
    expect(p[0]![0] + p[2]![0]).toBeCloseTo(p[1]![0] + p[3]![0], 1);
    expect(p[0]![1] + p[2]![1]).toBeCloseTo(p[1]![1] + p[3]![1], 1);
  });

  it('I8: F1 behind R; a tap on the overlap picks R; no loops', () => {
    expect(hitFront(MAP, [350, 300])).toBe('R');          // smaller front wins anyway
    const m = toggleBehind(MAP, 'F1', 'R')!;
    expect(m.fronts[0]!.behind).toEqual(['R']);
    expect(hitFront(m, [350, 300])).toBe('R');
    expect(hitFront(m, [200, 300])).toBe('F1');           // the uncovered part of F1
    expect(toggleBehind(m, 'R', 'F1')).toBeNull();        // R can't also be behind F1
    expect(toggleBehind(m, 'F1', 'R')!.fronts[0]!.behind).toBeUndefined();   // tap again = undo
  });

  it('I9: parts outside the photo or behind others are listed until confirmed or left out', () => {
    const m = toggleBehind(MAP, 'F1', 'R')!;
    expect(partsToCheck(m, PHOTO)).toEqual([
      { id: '', reasons: ['noPlinth'], outside: 0 },            // rule I11 (no plinth in this test map)
      { id: 'F1', reasons: ['behind'], outside: 0 },
      { id: 'S', reasons: ['outside'], outside: 2 },
    ]);
    const ok = setFront(setFront(m, 'F1', { checked: true }), 'S', { quote: false });
    expect(partsToCheck({ ...ok, no_plinth: true }, PHOTO)).toEqual([]);
  });
});
