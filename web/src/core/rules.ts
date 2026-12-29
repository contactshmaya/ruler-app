// Kitchen rules approved by the owner 2026-12-05 (backlog I11, I13, I14; D-67). Starting values only: the carpenter
// can change every one of them in the editor. No DOM.
//   I11 plinth     – every kitchen has one: map it and mark replace / keep (or say there is none)
//   I13 under sink – a low horizontal part right under the sink is a fixed cover panel; the part(s) under it, or a
//                    single part under the sink, are doors (no drawers there: pipes)
//   I14 same size  – two doors side by side over / under a full-width part: same width; two doors / drawers in one
//                    column with a larger part (stacked on it, or with it between them), or two very similar drawers
//                    in a tower (less certain): same height. Quoted the same size even when the photo makes them look
//                    different (the painting still follows the photo). D-67, D-68
import type { Front, MapSpec, Pt } from './schema';
import { quads } from './geom';
import { addFrontCorners, frontKind, setFrontKind, uniqueName } from './ops';

// rule values (editor defaults, not QA thresholds)
export const SINK_LOW_RATIO = 0.4;          // height / width below this = "low horizontal part"
export const COLUMN_OVERLAP = 0.6;          // share of the narrower width two parts must overlap to be in one column
export const STACK_GAP = 0.25;              // gap between stacked parts, as a share of the smaller height
export const PAIR_OVERLAP = 0.8;            // same-size pair: each part overlaps the other by this share of its width
export const PAIR_MAX_DIFF = 0.25;          // larger photo difference = really different sizes, no pair
export const LARGER = 1.3;                  // "larger part" = this many times taller than the pair

interface Box { x0: number; x1: number; y0: number; y1: number; w: number; h: number }

const dist = (a: Pt, b: Pt) => Math.hypot(a[0] - b[0], a[1] - b[1]);

function box(q: Pt[]): Box {
  const xs = q.map((p) => p[0]), ys = q.map((p) => p[1]);
  return {
    x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys),
    w: (dist(q[0]!, q[1]!) + dist(q[3]!, q[2]!)) / 2,          // top and bottom sides
    h: (dist(q[0]!, q[3]!) + dist(q[1]!, q[2]!)) / 2,          // left and right sides
  };
}

const overlapX = (a: Box, b: Box) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0));
const sameColumn = (a: Box, b: Box, share = COLUMN_OVERLAP) =>
  overlapX(a, b) >= share * Math.min(a.x1 - a.x0, b.x1 - b.x0);

function boxes(map: MapSpec): Map<string, Box> {
  const out = new Map<string, Box>();
  for (const [id, q] of quads(map)) out.set(id, box(q));
  return out;
}

// ---------------------------------------------------------------- I11 plinth
export const isPlinth = (f: Front): boolean => frontKind(f) === 'plinth';

/** No plinth mapped and the carpenter has not said the kitchen has none. */
export const plinthMissing = (map: MapSpec): boolean =>
  map.no_plinth !== true && map.tile_plinth !== true && map.fronts.length > 0 && !map.fronts.some(isPlinth);

// ---------------------------------------------------------------- I13 under the sink
export interface KindChange { id: string; from: string; to: 'door' | 'panel' }

/**
 * The carpenter picks the part right under the sink. A low horizontal part becomes a fixed cover panel and the
 * drawers stacked under it become doors; any other part becomes a door. The picked part is marked `sink: true`.
 */
export function underSink(map: MapSpec, id: string): { map: MapSpec; changes: KindChange[] } | null {
  const bs = boxes(map);
  const me = bs.get(id);
  if (!me || !map.fronts.some((f) => f.id === id)) return null;
  const changes: KindChange[] = [];
  const to = (fid: string, k: 'door' | 'panel') => {
    const f = map.fronts.find((x) => x.id === fid)!;
    const from = frontKind(f);
    if (from !== k && (from === 'drawer' || from === 'door' || from === 'panel')) changes.push({ id: fid, from, to: k });
  };
  const low = me.h < SINK_LOW_RATIO * me.w;
  // the parts stacked right under the picked one, top to bottom, while they touch
  const below: string[] = [];
  if (low) {
    let edge = me.y1, gap = STACK_GAP * me.h;
    const cand = [...bs].filter(([fid, b]) => fid !== id && sameColumn(me, b) && b.y0 >= me.y1 - gap)
      .sort((a, b) => a[1].y0 - b[1].y0);
    for (const [fid, b] of cand) {
      if (b.y0 > edge + Math.max(gap, STACK_GAP * b.h)) break;
      below.push(fid);
      edge = Math.max(edge, b.y1);
      gap = STACK_GAP * b.h;
    }
  }
  if (low && below.length) {
    to(id, 'panel');
    for (const fid of below) to(fid, 'door');
  } else {
    to(id, 'door');
  }
  let m = map;
  for (const c of changes) m = setFrontKind(m, c.id, c.to);
  m = { ...m, fronts: m.fronts.map((f) => (f.id === id ? { ...f, sink: true } : f)) };
  return { map: m, changes };
}

// ---------------------------------------------------------------- I14 same size in one tower
// D-68 (owner): two doors side by side over / under one full-width part of the tower (80 cm drawer, oven, fridge) are
// almost certainly symmetric → same width. Two drawers in a tower that look very similar are probably one height
// (less certain: they can be built to different heights). Side-by-side half-width drawers do not exist.
export const SIMILAR = 0.1;                 // "look very similar": drawers paired without a larger part

/** axis 'h' = same height (stacked), 'w' = same width (side by side); sure = false for the less certain drawer case. */
export interface SizePair { a: string; b: string; diff: number; axis: 'h' | 'w'; sure: boolean }

const overlapY = (a: Box, b: Box) => Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
const r2 = (x: number) => Math.round(x * 100) / 100;

/**
 * Same-size pairs, unless the carpenter gave the parts their own sizes:
 *  - two doors side by side with one part right above or below spanning both → same width;
 *  - two doors / drawers of one kind stacked in a column with a larger part (touching them, or between them) → same
 *    height; two drawers touching each other that look very similar (≤ SIMILAR) → same height, less certain.
 */
export function sizePairs(map: MapSpec, includeOwn = false): SizePair[] {
  const bs = boxes(map);
  const byId = new Map(map.fronts.map((f) => [f.id, f] as const));
  const ok = (f: Front) => ['door', 'drawer'].includes(frontKind(f)) && f.quote !== false && (includeOwn || !f.own_size);
  const ids = map.fronts.filter(ok).map((f) => f.id).filter((x) => bs.has(x));
  const out: SizePair[] = [];
  const used = new Set<string>();
  const others = (a: string, b: string) => [...bs].filter(([c]) => c !== a && c !== b);

  // side by side: doors only
  for (const a of ids)
    for (const b of ids) {
      if (a === b || used.has(a) || used.has(b)) continue;
      const fa = byId.get(a)!, fb = byId.get(b)!;
      if (frontKind(fa) !== 'door' || frontKind(fb) !== 'door') continue;
      const A = bs.get(a)!, B = bs.get(b)!;
      if (A.x0 > B.x0) continue;                                                     // a is the left one
      if (overlapY(A, B) < PAIR_OVERLAP * (A.y1 - A.y0) || overlapY(A, B) < PAIR_OVERLAP * (B.y1 - B.y0)) continue;
      const tol = STACK_GAP * Math.min(A.w, B.w);
      if (Math.abs(B.x0 - A.x1) > tol) continue;                                     // touching each other
      const diff = Math.abs(A.w - B.w) / Math.max(A.w, B.w);
      if (diff > PAIR_MAX_DIFF) continue;
      const vt = STACK_GAP * Math.min(A.h, B.h);
      const spans = (C: Box) => C.x0 <= A.x0 + tol && C.x1 >= B.x1 - tol;
      const full = others(a, b).some(([, C]) => spans(C) &&
        ((Math.abs(C.y1 - Math.min(A.y0, B.y0)) <= vt) || Math.abs(C.y0 - Math.max(A.y1, B.y1)) <= vt));
      if (!full) continue;
      out.push({ a, b, diff: r2(diff), axis: 'w', sure: true });
      used.add(a); used.add(b);
    }

  // stacked in one column
  for (const a of ids)
    for (const b of ids) {
      if (a === b || used.has(a) || used.has(b)) continue;
      const fa = byId.get(a)!, fb = byId.get(b)!;
      const A = bs.get(a)!, B = bs.get(b)!;
      if (frontKind(fa) !== frontKind(fb) || A.y0 > B.y0) continue;                // a is the upper one
      if (overlapX(A, B) < PAIR_OVERLAP * (A.x1 - A.x0) || overlapX(A, B) < PAIR_OVERLAP * (B.x1 - B.x0)) continue;
      const diff = Math.abs(A.h - B.h) / Math.max(A.h, B.h);
      if (diff > PAIR_MAX_DIFF) continue;
      const tol = STACK_GAP * Math.min(A.h, B.h);
      const tall = LARGER * Math.max(A.h, B.h);
      // the larger part (oven, big drawer, sink door …) is in the same stack: right above, right below or between
      // them – a wall cabinet across the counter does not count
      const big = others(a, b).filter(([, C]) => C.h > tall && (sameColumn(A, C) || sameColumn(B, C)));
      const touching = Math.abs(B.y0 - A.y1) <= tol;
      const between = big.some(([, C]) => Math.abs(C.y0 - A.y1) <= tol && Math.abs(B.y0 - C.y1) <= tol);
      const onStack = big.some(([, C]) => Math.abs(C.y1 - A.y0) <= tol || Math.abs(C.y0 - B.y1) <= tol);
      const sure = between || (touching && onStack);
      const likely = !sure && touching && frontKind(fa) === 'drawer' && diff <= SIMILAR;
      if (!sure && !likely) continue;
      out.push({ a, b, diff: r2(diff), axis: 'h', sure });
      used.add(a); used.add(b);
    }
  return out;
}

export interface PairInfo { other: string; diff: number; axis: 'h' | 'w'; sure: boolean }
export const pairOf = (pairs: SizePair[], id: string): PairInfo | null => {
  const p = pairs.find((x) => x.a === id || x.b === id);
  return p ? { other: p.a === id ? p.b : p.a, diff: p.diff, axis: p.axis, sure: p.sure } : null;
};

/** T-164 (D-71 / D-73): the pair mark on a front's label – "|" two doors side by side of one cabinet (same width,
 *  sure), "=" stacked with a larger part (sure), "≈" drawers touching in a tower without one (probably, check). */
export type PairMark = '|' | '=' | '≈';
export const pairMark = (p: Pick<PairInfo, 'axis' | 'sure'>): PairMark => (p.axis === 'w' ? '|' : p.sure ? '=' : '≈');
/** The label's pair part: « <mark> <other front's name>», or '' without a pair. r2 (owner's eye): a no-break space
 *  between the mark and the name, so "|1" never reads as "11" and the mark never wraps away from its number. */
export const pairLabel = (p: PairInfo | null, name: (id: string) => string): string => (p ? ` ${pairMark(p)}\u00a0${name(p.other)}` : '');

// ---------------------------------------------------------------- I16 gaps in a tower (D-69)
// In a tower of drawers or cabinets no front has a gap both above and below it. The top edge is right; the dark
// shadowed band under a front belongs to the front below (its handle area), so the lower front's top moves up to meet
// the front above.
export const GAP_MIN_PX = 1.5;              // below this the two already touch
export const GAP_MAX = 0.35;                // larger gaps (share of the smaller height) are real openings, not shadow

export interface TowerGap { upper: string; lower: string; gap: number }

export function towerGaps(map: MapSpec): TowerGap[] {
  const bs = boxes(map);
  const fronts = map.fronts.filter((f) => ['door', 'drawer', 'panel'].includes(frontKind(f)) && bs.has(f.id));
  const out: TowerGap[] = [];
  for (const lo of fronts) {
    const L = bs.get(lo.id)!;
    let best: TowerGap | null = null;
    for (const up of fronts) {
      if (up.id === lo.id || up.sides[2] === lo.sides[0]) continue;
      const U = bs.get(up.id)!;
      if (overlapX(U, L) < PAIR_OVERLAP * (U.x1 - U.x0) || overlapX(U, L) < PAIR_OVERLAP * (L.x1 - L.x0)) continue;
      const gap = L.y0 - U.y1;
      if (gap <= GAP_MIN_PX || gap > GAP_MAX * Math.min(U.h, L.h)) continue;
      if (!best || gap < best.gap) best = { upper: up.id, lower: lo.id, gap: Math.round(gap * 10) / 10 };
    }
    if (best) out.push(best);
  }
  return out;
}

/** Close every tower gap: the lower front takes the upper front's bottom line as its top. */
export function closeTowerGaps(map: MapSpec): { map: MapSpec; gaps: TowerGap[] } {
  const gaps = towerGaps(map);
  if (!gaps.length) return { map, gaps };
  const top = new Map(gaps.map((g) => [g.lower, map.fronts.find((f) => f.id === g.upper)!.sides[2]] as const));
  return {
    map: {
      ...map,
      fronts: map.fronts.map((f) => (top.has(f.id) ? { ...f, sides: [top.get(f.id)!, f.sides[1], f.sides[2], f.sides[3]] } : f)),
    },
    gaps,
  };
}

// ---------------------------------------------------------------- I26 appliances from the agent map
// Owner 2026-12-05: "if we can have the app mark it as such to begin with, it would be better". The agent maps mark
// fridges / ovens as appliances; hand and best maps mostly don't. Offer the agent's appliances on those maps. Fronts an
// appliance overlaps are listed to check ("behind X?"), not marked automatically: on the bench a dishwasher overlaps
// its own cabinet front, and best hp08 would have lost 5 painted fronts.
export const APPLIANCE_SAME = 0.5;          // overlap share that makes two appliances the same one
export const BEHIND_MIN = 0.02;             // a front this much covered by an appliance is listed to check

export interface FoundAppliance { id: string; corners: Pt[] }

const boxArea = (b: Box) => (b.x1 - b.x0) * (b.y1 - b.y0);
const overlapArea = (a: Box, b: Box) => overlapX(a, b) * overlapY(a, b);

/** Appliances in the agent map that the open map doesn't have yet. */
export function missingAppliances(map: MapSpec, agent: MapSpec | null): FoundAppliance[] {
  if (!agent) return [];
  const mine = map.fronts.filter((f) => frontKind(f) === 'appliance');
  const mq = quads(map);
  const mineB = mine.flatMap((f) => { const q = mq.get(f.id); return q ? [box(q)] : []; });
  const aq = quads(agent);
  const out: FoundAppliance[] = [];
  for (const f of agent.fronts) {
    if (frontKind(f) !== 'appliance') continue;
    const q = aq.get(f.id);
    if (!q) continue;
    const B = box(q);
    if (mineB.some((m) => overlapArea(m, B) >= APPLIANCE_SAME * Math.min(boxArea(m), boxArea(B)))) continue;
    out.push({ id: f.id, corners: q });
  }
  return out;
}

/** Add the found appliances (named as in the agent map). */
export function addAppliances(map: MapSpec, found: FoundAppliance[]): { map: MapSpec; added: string[] } {
  let m = map;
  const added: string[] = [];
  for (const a of found) {
    const r = addFrontCorners(m, a.corners, 0);
    if (!r) continue;
    const id = uniqueName(m.fronts.map((f) => f.id), /^[A-Za-z]+/.exec(a.id)?.[0] ?? 'AP');
    m = setFrontKind({ ...r.map, fronts: r.map.fronts.map((f) => (f.id === r.id ? { ...f, id } : f)) }, id, 'appliance');
    added.push(id);
  }
  return { map: m, added };
}

/** Appliances overlapping front `id` that it is not yet marked behind (the carpenter decides). */
export function appliancesOver(map: MapSpec, id: string): string[] {
  const f = map.fronts.find((x) => x.id === id);
  if (!f || frontKind(f) === 'appliance') return [];
  const bs = boxes(map);
  const F = bs.get(id);
  if (!F) return [];
  return map.fronts
    .filter((a) => frontKind(a) === 'appliance' && !(f.behind ?? []).includes(a.id) && !(a.behind ?? []).includes(id))
    .filter((a) => { const A = bs.get(a.id); return !!A && overlapArea(F, A) > BEHIND_MIN * boxArea(F); })
    .map((a) => a.id);
}

// ---------------------------------------------------------------- I19 hidden side panel (D-69)
// Owner: "go by the visible part and infer for the obscured". A tall side panel whose bottom is hidden (past the photo
// edge or behind another front) probably reaches the floor like the tall side panel whose bottom is seen. Offered, not
// applied: the carpenter decides.
export const TALL = 1.5;                    // side panel: height at least this many times its width
export const FLOOR_SHORT = 0.05;            // hidden panel ends at least this share of its height above the seen one

export interface FloorHint { id: string; like: string }

export function floorHints(map: MapSpec, photo: { w: number; h: number } | null): FloorHint[] {
  const qs = quads(map);
  const tall = map.fronts.filter((f) => frontKind(f) === 'panel' && qs.has(f.id)).map((f) => {
    const q = qs.get(f.id)!;
    const b = box(q);
    // bottom corners (2, 3) outside the photo, or the panel stands behind another front
    const out = (p: Pt) => !!photo && (p[0] < -1 || p[1] < -1 || p[0] > photo.w + 1 || p[1] > photo.h + 1);
    const hidden = out(q[2]!) || out(q[3]!) || !!f.behind?.length;
    return { f, b, hidden };
  }).filter((x) => x.b.h >= TALL * x.b.w);
  const out: FloorHint[] = [];
  for (const x of tall) {
    if (!x.hidden) continue;
    const seen = tall.filter((y) => y !== x && !y.hidden && y.b.y1 > x.b.y1 + FLOOR_SHORT * x.b.h)
      .sort((a, b) => Math.abs(a.b.y0 - x.b.y0) - Math.abs(b.b.y0 - x.b.y0))[0];
    if (seen) out.push({ id: x.f.id, like: seen.f.id });
  }
  return out;
}

/** Give panel `id` the bottom line of panel `like` (so it reaches the same floor). */
export function reachFloor(map: MapSpec, id: string, like: string): MapSpec | null {
  const f = map.fronts.find((x) => x.id === id);
  const g = map.fronts.find((x) => x.id === like);
  if (!f || !g) return null;
  return { ...map, fronts: map.fronts.map((x) => (x.id === id ? { ...x, sides: [x.sides[0], x.sides[1], g.sides[2], x.sides[3]] } : x)) };
}

// ---------------------------------------------------------------- plinth behind (owner 12-12)
// "A plinth is always recessed, or at most flush with the fronts, so it is always behind the fronts and appliances."
export const PLINTH_COVER_MIN = 0.02;       // share of the plinth's box another part must cover to count as in front

/**
 * Every plinth stands behind each front / appliance overlapping it (never the other way round). Only adds marks;
 * returns the same map object when nothing changes.
 */
export function plinthsBehind(map: MapSpec): { map: MapSpec; added: string[] } {
  const bs = boxes(map);
  const add = new Map<string, string[]>();        // plinth id -> fronts to add to its `behind`
  const drop = new Map<string, string[]>();       // front id -> plinths to remove from its `behind`
  const added: string[] = [];
  for (const p of map.fronts) {
    if (!isPlinth(p)) continue;
    const P = bs.get(p.id);
    if (!P) continue;
    for (const f of map.fronts) {
      if (f.id === p.id || isPlinth(f)) continue;
      const F = bs.get(f.id);
      if (!F || overlapArea(P, F) <= PLINTH_COVER_MIN * boxArea(P)) continue;
      if (!(p.behind ?? []).includes(f.id)) { add.set(p.id, [...(add.get(p.id) ?? []), f.id]); added.push(`${p.id}<${f.id}`); }
      if ((f.behind ?? []).includes(p.id)) drop.set(f.id, [...(drop.get(f.id) ?? []), p.id]);
    }
  }
  if (!add.size && !drop.size) return { map, added };
  const fronts = map.fronts.map((f) => {
    const a = add.get(f.id), d = drop.get(f.id);
    if (!a && !d) return f;
    const behind = [...(f.behind ?? []).filter((x) => !d?.includes(x)), ...(a ?? [])];
    const out: Front = { ...f, behind };
    if (!behind.length) delete out.behind;
    return out;
  });
  return { map: { ...map, fronts }, added };
}
