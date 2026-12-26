// T-111 r2 (owner's eye): a front's label never runs past its own front, so labels never overlap on a phone. The full
// label ("U3 · Door") if it fits the front's width on screen, else only the code ("U3"), else no label. No DOM: the
// caller passes the text measure (canvas measureText in ui/draw.ts).
import type { Pt } from './schema';

/** The width of a front's quad (corners top-left, top-right, bottom-right, bottom-left): its shorter top / bottom edge. */
export function quadWidth(q: readonly Pt[]): number {
  if (q.length < 4) return 0;
  const d = (a: Pt, b: Pt) => Math.hypot(b[0] - a[0], b[1] - a[1]);
  return Math.min(d(q[0]!, q[1]!), d(q[3]!, q[2]!));
}

/** The label that fits in `room` px (the text plus `pad`), or null when even the code does not fit. */
export function fitLabel(full: string, code: string, room: number, measure: (s: string) => number, pad = 8): string | null {
  if (measure(full) + pad <= room) return full;
  if (measure(code) + pad <= room) return code;
  return null;
}
