import { describe, expect, it } from 'vitest';
import type { MapSpec } from './schema';
import { frontKind } from './ops';
import { inQuote, partsToCheck, setFront } from './quote';
import { addAppliances, appliancesOver, closeTowerGaps, floorHints, missingAppliances, pairOf, reachFloor, plinthMissing, sizePairs, towerGaps, underSink } from './rules';
import { quad } from './geom';
import { setFrontKind } from './ops';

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
    expect(sizePairs(MAP)).toEqual([
      { a: 'D1', b: 'D2', diff: 0, axis: 'h', sure: false },          // equal drawers, no larger part: probably (D-68)
      { a: 'A', b: 'B', diff: 0.03, axis: 'h', sure: true },
    ]);
    expect(pairOf(sizePairs(MAP), 'B')).toEqual({ other: 'A', diff: 0.03, axis: 'h', sure: true });
    const own = setFront(setFront(MAP, 'A', { own_size: true }), 'B', { own_size: true });
    expect(sizePairs(own).map((p) => p.a)).toEqual(['D1']);
    expect(sizePairs(own, true)).toHaveLength(2);                    // still offered in the panel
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
    expect(sizePairs(m)).toEqual([{ a: 'A', b: 'B', diff: 0.03, axis: 'h', sure: true }]);
  });

  it('I14 (D-68): very similar drawers without a larger part = probably one height; less similar = no pair', () => {
    const noOven = { ...MAP, fronts: MAP.fronts.filter((f) => f.id !== 'OV') };
    const AB = (m: MapSpec) => sizePairs(m).filter((p) => p.a === 'A');
    expect(AB(noOven)).toEqual([{ a: 'A', b: 'B', diff: 0.03, axis: 'h', sure: false }]);
    const apart = { ...noOven, lines: { ...noOven.lines, y795: h(770) } };          // B 120 vs A 150: 20 % apart
    expect(AB(apart)).toEqual([]);
    const doors = { ...noOven, fronts: noOven.fronts.map((f) => (f.id === 'A' || f.id === 'B' ? { ...f, kind: 'door' } : f)) };
    expect(AB(doors)).toEqual([]);                                                  // doors: only with a larger part
  });

  it('I14 (D-68): two doors side by side over a full-width drawer = same width; no full-width part, no pair', () => {
    const m: MapSpec = {
      lines: { x0: v(0), x395: v(395), x800: v(800), y0: h(0), y500: h(500), y700: h(700) },
      fronts: [
        { id: 'L', type: 'front', kind: 'door', sides: ['y0', 'x395', 'y500', 'x0'] },
        { id: 'R', type: 'front', kind: 'door', sides: ['y0', 'x800', 'y500', 'x395'] },
        { id: 'DR', type: 'front', kind: 'drawer', sides: ['y500', 'x800', 'y700', 'x0'] },
      ],
    };
    expect(sizePairs(m)).toEqual([{ a: 'L', b: 'R', diff: 0.02, axis: 'w', sure: true }]);
    expect(sizePairs({ ...m, fronts: m.fronts.slice(0, 2) })).toEqual([]);
    const drawers = { ...m, fronts: m.fronts.map((f) => (f.id === 'DR' ? f : { ...f, kind: 'drawer' })) };
    expect(sizePairs(drawers)).toEqual([]);                                         // no side-by-side half drawers
  });

  it('I11: no plinth is listed until mapped or "no plinth"; a mapped plinth is replaced by default (owner 12-12)', () => {
    expect(plinthMissing(MAP)).toBe(true);
    expect(partsToCheck(MAP, null)[0]).toEqual({ id: '', reasons: ['noPlinth'], outside: 0 });
    expect(partsToCheck({ ...MAP, no_plinth: true }, null)).toEqual([]);
    const withP: MapSpec = { ...MAP, fronts: [...MAP.fronts, { id: 'P', type: 'plinth', kind: 'plinth', sides: ['y850', 'b', 'y850', 'a'] }] };
    expect(partsToCheck(withP, null)).toEqual([]);
    expect(inQuote(withP.fronts.find((f) => f.id === 'P')!)).toBe(true);
    expect(inQuote(setFront(withP, 'P', { quote: false }).fronts.find((f) => f.id === 'P')!)).toBe(false);
  });

  it('I12: a tile plinth (in line with the floor tiles) clears "no plinth mapped"', () => {
    expect(plinthMissing({ ...MAP, tile_plinth: true })).toBe(false);
  });

  it('I23: an opening waits for paint (door) or leave (out of the quote); never painted by default', () => {
    const m = setFrontKind(MAP, 'TD', 'opening');
    expect(frontKind(m.fronts.find((f) => f.id === 'TD')!)).toBe('opening');
    expect(partsToCheck(m, null)).toContainEqual({ id: 'TD', reasons: ['opening'], outside: 0 });
    expect(partsToCheck(setFront(m, 'TD', { quote: false }), null).map((x) => x.id)).not.toContain('TD');
    expect(partsToCheck(setFrontKind(m, 'TD', 'door'), null).map((x) => x.id)).not.toContain('TD');
  });

  it('I16: the shadow gap under a front goes to the front below (its top moves up); real openings stay', () => {
    // U 100–300, shadow 300–312, L 312–500 (same column); W far below with a 150 px opening
    const m: MapSpec = {
      lines: { a: v(0), b: v(400), y100: h(100), y300: h(300), y312: h(312), y500: h(500), y650: h(650), y800: h(800) },
      fronts: [
        { id: 'U', type: 'front', kind: 'drawer', sides: ['y100', 'b', 'y300', 'a'] },
        { id: 'L', type: 'front', kind: 'drawer', sides: ['y312', 'b', 'y500', 'a'] },
        { id: 'W', type: 'front', kind: 'door', sides: ['y650', 'b', 'y800', 'a'] },
      ],
    };
    expect(towerGaps(m)).toEqual([{ upper: 'U', lower: 'L', gap: 12 }]);
    const r = closeTowerGaps(m);
    const L = quad(r.map, r.map.fronts.find((f) => f.id === 'L')!)!;
    expect(Math.min(...L.map((p) => p[1]))).toBeCloseTo(300, 1);                  // top moved up
    expect(Math.max(...L.map((p) => p[1]))).toBeCloseTo(500, 1);                  // bottom unchanged
    expect(r.map.fronts.find((f) => f.id === 'U')).toEqual(m.fronts[0]);           // upper untouched
    expect(towerGaps(r.map)).toEqual([]);
  });

  it('I26: appliances the agent map found are offered once; a front they overlap is listed, not marked', () => {
    const agent: MapSpec = {
      lines: { p: v(820), q: v(990), t: h(300), b: h(900) },
      fronts: [{ id: 'FR1', type: 'appliance', kind: 'appliance', sides: ['t', 'q', 'b', 'p'] }],
    };
    const found = missingAppliances(MAP, agent);
    expect(found.map((x) => x.id)).toEqual(['FR1']);
    const r = addAppliances(MAP, found);
    expect(r.added).toEqual(['FR1']);                                         // keeps the agent's name
    expect(frontKind(r.map.fronts.find((f) => f.id === 'FR1')!)).toBe('appliance');
    expect(r.map.fronts.find((f) => f.id === 'TD')!.behind).toBeUndefined(); // not marked automatically
    expect(appliancesOver(r.map, 'TD')).toEqual(['FR1']);                     // TD (800–1000) overlaps it
    const item = partsToCheck({ ...r.map, no_plinth: true }, null).find((x) => x.id === 'TD');
    expect(item?.reasons).toEqual(['appliance']);
    expect(missingAppliances(r.map, agent)).toEqual([]);                      // not offered twice
    const marked = setFront(r.map, 'TD', { behind: ['FR1'] });
    expect(appliancesOver(marked, 'TD')).toEqual([]);
  });

  it('I19: a tall side panel whose bottom is past the photo edge is offered the floor of the one that is seen', () => {
    // left panel PL reaches the floor (y 900) inside the photo; right panel PR runs past the right photo edge (x 1260)
    const m: MapSpec = {
      lines: { a: v(0), b: v(60), c: v(1150), d: v(1260), t: h(100), floor: h(900), cut: h(760) },
      fronts: [
        { id: 'PL', type: 'panel', kind: 'panel', sides: ['t', 'b', 'floor', 'a'] },
        { id: 'PR', type: 'panel', kind: 'panel', sides: ['t', 'd', 'cut', 'c'] },
      ],
    };
    expect(floorHints(m, { w: 1200, h: 1000 })).toEqual([{ id: 'PR', like: 'PL' }]);
    expect(floorHints(m, { w: 1300, h: 1000 })).toEqual([]);                  // PR fully seen: its bottom is real
    const r = reachFloor(m, 'PR', 'PL')!;
    expect(r.fronts.find((f) => f.id === 'PR')!.sides[2]).toBe('floor');
  });
});

