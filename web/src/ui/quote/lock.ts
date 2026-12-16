// @NATIVE_MIGRATION navigation: window pointerdown + setTimeout for the price screen's idle lock; native: AppState + a touch responder on the screen root.
// The protected price screen stays open for this visit until "show the customer", leaving the price screen, or
// GATE_IDLE_MS without a touch (proposal). Memory only: a reload always asks again.
import { useEffect, useState } from 'react';
import { GATE_IDLE_MS } from '../../core/quoteFlow';

let open = false;
const subs = new Set<(v: boolean) => void>();
const set = (v: boolean) => { open = v; subs.forEach((f) => f(v)); };

export const unlockPrice = () => set(true);
export const lockPrice = () => set(false);

/** Whether the price screen is open; while it is, any touch restarts the idle timer. */
export function usePriceLock(): boolean {
  const [v, setV] = useState(open);
  useEffect(() => { subs.add(setV); return () => { subs.delete(setV); }; }, []);
  useEffect(() => {
    if (!v) return;
    let id = setTimeout(lockPrice, GATE_IDLE_MS);
    const touch = () => { clearTimeout(id); id = setTimeout(lockPrice, GATE_IDLE_MS); };
    window.addEventListener('pointerdown', touch);
    window.addEventListener('keydown', touch);
    return () => { clearTimeout(id); window.removeEventListener('pointerdown', touch); window.removeEventListener('keydown', touch); };
  }, [v]);
  return v;
}
