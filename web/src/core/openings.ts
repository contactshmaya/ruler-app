// Elevation (b): door openings, hinges and handles (design 2026-12-17; CTO Q14: the guess lives only here and writes
// `opening_src: "guess"`; the PDF only reads it). Pure functions on the map, no DOM. Every rule value (hinge count by
// height, cup positions, lift-up ratio, "similar", handle defaults) is data in schema/hinge-rules.json (provisional
// until Yuval answers Q1 / Q2 / Q4), so his answer changes data, not code.
// Left / right are physical (as seen facing the kitchen) and never mirror in Hebrew.
import rulesJson from '../../../schema/hinge-rules.json';
import type { Front, MapSpec, Pt } from './schema';
import { OPENINGS, SET_BY, type CupSchema, type HANDLE_PLACES, type HANDLE_TYPES, type CUP_EDGES, type HandleSchema } from './schema';
import type { z } from 'zod';
import { quad, quads } from './geom';
import { frontKind } from './ops';
import { pixelSize } from './pricing';
import { snapMm } from './sizes';

export type Opening = (typeof OPENINGS)[number];
export type HandleType = (typeof HANDLE_TYPES)[number];
export type HandlePlace = (typeof HANDLE_PLACES)[number];
export type CupEdge = (typeof CUP_EDGES)[number];
export type Handle = z.infer<typeof HandleSchema>;
export type Cup = z.infer<typeof CupSchema>;
/** A cup position as shown: `mm` null = not known yet (the front's size needs the scale, D-111). */
export interface CupView { edge: CupEdge; mm: number | null }

export const HINGE_RULES = {
  byHeight: rulesJson.hinges_by_height.map((r) => ({ maxMm: r.max_mm, hinges: r.hinges })),
  overMax: rulesJson.hinges_over_max,
  unknownHeight: rulesJson.hinges_unknown_height,
  min: rulesJson.min_hinges,
  max: rulesJson.max_hinges,
  cupTopMm: rulesJson.cup_top_mm,
  cupBottomMm: rulesJson.cup_bottom_mm,
  liftCupSideMm: rulesJson.lift_up_cup_side_mm,
  liftUpRatio: rulesJson.lift_up_ratio,
  similarMm: rulesJson.similar_mm,
  similarPxShare: rulesJson.similar_px_share,
  places: rulesJson.handle_places as Record<'base_door' | 'wall_door' | 'drawer' | 'lift_up', HandlePlace>,
};

/** In the editor's grid order (physical, both languages): drop-down is planned, shown but not settable. */
export const OPENING_GRID: readonly Opening[] = ['hinge_left', 'lift_up', 'hinge_right', 'drawer', 'fixed', 'drop_down'];
export const PLANNED: readonly Opening[] = ['drop_down'];
export const HINGED: readonly Opening[] = ['hinge_left', 'hinge_right', 'lift_up'];
export const isHinged = (o: Opening | undefined): boolean => !!o && HINGED.includes(o);

/** An opening may be set on a door, drawer or panel only (the schema check, schema.ts `openingErrors`). */
export const openingAllowed = (f: Front): boolean => ['door', 'drawer', 'panel'].includes(frontKind(f));
/** Fronts the Openings mode walks through: doors and drawers (a panel only when it already has an opening). */
export const needsOpening = (f: Front): boolean => {
  const k = frontKind(f);
  return k === 'door' || k === 'drawer' || (k === 'panel' && f.opening !== undefined);
};
export const isSet = (f: Front): boolean => f.opening !== undefined && f.opening_src === 'set';
/** The map has any opening data: the guesses are kept up to date after each edit from then on. */
export const hasOpenings = (m: MapSpec): boolean => m.fronts.some((f) => f.opening !== undefined);

// ---------------------------------------------------------------- geometry helpers (photo px)

interface Box { x0: number; y0: number; x1: number; y1: number; w: number; h: number }
function boxOf(q: Pt[]): Box {
  const xs = q.map((p) => p[0]), ys = q.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
}
const overlap = (a0: number, a1: number, b0: number, b1: number) => Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));

/** Wall row (upper cabinets): the map's group "U"; without groups, a part entirely above the floor-standing parts. */
export function rowOf(map: MapSpec, boxes: Map<string, Box>, f: Front): 'W' | 'B' {
  if (f.group !== undefined || map.fronts.some((x) => x.group !== undefined)) return f.group === 'U' ? 'W' : 'B';
  const b = boxes.get(f.id);
  if (!b) return 'B';
  const kinds = new Map(map.fronts.map((x) => [x.id, x.kind] as const));
  return inferRows([...boxes].map(([id, x]) => [id, [x.x0, x.y0, x.x1, x.y1]] as const), (id) => kinds.get(id), rowOverride(map)).up.has(f.id) ? 'W' : 'B';
}

export type RowType = 'W' | 'B';
export const ROW_TYPES: readonly RowType[] = ['W', 'B'];
/** T-009d: the carpenter's (or measurer's) type for the row the app guessed with no floor cue, if set. */
export const rowOverride = (map: MapSpec): RowType | undefined =>
  map.row_override === 'W' || map.row_override === 'B' ? map.row_override : undefined;

/** The row inference's answer: the wall-row fronts (`up`) and the fronts of a row whose type was guessed with no floor
 * cue (`guessed`: one row, no drawer, no plinth under it, no tall part level with it or reaching well below it). */
export interface RowInference { up: Set<string>; guessed: Set<string> }

type Run = [number, number, string[]];
/** Vertical runs of boxes (y down): [top, bottom, ids], joined when they overlap or touch within tol. */
function runsOf(bx: Map<string, readonly [number, number, number, number]>, ids: string[], tol: number): Run[] {
  const out: Run[] = [];
  const sorted = [...ids].sort((a, b) => bx.get(a)![1] - bx.get(b)![1] || bx.get(a)![3] - bx.get(b)![3]);
  for (const k of sorted) {
    const b = bx.get(k)!, last = out[out.length - 1];
    if (last && b[1] <= last[1] + tol) { last[1] = Math.max(last[1], b[3]); last[2].push(k); } else out.push([b[1], b[3], [k]]);
  }
  return out;
}

/** Owner's eye F19 + Vera's edge cases (T-009c): the wall-row fronts of a map without row groups, by the photo's
 * boxes (y down). The engine's cloud/elevation.py `infer_groups` is the same rule, step for step (shared cases
 * schema/rules.cases.json "codes"): tall parts are taken out until the backsplash shows; the lowest run is base
 * unless it has no floor sign (drawer, plinth under it, a tall part level with it) and the floor is well below it
 * or it is the only run; going up, runs stay base while they have a floor sign or sit close over the run below
 * (behind an island); the first run over a clear gap is the wall row, and all above it. One row with no floor
 * sign reads as W (Vera's case c). */
export function inferUpper(boxes: Iterable<readonly [string, readonly [number, number, number, number]]>,
  kindOf: (id: string) => string | undefined = () => undefined): Set<string> {
  return inferRows(boxes, kindOf).up;
}

/** `inferUpper` plus the guessed row (T-009d, CTO): a row read with no floor cue is marked `guessed` (it reads as W);
 * `override` (the map's `row_override`) then sets that row's type – it changes only a guessed row, never one with a
 * cue. Same as cloud/elevation.py `infer_rows`; shared cases schema/rules.cases.json "codes" (`guessed`, `row_override`). */
export function inferRows(boxes: Iterable<readonly [string, readonly [number, number, number, number]]>,
  kindOf: (id: string) => string | undefined = () => undefined, override?: RowType): RowInference {
  const bx = new Map(boxes);
  const kind = (k: string) => kindOf(k) ?? 'door';
  const h = (k: string) => bx.get(k)![3] - bx.get(k)![1];
  const plinths = [...bx.keys()].filter((k) => kind(k) === 'plinth');
  const fr = [...bx.keys()].filter((k) => kind(k) !== 'plinth');
  const up = new Set<string>();
  const guessed = new Set<string>();
  if (!fr.length) return { up, guessed };
  const hs = fr.map(h).sort((a, b) => a - b), n = hs.length;
  const med = n % 2 ? hs[(n - 1) / 2]! : (hs[n / 2 - 1]! + hs[n / 2]!) / 2;
  const tol = 0.05 * med, y0 = Math.min(...fr.map((k) => bx.get(k)![1])), y1 = Math.max(...fr.map((k) => bx.get(k)![3]));
  const gaps = (ids: string[]) => {
    const g: [number, number][] = [];
    let at = y0;
    for (const [t, b] of runsOf(bx, ids, tol)) { if (t - at > 0.15 * med) g.push([at, t]); at = Math.max(at, b); }
    if (y1 - at > 0.15 * med) g.push([at, y1]);
    return g;
  };
  const rest = [...fr];
  const cand = fr.filter((k) => h(k) > 1.5 * hs[0]!).sort((a, b) => h(b) - h(a) || (a < b ? -1 : a > b ? 1 : 0));
  let g = gaps(rest);
  while (!g.length && cand.length && rest.length > 1) { rest.splice(rest.indexOf(cand.shift()!), 1); g = gaps(rest); }
  const tall = new Set(g.length ? fr.filter((k) => !rest.includes(k) && g.some(([a, b]) => bx.get(k)![1] <= a + tol && bx.get(k)![3] >= b - tol)) : []);
  const runs = runsOf(bx, fr.filter((k) => !tall.has(k)), tol);
  const floor = Math.max(...[...bx.values()].map((b) => b[3]));
  const floorSign = ([t, b, ids]: Run) =>
    ids.some((k) => kind(k) === 'drawer')
    || plinths.some((p) => Math.abs(bx.get(p)![1] - b) < 0.3 * med
      && ids.some((k) => Math.min(bx.get(p)![2], bx.get(k)![2]) - Math.max(bx.get(p)![0], bx.get(k)![0]) > 0))
    || [...tall].some((k) => Math.abs(bx.get(k)![3] - b) < 0.25 * (b - t));
  let wall = false;
  for (let i = runs.length - 1; i >= 0; i--) {
    const r = runs[i]!;
    if (i === runs.length - 1) wall = !floorSign(r) && (runs.length === 1 || floor - r[1] > 0.5 * (r[1] - r[0]));
    else if (!wall) { const below = runs[i + 1]!; wall = !floorSign(r) && below[0] - r[1] > 0.35 * (below[1] - below[0]); }
    if (wall) for (const k of r[2]) up.add(k);
  }
  // the only run, with no floor sign and no tall part reaching well below it: its type is a guess (read as W)
  const only = runs.length === 1 ? runs[0]! : null;
  if (only && !floorSign(only) && !(floor - only[1] > 0.5 * (only[1] - only[0]))) {
    for (const k of only[2]) guessed.add(k);
    if (override === 'B') for (const k of only[2]) up.delete(k);
    else if (override === 'W') for (const k of only[2]) up.add(k);
  }
  return { up, guessed };
}

/** T-009d: the row the app guessed with no floor cue on a map without row groups – its fronts (photo boxes), the type
 * shown and whether a person set it (the soft note shows while `set` is false; it never blocks). Null: no guessed row. */
export interface RowGuess { ids: string[]; type: RowType; set: boolean }
export function rowGuess(map: MapSpec): RowGuess | null {
  if (map.fronts.some((x) => x.group !== undefined)) return null;
  const boxes = boxesOf(map);
  const kinds = new Map(map.fronts.map((x) => [x.id, x.kind] as const));
  const o = rowOverride(map);
  const r = inferRows([...boxes].map(([id, x]) => [id, [x.x0, x.y0, x.x1, x.y1]] as const), (id) => kinds.get(id), o);
  if (!r.guessed.size) return null;
  const ids = map.fronts.filter((f) => r.guessed.has(f.id)).map((f) => f.id);
  return { ids, type: r.up.has(ids[0]!) ? 'W' : 'B', set: o !== undefined };
}

/** One tap on W / B for the guessed row: stored on the map as `row_override` (kept over a reload; the PDF codes and
 * legend follow it). Returns the same map when there is no guessed row or nothing changes. */
export function setRowType(map: MapSpec, type: RowType): MapSpec {
  if (!ROW_TYPES.includes(type) || !rowGuess(map) || map.row_override === type) return map;
  return { ...map, row_override: type };
}

function boxesOf(map: MapSpec): Map<string, Box> {
  const out = new Map<string, Box>();
  for (const [id, q] of quads(map)) out.set(id, boxOf(q));
  return out;
}

/** Same kind, same row and the same size: within `similarMm` with a scale (mm per photo px), else a share of the size. */
function sameSize(a: Box, b: Box, mmPerPx: number | null): boolean {
  if (mmPerPx) return Math.abs(a.w - b.w) * mmPerPx <= HINGE_RULES.similarMm && Math.abs(a.h - b.h) * mmPerPx <= HINGE_RULES.similarMm;
  const s = HINGE_RULES.similarPxShare;
  return Math.abs(a.w - b.w) <= s * Math.max(a.w, b.w) && Math.abs(a.h - b.h) <= s * Math.max(a.h, b.h);
}

interface Layout { boxes: Map<string, Box>; row: Map<string, 'W' | 'B'>; pairs: Map<string, 'L' | 'R'> }

/** Rows, and pairs of doors (rule 5): two doors next to each other in one row, the same size, touching. Greedy left to
 * right, so W1+W2 and W3+W4 pair as in Yuval's sample (F03 / F02 open outwards from the middle). */
function layoutOf(map: MapSpec, mmPerPx: number | null): Layout {
  const boxes = boxesOf(map);
  const row = new Map<string, 'W' | 'B'>();
  for (const f of map.fronts) if (boxes.has(f.id)) row.set(f.id, rowOf(map, boxes, f));
  const pairs = new Map<string, 'L' | 'R'>();
  const byId = new Map(map.fronts.map((f) => [f.id, f] as const));
  const doors = map.fronts.filter((f) => frontKind(f) === 'door' && boxes.has(f.id)).sort((a, b) => boxes.get(a.id)!.x0 - boxes.get(b.id)!.x0);
  for (const a of doors) {
    if (pairs.has(a.id)) continue;
    const A = boxes.get(a.id)!;
    const right = rightNeighbour(map, boxes, row, a.id);
    if (!right || pairs.has(right)) continue;
    const b = byId.get(right)!;
    if (frontKind(b) !== 'door') continue;
    const B = boxes.get(right)!;
    if (!sameSize(A, B, mmPerPx) || Math.abs(B.x0 - A.x1) > 0.05 * Math.min(A.w, B.w)) continue;
    pairs.set(a.id, 'L');
    pairs.set(right, 'R');
  }
  return { boxes, row, pairs };
}

/** The front next to `id` on the given side in its row (vertical overlap ≥ half the smaller height), or null. */
function neighbour(map: MapSpec, boxes: Map<string, Box>, row: Map<string, 'W' | 'B'>, id: string, side: 'L' | 'R'): string | null {
  const a = boxes.get(id)!;
  let best: string | null = null, bestD = Infinity;
  for (const f of map.fronts) {
    if (f.id === id || row.get(f.id) !== row.get(id)) continue;
    const k = frontKind(f);
    if (k === 'plinth') continue;
    const b = boxes.get(f.id);
    if (!b || overlap(a.y0, a.y1, b.y0, b.y1) < 0.5 * Math.min(a.h, b.h)) continue;
    const d = side === 'R' ? b.x0 - a.x1 : a.x0 - b.x1;
    if (d > -0.2 * Math.min(a.w, b.w) && d < bestD) { best = f.id; bestD = d; }
  }
  return best;
}
const rightNeighbour = (m: MapSpec, b: Map<string, Box>, r: Map<string, 'W' | 'B'>, id: string) => neighbour(m, b, r, id, 'R');

// ---------------------------------------------------------------- the guess (design §1.4, first match wins)

export function guessOpening(map: MapSpec, f: Front, lay: Layout = layoutOf(map, null)): Opening | null {
  const k = frontKind(f);
  if (k === 'drawer') return 'drawer';                                   // 1
  const b = lay.boxes.get(f.id);
  if (k !== 'door' || !b) return null;                                  // 3: panel, plinth, glass, opening, appliance …
  if (f.sink && b.w > b.h) return 'fixed';                              // 2: a false front under the sink (I13)
  if (lay.row.get(f.id) === 'W' && b.w > HINGE_RULES.liftUpRatio * b.h) return 'lift_up';   // 4
  const pair = lay.pairs.get(f.id);                                     // 5: a pair opens outwards
  if (pair) return pair === 'L' ? 'hinge_left' : 'hinge_right';
  const left = neighbour(map, lay.boxes, lay.row, f.id, 'L');           // 6: end of run → hinge on that end
  const right = neighbour(map, lay.boxes, lay.row, f.id, 'R');
  if (!left) return 'hinge_left';
  if (!right) return 'hinge_right';
  return 'hinge_left';                                                  // 7: still a guess ("?")
}

function withoutHinges(f: Front): Front {
  const out = { ...f };
  delete out.hinges;
  delete out.hinge_cups;
  return out;
}

function stripOpening(f: Front): Front {
  const out = withoutHinges(f);
  delete out.opening;
  delete out.opening_src;
  delete out.handle;
  return out;
}

/**
 * Guesses for every front not set by the carpenter (`opening_src: "guess"`); a part that may not have an opening loses
 * every opening field. A "set" opening is never overwritten. Returns the same map object when nothing changed.
 */
export function applyGuesses(map: MapSpec, mmPerPx: number | null = null): MapSpec {
  const lay = layoutOf(map, mmPerPx);
  let changed = false;
  const fronts = map.fronts.map((f) => {
    if (!openingAllowed(f)) {
      if (f.opening === undefined && f.opening_src === undefined && f.hinges === undefined && f.hinge_cups === undefined && f.handle === undefined) return f;
      changed = true;
      return stripOpening(f);
    }
    if (isSet(f)) return f;
    const g = guessOpening(map, f, lay);
    if (g === null) {
      if (f.opening === undefined && f.opening_src === undefined) return f;
      changed = true;
      const out = withoutHinges(f);
      delete out.opening;
      delete out.opening_src;
      return out;
    }
    if (f.opening === g && f.opening_src === 'guess' && (isHinged(g) || (f.hinges === undefined && f.hinge_cups === undefined))) return f;
    changed = true;
    const out: Front = isHinged(g) && (f.opening === undefined || sameHingeEdges(f.opening as Opening, g)) ? { ...f } : withoutHinges(f);
    out.opening = g;
    out.opening_src = 'guess';
    return out;
  });
  return changed ? { ...map, fronts } : map;
}

/** Cups measured from the same edges (side hinges: top / bottom; lift-up: left / right). */
const sameHingeEdges = (a: Opening, b: Opening) => (a === 'lift_up') === (b === 'lift_up');

// ---------------------------------------------------------------- hinges, cups, handles

/** Default hinge count by the size along the hinge edge (height; the width for a lift-up). Unknown size: the rule's. */
export function defaultHinges(edgeMm: number | null): number {
  if (edgeMm === null || !(edgeMm > 0)) return HINGE_RULES.unknownHeight;
  for (const r of HINGE_RULES.byHeight) if (edgeMm <= r.maxMm) return r.hinges;
  return HINGE_RULES.overMax;
}

/** The front's size in mm from the scale (estimate), or nulls without one. */
export interface SizeMm { w: number | null; h: number | null }

/** A front's size from the photo and the scale (D-111), snapped to the standard sizes (sizes.ts): an estimate. */
export function frontSizeMm(map: MapSpec, f: Front, mmPerPx: number | null): SizeMm {
  const q = mmPerPx ? quad(map, f) : null;
  if (!q || !mmPerPx) return { w: null, h: null };
  const p = pixelSize(q);
  return { w: snapMm(p.w * mmPerPx, 'w').mm, h: snapMm(p.h * mmPerPx, 'h').mm };
}

export const hingeEdgeMm =(f: Front, s: SizeMm): number | null => (f.opening === 'lift_up' ? s.w : s.h);
export const hingeCount = (f: Front, s: SizeMm): number => (isHinged(f.opening as Opening) ? f.hinges ?? defaultHinges(hingeEdgeMm(f, s)) : 0);

/** Cup positions: the front's own, else the defaults (side: cup 1 from the top, the rest from the bottom, middle ones
 * spaced evenly; lift-up: from the left, the last from the right). A middle cup needs the size: null without it. */
export function cupsOf(f: Front, s: SizeMm, n: number = hingeCount(f, s)): CupView[] {
  if (f.hinge_cups && f.hinge_cups.length === n) return f.hinge_cups.map((c) => ({ edge: c.edge, mm: c.mm }));
  const lift = f.opening === 'lift_up';
  const len = lift ? s.w : s.h;
  const first = lift ? HINGE_RULES.liftCupSideMm : HINGE_RULES.cupTopMm;
  const last = lift ? HINGE_RULES.liftCupSideMm : HINGE_RULES.cupBottomMm;
  const out: CupView[] = [];
  for (let i = 0; i < n; i++) {
    if (i === 0) out.push({ edge: lift ? 'left' : 'top', mm: first });
    else if (i === n - 1) out.push({ edge: lift ? 'right' : 'bottom', mm: last });
    else if (len === null) out.push({ edge: lift ? 'left' : 'bottom', mm: null });
    else if (lift) out.push({ edge: 'left', mm: Math.round(first + ((len - first - last) * i) / (n - 1)) });
    else out.push({ edge: 'bottom', mm: Math.round(last + ((len - first - last) * (n - 1 - i)) / (n - 1)) });
  }
  return out;
}

/** Where a chosen handle sits when no place is given (rule file), by kind and row. */
export function placeFor(f: Front, row: 'W' | 'B'): HandlePlace {
  const o = f.opening as Opening | undefined;
  const p = HINGE_RULES.places;
  return o === 'drawer' || frontKind(f) === 'drawer' ? p.drawer : o === 'lift_up' ? p.lift_up : row === 'W' ? p.wall_door : p.base_door;
}

/** The handle shown: the front's own, else the kitchen's default (placed as its kind needs; a drawer's is top centre),
 * else none – no handle is guessed (owner 2026-12-18: centred handles and gola can't be told from a photo). */
export function handleOf(map: MapSpec, f: Front, row: 'W' | 'B' = rowOf(map, boxesOf(map), f)): Handle | null {
  if (f.handle) return f.handle as Handle;
  const kitchen = map.handle_default as Handle | undefined;
  if (!kitchen) return null;
  const place = placeFor(f, row);
  return { ...kitchen, place: place === 'center' ? 'center' : kitchen.place ?? place };
}

// ---------------------------------------------------------------- edits (each returns a new map; one undo step each)

function patchFront(map: MapSpec, ids: readonly string[], fn: (f: Front) => Front): MapSpec {
  const set = new Set(ids);
  return { ...map, fronts: map.fronts.map((f) => (set.has(f.id) ? fn(f) : f)) };
}

/** One tap on an opening: set by the carpenter. Hinges / cups go when the new opening has none or other cup edges. */
export function setOpening(map: MapSpec, id: string, o: Opening): MapSpec {
  if (PLANNED.includes(o)) return map;
  return patchFront(map, [id], (f) => {
    if (!openingAllowed(f)) return f;
    const keep = isHinged(o) && (f.opening === undefined || sameHingeEdges(f.opening as Opening, o)) && isHinged(f.opening as Opening);
    const out = keep ? { ...f } : withoutHinges(f);
    out.opening = o;
    out.opening_src = 'set';
    return out;
  });
}

/** Mark the front's current opening (its guess) as the carpenter's. */
export function confirmOpening(map: MapSpec, id: string): MapSpec {
  const f = map.fronts.find((x) => x.id === id);
  if (!f || !openingAllowed(f)) return map;
  const o = (f.opening as Opening | undefined) ?? guessOpening(map, f);
  if (!o) return map;
  return patchFront(map, [id], (x) => ({ ...x, opening: o, opening_src: 'set' }));
}

/** − / + on the hinges: writes the count, and the cup positions when all of them are known. */
export function setHinges(map: MapSpec, id: string, n: number, s: SizeMm): MapSpec {
  const count = Math.max(HINGE_RULES.min, Math.min(HINGE_RULES.max, Math.round(n)));
  return patchFront(map, [id], (f) => {
    if (!isHinged(f.opening as Opening)) return f;
    const out: Front = { ...withoutHinges(f), hinges: count, opening_src: 'set' };
    const cups = cupsOf(out, s, count);
    if (cups.every((c) => c.mm !== null)) out.hinge_cups = cups as Cup[];
    return out;
  });
}

/** One cup's distance typed by the carpenter (all cup positions must be known: the size needs the scale). */
export function setCup(map: MapSpec, id: string, index: number, mm: number, s: SizeMm): MapSpec {
  return patchFront(map, [id], (f) => {
    if (!isHinged(f.opening as Opening) || !(mm >= 0) || mm > 3000) return f;
    const n = hingeCount(f, s);
    const cups = cupsOf(f, s, n);
    if (index < 0 || index >= n || cups.some((c, i) => i !== index && c.mm === null)) return f;
    cups[index] = { edge: cups[index]!.edge, mm: Math.round(mm) };
    return { ...f, hinges: n, hinge_cups: cups as Cup[], opening_src: 'set' };
  });
}

/** Handle type or place; a front without its own handle starts from the one shown. Marks the front as set. */
export function setHandle(map: MapSpec, id: string, patch: Partial<Handle>): MapSpec {
  const f0 = map.fronts.find((x) => x.id === id);
  if (!f0 || !openingAllowed(f0)) return map;
  const o = (f0.opening as Opening | undefined) ?? guessOpening(map, f0);
  return patchFront(map, [id], (f) => {
    const shown = handleOf(map, f);
    const h: Handle = { type: 'none', ...shown, ...patch } as Handle;
    if (h.type === 'bar' || h.type === 'knob') h.place ??= placeFor(f, rowOfFront(map, f.id));
    else delete h.place;
    return { ...f, handle: h, ...(o ? { opening: o, opening_src: 'set' as const } : {}) };
  });
}

/** D-159: fronts that open (not fixed) and have no handle of their own or from the kitchen – drawn without a handle
 * mark, counted as "N handles not set" and listed on the ordering sheet (warn, never block). "None" counts as set. */
export function handlesNotSet(map: MapSpec): string[] {
  const byId = new Map(map.fronts.map((f) => [f.id, f] as const));
  return readingOrder(map).filter((id) => {
    const f = byId.get(id)!;
    return needsOpening(f) && f.opening !== 'fixed' && handleOf(map, f) === null;
  });
}

/** D-159 bulk: the selected front's handle on every front without one (each placed as its kind needs), one step.
 * The fronts' openings are not confirmed by this. → the new map and the ids set. */
export function handleForAll(map: MapSpec, id: string): { map: MapSpec; ids: string[] } {
  const src = map.fronts.find((x) => x.id === id);
  const h = src?.handle as Handle | undefined;
  if (!src || !h) return { map, ids: [] };
  const ids = handlesNotSet(map).filter((x) => x !== id);
  if (!ids.length) return { map, ids: [] };
  const next = patchFront(map, ids, (f) => {
    const out: Handle = { ...h };
    delete out.place;
    if (out.type === 'bar' || out.type === 'knob') out.place = placeFor(f, rowOfFront(map, f.id));
    return { ...f, handle: out };
  });
  return { map: next, ids };
}

export type SetBy = (typeof SET_BY)[number];
const OPENING_FIELDS = ['opening', 'opening_src', 'hinges', 'hinge_cups', 'handle'] as const;

/** D-159: who set it. Every front whose opening, hinges or handle changed from `before` – and is now the person's, not a
 * guess (a set opening, or a handle) – gets `set_by`. Guesses are never stamped. */
export function stampSetBy(before: MapSpec, after: MapSpec, by: SetBy): MapSpec {
  const old = new Map(before.fronts.map((f) => [f.id, f] as const));
  let changed = false;
  const fronts = after.fronts.map((f) => {
    const o = old.get(f.id);
    const diff = (k: (typeof OPENING_FIELDS)[number]) => JSON.stringify(f[k]) !== JSON.stringify(o?.[k]);
    if (!OPENING_FIELDS.some(diff) || !(isSet(f) || diff('handle')) || f.set_by === by) return f;
    changed = true;
    return { ...f, set_by: by };
  });
  return changed ? { ...after, fronts } : after;
}

// ---------------------------------------------------------------- "Same for N similar" and the walk

/** Similar: the same kind, the same row and the same size (±similar_mm with a scale). */
export function similarFronts(map: MapSpec, id: string, mmPerPx: number | null = null): string[] {
  const lay = layoutOf(map, mmPerPx);
  const f = map.fronts.find((x) => x.id === id);
  const a = lay.boxes.get(id);
  if (!f || !a || !needsOpening(f)) return [];
  return map.fronts.filter((g) => g.id !== id && frontKind(g) === frontKind(f) && lay.row.get(g.id) === lay.row.get(id)
    && lay.boxes.has(g.id) && sameSize(a, lay.boxes.get(g.id)!, mmPerPx)).map((g) => g.id);
}

const mirror = (o: Opening): Opening => (o === 'hinge_left' ? 'hinge_right' : o === 'hinge_right' ? 'hinge_left' : o);

/** Copies the opening, hinges and handle to every similar front in one step; the partner of a pair is mirrored
 * (copying "hinges right" from W2 gives W1 and W3 hinges left, W4 hinges right). → the new map and the ids set. */
export function sameForSimilar(map: MapSpec, id: string, mmPerPx: number | null = null): { map: MapSpec; ids: string[] } {
  const src = map.fronts.find((x) => x.id === id);
  if (!src) return { map, ids: [] };
  const o = (src.opening as Opening | undefined) ?? guessOpening(map, src);
  const ids = similarFronts(map, id, mmPerPx);
  if (!o || !ids.length) return { map, ids: [] };
  const lay = layoutOf(map, mmPerPx);
  const mine = lay.pairs.get(id);
  const handle = src.handle ? { ...(src.handle as Handle) } : undefined;
  let next = patchFront(map, [id], (f) => ({ ...f, opening: o, opening_src: 'set' }));
  next = patchFront(next, ids, (g) => {
    const theirs = lay.pairs.get(g.id);
    const go = mine && theirs && mine !== theirs ? mirror(o) : o;
    const out: Front = { ...withoutHinges(g), opening: go, opening_src: 'set' };
    if (isHinged(go) && src.hinges !== undefined && sameHingeEdges(o, go)) out.hinges = src.hinges;
    if (out.hinges !== undefined && src.hinge_cups) out.hinge_cups = src.hinge_cups.map((c) => ({ ...c }));
    if (handle) out.handle = { ...handle }; else delete out.handle;
    return out;
  });
  return { map: next, ids };
}

/** Physical reading order (both languages): the wall row first, then the base row; left to right, then top down. */
export function readingOrder(map: MapSpec): string[] {
  const lay = layoutOf(map, null);
  return map.fronts.filter((f) => lay.boxes.has(f.id))
    .sort((a, b) => (lay.row.get(a.id) === 'W' ? 0 : 1) - (lay.row.get(b.id) === 'W' ? 0 : 1)
      || lay.boxes.get(a.id)!.x0 - lay.boxes.get(b.id)!.x0 || lay.boxes.get(a.id)!.y0 - lay.boxes.get(b.id)!.y0)
    .map((f) => f.id);
}

/** Fronts still to check in Openings mode (guessed, not confirmed), in reading order. */
export function toConfirm(map: MapSpec): string[] {
  const byId = new Map(map.fronts.map((f) => [f.id, f] as const));
  return readingOrder(map).filter((id) => { const f = byId.get(id)!; return needsOpening(f) && !isSet(f); });
}

/** The next front to check after `id` (wrapping round), or null when all are confirmed. */
export function nextToConfirm(map: MapSpec, id: string | null): string | null {
  const left = toConfirm(map);
  if (!left.length) return null;
  const order = readingOrder(map);
  const at = id ? order.indexOf(id) : -1;
  return left.find((x) => order.indexOf(x) > at) ?? left[0]!;
}

export const rowOfFront = (map: MapSpec, id: string): 'W' | 'B' => {
  const f = map.fronts.find((x) => x.id === id);
  return f ? rowOf(map, boxesOf(map), f) : 'B';
};

// ---------------------------------------------------------------- symbols for the editor canvas (photo px)

/** Drawing primitives in photo px (the canvas only converts and strokes them, CLAUDE §6b). */
export type Sym =
  | { k: 'apex'; pts: Pt[] }                // dashed: from the opening-side corners to the middle of the hinge edge
  | { k: 'grip'; a: Pt; b: Pt }             // drawer grip line under the top edge
  | { k: 'cup'; at: Pt }
  | { k: 'bar'; a: Pt; b: Pt }
  | { k: 'knob'; at: Pt }
  | { k: 'push'; at: Pt }
  | { k: 'profile'; a: Pt; b: Pt }          // grip profile strip above the front (not front area)
  | { k: 'fixed'; at: Pt }
  | { k: 'guess'; at: Pt };                 // "?" – not confirmed

/** A point inside the front's quad by its share across (u, 0 = left) and down (v, 0 = top). */
function at(q: Pt[], u: number, v: number): Pt {
  const [tl, tr, br, bl] = q as [Pt, Pt, Pt, Pt];
  const top: Pt = [tl[0] + (tr[0] - tl[0]) * u, tl[1] + (tr[1] - tl[1]) * u];
  const bot: Pt = [bl[0] + (br[0] - bl[0]) * u, bl[1] + (br[1] - bl[1]) * u];
  return [top[0] + (bot[0] - top[0]) * v, top[1] + (bot[1] - top[1]) * v];
}

const PLACE_V: Record<HandlePlace, [number, number]> = { top: [0.1, 0.3], middle: [0.4, 0.6], bottom: [0.7, 0.9], center: [0.12, 0.12] };

export function openingSymbols(map: MapSpec, f: Front, s: SizeMm = { w: null, h: null }): Sym[] {
  const q = quad(map, f);
  const o = f.opening as Opening | undefined;
  if (!q || !o) return [];
  const out: Sym[] = [];
  if (o === 'hinge_left') out.push({ k: 'apex', pts: [at(q, 1, 0), at(q, 0, 0.5), at(q, 1, 1)] });
  if (o === 'hinge_right') out.push({ k: 'apex', pts: [at(q, 0, 0), at(q, 1, 0.5), at(q, 0, 1)] });
  if (o === 'lift_up') out.push({ k: 'apex', pts: [at(q, 0, 1), at(q, 0.5, 0), at(q, 1, 1)] });
  if (o === 'drop_down') out.push({ k: 'apex', pts: [at(q, 0, 0), at(q, 0.5, 1), at(q, 1, 0)] });
  if (o === 'drawer') out.push({ k: 'grip', a: at(q, 0.06, 0.08), b: at(q, 0.94, 0.08) });
  if (o === 'fixed') out.push({ k: 'fixed', at: at(q, 0.5, 0.75) });
  if (isHinged(o)) {
    const n = hingeCount(f, s);
    const cups = cupsOf(f, s, n);
    cups.forEach((c, i) => {
      if (o === 'lift_up') {
        const len = s.w;
        const u = len && c.mm !== null ? (c.edge === 'right' ? 1 - c.mm / len : c.mm / len) : 0.12 + (0.76 * i) / Math.max(1, n - 1);
        out.push({ k: 'cup', at: at(q, u, 0.08) });
      } else {
        const len = s.h;
        const v = len && c.mm !== null ? (c.edge === 'top' ? c.mm / len : 1 - c.mm / len) : 0.12 + (0.76 * i) / Math.max(1, n - 1);
        out.push({ k: 'cup', at: at(q, o === 'hinge_left' ? 0.07 : 0.93, v) });
      }
    });
  }
  const h = handleOf(map, f) ?? { type: 'none' as const };
  const side = o === 'hinge_left' ? 0.9 : 0.1;
  const across = o === 'drawer' || o === 'lift_up' || o === 'fixed' || o === 'drop_down';
  if (h.type === 'profile') out.push({ k: 'profile', a: at(q, 0, -0.04), b: at(q, 1, -0.04) });
  else if (h.type === 'bar' || h.type === 'knob') {
    if (across) {
      const v = o === 'lift_up' ? 0.85 : o === 'drop_down' ? 0.15 : 0.2;
      if (h.type === 'bar') out.push({ k: 'bar', a: at(q, 0.38, v), b: at(q, 0.62, v) });
      else out.push({ k: 'knob', at: at(q, 0.5, v) });
    } else {
      const [v0, v1] = PLACE_V[!h.place || h.place === 'center' ? 'top' : h.place];
      if (h.type === 'bar') out.push({ k: 'bar', a: at(q, side, v0), b: at(q, side, v1) });
      else out.push({ k: 'knob', at: at(q, side, (v0 + v1) / 2) });
    }
  } else if (h.type === 'push') out.push({ k: 'push', at: at(q, across ? 0.5 : side, across ? 0.2 : 0.5) });
  if (!isSet(f) && needsOpening(f)) out.push({ k: 'guess', at: at(q, 0.82, 0.14) });
  return out;
}

export { OPENINGS };

// ---------------------------------------------------------------- size labels on the Openings drawing (T-045)

/** How a front's size is written on the Openings drawing: one line «≈ W × H», or two lines «≈ W» over «× H». */
export interface SizeLabelFit { lines: string[]; size: number }
/** Rough width of one character of the size label, as a share of its font size (digits, fractions, ″, ×). */
export const SIZE_CHAR_W = 0.6;
const SIZE_LINE_H = 1.25;

/**
 * T-045 (owner's eye FIX 3): fit a front's size label in its front (drawing units). Shrink the text from `maxSize`
 * down to `minSize` (the floor, e.g. 11 px on screen); if one line still does not fit, write it on two lines, width over
 * height; if that does not fit either, the label is left out – except on the selected front, which always shows it
 * (two lines at the floor). `room` = the front's width and the height free under its code label.
 */
export function sizeLabelFit(text: string, room: { w: number; h: number }, maxSize: number, minSize: number, selected: boolean): SizeLabelFit | null {
  const t = text.trim();
  if (!t || maxSize <= 0) return null;
  const fitW = (s: string) => room.w / (Math.max(1, [...s].length) * SIZE_CHAR_W);
  const one = Math.min(maxSize, fitW(t), room.h / SIZE_LINE_H);
  if (one >= minSize) return { lines: [t], size: one };
  // the × between width and height: plain spaces (mm) or no-break spaces (inches, core/numbers sizeText)
  const cut = t.search(/[ \u00a0]×[ \u00a0]/);
  const two = cut > 0 ? [t.slice(0, cut).trim(), t.slice(cut).trim()] : [t];
  if (two.length === 2) {
    const s = Math.min(maxSize, ...two.map(fitW), room.h / (2 * SIZE_LINE_H));
    if (s >= minSize) return { lines: two, size: s };
  }
  return selected ? { lines: two, size: Math.min(maxSize, minSize) } : null;
}

/**
 * T-050 (owner's note O1): the fronts of one row on the Openings drawing, so their size labels can share one font size
 * (W1 no longer bigger than W2–W4 beside it). Fronts are taken top to bottom; a front joins the current row when its
 * vertical span overlaps the row's span by more than half of the smaller height (stacked drawers join the doors beside
 * them). Returns the ids, row by row.
 */
export function labelRows(items: readonly { id: string; y0: number; y1: number }[]): string[][] {
  const rows: { ids: string[]; y0: number; y1: number }[] = [];
  for (const it of [...items].sort((a, b) => a.y0 - b.y0 || a.y1 - b.y1)) {
    const row = rows[rows.length - 1];
    const overlap = row ? Math.min(row.y1, it.y1) - Math.max(row.y0, it.y0) : 0;
    if (row && overlap > 0.5 * Math.min(row.y1 - row.y0, it.y1 - it.y0)) {
      row.ids.push(it.id); row.y0 = Math.min(row.y0, it.y0); row.y1 = Math.max(row.y1, it.y1);
    } else rows.push({ ids: [it.id], y0: it.y0, y1: it.y1 });
  }
  return rows.map((r) => r.ids);
}

/**
 * T-050 F3b (owner's eye): on a phone held sideways the Openings drawing is as wide as it can be while its first (top)
 * row of fronts, codes and sizes included, still ends above the bottom bar on the first view. `items`: the fronts in
 * drawing units (as for labelRows); `top`: the drawing's top edge (viewBox y) and `width` its width, in drawing units;
 * `room`: screen px from the drawing's top to the bottom bar; `card`: the card's inner width in px. Returns the drawing's
 * width in px: the card's width when the row already fits there, else the width at which the row's bottom meets `room`.
 */
export function firstRowWidth(items: readonly { id: string; y0: number; y1: number }[], top: number, width: number,
  room: number, card: number): number {
  const first = new Set(labelRows(items)[0] ?? []);
  const bottom = Math.max(...items.filter((i) => first.has(i.id)).map((i) => i.y1));
  if (!first.size || !(bottom > top) || !(width > 0) || !(room > 0)) return card;
  return Math.min(card, (room * width) / (bottom - top));
}

/**
 * T-050 F3b (D): the inch sizes of one row of fronts on the Openings drawing of a sideways phone. A size that does not fit
 * on one line at `minSize` in its box (`roomW`) but would without the spaces around the × ("≈ 23 3/4″×30 3/8″") makes
 * the **whole row** use that tight form (one form per row, like the one font size per row of O1). The ≈ is never dropped:
 * it marks an estimate (app-CLAUDE §6). Same figures. Millimetres, every other screen, the quote and the PDF keep the
 * shared format. When even that breaks, the space after the ≈ goes too (STACK-1). Returns the texts in the order given.
 */
export function sidewaysInchRow(items: readonly { text: string; roomW: number }[], minSize: number): string[] {
  const fits = (t: string, w: number) => [...t].length * SIZE_CHAR_W * minSize <= w + 1e-9;
  const tight = (t: string) => t.replace(/\s*×\s*/g, '×');
  // STACK-1 (T-132 A made 24″ fronts 23 3/4″): if the tight form still breaks, the tighter one also closes the space
  // after the ≈ ("≈23 3/4″×30 7/16″"); the ≈ itself stays. The least tight form that fits every breaking size wins.
  const tighter = (t: string) => tight(t).replace(/^≈[ \u00a0]+/, '≈');
  const bad = items.filter((i) => i.text && !fits(i.text, i.roomW));
  const forms = [tight, tighter];
  const form = forms.find((f) => bad.length > 0 && bad.every((i) => fits(f(i.text), i.roomW)))
    ?? forms.find((f) => bad.some((i) => fits(f(i.text), i.roomW)));
  return items.map((i) => (form ? form(i.text) : i.text));
}
