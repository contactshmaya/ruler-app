// @NATIVE_MIGRATION layout: ResizeObserver + getBoundingClientRect give the Openings drawing's on-screen scale (screen px per drawing unit, T-045); native: onLayout of the drawing view.
// T-045 follow-up (Vera nit b): one ResizeObserver per mounted drawing, not one per render.
import { useCallback, useEffect, useRef, useState } from 'react';

/** The part of an <svg> the scale needs (a fake one in tests). */
export interface ScaledEl { viewBox: { baseVal: { width: number; height: number } | null }; getBoundingClientRect(): { width: number; height: number } }
type Observer = { observe(el: never): void; disconnect(): void };
export type ObserverCtor = new (cb: () => void) => Observer;

/** Screen px per drawing unit, or null while the drawing has no size yet. */
export function drawingScale(el: ScaledEl): number | null {
  const vb = el.viewBox.baseVal;
  if (!vb || !vb.width || !vb.height) return null;
  // T-050: the drawing keeps its proportions inside the box (preserveAspectRatio meet), so a box capped in height (a
  // sideways phone) draws smaller than its width says: the scale is the smaller of the two ratios
  const r = el.getBoundingClientRect();
  return Math.min(r.width / vb.width, r.height / vb.height);
}

/** Read the scale now and on every resize of `el`; returns the cleanup. No observer where the browser has none. */
export function watchDrawingScale(el: ScaledEl, set: (s: number) => void, RO: ObserverCtor | undefined): () => void {
  const read = () => { const s = drawingScale(el); if (s !== null) set(s); };
  read();
  if (!RO) return () => {};
  const ro = new RO(read);
  ro.observe(el as never);
  return () => ro.disconnect();
}

/**
 * The drawing's screen px per drawing unit (0 until known). Put `ref` on the <svg>. The observer is made once per mounted
 * element (a new element, e.g. after the drawing was hidden, gets a new one); the scale is also re-read after each
 * render without a new observer, since a new map changes the viewBox without resizing the element.
 */
export function useDrawingScale(): [(el: SVGSVGElement | null) => void, number] {
  const [el, setEl] = useState<SVGSVGElement | null>(null);
  const [pxPerUnit, setPxPerUnit] = useState(0);
  const elRef = useRef<SVGSVGElement | null>(null);
  const ref = useCallback((e: SVGSVGElement | null) => { elRef.current = e; setEl(e); }, []);
  useEffect(() => {
    if (!el) return;
    return watchDrawingScale(el, setPxPerUnit, typeof ResizeObserver === 'undefined' ? undefined : ResizeObserver);
  }, [el]);
  useEffect(() => {
    const e = elRef.current;
    if (!e) return;
    const s = drawingScale(e);
    if (s !== null) setPxPerUnit(s);
  });
  return [ref, pxPerUnit];
}
