// Kitchen rules approved by the owner 2026-12-05 (backlog I11, I13, I14; D-67). Starting values only: the carpenter
// can change every one of them in the editor. No DOM.
//   I11 plinth     – every kitchen has one: map it and mark replace / keep (or say there is none)
//   I13 under sink – a low horizontal part right under the sink is a fixed cover panel; the part(s) under it, or a
//                    single part under the sink, are doors (no drawers there: pipes)
//   I14 same size  – two doors / drawers in one column with a larger part (stacked on it, or with it between them)
//                    are quoted the same size,
//                    even when the photo makes them look different (the painting still follows the photo)
import type { Front, MapSpec, Pt } from './schema';
import { quads } from './geom';
import { frontKind, setFrontKind } from './ops';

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
  map.no_plinth !== true && map.fronts.length > 0 && !map.fronts.some(isPlinth);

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

// ---------------------------------------------------------------- I14 same size in one column
export interface SizePair { a: string; b: string; diff: number }

/**
 * Door / drawer pairs of one kind in one column with a larger part – touching each other, or with the larger part
 * between them – unless the carpenter gave them their own sizes.
 */
export function sizePairs(map: MapSpec, includeOwn = false): SizePair[] {
  const bs = boxes(map);
  const byId = new Map(map.fronts.map((f) => [f.id, f] as const));
  const ok = (f: Front) => ['door', 'drawer'].includes(frontKind(f)) && f.quote !== false && (includeOwn || !f.own_size);
  const ids = map.fronts.filter(ok).map((f) => f.id).filter((x) => bs.has(x));
  const out: SizePair[] = [];
  const used = new Set<string>();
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
      const big = [...bs].filter(([c, C]) => c !== a && c !== b && C.h > tall && (sameColumn(A, C) || sameColumn(B, C)));
      const touching = Math.abs(B.y0 - A.y1) <= tol;
      const between = big.some(([, C]) => Math.abs(C.y0 - A.y1) <= tol && Math.abs(B.y0 - C.y1) <= tol);
      const onStack = big.some(([, C]) => Math.abs(C.y1 - A.y0) <= tol || Math.abs(C.y0 - B.y1) <= tol);
      if (!between && !(touching && onStack)) continue;
      out.push({ a, b, diff: Math.round(diff * 100) / 100 });
      used.add(a); used.add(b);
    }
  return out;
}

export const pairOf = (pairs: SizePair[], id: string): { other: string; diff: number } | null => {
  const p = pairs.find((x) => x.a === id || x.b === id);
  return p ? { other: p.a === id ? p.b : p.a, diff: p.diff } : null;
};
