// T-115: the maker simulator's "still working" display while photos upload, map and paint (no DOM; ui/ only renders it).
// Same thresholds as the carpenter app (T-095, core/mappingWait.ts): the start line under 2 min, a calmer line from
// 2 min, "longer than usual" from 5 min. No "you can leave this screen" line: the simulator keeps its photos in the
// page only, so leaving loses them. The time counts on the device from when the stage began (the sim's jobs carry no
// engine start time). No percentage: the engine gives no progress.
import { clockText, WAIT_LATE_S, WAIT_LONG_S } from './mappingWait';

export type SimStage = 'upload' | 'map' | 'paint';
export const SIM_STAGES: readonly SimStage[] = ['upload', 'map', 'paint'];
export type SimWaitLine = 'start' | 'long' | 'late';

export interface SimWait { stage: SimStage; sec: number; clock: string; line: SimWaitLine; lineKey: string; elapsedKey: string }

/** The message key under the time. The map reuses the carpenter app's start and long lines (same engine, same
 * times); its late line is the simulator's own (a homeowner cannot mark a photo by hand). */
export function simWaitLineKey(stage: SimStage, line: SimWaitLine): string {
  if (stage === 'map' && line !== 'late') return `shell.processing.wait.${line}`;
  return `sim.wait.${stage}.${line}`;
}

export function simWaitLine(sec: number): SimWaitLine {
  return sec >= WAIT_LATE_S ? 'late' : sec >= WAIT_LONG_S ? 'long' : 'start';
}

/** The wait of a stage that began at `startMs` (device ms), or null when nothing is waiting. */
export function simWait(stage: SimStage, startMs: number | null, nowMs: number): SimWait | null {
  if (startMs === null || !Number.isFinite(startMs)) return null;
  const sec = Math.max(0, Math.floor((nowMs - startMs) / 1000));
  const line = simWaitLine(sec);
  return { stage, sec, clock: clockText(sec), line, lineKey: simWaitLineKey(stage, line), elapsedKey: 'shell.processing.wait.elapsed' };
}

/** Full-screen before / after: where the divider stands, as a fraction of the picture's width from its left edge.
 * `pos` = how much shows "before" from the reading start (left to right: from the left; Hebrew: from the right). */
export function dividerFraction(pos: number, rtl: boolean): number {
  const p = Math.max(0, Math.min(100, pos)) / 100;
  return rtl ? 1 - p : p;
}
