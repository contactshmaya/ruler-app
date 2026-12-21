// @NATIVE_MIGRATION navigation: window pointerdown + setTimeout for the price screen's idle lock; native: AppState + a touch responder on the screen root.
// The protected screens (price, settings) stay open for this visit until "show the customer", leaving them, or
// GATE_IDLE_MS without a touch (proposal). Memory only: a reload always asks again. The level says how the gate was
// passed: settings need 'pin' (the code), a plain confirm only opens the price screen when the carpenter chose it.
import { useEffect, useState } from 'react';
import { GATE_IDLE_MS } from '../../core/quoteFlow';

export type Unlock = 'pin' | 'confirm' | null;
let open: Unlock = null;
const subs = new Set<(v: Unlock) => void>();
const set = (v: Unlock) => { open = v; subs.forEach((f) => f(v)); };

export const unlockPrice = (how: 'pin' | 'confirm') => set(how);
export const lockPrice = () => set(null);

/** How the protected screens are open (null = shut); while open, any touch restarts the idle timer. */
export function usePriceLock(): Unlock {
  const [v, setV] = useState<Unlock>(open);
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
