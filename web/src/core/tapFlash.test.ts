// T-121 (D-276 a): the first tap on a colour / model swatch flashes exactly the fronts the choice paints, then applies.
// Synthetic maps only.
import { describe, expect, it } from 'vitest';
import type { Front, MapSpec } from './schema';
import { createTapFlash, FLASH_MS, paintTargetIds, paintTargets, quadPoints, tapStep, type FlashTimer } from './tapFlash';

// three columns of fronts side by side, 100 px wide each
const LINES: MapSpec['lines'] = {
  T: [[0, 0], [300, 0]], B: [[0, 100], [300, 100]],
  X0: [[0, 0], [0, 100]], X1: [[100, 0], [100, 100]], X2: [[200, 0], [200, 100]], X3: [[300, 0], [300, 100]],
};
const col = (id: string, l: string, r: string, extra: Partial<Front> = {}): Front =>
  ({ id, type: 'front', kind: 'door', sides: ['T', r, 'B', l], ...extra });

function fakeTimer() {
  const jobs: { at: number; fn: () => void; id: number }[] = [];
  let now = 0, n = 0;
  const timer: FlashTimer = {
    after: (ms, fn) => { const id = ++n; jobs.push({ at: now + ms, fn, id }); return id; },
    cancel: (h) => { const i = jobs.findIndex((j) => j.id === h); if (i >= 0) jobs.splice(i, 1); },
  };
  const advance = (ms: number) => {
    now += ms;
    for (const j of [...jobs].sort((a, b) => a.at - b.at)) if (j.at <= now) { jobs.splice(jobs.indexOf(j), 1); j.fn(); }
  };
  return { timer, advance, pending: () => jobs.length };
}

describe('tap flash: targets', () => {
  it('flashes quoted and "paint, don\'t quote" fronts; never "client keeps it", appliances or plinths', () => {
    const map: MapSpec = { lines: LINES, no_plinth: true, fronts: [
      col('A', 'X0', 'X1'),
      col('B', 'X1', 'X2', { quote: false, not_quoted: 'paint_only' }),
      col('C', 'X2', 'X3', { quote: false, not_quoted: 'not_replaced' }),
      { id: 'D', type: 'appliance', kind: 'appliance', sides: ['T', 'X3', 'B', 'X2'] },
    ] };
    expect(paintTargetIds(map)).toEqual(['A', 'B']);
    const q = paintTargets(map);
    expect(q).toHaveLength(2);
    expect(q[0]).toEqual([[0, 0], [100, 0], [100, 100], [0, 100]]);
    expect(q[1]).toEqual([[100, 0], [200, 0], [200, 100], [100, 100]]);
    expect(quadPoints(q[0]!)).toBe('0,0 100,0 100,100 0,100');
  });

  it('no map, or a front without its lines: nothing to flash', () => {
    expect(paintTargets(null)).toEqual([]);
    expect(paintTargetIds(undefined)).toEqual([]);
    expect(paintTargets({ lines: LINES, no_plinth: true, fronts: [col('A', 'X0', 'NOPE')] })).toEqual([]);
  });
});

describe('tap flash: steps', () => {
  it('first tap on another swatch flashes; the selected swatch does nothing; a second tap during the flash applies', () => {
    expect(tapStep({ key: 'b', selected: 'a', flashing: null, targets: 3 })).toBe('flash');
    expect(tapStep({ key: 'a', selected: 'a', flashing: null, targets: 3 })).toBe('none');
    expect(tapStep({ key: 'b', selected: 'a', flashing: 'b', targets: 3 })).toBe('apply');
    expect(tapStep({ key: 'c', selected: 'a', flashing: 'b', targets: 3 })).toBe('flash');
    expect(tapStep({ key: 'b', selected: 'a', flashing: null, targets: 0 })).toBe('apply');   // nothing to show
  });

  it('the duration is within the design range (400–600 ms)', () => {
    expect(FLASH_MS).toBeGreaterThanOrEqual(400);
    expect(FLASH_MS).toBeLessThanOrEqual(600);
  });

  it('the choice applies only after the flash; the flash ends then', () => {
    const t = fakeTimer();
    const seen: (string | null)[] = [];
    const f = createTapFlash(t.timer, (k) => seen.push(k));
    let chosen = 'a';
    expect(f.tap('b', chosen, 4, () => { chosen = 'b'; })).toBe('flash');
    expect(f.flashing).toBe('b');
    t.advance(FLASH_MS - 1);
    expect(chosen).toBe('a');
    t.advance(1);
    expect(chosen).toBe('b');
    expect(f.flashing).toBeNull();
    expect(seen).toEqual(['b', null]);
  });

  it('a second tap on the same swatch applies at once; another swatch replaces the flash (only the last applies)', () => {
    const t = fakeTimer();
    const f = createTapFlash(t.timer, () => {});
    const applied: string[] = [];
    f.tap('b', 'a', 2, () => applied.push('b'));
    f.tap('b', 'a', 2, () => applied.push('b2'));
    expect(applied).toEqual(['b']);
    expect(t.pending()).toBe(0);
    f.tap('c', 'b', 2, () => applied.push('c'));
    f.tap('d', 'b', 2, () => applied.push('d'));
    t.advance(FLASH_MS);
    expect(applied).toEqual(['b', 'd']);
  });

  it('closing the screen drops a pending choice', () => {
    const t = fakeTimer();
    const f = createTapFlash(t.timer, () => {});
    const applied: string[] = [];
    f.tap('b', 'a', 2, () => applied.push('b'));
    f.dispose();
    t.advance(FLASH_MS * 2);
    expect(applied).toEqual([]);
  });
});
