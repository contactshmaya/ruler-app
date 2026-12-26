// T-115: the simulator's "still working" display (upload, map, paint waits) and the full-screen before / after maths.
import { describe, expect, it } from 'vitest';
import he from '../../messages/he.json';
import en from '../../messages/en.json';
import { WAIT_LATE_S, WAIT_LONG_S } from './mappingWait';
import { dividerFraction, SIM_STAGES, simWait, simWaitLineKey, type SimStage } from './simWait';

const T0 = Date.parse('2026-12-26T10:00:00Z');
const get = (m: object, key: string): unknown => key.split('.').reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], m);

describe('simWait', () => {
  it('no wait without a start time', () => {
    expect(simWait('upload', null, T0)).toBeNull();
  });
  it('counts whole seconds from the stage start, as m:ss', () => {
    const w = simWait('map', T0, T0 + 65_900)!;
    expect(w.sec).toBe(65);
    expect(w.clock).toBe('1:05');
    expect(w.stage).toBe('map');
  });
  it('a start time ahead of the device clock reads 0:00, never negative', () => {
    expect(simWait('paint', T0 + 5_000, T0)!.clock).toBe('0:00');
  });
  it('same thresholds as the carpenter app (T-095): start under 2 min, long from 2 min, late from 5 min', () => {
    expect(WAIT_LONG_S).toBe(120);
    expect(WAIT_LATE_S).toBe(300);
    for (const stage of SIM_STAGES) {
      expect(simWait(stage, T0, T0)!.line).toBe('start');
      expect(simWait(stage, T0, T0 + 45_000)!.line).toBe('start');           // no "you can leave" line in the simulator
      expect(simWait(stage, T0, T0 + 119_999)!.line).toBe('start');
      expect(simWait(stage, T0, T0 + 120_000)!.line).toBe('long');
      expect(simWait(stage, T0, T0 + 299_999)!.line).toBe('long');
      expect(simWait(stage, T0, T0 + 300_000)!.line).toBe('late');
    }
  });
  it('the map reuses the carpenter app\'s start and long lines; its late line is the simulator\'s (no "mark by hand")', () => {
    expect(simWaitLineKey('map', 'start')).toBe('shell.processing.wait.start');
    expect(simWaitLineKey('map', 'long')).toBe('shell.processing.wait.long');
    expect(simWaitLineKey('map', 'late')).toBe('sim.wait.map.late');
    expect(simWaitLineKey('upload', 'start')).toBe('sim.wait.upload.start');
    expect(simWaitLineKey('paint', 'long')).toBe('sim.wait.paint.long');
    expect(simWait('map', T0, T0)!.elapsedKey).toBe('shell.processing.wait.elapsed');
  });
  it('every line exists in he and en, has no percentage, and the time line takes the clock', () => {
    for (const m of [he, en]) {
      for (const stage of SIM_STAGES as readonly SimStage[]) {
        for (const line of ['start', 'long', 'late'] as const) {
          const s = get(m, simWaitLineKey(stage, line));
          expect(typeof s, `${simWaitLineKey(stage, line)}`).toBe('string');
          expect(s as string).not.toMatch(/%/);
        }
      }
      expect(get(m, 'shell.processing.wait.elapsed') as string).toContain('{{time}}');
      expect(get(m, 'sim.wait.map.late') as string).not.toMatch(/hand|ידני/);
    }
  });
});

describe('full-screen before / after divider', () => {
  it('left to right: the divider is pos % from the left edge', () => {
    expect(dividerFraction(20, false)).toBeCloseTo(0.2);
  });
  it('Hebrew: "before" reads from the right, so the divider is pos % from the right edge', () => {
    expect(dividerFraction(20, true)).toBeCloseTo(0.8);
  });
  it('clamps', () => {
    expect(dividerFraction(-5, false)).toBe(0);
    expect(dividerFraction(140, false)).toBe(1);
  });
});
