// @NATIVE_MIGRATION storage: the measurer lock lives in localStorage through the storage adapter (deviceKv) and follows other tabs by the window 'storage' event; native: AsyncStorage / MMKV through the same adapter, re-read on AppState 'active'.
// Measurer mode (D-131, D-146, T-016c): a device-level lock per login. Opening the measuring step turns it on; then no
// screen shows money (no price tab, no pricing gear, no customer estimate, no pricing settings) until the carpenter's
// code ends it (EndMeasuring) or the login ends (logout, a new login). Route changes, new tabs and reloads keep it.
// The rule itself is core (quoteFlow.ts measurerLock / measurerAfter / quoteChrome); this file wires it to the device.
import { useEffect, useState } from 'react';
import { deviceKv } from '../../adapters/storage';
import { MEASURER_KEY, measurerAfter, measurerLock, type QuoteStep } from '../../core/quoteFlow';

const lock = measurerLock(deviceKv);
let user: string | null = null;      // the logged-in user (the shell tells us); null until known = fail closed
let on = lock.isOn(user);
const subs = new Set<() => void>();
/** Re-read the device store (every route change, another tab's change): a lock set elsewhere applies here at once. */
export function syncMeasurer() {
  const v = lock.isOn(user);
  if (v !== on) { on = v; subs.forEach((f) => f()); }
}
try {
  window.addEventListener('storage', (e) => { if (e.key === MEASURER_KEY || e.key === null) syncMeasurer(); });
} catch { /* no window (tests): route changes re-read the store */ }

/** The shell tells which login is active (null = logged out). */
export function setMeasurerUser(u: string | null) { user = u; syncMeasurer(); }
/** The login ends (logout button) or a new login starts: the device is back in carpenter mode. */
export function clearMeasurerAtLogin() { lock.end(); syncMeasurer(); }
/** Only EndMeasuring calls this, after the carpenter's code passed the gate. */
export function endMeasurer() { lock.end(); syncMeasurer(); }
/** The measuring step opened: lock the device for this login. */
export function startMeasurer() { lock.start(user); syncMeasurer(); }
/** The lock as last read (tests, non-React callers). */
export const isMeasuring = () => on;

/** Is the device in measurer mode? (re-renders when it changes) */
export function useMeasurerLock(): boolean {
  const [, tick] = useState(0);
  useEffect(() => { const f = () => tick((n) => n + 1); subs.add(f); syncMeasurer(); return () => { subs.delete(f); }; }, []);
  return on;
}

/** Measurer mode on this quote step: opening the measuring step turns the device lock on (and it stays on). */
export function useMeasurer(step: QuoteStep): boolean {
  const locked = useMeasurerLock();
  // only on entering the step: after the code ended the lock, the carpenter is sent on from the measuring step
  useEffect(() => { if (step === 'measure') startMeasurer(); }, [step]);
  return measurerAfter(locked, step);
}
