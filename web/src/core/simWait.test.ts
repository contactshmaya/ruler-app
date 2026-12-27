// T-115: the simulator's "still working" display (upload, map, paint waits) and the full-screen before / after maths.
import { describe, expect, it } from 'vitest';
import he from '../../messages/he.json';
import en from '../../messages/en.json';
import { WAIT_LATE_S, WAIT_LONG_S } from './mappingWait';
import { dividerFraction, SIM_STAGES, SIM_TIMEOUT_S, simLineParams, simLines, simShowsExamples, simStepDetailKey, simStepKey, simThresholds, simChoiceKey, simChoiceOpen, simWait, simWaitLineKey, type SimStage } from './simWait';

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
  it('upload (no client timeout): the carpenter app\'s thresholds (T-095): start under 2 min, long from 2 min, late from 5 min', () => {
    expect(WAIT_LONG_S).toBe(120);
    expect(WAIT_LATE_S).toBe(300);
    expect(SIM_TIMEOUT_S.upload).toBeNull();
    expect(simWait('upload', T0, T0)!.line).toBe('start');
    expect(simWait('upload', T0, T0 + 45_000)!.line).toBe('start');           // no "you can leave" line in the simulator
    expect(simWait('upload', T0, T0 + 119_999)!.line).toBe('start');
    expect(simWait('upload', T0, T0 + 120_000)!.line).toBe('long');
    expect(simWait('upload', T0, T0 + 299_999)!.line).toBe('long');
    expect(simWait('upload', T0, T0 + 300_000)!.line).toBe('late');
  });
  it('T-115 r2 item 6: map and paint lines follow their own client timeout (the slow line at half of it); no late line', () => {
    expect(SIM_TIMEOUT_S).toEqual({ upload: null, map: 240, paint: 120 });   // the client's waitJob limits, unchanged
    expect(simThresholds('map')).toEqual({ long: 120, late: null });
    expect(simThresholds('paint')).toEqual({ long: 60, late: null });
    expect(simWait('paint', T0, T0 + 59_999)!.line).toBe('start');
    expect(simWait('paint', T0, T0 + 60_000)!.line).toBe('long');
    expect(simWait('paint', T0, T0 + 400_000)!.line).toBe('long');           // never 'late'
    expect(simWait('map', T0, T0 + 119_999)!.line).toBe('start');
    expect(simWait('map', T0, T0 + 120_000)!.line).toBe('long');
    expect(simWait('map', T0, T0 + 400_000)!.line).toBe('long');
    expect(simLines('map')).toEqual(['start', 'long']);
    expect(simLines('paint')).toEqual(['start', 'long']);
    expect(simLines('upload')).toEqual(['start', 'long', 'late']);
  });
  it('T-115 r2 item 6: every wait line starts below its stage\'s client timeout (a line the visitor could never see is a bug)', () => {
    for (const stage of SIM_STAGES) {
      const limit = SIM_TIMEOUT_S[stage];
      if (limit === null) continue;
      const t = simThresholds(stage);
      for (const line of simLines(stage)) {
        const from = line === 'start' ? 0 : line === 'long' ? t.long : t.late!;
        expect(from, `${stage}.${line}`).toBeLessThan(limit);
      }
    }
  });
  it('the map reuses the carpenter app\'s start line; its long and late lines are the simulator\'s (owner\'s eye r1: no "mapping", no "mark by hand")', () => {
    expect(simWaitLineKey('map', 'start')).toBe('sim.wait.map.start');
    expect(simWaitLineKey('map', 'long')).toBe('sim.wait.map.long');

    expect(simWaitLineKey('upload', 'start')).toBe('sim.wait.upload.start');
    expect(simWaitLineKey('paint', 'long')).toBe('sim.wait.paint.long');
    expect(simWait('map', T0, T0)!.elapsedKey).toBe('shell.processing.wait.elapsed');
  });
  it('every line exists in he and en, has no percentage, and the time line takes the clock', () => {
    for (const m of [he, en]) {
      for (const stage of SIM_STAGES as readonly SimStage[]) {
        for (const line of simLines(stage)) {
          for (const photos of [1, 2, 3]) {
            const s = get(m, simWaitLineKey(stage, line, photos));
            expect(typeof s, `${simWaitLineKey(stage, line, photos)}`).toBe('string');
            expect(s as string).not.toMatch(/%/);
          }
        }
        for (const photos of [1, 3]) expect(typeof get(m, simStepKey(stage, photos))).toBe('string');
      }
      expect(get(m, 'shell.processing.wait.elapsed') as string).toContain('{{time}}');
      expect(get(m, 'sim.wait.map.long') as string).not.toMatch(/mapping|המיפוי|hand|ידני/i);
      expect(get(m, 'sim.wait.map.late'), 'unreachable before the 240 s timeout: removed').toBeUndefined();
      expect(get(m, 'sim.wait.paint.late'), 'unreachable before the 120 s timeout: removed').toBeUndefined();
    }
    expect(he.sim.wait.map.long).toContain('עדיין מזהים את החזיתות');
    expect(en.sim.wait.map.long).toContain('Still finding the fronts');
  });
  it('owner\'s eye r1 fix 3: one photo reads singular, more than one plural, in the step and in the line under it', () => {
    expect(simStepKey('upload', 1)).toBe('sim.working.upload');
    expect(simStepKey('upload', 2)).toBe('sim.working.uploadMany');
    expect(simWaitLineKey('upload', 'start', 1)).toBe('sim.wait.upload1.start');
    expect(simWaitLineKey('upload', 'long', 3)).toBe('sim.wait.upload.long');
    expect(simStepKey('map', 3)).toBe('sim.working.map');
    expect(en.sim.working.upload).toMatch(/photo$/);
    expect(en.sim.working.uploadMany).toMatch(/photos$/);
    expect(en.sim.wait.upload1.start).not.toMatch(/photos/);
    expect(en.sim.wait.upload.start).toMatch(/photos/);
    expect(he.sim.wait.upload1.start).toContain('התמונה');
    expect(he.sim.wait.upload1.start).not.toContain('התמונות');
    expect(he.sim.working.uploadMany).toContain('התמונות');
  });
  it('owner\'s eye r1 fix 1: "taking a little longer / see examples" only after the current stage\'s own 2 minutes; a new stage starts without it', () => {
    expect(simShowsExamples(null)).toBe(false);
    expect(simShowsExamples(simWait('upload', T0, T0 + 119_000))).toBe(false);
    expect(simShowsExamples(simWait('upload', T0, T0 + 130_000))).toBe(true);
    // the upload took 130 s; the map stage begins now: at its 0:00 no examples line
    expect(simShowsExamples(simWait('map', T0 + 130_000, T0 + 130_000))).toBe(false);
    expect(simShowsExamples(simWait('paint', T0, T0 + 300_000))).toBe(true);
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

describe('T-115 D-276 d: one fixed line under the current step', () => {
  it('upload (singular / plural), map, paint: one fixed key each, while the stage is in its start line', () => {
    expect(simStepDetailKey(simWait('upload', T0, T0 + 5_000, 1))).toBe('sim.working.detail.upload');
    expect(simStepDetailKey(simWait('upload', T0, T0 + 5_000, 3))).toBe('sim.working.detail.uploadMany');
    expect(simStepDetailKey(simWait('map', T0, T0 + 5_000, 3))).toBe('sim.working.detail.map');
    expect(simStepDetailKey(simWait('paint', T0, T0 + 5_000, 1))).toBe('sim.working.detail.paint');
    expect(simStepDetailKey(null)).toBeNull();
  });
  it('fixed: the same line all through the start phase (no rotation, no timer)', () => {
    const keys = new Set([0, 10_000, 30_000, 59_000].map((d) => simStepDetailKey(simWait('paint', T0, T0 + d, 1))));
    expect(keys.size).toBe(1);
  });
  it('the stage\'s long line (half its timeout) takes over: no step line from then on', () => {
    expect(simStepDetailKey(simWait('paint', T0, T0 + 60_000, 1))).toBeNull();
    expect(simStepDetailKey(simWait('map', T0, T0 + 120_000, 1))).toBeNull();
    expect(simStepDetailKey(simWait('upload', T0, T0 + 120_000, 2))).toBeNull();
  });
  it('the approved wording, he + en, present tense, never "done"', () => {
    expect(he.sim.working.detail).toEqual({ upload: 'מכינים את התמונה לשליחה', uploadMany: 'מכינים את התמונות לשליחה',
      map: 'מחפשים דלתות, מגירות ופנלים', paint: 'צובעים רק את החזיתות, לא את הקירות והשיש' });
    expect(en.sim.working.detail).toEqual({ upload: 'Getting the photo ready to send', uploadMany: 'Getting the photos ready to send',
      map: 'Looking for the cabinet doors, drawers and panels', paint: 'Painting only the fronts, not the walls or counter' });
    for (const m of [he, en]) for (const s of Object.values(m.sim.working.detail)) expect(s).not.toMatch(/done|finished|הסתיים|מוכן|אור|צל|משטח|light|shadow/i);
  });
});

describe('T-115 r4 (Vera): no wait line promises longer than its stage\'s client timeout', () => {
  const minutesIn = (text: string, params: Record<string, number>): number[] => {
    const filled = text.replace(/\{\{(\w+)\}\}/g, (_, k: string) => String(params[k] ?? NaN));
    return [...filled.matchAll(/(\d+)\s*(?:minutes?|דקות|דקה)/g), ...filled.matchAll(/(?:up to|עד)\s*(\d+)/g)].map((x) => Number(x[1]));
  };
  it('the map lines take their minute count from the map timeout (240 s → 4), never a fixed number', () => {
    expect(simLineParams('map')).toEqual({ minutes: SIM_TIMEOUT_S.map! / 60 });
    expect(simLineParams('map').minutes).toBe(4);
    expect(simWait('map', T0, T0)!.lineParams).toEqual({ minutes: 4 });
    for (const m of [he, en]) for (const line of simLines('map')) {
      const s = get(m, simWaitLineKey('map', line)) as string;
      expect(s, line).toContain('{{minutes}}');
      expect(s, line).not.toMatch(/\b5\b/);
    }
  });
  it('every minute count in a timed stage\'s lines (he + en) is at most that stage\'s timeout in minutes', () => {
    for (const stage of SIM_STAGES) {
      const limit = SIM_TIMEOUT_S[stage];
      if (limit === null) continue;
      for (const m of [he, en]) for (const line of simLines(stage)) for (const photos of [1, 3]) {
        const key = simWaitLineKey(stage, line, photos);
        for (const n of minutesIn(get(m, key) as string, simLineParams(stage))) expect(n, `${key}: ${n} min`).toBeLessThanOrEqual(limit / 60);
      }
    }
  });
  it('the carpenter app\'s own line is unchanged (T-095)', () => {
    expect(en.shell.processing.wait.start).toBe('Most photos take under 2 minutes. Kitchens with many cabinets can take up to 5.');
    expect(he.shell.processing.wait.start).toBe('רוב התמונות מוכנות תוך פחות מ-2 דקות. מטבח עם הרבה ארונות יכול לקחת עד 5 דקות.');
  });
});

describe('T-124 (D-276 c): the visitor picks model and colour while the photo uploads and maps', () => {
  it('the choice is open in the upload and map stages and locked once the paint begins (one render per request)', () => {
    expect(simChoiceOpen('upload')).toBe(true);
    expect(simChoiceOpen('map')).toBe(true);
    expect(simChoiceOpen('paint')).toBe(false);
  });
  it('the line over the strips says "choose" while open and "painting your choice" once locked, in he + en', () => {
    expect(simChoiceKey('upload')).toBe('sim.working.choose');
    expect(simChoiceKey('map')).toBe('sim.working.choose');
    expect(simChoiceKey('paint')).toBe('sim.working.chosen');
    for (const m of [he, en]) for (const stage of SIM_STAGES) {
      const s = get(m, simChoiceKey(stage));
      expect(typeof s, simChoiceKey(stage)).toBe('string');
      expect(s as string).not.toMatch(/%|\d/);
    }
  });
  it('r2: the locked strips carry a short visible word in he + en', () => {
    expect(get(en, 'sim.working.locked')).toBe('Locked');
    expect(get(he, 'sim.working.locked')).toBe('נעול');
  });
});
