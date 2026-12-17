// @NATIVE_MIGRATION storage: sessionStorage for the per-job measurer mode (survives a reload in the same tab); native: in-memory navigation state.
// Measurer mode (D-131, T-013d r2): once the measuring step opens, every quote screen of that job hides the price tab
// and the pricing gear until the carpenter leaves the job's quote screens (Shell calls clearMeasurer). The rule itself
// is core (quoteFlow.ts measurerAfter / quoteChrome); this file only remembers it for the visit.
import { useEffect, useState } from 'react';
import { measurerAfter, type QuoteStep } from '../../core/quoteFlow';

const KEY = 'ruler.measurer';
const read = (): string | null => { try { return sessionStorage.getItem(KEY); } catch { return null; } };
const write = (job: string | null) => {
  try { if (job) sessionStorage.setItem(KEY, job); else sessionStorage.removeItem(KEY); } catch { /* blocked: memory only */ }
};
let current: string | null = read();          // the job in measurer mode, if any
const subs = new Set<() => void>();
const set = (job: string | null) => { if (current === job) return; current = job; write(job); subs.forEach((f) => f()); };

/** Leaving the job's quote screens ends measurer mode (idempotent; safe to call on every route change). */
export const clearMeasurer = () => set(null);

/** Is this job in measurer mode on this step? Entering the measuring step turns it on (and it stays on). */
export function useMeasurer(job: string, step: QuoteStep): boolean {
  const [, tick] = useState(0);
  useEffect(() => { const f = () => tick((n) => n + 1); subs.add(f); return () => { subs.delete(f); }; }, []);
  const on = measurerAfter(current === job, step);
  useEffect(() => { if (on) set(job); }, [on, job]);
  return on;
}
