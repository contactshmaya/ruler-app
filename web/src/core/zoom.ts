// T-053: pinch-zoom and pan inside a photo box (the scale screen's photo, the preview's render / original). Pure
// maths, no DOM: screen = image * v.scale + (v.tx, v.ty) (core/view.ts). The UI turns pointers into these calls.
//
// Rules (documented in the card T-053):
// - "Fit" (the whole photo in the box) is the smallest zoom; the largest is ZOOM_MAX × fit.
// - Not zoomed: one finger belongs to the page (T-055: a swipe on the photo scrolls the page); two fingers pinch.
// - Zoomed: one finger pans the photo (the photo box holds the touch); two fingers pinch; the page scrolls from
//   anywhere outside the photo, and the fit button (or a double tap where taps mean nothing else) goes back to fit.
// - The photo never leaves the box: zoomed, each edge may come at most `margin` px inside the box (room for a point's
//   cross and its 44 px target on the photo's edge, T-054 r3).
import type { Pt } from './schema';
import { fitView, toImage, type View } from './view';

export const ZOOM_MAX = 8;
/** One tap of + / − zooms by this factor. */
export const ZOOM_STEP = 2;
/** Zoomed, a photo edge may come this far inside the box (screen px): 22 px target radius + 2 px. */
export const PAN_MARGIN = 24;
/** A pinch that ends below this × fit snaps back to fit. */
export const SNAP_FIT = 1.05;
/** Double tap: the second tap within this many ms and this many screen px of the first. */
export const DOUBLE_TAP_MS = 300;
export const DOUBLE_TAP_PX = 30;

export interface Frame { imgW: number; imgH: number; boxW: number; boxH: number }

/** The fit view (no margin): the whole photo, centred. */
export const fitOf = (f: Frame): View => fitView(f.imgW, f.imgH, f.boxW, f.boxH, 0);

/** Zoom relative to fit (1 = fit). */
export const zoomOf = (v: View, f: Frame): number => v.scale / fitOf(f).scale;

/** True when the view is zoomed in past fit (by more than a rounding error). */
export const isZoomed = (v: View | null, f: Frame): boolean => !!v && zoomOf(v, f) > 1 + 1e-6;

function clampAxis(t: number, content: number, box: number, margin: number): number {
  if (content + 2 * margin <= box) return (box - content) / 2;     // smaller than the box: centred
  return Math.min(margin, Math.max(box - content - margin, t));
}

/** The view kept inside the rules: scale between fit and ZOOM_MAX × fit; at fit exactly the fit view; zoomed, the
 * photo covers the box but for `margin` px at each edge. */
export function clampView(v: View, f: Frame, margin = PAN_MARGIN): View {
  const fit = fitOf(f);
  const scale = Math.min(fit.scale * ZOOM_MAX, Math.max(fit.scale, v.scale));
  if (scale <= fit.scale * (1 + 1e-6)) return fit;
  return { scale, tx: clampAxis(v.tx, f.imgW * scale, f.boxW, margin), ty: clampAxis(v.ty, f.imgH * scale, f.boxH, margin) };
}

/** Zoom by `factor` keeping the photo point under `at` (screen px) where it is; clamped. */
export function zoomAround(v: View, at: Pt, factor: number, f: Frame): View {
  const ip = toImage(v, at);
  const scale = v.scale * factor;
  return clampView({ scale, tx: at[0] - ip[0] * scale, ty: at[1] - ip[1] * scale }, f);
}

/** The + / − buttons: one step in or out around the box centre. */
export const stepZoom = (v: View, dir: 1 | -1, f: Frame): View =>
  zoomAround(v, [f.boxW / 2, f.boxH / 2], dir > 0 ? ZOOM_STEP : 1 / ZOOM_STEP, f);

/** One finger dragging a zoomed photo: the view at the press, moved by the finger's travel; clamped. */
export const panFrom = (v0: View, from: Pt, to: Pt, f: Frame): View =>
  clampView({ ...v0, tx: v0.tx + to[0] - from[0], ty: v0.ty + to[1] - from[1] }, f);

/** Two-finger pinch from the press (fingers a0, b0 on view v0) to now (a1, b1): the photo point between the fingers
 * follows their midpoint and the zoom follows their spread; clamped. */
export function pinchFrom(v0: View, a0: Pt, b0: Pt, a1: Pt, b1: Pt, f: Frame): View {
  const d0 = Math.hypot(b0[0] - a0[0], b0[1] - a0[1]) || 1;
  const d1 = Math.hypot(b1[0] - a1[0], b1[1] - a1[1]) || 1;
  const m0: Pt = [(a0[0] + b0[0]) / 2, (a0[1] + b0[1]) / 2];
  const m1: Pt = [(a1[0] + b1[0]) / 2, (a1[1] + b1[1]) / 2];
  const ip = toImage(v0, m0);
  const fit = fitOf(f);
  const scale = Math.min(fit.scale * ZOOM_MAX, Math.max(fit.scale, v0.scale * (d1 / d0)));
  return clampView({ scale, tx: m1[0] - ip[0] * scale, ty: m1[1] - ip[1] * scale }, f);
}

/** At the end of a pinch: a zoom this close to fit becomes fit (null = fit). */
export const settle = (v: View, f: Frame): View | null => (zoomOf(v, f) < SNAP_FIT ? null : clampView(v, f));

/** The stored zoom after the box or photo changed size: the same zoom and the same photo point at the box centre. */
export function refit(v: View | null, old: Frame, now: Frame): View | null {
  if (!v || !isZoomed(v, old)) return null;
  const z = zoomOf(v, old);
  const c = toImage(v, [old.boxW / 2, old.boxH / 2]);
  const scale = fitOf(now).scale * z;
  return clampView({ scale, tx: now.boxW / 2 - c[0] * scale, ty: now.boxH / 2 - c[1] * scale }, now);
}

/** True when a tap at `at` (time `t` ms) is the second of a double tap after the tap `prev`. */
export const isDoubleTap = (prev: { t: number; at: Pt } | null, t: number, at: Pt): boolean =>
  !!prev && t - prev.t <= DOUBLE_TAP_MS && Math.hypot(at[0] - prev.at[0], at[1] - prev.at[1]) <= DOUBLE_TAP_PX;

/** The SVG viewBox that shows view `v` in a box of boxW × boxH (with preserveAspectRatio meet the mapping is exact). */
export function viewBoxOf(v: View, boxW: number, boxH: number): [number, number, number, number] {
  return [-v.tx / v.scale, -v.ty / v.scale, boxW / v.scale, boxH / v.scale];
}

/** T-053 r3: a zoomed picture drawn with a CSS transform (screen = t + s × local, origin top-left) stays inside its own
 * w × h layout box: the clip-path inset (top, right, bottom, left) in the picture's local px. Nothing is clipped at fit. */
export function clipInset(v: View, w: number, h: number): [number, number, number, number] {
  const s = v.scale;
  return [Math.max(0, -v.ty / s), Math.max(0, w - (w - v.tx) / s), Math.max(0, h - (h - v.ty) / s), Math.max(0, -v.tx / s)];
}
