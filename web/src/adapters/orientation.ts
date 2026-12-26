// @NATIVE_MIGRATION orientation: window.innerWidth / innerHeight with the "resize" and "orientationchange" events tell the turn-sideways hint (D-277) whether the phone is upright, and sessionStorage keeps "hint closed" for this visit; native: Dimensions.addEventListener("change") (or expo-screen-orientation) + a module variable for the visit.
// T-122: the screen's size for core/summary.ts showTurnHint; no decision here.
import type { Viewport } from '../core/summary';

const KEY = 'ruler.turnHintClosed';
let closedHere = false;   // storage blocked: closed for this page only
const listeners = new Set<() => void>();

/** The window's size now (0 × 0 where there is no window, e.g. a static render in a test). */
export function viewport(): Viewport {
  if (typeof window === 'undefined') return { w: 0, h: 0 };
  return { w: window.innerWidth, h: window.innerHeight };
}

/** Calls `cb` when the screen turns or the window changes size. Returns the unsubscribe. */
export function onViewport(cb: () => void): () => void {
  if (typeof window === 'undefined') return () => undefined;
  window.addEventListener('resize', cb);
  window.addEventListener('orientationchange', cb);
  return () => { window.removeEventListener('resize', cb); window.removeEventListener('orientationchange', cb); };
}

/** "Closed for this visit": one flag for every screen that shows the hint. */
export const turnHint = {
  closed(): boolean {
    if (closedHere) return true;
    try { return typeof sessionStorage !== 'undefined' && sessionStorage.getItem(KEY) === '1'; } catch { return false; }
  },
  close(): void {
    closedHere = true;
    try { sessionStorage.setItem(KEY, '1'); } catch { /* blocked: closedHere keeps it closed on this page */ }
    for (const l of [...listeners]) l();
  },
  /** Another screen's hint was closed: every open hint hides at once. */
  onChange(cb: () => void): () => void { listeners.add(cb); return () => void listeners.delete(cb); },
};
