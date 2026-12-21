// Snap of estimated front sizes to standard sizes (Yuval 2026-12-17, answer 8(a)). Pure logic, no DOM.
// A width or height near a standard cabinet size becomes that size minus the gap between fronts (795 / 800 → 800 − gap),
// and fronts that look identical get one size. The raw estimate is kept next to the snapped one; both stay estimates
// (CLAUDE §6). Every value (standard sizes, gap, "near", "identical") is data in schema/size-rules.json (provisional
// until Yuval confirms it), so his answer changes the data, not this code.
import rulesJson from '../../../schema/size-rules.json';

export interface SizeRules {
  gapMm: number;
  nearMm: number;       // a raw size this close to a standard size (or to the standard minus the gap) snaps
  sameMm: number;       // two fronts of one kind on one photo within this on both sides look identical
  widthsMm: number[];
  heightsMm: number[];
}

export const SIZE_RULES: SizeRules = {
  gapMm: rulesJson.gap_mm,
  nearMm: rulesJson.near_mm,
  sameMm: rulesJson.same_mm,
  widthsMm: [...rulesJson.widths_mm],
  heightsMm: [...rulesJson.heights_mm],
};

export type Axis = 'w' | 'h';
export interface Snapped { mm: number; std: number | null }   // std = the standard size it snapped to (null = not near one)

/** One size: the nearest standard size minus the gap when the raw size is near it, else the raw size. */
export function snapMm(raw: number, axis: Axis, r: SizeRules = SIZE_RULES): Snapped {
  if (!Number.isFinite(raw) || raw <= 0) return { mm: raw, std: null };
  let best: number | null = null;
  let bestD = Infinity;
  for (const s of axis === 'w' ? r.widthsMm : r.heightsMm) {
    // near the standard size itself or near the front size it gives (standard − gap)
    const d = Math.min(Math.abs(raw - s), Math.abs(raw - (s - r.gapMm)));
    if (d <= r.nearMm && d < bestD) { best = s; bestD = d; }
  }
  return best === null ? { mm: raw, std: null } : { mm: best - r.gapMm, std: best };
}

/** What the snap needs of a front. `typedW` = the carpenter typed this front's real width (the scale, D-111): exact. */
export interface SizedFront {
  key: string;
  id: string;
  photo: string;
  kind: string;
  widthMm: number;
  heightMm: number;
  sizeLike?: string;
  typedW?: boolean;
}
export interface SnapResult { w: number; h: number; stdW: number | null; stdH: number | null; group: string }

/**
 * Snapped size of every front. Fronts that look identical (same photo and kind, within `sameMm` on both sides, or
 * linked by "same size as") form one group; the group's mean size is snapped once, so they all get the same size.
 * A group holding the typed front keeps the typed width.
 */
export function snapSizes(fronts: SizedFront[], r: SizeRules = SIZE_RULES): Map<string, SnapResult> {
  const parent = new Map(fronts.map((f) => [f.key, f.key] as const));
  const find = (k: string): string => { let x = k; while (parent.get(x) !== x) x = parent.get(x)!; return x; };
  const join = (a: string, b: string) => { const ra = find(a), rb = find(b); if (ra !== rb) parent.set(rb, ra); };
  for (let i = 0; i < fronts.length; i++) {
    for (let j = i + 1; j < fronts.length; j++) {
      const a = fronts[i]!, b = fronts[j]!;
      if (a.photo !== b.photo) continue;
      const linked = a.sizeLike === b.id || b.sizeLike === a.id;
      const near = a.kind === b.kind && Math.abs(a.widthMm - b.widthMm) <= r.sameMm && Math.abs(a.heightMm - b.heightMm) <= r.sameMm;
      if (linked || near) join(a.key, b.key);
    }
  }
  const groups = new Map<string, SizedFront[]>();
  for (const f of fronts) { const g = find(f.key); groups.set(g, [...(groups.get(g) ?? []), f]); }
  const out = new Map<string, SnapResult>();
  for (const [g, list] of groups) {
    const mean = (k: 'widthMm' | 'heightMm') => list.reduce((a, f) => a + f[k], 0) / list.length;
    const typed = list.find((f) => f.typedW);
    const w = typed ? { mm: typed.widthMm, std: null } : snapMm(mean('widthMm'), 'w', r);
    const h = snapMm(mean('heightMm'), 'h', r);
    for (const f of list) out.set(f.key, { w: w.mm, h: h.mm, stdW: w.std, stdH: h.std, group: g });
  }
  return out;
}
