// @NATIVE_MIGRATION gesture: Pointer Events ids + positions fed to the zoom maths in core/zoom.ts (pinch, pan, + / − / fit); native: react-native-gesture-handler Pinch + Pan gestures feeding the same core functions.
// T-053: pinch-zoom and pan inside a photo box (scale screen, preview). The screen tracks its own pointers' positions in
// box px and hands them here; all maths is core/zoom.ts. Rules (core/zoom.ts head): not zoomed, one finger is the
// page's (T-055 page scroll); zoomed, one finger pans; two fingers pinch.
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Maximize, Minus, Plus } from 'lucide-react';
import type { Pt } from '../core/schema';
import type { View } from '../core/view';
import { TAP_SLOP } from '../core/scalePoints';
import { fitOf, isZoomed, panFrom, pinchFrom, refit, settle, stepZoom, zoomAround, zoomOf, ZOOM_MAX, ZOOM_STEP, type Frame } from '../core/zoom';

type Gesture =
  | { kind: 'pan'; id: number; from: Pt; v0: View; moving: boolean }
  | { kind: 'pinch'; ids: [number, number]; a0: Pt; b0: Pt; v0: View };

export interface Zoom {
  /** The view to draw with (fit when not zoomed); null until the box is measured. */
  view: View | null;
  zoomed: boolean;
  /** Zoom relative to fit (1 = fit). */
  level: number;
  /** A pointer went down at `at` (box px). 'pinch' = it is the second finger: the screen drops its tap. */
  down(id: number, at: Pt): 'pinch' | 'pan' | 'none';
  /** A pointer moved. True while a pinch or a pan (past the tap slop) is running: the screen drops its tap. */
  move(id: number, at: Pt): boolean;
  /** A pointer went up or was cancelled. */
  up(id: number): void;
  /** True while two fingers pinch. */
  pinching(): boolean;
  /** Fingers / pens on the photo now (handed to down, not yet up). */
  count(): number;
  step(dir: 1 | -1): void;
  /** Zoom one step in around `at` (box px): a double tap at fit. */
  inAt(at: Pt): void;
  fit(): void;
}

const same = (a: Frame | null, b: Frame | null) =>
  !!a && !!b && a.imgW === b.imgW && a.imgH === b.imgH && a.boxW === b.boxW && a.boxH === b.boxH;

export function useZoom(frame: Frame | null): Zoom {
  const [z, setZState] = useState<View | null>(null);
  const zRef = useRef<View | null>(null);
  const fRef = useRef<Frame | null>(frame);
  const pts = useRef(new Map<number, Pt>());
  const g = useRef<Gesture | null>(null);
  const setZ = useCallback((v: View | null) => { zRef.current = v; setZState(v); }, []);

  // the box or the photo changed size: the same zoom on the same photo point (fit stays fit)
  useEffect(() => {
    const old = fRef.current;
    fRef.current = frame;
    if (!frame || !old || same(old, frame)) return;
    g.current = null;
    setZ(old.imgW === frame.imgW && old.imgH === frame.imgH ? refit(zRef.current, old, frame) : null);
  }, [frame?.imgW, frame?.imgH, frame?.boxW, frame?.boxH]);   // eslint-disable-line react-hooks/exhaustive-deps

  const cur = (): View | null => (fRef.current ? zRef.current ?? fitOf(fRef.current) : null);
  const zoomedNow = () => !!fRef.current && isZoomed(zRef.current, fRef.current);

  const startPan = (id: number, at: Pt) => {
    const v0 = cur();
    g.current = v0 && zoomedNow() ? { kind: 'pan', id, from: at, v0, moving: false } : null;
  };

  const api: Zoom = {
    view: frame ? z ?? fitOf(frame) : null,
    zoomed: !!frame && isZoomed(z, frame),
    level: frame && z ? zoomOf(z, frame) : 1,
    down(id, at) {
      pts.current.set(id, at);
      const f = fRef.current, v0 = cur();
      if (!f || !v0) return 'none';
      if (pts.current.size === 2) {
        const [[ia, a], [ib, b]] = [...pts.current.entries()] as [[number, Pt], [number, Pt]];
        g.current = { kind: 'pinch', ids: [ia, ib], a0: a, b0: b, v0 };
        return 'pinch';
      }
      if (pts.current.size > 2) return 'pinch';
      startPan(id, at);
      return g.current ? 'pan' : 'none';
    },
    move(id, at) {
      if (!pts.current.has(id)) return false;
      pts.current.set(id, at);
      const f = fRef.current, gs = g.current;
      if (!f || !gs) return false;
      if (gs.kind === 'pinch') {
        const a = pts.current.get(gs.ids[0]), b = pts.current.get(gs.ids[1]);
        if (a && b) setZ(pinchFrom(gs.v0, gs.a0, gs.b0, a, b, f));
        return true;
      }
      if (gs.id !== id) return false;
      if (!gs.moving && Math.hypot(at[0] - gs.from[0], at[1] - gs.from[1]) < TAP_SLOP) return false;
      gs.moving = true;
      setZ(panFrom(gs.v0, gs.from, at, f));
      return true;
    },
    up(id) {
      pts.current.delete(id);
      const f = fRef.current, gs = g.current;
      if (!gs) return;
      if (gs.kind === 'pinch' && gs.ids.includes(id)) {
        const v = zRef.current;
        if (f && v) setZ(settle(v, f));
        g.current = null;
        // the finger left on the photo pans on from where it is (no jump)
        const rest = [...pts.current.entries()][0];
        if (rest) startPan(rest[0], rest[1]);
        return;
      }
      if (gs.kind === 'pan' && gs.id === id) g.current = null;
    },
    pinching: () => g.current?.kind === 'pinch',
    count: () => pts.current.size,
    step(dir) {
      const f = fRef.current, v = cur();
      if (!f || !v) return;
      const n = stepZoom(v, dir, f);
      setZ(isZoomed(n, f) ? n : null);
    },
    inAt(at) {
      const f = fRef.current, v = cur();
      if (f && v) setZ(zoomAround(v, at, ZOOM_STEP, f));
    },
    fit() { g.current = null; setZ(null); },
  };
  return api;
}

/** + / − / whole photo, each a 44 px target, over the photo's bottom end corner. */
export function ZoomButtons({ zoom }: { zoom: Zoom }) {
  const { t } = useTranslation();
  if (!zoom.view) return null;
  return (
    <div className="zoom-btns" role="group" data-zoom={zoom.level.toFixed(2)}
      onPointerDown={(e) => e.stopPropagation()}>
      <button type="button" className="zoom-btn" aria-label={t('zoom.in')} title={t('zoom.in')} data-zoom-in=""
        disabled={zoom.level >= ZOOM_MAX - 1e-6} onClick={() => zoom.step(1)}><Plus size={22} /></button>
      <button type="button" className="zoom-btn" aria-label={t('zoom.out')} title={t('zoom.out')} data-zoom-out=""
        disabled={!zoom.zoomed} onClick={() => zoom.step(-1)}><Minus size={22} /></button>
      <button type="button" className="zoom-btn" aria-label={t('zoom.fit')} title={t('zoom.fit')} data-zoom-fit=""
        disabled={!zoom.zoomed} onClick={() => zoom.fit()}><Maximize size={20} /></button>
    </div>
  );
}
