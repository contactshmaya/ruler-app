// Quote-side marks on fronts (owner feedback 2026-12-05, backlog I6–I9). No DOM.
//   quote   – in the quote or left out (I6)
//   square  – a part reaching past the photo edge is drawn with opposite sides parallel (I7)
//   behind  – a front partly hidden behind another (I8): the hidden part is estimated, never painted
//   check   – parts not fully seen in the photo are listed until the carpenter confirms them (I9)
import type { Front, Line, MapSpec, Pt } from './schema';
import { lineUsers, quad, quads } from './geom';
import { frontKind, isPainted, uniqueName } from './ops';
import { round1 } from './rows';
import { appliancesOver, isPlinth, plinthMissing } from './rules';
import { glassOut } from './glass';

export interface PhotoSize { w: number; h: number }

/** D-119: appliances and other parts (frames, recesses) are never quoted; work on them is an extra line (D-89). */
export const neverQuoted = (f: Front): boolean => ['appliance', 'other'].includes(frontKind(f));

/**
 * In the quote: the carpenter's mark, else every door, drawer and panel – and the plinth (owner 12-12: replacing it is
 * the default; a tile plinth is never mapped, I12). Never an appliance or other part, whatever its mark (D-119).
 */
export const inQuote = (f: Front): boolean =>
  !neverQuoted(f) && !glassOut(f) && (f.quote ?? (isPainted(f) || isPlinth(f)));   // T-024 (flag): glass only with quote: true

/** Owner 12-12: a size the carpenter has settled – confirmed, or quoted the same as another front. */
export const sizeSettled = (f: Front): boolean => !!f.checked || !!f.size_like;

export function setFront(map: MapSpec, id: string, patch: Partial<Pick<Front, 'quote' | 'checked' | 'behind' | 'own_size' | 'size_like'>>): MapSpec {
  return {
    ...map,
    fronts: map.fronts.map((f) => {
      if (f.id !== id) return f;
      const out: Front = { ...f, ...patch };
      if (out.behind && !out.behind.length) delete out.behind;
      for (const k of Object.keys(patch) as (keyof typeof patch)[]) if (patch[k] === undefined) delete out[k];
      return out;
    }),
  };
}

/** Corners of a quad outside the photo (1 px slack: a corner on the edge counts as seen). */
export function cornersOutside(q: Pt[], photo: PhotoSize): number {
  return q.filter((p) => p[0] < -1 || p[1] < -1 || p[0] > photo.w + 1 || p[1] > photo.h + 1).length;
}

/**
 * Make a front's opposite sides parallel by moving one corner: D = A + C − B (B the corner opposite D).
 * Past the photo edge: the corner opposite the best-seen one is moved; with every corner inside, the one that moves least.
 * Its two sides get their own lines if other fronts use them, so neighbours never move.
 */
export function squareFront(map: MapSpec, id: string, photo: PhotoSize | null): MapSpec | null {
  const f = map.fronts.find((x) => x.id === id);
  const q = f && quad(map, f);
  if (!f || !q) return null;
  const fix = (k: number): Pt => {
    const a = q[(k + 3) % 4]!, b = q[(k + 2) % 4]!, c = q[(k + 1) % 4]!;
    return [round1(a[0] + c[0] - b[0]), round1(a[1] + c[1] - b[1])];
  };
  // how far a corner is inside the photo (negative = outside)
  const depth = (p: Pt) => (photo ? Math.min(p[0], p[1], photo.w - p[0], photo.h - p[1]) : 0);
  const anyOut = !!photo && q.some((p) => depth(p) < -1);
  let k = 0;
  let best = -Infinity;
  for (let i = 0; i < 4; i++) {
    const p = q[i]!, n = fix(i);
    // part past the photo edge: keep the best-seen corner and its two neighbours, recompute the opposite one;
    // all inside: move the corner that has to move least
    const score = anyOut ? depth(q[(i + 2) % 4]!) : -Math.hypot(n[0] - p[0], n[1] - p[1]);
    if (score > best) { best = score; k = i; }
  }
  const D = fix(k);
  if (Math.hypot(D[0] - q[k]![0], D[1] - q[k]![1]) < 0.05) return map;   // already parallel
  // corner k lies on side k-1 (corners k-1, k) and side k (corners k, k+1)
  const lines: Record<string, Line> = { ...map.lines };
  const sides: string[] = [...f.sides];
  for (const [side, other] of [[(k + 3) % 4, q[(k + 3) % 4]!], [k, q[(k + 1) % 4]!]] as const) {
    const name = sides[side]!;
    const shared = lineUsers(map, name).some((u) => u.front.id !== id);
    const n = shared ? uniqueName([...Object.keys(lines)], 'E') : name;
    lines[n] = side === k ? [D, other] : [other, D];
    sides[side] = n;
  }
  return { ...map, lines, fronts: map.fronts.map((x) => (x.id === id ? { ...x, sides: sides as Front['sides'] } : x)) };
}

/** Mark `id` as standing behind `front` (or undo the mark). Refused if it would make a loop. */
export function toggleBehind(map: MapSpec, id: string, front: string): MapSpec | null {
  const f = map.fronts.find((x) => x.id === id);
  const g = map.fronts.find((x) => x.id === front);
  if (!f || !g || id === front) return null;
  const cur = f.behind ?? [];
  if (cur.includes(front)) return setFront(map, id, { behind: cur.filter((x) => x !== front) });
  if ((g.behind ?? []).includes(id)) return null;
  return setFront(map, id, { behind: [...cur, front], checked: false });
}

export type CheckReason = 'outside' | 'behind' | 'noPlinth' | 'opening' | 'appliance';
/** id '' = the whole kitchen (no plinth mapped). */
export interface CheckItem { id: string; reasons: CheckReason[]; outside: number }

/**
 * Parts in the quote that the photo doesn't fully show, and whose size the carpenter hasn't settled yet (confirmed or
 * "same size as"); a kitchen with no plinth mapped (rule I11); an opening not yet decided (I23). The plinth is
 * replaced by default (owner 12-12), so it is listed only when its size is estimated.
 */
export function partsToCheck(map: MapSpec, photo: PhotoSize | null): CheckItem[] {
  const qs = quads(map);
  const out: CheckItem[] = [];
  if (plinthMissing(map)) out.push({ id: '', reasons: ['noPlinth'], outside: 0 });
  for (const f of map.fronts) {
    if (frontKind(f) === 'opening' && f.quote === undefined) { out.push({ id: f.id, reasons: ['opening'], outside: 0 }); continue; }
    if (!inQuote(f) || sizeSettled(f)) continue;
    const q = qs.get(f.id);
    const n = q && photo ? cornersOutside(q, photo) : 0;
    const reasons: CheckReason[] = [];
    if (n) reasons.push('outside');
    if (f.behind?.length) reasons.push('behind');
    if (appliancesOver(map, f.id).length) reasons.push('appliance');   // I26: overlaps an appliance – behind it?
    if (reasons.length) out.push({ id: f.id, reasons, outside: n });
  }
  return out;
}

/**
 * Quote front `id` at the size of front `like` (owner 12-12: "N20 is the same size as N19", hidden parts of a tower).
 * `like` null clears it. Refused for itself, an unknown front, or a loop (like → … → id).
 */
export function setSizeLike(map: MapSpec, id: string, like: string | null): MapSpec | null {
  if (like === null) return setFront(map, id, { size_like: undefined });
  const byId = new Map(map.fronts.map((f) => [f.id, f] as const));
  if (like === id || !byId.has(id) || !byId.has(like)) return null;
  for (let cur: string | undefined = like, n = 0; cur && n <= map.fronts.length; cur = byId.get(cur)?.size_like, n++) {
    if (cur === id) return null;
  }
  return setFront(map, id, { size_like: like });
}
