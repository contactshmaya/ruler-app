import { describe, expect, it } from 'vitest';
import type { Job } from './cloud';
import {
  jobLabel, MIN_LONG_SIDE, PHOTO_MAX, PHOTO_MIN, isLoginReason, parseRoute, photoCount, photoStage, pollJob, reasonText, routeHash,
  stepOf, workSize, type Route,
} from './shell';

const job = (status: Job['status'], extra: Partial<Job> = {}): Job => ({
  job_id: 'j1', kind: 'auto_map', status, request_id: 'r', photo_id: 'p', attempts: 0, created_at: '2026-12-16T00:00:00Z', ...extra,
});

describe('photo count (D-98)', () => {
  it('5–8 photos', () => {
    expect([PHOTO_MIN, PHOTO_MAX]).toEqual([5, 8]);
    expect(photoCount(4)).toMatchObject({ enough: false, full: false });
    expect(photoCount(5)).toMatchObject({ enough: true, full: false });
    expect(photoCount(8)).toMatchObject({ enough: true, full: true });
  });
});

describe('work image size (D-37)', () => {
  it('long side down to 2016 px, never up', () => {
    expect(workSize(4032, 3024)).toEqual({ w: 2016, h: 1512, scale: 0.5 });
    expect(workSize(3024, 4032)).toMatchObject({ w: 1512, h: 2016 });
    expect(workSize(1800, 1200)).toEqual({ w: 1800, h: 1200, scale: 1 });
    expect(MIN_LONG_SIDE).toBe(1600);
  });
});

describe('reason texts (D-13)', () => {
  const now = new Date('2026-12-16T15:48:00Z');
  it('USER_DAILY: hours and minutes until the reset, with the limit (T-030 item 10: and the reset time on the account clock)', () => {
    const r = reasonText({ reason: 'USER_DAILY', resetsAt: '2026-12-16T22:00:00Z', params: { limit: 20 } }, now, {},
      { who: 'IL', tz: 'Asia/Jerusalem', deviceZone: 'Asia/Jerusalem' });
    expect(r).toEqual({ key: 'reason.USER_DAILY', params: { limit: 20, hours: 6, minutes: 12, time: '00:00' } });
    // without the account's clock no time can be told: the text without it, never a fixed 00:00
    expect(reasonText({ reason: 'USER_DAILY', resetsAt: '2026-12-16T22:00:00Z', params: { limit: 20 } }, now).key).toBe('reason.USER_DAILY_short');
  });
  it('a missing number picks the text without it (never a bare placeholder)', () => {
    expect(reasonText({ reason: 'USER_DAILY', params: { limit: 20 } }, now).key).toBe('reason.USER_DAILY_short');
    expect(reasonText({ reason: 'TIMEOUT' }, now).key).toBe('reason.TIMEOUT_short');
    expect(reasonText({ reason: 'TIMEOUT', params: { seconds: 180 } }, now)).toEqual({ key: 'reason.TIMEOUT', params: { seconds: 180 } });
  });
  it('PHOTO_TOO_SMALL uses the long side the app measured', () => {
    expect(reasonText({ reason: 'PHOTO_TOO_SMALL' }, now, { long_side: 1200 }))
      .toEqual({ key: 'reason.PHOTO_TOO_SMALL', params: { long_side: 1200, min_side: 1600 } });
    expect(reasonText({ reason: 'PHOTO_TOO_SMALL' }, now).key).toBe('reason.PHOTO_TOO_SMALL_short');
  });
  it('unknown codes show the server-error text; objects in params are dropped', () => {
    expect(reasonText({ reason: 'SOMETHING_NEW', params: { x: { y: 1 } } }, now)).toEqual({ key: 'reason.SERVER_ERROR', params: {} });
  });
  it('login reasons', () => {
    expect(['AUTH_REQUIRED', 'AUTH_INVALID', 'AUTH_EXPIRED'].every(isLoginReason)).toBe(true);
    expect(isLoginReason('USER_DAILY')).toBe(false);
  });
});

describe('routes', () => {
  const all: Route[] = [
    { name: 'jobs' }, { name: 'newJob' }, { name: 'photos', job: 'a1' }, { name: 'processing', job: 'a1' },
    { name: 'editor', job: 'a1', photo: 'p-2' }, { name: 'preview', job: 'a1', photo: 'p_3' },
  ];
  it('round trip', () => {
    for (const r of all) expect(parseRoute(routeHash(r))).toEqual(r);
  });
  it('anything else is the job list', () => {
    for (const h of ['', '#', '#/x', '#/jobs/a b/photos', '#/jobs/a1/photo/../map', '#/jobs/a1/photos/extra', '#/jobs/<x>/processing'])
      expect(parseRoute(h)).toEqual({ name: 'jobs' });
  });
  it('steps', () => {
    expect(all.map(stepOf)).toEqual([null, null, 'photos', 'map', 'map', 'preview']);
  });
});

describe('photo stage', () => {
  it('map, job status', () => {
    expect(photoStage(true, undefined)).toBe('mapped');
    expect(photoStage(false, undefined)).toBe('uploaded');
    expect(photoStage(false, job('queued'))).toBe('queued');
    expect(photoStage(false, job('running'))).toBe('mapping');
    expect(photoStage(false, job('done'))).toBe('mapped');
    expect(photoStage(false, job('failed'))).toBe('failed');
  });
});

describe('pollJob', () => {
  it('reads until done, sleeping between reads', async () => {
    const seq = [job('queued'), job('running'), job('done')];
    const sleeps: number[] = [];
    const seen: string[] = [];
    const end = await pollJob(async () => seq.shift()!, 'j1', async (ms) => { sleeps.push(ms); }, { intervalMs: 10, onUpdate: (j) => seen.push(j.status) });
    expect(end.status).toBe('done');
    expect(sleeps).toEqual([10, 10]);
    expect(seen).toEqual(['queued', 'running', 'done']);
  });
  it('stops after maxPolls (no endless loop)', async () => {
    let n = 0;
    const end = await pollJob(async () => { n++; return job('running'); }, 'j1', async () => {}, { maxPolls: 3 });
    expect(end.status).toBe('running');
    expect(n).toBe(4);
  });
});

describe('job label (D-156)', () => {
  it('the name when there is one, else the per-account job number', () => {
    expect(jobLabel({ title: 'Kitchen', job_number: 12 })).toEqual({ name: 'Kitchen' });
    expect(jobLabel({ title: '  ', job_number: 12 })).toEqual({ number: 12 });
    expect(jobLabel({ title: '', job_number: 1 })).toEqual({ number: 1 });
  });
});
