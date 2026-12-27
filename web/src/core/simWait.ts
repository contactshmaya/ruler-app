// T-115: the maker simulator's "still working" display while photos upload, map and paint (no DOM; ui/ only renders it).
// Thresholds (T-115 r2): the upload keeps the carpenter app's (T-095, core/mappingWait.ts: calmer line from 2 min,
// "longer than usual" from 5 min); map and paint follow their own client timeout (simThresholds). No "you can leave this screen" line: the simulator keeps its photos in the
// page only, so leaving loses them. The time counts on the device from when the stage began (the sim's jobs carry no
// engine start time). No percentage: the engine gives no progress.
import { clockText, WAIT_LATE_S, WAIT_LONG_S } from './mappingWait';

export type SimStage = 'upload' | 'map' | 'paint';
export const SIM_STAGES: readonly SimStage[] = ['upload', 'map', 'paint'];
export type SimWaitLine = 'start' | 'long' | 'late';

/** T-115 r2 (item 6, Vera): the client's own limit per stage, in seconds (SimApp's waitJob calls use these, values
 * unchanged: changing them is the CTO's call). The upload has none (a plain request). */
export const SIM_TIMEOUT_S: Record<SimStage, number | null> = { upload: null, map: 240, paint: 120 };

/** When the calmer "long" line (and the examples line) and the "late" line begin, per stage. With a client timeout the
 * long line starts at half of it and there is no late line (it could never show before the client gives up). Without
 * one (upload) the carpenter app's thresholds (T-095: 2 min, 5 min). */
export function simThresholds(stage: SimStage): { long: number; late: number | null } {
  const limit = SIM_TIMEOUT_S[stage];
  return limit === null ? { long: WAIT_LONG_S, late: WAIT_LATE_S } : { long: limit / 2, late: null };
}

/** T-115 r4 (Vera): the minute count a stage's lines may promise ("up to {{minutes}} minutes") comes from that stage's
 * client timeout (map 240 s → 4), so no line promises longer than the client waits. Stages without a limit: none. */
export function simLineParams(stage: SimStage): Record<string, number> {
  const limit = SIM_TIMEOUT_S[stage];
  return limit === null ? {} : { minutes: Math.floor(limit / 60) };
}

/** The lines a stage can show, in order. */
export function simLines(stage: SimStage): SimWaitLine[] {
  return simThresholds(stage).late === null ? ['start', 'long'] : ['start', 'long', 'late'];
}

export interface SimWait { stage: SimStage; sec: number; clock: string; line: SimWaitLine; lineKey: string; lineParams: Record<string, number>; elapsedKey: string }

/** The message key under the time. Every map and paint line is the simulator's own (T-115 r4: the carpenter app's
 * start line promises 5 minutes, the sim gives up at 4); the map lines (owner's eye T-115 r1: a homeowner's words, "still finding the fronts", not
 * "mapping"; and a homeowner cannot mark a photo by hand). The upload line is singular for one photo, plural for more. */
export function simWaitLineKey(stage: SimStage, line: SimWaitLine, photos = 2): string {
  if (stage === 'upload' && photos === 1) return `sim.wait.upload1.${line}`;
  return `sim.wait.${stage}.${line}`;
}

/** The step's own name on the working screen: "Uploading the photo" for one, "…the photos" for more (owner's eye r1). */
export function simStepKey(stage: SimStage, photos: number): string {
  return stage === 'upload' && photos > 1 ? 'sim.working.uploadMany' : `sim.working.${stage}`;
}

/** T-115 D-276 d: one fixed line under the current step (no rotation, no timer), only while the stage is in its start
 * line; from the stage's long line on, that line takes over. Plural upload wording for several photos. */
export function simStepDetailKey(w: SimWait | null): string | null {
  if (!w || w.line !== 'start') return null;
  if (w.stage === 'upload') return w.lineKey.startsWith('sim.wait.upload1.') ? 'sim.working.detail.upload' : 'sim.working.detail.uploadMany';
  return `sim.working.detail.${w.stage}`;
}

/** "This is taking a little longer, meanwhile see examples": only once the CURRENT stage passed its own 2 minutes, so
 * it never carries over to the next stage at 0:00 (owner's eye T-115 r1, fix 1). */
export function simShowsExamples(w: SimWait | null): boolean {
  return !!w && w.line !== 'start';
}

/** T-124 (D-276 c): the visitor may pick model and colour on the wait screen while the photo uploads and maps; the
 * choice locks once the paint begins, so a change can never start a second render for the same request. */
export function simChoiceOpen(stage: SimStage): boolean {
  return stage !== 'paint';
}

/** T-124: the line over the wait screen's strips: "choose while we work", then "painting your choice". */
export function simChoiceKey(stage: SimStage): string {
  return simChoiceOpen(stage) ? 'sim.working.choose' : 'sim.working.chosen';
}

export function simWaitLine(sec: number, stage: SimStage = 'upload'): SimWaitLine {
  const t = simThresholds(stage);
  return t.late !== null && sec >= t.late ? 'late' : sec >= t.long ? 'long' : 'start';
}

/** The wait of a stage that began at `startMs` (device ms), or null when nothing is waiting. */
export function simWait(stage: SimStage, startMs: number | null, nowMs: number, photos = 2): SimWait | null {
  if (startMs === null || !Number.isFinite(startMs)) return null;
  const sec = Math.max(0, Math.floor((nowMs - startMs) / 1000));
  const line = simWaitLine(sec, stage);
  return { stage, sec, clock: clockText(sec), line, lineKey: simWaitLineKey(stage, line, photos), lineParams: simLineParams(stage),
    elapsedKey: 'shell.processing.wait.elapsed' };
}

/** Full-screen before / after: where the divider stands, as a fraction of the picture's width from its left edge.
 * `pos` = how much shows "before" from the reading start (left to right: from the left; Hebrew: from the right). */
export function dividerFraction(pos: number, rtl: boolean): number {
  const p = Math.max(0, Math.min(100, pos)) / 100;
  return rtl ? 1 - p : p;
}
