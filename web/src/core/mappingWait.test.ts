// T-095: the "still working" display while a photo is mapped: elapsed time, phase thresholds, the leave line.
import { describe, expect, it } from 'vitest';
import type { Job } from './cloud';
import {
  WAIT_LATE_S, WAIT_LEAVE_S, WAIT_LONG_S, clockText, mappingWait, waitPhase, waitSeconds, waitShowsLeave,
} from './mappingWait';

const T0 = Date.parse('2026-12-25T10:00:00Z');
const job = (o: Partial<Job> = {}): Job => ({
  job_id: 'j', kind: 'auto_map', status: 'running', request_id: 'r', photo_id: 'p', attempts: 1,
  created_at: '2026-12-25T09:59:50Z', started_at: '2026-12-25T10:00:00Z', ...o,
});

describe('waitSeconds', () => {
  it('counts from the engine start time, whole seconds', () => {
    expect(waitSeconds(job(), T0, T0)).toBe(0);
    expect(waitSeconds(job(), T0 + 65_900, T0)).toBe(65);
  });
  it('falls back to the created time when the job has no start time yet', () => {
    expect(waitSeconds(job({ started_at: null }), T0, T0)).toBe(10);
  });
  it('a small clock skew behind the engine shows 0, never a negative time', () => {
    expect(waitSeconds(job(), T0 - 5_000, T0 - 5_000)).toBe(0);
  });
  it('a device clock far off the engine counts from when this screen first saw the job', () => {
    expect(waitSeconds(job(), T0 - 3_600_000, T0 - 3_600_000 - 20_000)).toBe(20);     // an hour behind
    expect(waitSeconds(job(), T0 + 7_200_000, T0 + 7_200_000 - 42_000)).toBe(42);     // two hours ahead
    expect(waitSeconds(job({ started_at: 'garbage', created_at: 'garbage' }), T0 + 9_000, T0)).toBe(9);
  });
});

describe('waitPhase', () => {
  it('start → leave → long (about 2 min) → late (past the 5 min the start line promised)', () => {
    expect([WAIT_LEAVE_S, WAIT_LONG_S, WAIT_LATE_S]).toEqual([30, 120, 300]);
    expect(waitPhase(0)).toBe('start');
    expect(waitPhase(29)).toBe('start');
    expect(waitPhase(30)).toBe('leave');
    expect(waitPhase(119)).toBe('leave');
    expect(waitPhase(120)).toBe('long');
    expect(waitPhase(299)).toBe('long');
    expect(waitPhase(300)).toBe('late');
    expect(waitPhase(5000)).toBe('late');
  });
  it('the leave line shows from the leave phase on, never at the start', () => {
    expect(waitShowsLeave('start')).toBe(false);
    expect(['leave', 'long', 'late'].every((p) => waitShowsLeave(p as never))).toBe(true);
  });
});

describe('clockText', () => {
  it('m:ss, minutes not capped', () => {
    expect(clockText(0)).toBe('0:00');
    expect(clockText(9)).toBe('0:09');
    expect(clockText(65)).toBe('1:05');
    expect(clockText(600)).toBe('10:00');
    expect(clockText(-3)).toBe('0:00');
  });
});

describe('mappingWait', () => {
  it('only a running job has a wait (queued, done, failed or none: null)', () => {
    expect(mappingWait(undefined, T0, T0)).toBeNull();
    for (const status of ['queued', 'done', 'failed'] as const) expect(mappingWait(job({ status }), T0, T0)).toBeNull();
  });
  it('a running job: seconds, phase, clock text and whether the leave line shows', () => {
    expect(mappingWait(job(), T0 + 5_000, T0)).toEqual({ sec: 5, phase: 'start', clock: '0:05', leave: false, line: 'start' });
    expect(mappingWait(job(), T0 + 45_000, T0)).toEqual({ sec: 45, phase: 'leave', clock: '0:45', leave: true, line: 'start' });
    expect(mappingWait(job(), T0 + 125_000, T0)).toEqual({ sec: 125, phase: 'long', clock: '2:05', leave: true, line: 'long' });
    expect(mappingWait(job(), T0 + 301_000, T0)).toEqual({ sec: 301, phase: 'late', clock: '5:01', leave: true, line: 'late' });
  });
});

describe('the wait texts in both message files', () => {
  it('every line the screen can show exists in he and en, differs between them, and the time slot is there', async () => {
    const he = (await import('../../messages/he.json')).default as { shell: { processing: { wait: Record<string, string> } } };
    const en = (await import('../../messages/en.json')).default as typeof he;
    for (const k of ['elapsed', 'start', 'long', 'late', 'leave']) {
      const [h, e] = [he.shell.processing.wait[k], en.shell.processing.wait[k]];
      expect(h, `he ${k}`).toBeTruthy();
      expect(e, `en ${k}`).toBeTruthy();
      expect(h).not.toBe(e);
      expect(/[֐-׿]/.test(h!)).toBe(true);
    }
    expect(he.shell.processing.wait.elapsed).toContain('{{time}}');
    expect(en.shell.processing.wait.elapsed).toContain('{{time}}');
    // no percentage anywhere in the wait texts (item 5: no fake progress)
    expect(JSON.stringify([he.shell.processing.wait, en.shell.processing.wait])).not.toMatch(/%/);
  });
});
