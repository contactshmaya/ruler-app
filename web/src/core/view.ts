// Zoom / pan maths for the editor canvas (screen = image * scale + offset). No DOM.
import type { Pt } from './schema';

export interface View { scale: number; tx: number; ty: number }

export const MIN_ZOOM = 0.5;   // relative to "fit"
export const MAX_ZOOM = 16;

export function fitView(imgW: number, imgH: number, cw: number, ch: number, margin = 8): View {
  const scale = Math.min((cw - 2 * margin) / imgW, (ch - 2 * margin) / imgH);
  return { scale, tx: (cw - imgW * scale) / 2, ty: (ch - imgH * scale) / 2 };
}

export const toImage = (v: View, p: Pt): Pt => [(p[0] - v.tx) / v.scale, (p[1] - v.ty) / v.scale];
export const toScreen = (v: View, p: Pt): Pt => [p[0] * v.scale + v.tx, p[1] * v.scale + v.ty];

function clampScale(s: number, fitScale: number): number {
  return Math.min(fitScale * MAX_ZOOM, Math.max(fitScale * MIN_ZOOM, s));
}

/** Zoom by `factor` keeping the image point under `at` (screen) where it is. */
export function zoomAt(v: View, at: Pt, factor: number, fitScale: number): View {
  const scale = clampScale(v.scale * factor, fitScale);
  const ip = toImage(v, at);
  return { scale, tx: at[0] - ip[0] * scale, ty: at[1] - ip[1] * scale };
}

export const panBy = (v: View, dx: number, dy: number): View => ({ ...v, tx: v.tx + dx, ty: v.ty + dy });

/** Two-finger pinch: fingers moved from (a0, b0) to (a1, b1); the image point between them follows the fingers. */
export function pinch(v: View, a0: Pt, b0: Pt, a1: Pt, b1: Pt, fitScale: number): View {
  const d0 = Math.hypot(b0[0] - a0[0], b0[1] - a0[1]) || 1;
  const d1 = Math.hypot(b1[0] - a1[0], b1[1] - a1[1]) || 1;
  const m0: Pt = [(a0[0] + b0[0]) / 2, (a0[1] + b0[1]) / 2];
  const m1: Pt = [(a1[0] + b1[0]) / 2, (a1[1] + b1[1]) / 2];
  const ip = toImage(v, m0);
  const scale = clampScale(v.scale * (d1 / d0), fitScale);
  return { scale, tx: m1[0] - ip[0] * scale, ty: m1[1] - ip[1] * scale };
}

/** Hit tolerance in image px for a touch target of `pt` screen points (app-CLAUDE §6a: targets ≥ 44 pt → 22 pt radius). */
export const hitTolerance = (v: View, pt = 22): number => pt / v.scale;

/** Inspect margins around a selected front, as a share of its longer side (D-80; cm once the map has a scale). */
export const INSPECT_MARGINS = [0.1, 0.25, 0.5] as const;

/**
 * View that frames the points (a front's corners) plus `margin` × their longer side on every side, centred in the
 * canvas. The zoom stays inside the usual limits (MIN_ZOOM … MAX_ZOOM of "fit").
 */
export function frameView(pts: Pt[], margin: number, cw: number, ch: number, fitScale: number): View {
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const m = Math.max(x1 - x0, y1 - y0) * margin;
  const w = Math.max(1, x1 - x0 + 2 * m), h = Math.max(1, y1 - y0 + 2 * m);
  const scale = clampScale(Math.min(cw / w, ch / h), fitScale);
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  return { scale, tx: cw / 2 - cx * scale, ty: ch / 2 - cy * scale };
}

/** T-111 r2 (owner's eye): on a narrow canvas (a phone) the first view fits the width of the cabinet area (the fronts'
 * corners plus a small margin) instead of the whole photo, which left the photo small between empty bands. Only when
 * that zooms in; elsewhere, or with no fronts, the whole photo. The fit scale stays the whole photo's (zoom limits). */
export function startView(imgW: number, imgH: number, cw: number, ch: number, fronts: readonly Pt[] | null, narrowPx = 600): { view: View; fitScale: number } {
  const fit = fitView(imgW, imgH, cw, ch);
  if (!fronts || fronts.length < 2 || cw >= narrowPx) return { view: fit, fitScale: fit.scale };
  const v = frameView([...fronts], 0.04, cw, ch, fit.scale);
  return { view: v.scale > fit.scale ? v : fit, fitScale: fit.scale };
}
