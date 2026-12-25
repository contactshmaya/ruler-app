// T-095 (D-250): the "still working" display while a photo is mapped (no DOM; ui/ only renders it).
// Thresholds from the T-090 run times of the production agent (214 mapped web kitchens, 2026-12-24/25): median 103 s,
// 63 % within 2 min, 85 % within 3 min, 95 % within 4 min, 99 % within 5 min, max 310 s; the agent's deadline is 295 s.
// Longer runs go with more fronts (median 70 s under 15 fronts, about 200 s at 25+). So: the start line says "most under
// 2 minutes, many cabinets up to 5"; after 2 min a calmer "many cabinets, still working"; past 5 min "longer than usual".
// The leave line: verified that the engine job runs on with the screen closed and the map is there on return
// (server/tests/test_still_working_t095.py, web/e2e/stillworking.e2e.ts). No percentage: the engine gives no progress.
import type { Job } from './cloud';

export type WaitPhase = 'start' | 'leave' | 'long' | 'late';
/** From here the screen says the carpenter may leave (the first seconds show that the map has begun). */
export const WAIT_LEAVE_S = 30;
/** About 2 min: the calmer line (63 % of the T-090 maps were done by then). */
export const WAIT_LONG_S = 120;
/** 5 min: past what the start line promised (99 % of the T-090 maps were done by then). */
export const WAIT_LATE_S = 300;
/** A device clock further than this from the engine's start time is not trusted (skew, wrong time zone setting). */
const TRUST_BEHIND_S = 10;
const TRUST_AHEAD_S = 1800;

/** Whole seconds the photo has been mapping: from the engine's start time (else its created time). If the device clock
 * is clearly off the engine's (more than 10 s behind or 30 min ahead), from `seenMs`, when this screen first saw it. */
export function waitSeconds(job: Pick<Job, 'started_at' | 'created_at'>, nowMs: number, seenMs: number): number {
  const start = Date.parse(job.started_at ?? job.created_at);
  const d = (nowMs - start) / 1000;
  if (Number.isFinite(d) && d >= -TRUST_BEHIND_S && d <= TRUST_AHEAD_S) return Math.max(0, Math.floor(d));
  return Math.max(0, Math.floor((nowMs - seenMs) / 1000));
}

export function waitPhase(sec: number): WaitPhase {
  if (sec >= WAIT_LATE_S) return 'late';
  if (sec >= WAIT_LONG_S) return 'long';
  if (sec >= WAIT_LEAVE_S) return 'leave';
  return 'start';
}

export const waitShowsLeave = (p: WaitPhase) => p !== 'start';

/** m:ss (minutes not capped). */
export function clockText(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** `line` = the message under the time (shell.processing.wait.<line>): the leave phase keeps the start line. */
export interface MappingWait { sec: number; phase: WaitPhase; clock: string; leave: boolean; line: 'start' | 'long' | 'late' }

/** The wait of a running map job, or null (no job, queued, done or failed). */
export function mappingWait(job: Job | undefined, nowMs: number, seenMs: number): MappingWait | null {
  if (!job || job.status !== 'running') return null;
  const sec = waitSeconds(job, nowMs, seenMs);
  const phase = waitPhase(sec);
  return { sec, phase, clock: clockText(sec), leave: waitShowsLeave(phase), line: phase === 'leave' ? 'start' : phase };
}
