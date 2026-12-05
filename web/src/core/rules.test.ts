import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { frontKind } from './ops';
import { partsToCheck, setFront } from './quote';
import { pairOf, plinthMissing, sizePairs, underSink } from './rules';

const h = (y: number): [[number, number], [number, number]] => [[0, y], [1200, y]];
const v = (x: number): [[number, number], [number, number]] => [[x, 0], [x, 1000]];

// sink column (x 100–400): low cover SP, two drawers under it; oven column (x 500–700): oven, two drawers;
// single tall part TD (x 800–1000)
const MAP: MapSpec = {
  lines: {
    a: v(100), b: v(400), c: v(500), d: v(700), e: v(800), f: v(1000),
    y100: h(100), y400: h(400), y450: h(450), y500: h(500), y650: h(650), y795: h(795), y850: h(850),
  },
  fronts: [
    { id: 'SP', type: 'front', kind: 'drawer', sides: ['y400', 'b', 'y450', 'a'] },
    { id: 'D1', type: 'front', kind: 'drawer', sides: ['y450', 'b', 'y650', 'a'] },
    { id: 'D2', type: 'front', kind: 'drawer', sides: ['y650', 'b', 'y850', 'a'] },
    { id: 'OV', type: 'appliance', kind: 'appliance', sides: ['y100', 'd', 'y500', 'c'] },
    { id: 'A', type: 'front', kind: 'drawer', sides: ['y500', 'd', 'y650', 'c'] },
    { id: 'B', type: 'front', kind: 'drawer', sides: ['y650', 'd', 'y795', 'c'] },
    { id: 'TD', type: 'front', kind: 'drawer', sides: ['y400', 'f', 'y850', 'e'] },
  ],
};

describe('kitchen rules (owner 2026-12-05, I11 / I13 / I14)', () => {
  it('I13: low part under the sink = fixed cover panel, drawers under it = doors', () => {
    const r = underSink(MAP, 'SP')!;
    const k = (id: string) => frontKind(r.map.fronts.find((f) => f.id === id)!);
    expect([k('SP'), k('D1'), k('D2')]).toEqual(['panel', 'door', 'door']);
    expect(k('A')).toBe('drawer');                                   // other column untouched
    expect(r.map.fronts.find((f) => f.id === 'SP')!.sink).toBe(true);
    expect(r.changes.map((c) => c.id)).toEqual(['SP', 'D1', 'D2']);
  });

  it('I13: a single tall part under the sink = door', () => {
    const r = underSink(MAP, 'TD')!;
    expect(frontKind(r.map.fronts.find((f) => f.id === 'TD')!)).toBe('door');
    expect(r.changes).toEqual([{ id: 'TD', from: 'drawer', to: 'door' }]);
  });

  it('I14: two stacked drawers beside a larger part are one size; the carpenter can split them', () => {
    expect(sizePairs(MAP)).toEqual([{ a: 'A', b: 'B', diff: 0.03 }]);
    expect(pairOf(sizePairs(MAP), 'B')).toEqual({ other: 'A', diff: 0.03 });
    const own = setFront(setFront(MAP, 'A', { own_size: true }), 'B', { own_size: true });
    expect(sizePairs(own)).toEqual([]);
    expect(sizePairs(own, true)).toHaveLength(1);                    // still offered in the panel
    expect(setFront(own, 'A', { own_size: undefined }).fronts.find((f) => f.id === 'A')).not.toHaveProperty('own_size');
  });

  it('I14: the larger part between the two (drawer – oven – drawer) also makes a pair', () => {
    const m: MapSpec = {
      lines: { c: v(500), d: v(700), y100: h(100), y250: h(250), y650: h(650), y795: h(795) },
      fronts: [
        { id: 'A', type: 'front', kind: 'drawer', sides: ['y100', 'd', 'y250', 'c'] },
        { id: 'OV', type: 'appliance', kind: 'appliance', sides: ['y250', 'd', 'y650', 'c'] },
        { id: 'B', type: 'front', kind: 'drawer', sides: ['y650', 'd', 'y795', 'c'] },
      ],
    };
    expect(sizePairs(m)).toEqual([{ a: 'A', b: 'B', diff: 0.03 }]);
  });

  it('I14: no larger part in the column, no pair', () => {
    const noOven = { ...MAP, fronts: MAP.fronts.filter((f) => f.id !== 'OV') };
    expect(sizePairs(noOven)).toEqual([]);
  });

  it('I11: no plinth is listed until mapped or "no plinth"; a plinth waits for replace / keep', () => {
    expect(plinthMissing(MAP)).toBe(true);
    expect(partsToCheck(MAP, null)[0]).toEqual({ id: '', reasons: ['noPlinth'], outside: 0 });
    expect(partsToCheck({ ...MAP, no_plinth: true }, null)).toEqual([]);
    const withP: MapSpec = { ...MAP, fronts: [...MAP.fronts, { id: 'P', type: 'plinth', kind: 'plinth', sides: ['y850', 'b', 'y850', 'a'] }] };
    expect(partsToCheck(withP, null)).toEqual([{ id: 'P', reasons: ['plinth'], outside: 0 }]);
    expect(partsToCheck(setFront(withP, 'P', { quote: false }), null)).toEqual([]);
  });
});
