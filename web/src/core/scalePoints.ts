// T-054 / T-055: the scale screen's tile points – the cross marker, its touch target, the tap / drag rule and the
// magnifier (loupe). Screen = image * v.scale + (v.tx, v.ty) (core/view.ts). No DOM.
import type { Pt } from './schema';
import { toImage, toScreen, type View } from './view';

/** Touch target radius in screen px (app-CLAUDE §6a: targets ≥ 44 pt). */
export const HANDLE_R = 22;
/** A finger / pen that moves less than this (screen px) between down and up is a tap; more is a scroll or a drag. */
export const TAP_SLOP = 10;
/** The cross: a gap of GAP px around the exact point, arms ARM px long beyond it (screen px). */
export const CROSS_GAP = 4;
export const CROSS_ARM = 14;
/** The magnifier: LOUPE_SIZE px across, LOUPE_ZOOM × the photo as drawn, LOUPE_LIFT px clear of the finger. */
export const LOUPE_SIZE = 120;
export const LOUPE_ZOOM = 3;
export const LOUPE_LIFT = 36;

/**
 * T-065: the photo box's height on a sideways phone, from the room its scroller gives it (the scroller's inner height
 * between the real top and bottom bars, screen px). A box centred in that room leaves a corner point's whole touch
 * target (radius `r`) plus `slack` px clear above and below, so it shrinks no more than that; never above `max`.
 */
export const sidewaysBoxHeight = (room: number, max = 640, r = HANDLE_R, slack = 1): number =>
  Math.max(0, Math.min(max, Math.floor(room - 2 * (r + slack))));

/** The point nearest to `at` (screen px) within the touch target, or null. */
export function pickPoint(v: View, pts: readonly Pt[], at: Pt, r = HANDLE_R): number | null {
  let best: number | null = null, d0 = r;
  pts.forEach((p, i) => {
    const s = toScreen(v, p);
    const d = Math.hypot(s[0] - at[0], s[1] - at[1]);
    if (d <= d0) { d0 = d; best = i; }
  });
  return best;
}

/** True when down → up moved less than the slop (a tap, not a scroll or a drag). */
export const isTap = (down: Pt, up: Pt, slop = TAP_SLOP): boolean => Math.hypot(up[0] - down[0], up[1] - down[1]) < slop;

/** Keeps an image point on the photo. */
export const clampToImage = (p: Pt, w: number, h: number): Pt => [Math.min(w, Math.max(0, p[0])), Math.min(h, Math.max(0, p[1]))];

/** Where a dragged point goes: the finger's position plus the grab offset taken at the press (so the point never jumps
 * under the finger; a pen pressed on the point has no offset at all), on the photo. */
export function dragTo(v: View, finger: Pt, grab: Pt, w: number, h: number): Pt {
  const p = toImage(v, finger);
  return clampToImage([p[0] + grab[0], p[1] + grab[1]], w, h);
}

/** The grab offset (image px) between a point and the finger that pressed it. */
export function grabOffset(v: View, point: Pt, finger: Pt): Pt {
  const f = toImage(v, finger);
  return [point[0] - f[0], point[1] - f[1]];
}

/** The cross's four arms around `p`, in the units of `k` screen px per unit (1 on screen, v.scale in image px). */
export function crossArms(p: Pt, k: number, gap = CROSS_GAP, arm = CROSS_ARM): [Pt, Pt][] {
  const g = gap / k, e = (gap + arm) / k;
  return [
    [[p[0] - e, p[1]], [p[0] - g, p[1]]], [[p[0] + g, p[1]], [p[0] + e, p[1]]],
    [[p[0], p[1] - e], [p[0], p[1] - g]], [[p[0], p[1] + g], [p[0], p[1] + e]],
  ];
}

export interface Loupe {
  /** Top-left corner of the loupe in the photo box (screen px) and its size. */
  left: number; top: number; size: number;
  /** The part of the photo it shows (image px): x, y, width, height – centred on the point. */
  view: [number, number, number, number];
}

/** The magnifier for a point being dragged: above the finger, or below it near the top edge; kept inside the box
 * (cw × ch screen px) sideways. */
export function loupe(v: View, p: Pt, cw: number, ch: number, size = LOUPE_SIZE, zoom = LOUPE_ZOOM, lift = LOUPE_LIFT): Loupe {
  const s = toScreen(v, p);
  const span = size / (v.scale * zoom);
  let top = s[1] - lift - size;
  if (top < 0) top = Math.min(s[1] + lift, Math.max(0, ch - size));
  const left = Math.min(Math.max(0, s[0] - size / 2), Math.max(0, cw - size));
  return { left, top, size, view: [p[0] - span / 2, p[1] - span / 2, span, span] };
}

/** The tile line between the two points, stopped `d` short of each (image px), so the cross's centre gap stays clear. */
export function trimLine(a: Pt, b: Pt, d: number): [Pt, Pt] | null {
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (len <= 2 * d) return null;
  const ux = (b[0] - a[0]) / len, uy = (b[1] - a[1]) / len;
  return [[a[0] + ux * d, a[1] + uy * d], [b[0] - ux * d, b[1] - uy * d]];
}

/** T-054 r2: where a front's label goes so it stays clear of the tile crosses. `c` = the label's centre (image px),
 * `k` = screen px per image px, `fs` = font size (image px), `chars` = the label's length. A label that would touch a
 * cross (with `pad` screen px to spare) moves up or down, away from it; the point never moves. */
export function labelClear(c: Pt, pts: readonly Pt[], k: number, fs: number, chars: number, pad = 4): Pt {
  const halfW = 0.32 * fs * Math.max(1, chars), halfH = 0.6 * fs;
  const reach = (CROSS_GAP + CROSS_ARM + pad) / k;
  let y = c[1];
  for (const p of pts) {
    if (Math.abs(p[0] - c[0]) < halfW + reach && Math.abs(p[1] - y) < halfH + reach) {
      y = p[1] <= y ? p[1] + reach + halfH : p[1] - reach - halfH;
    }
  }
  return [c[0], y];
}

/** T-152 (stack 2 owner's eye 3): the smallest front number on the quote picture, in screen px (at 390 px wide the
 * photo's own size, the long side / 40, drew it about 8 px high: hard to read at arm's length). */
export const LABEL_MIN_PX = 16;

/** T-152: the front numbers' font size in photo px: the long side / 40 as before, but never under `minPx` on screen at
 * the photo's fit scale `fitK` (screen px per photo px; zoomed in, the numbers grow with the photo as before). */
export function labelFontSize(w: number, h: number, fitK: number, minPx = LABEL_MIN_PX): number {
  const base = Math.max(w, h) / 40;
  return fitK > 0 && Number.isFinite(fitK) ? Math.max(base, minPx / fitK) : base;
}
