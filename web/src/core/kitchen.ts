// T-042 P1 (D-211, D-212): one kitchen from all of a job's photos – manual phase, no matching. No DOM.
//   order     the photos left to right (the carpenter's order; capture order until changed)
//   numbers   one numbering across the kitchen: from the first photo, on the left; in a photo base fronts left to right,
//             then upper ones, then plinths. A front seen in two photos (linked by the carpenter) has one number.
//             Numbers are STABLE (CTO default, Q4): a link, a split or a photo move never renumbers existing fronts;
//             only new fronts (a new photo, a front drawn later, a front split off) get the next free number (D-212
//             answer 3). Dense 1..n only when the carpenter presses "Renumber".
//   size      a front seen in several photos is sized from the best photo (`bestSighting`), unless the carpenter picked
//             one (`quote_from`); the quote counts each kitchen front once (`quoteSkips`).
//   pairs     each link is a pair. A link the carpenter makes by hand is 'confirmed' at once (CTO default, Q3); only
//             automatic pairs (P2, later) start 'proposed' (unchecked). Unchecked pairs only warn (D-212 answer 4);
//             "Confirm all" checks them all (answer 5). A split takes the link away.
// The engine stores the document (PUT /projects/{id}/kitchen, cloud/kitchen.py) and checks its shape and photo ids.
import { quad } from './geom';
import { frontKind } from './ops';
import { cornersOutside } from './quote';
import { frontLabels, measureKey, type LabelKind, type PhotoMap, type PhotoScale } from './quoteFlow';
import type { MapSpec } from './schema';

export interface Sighting { photo: string; front: string }
export interface KitchenFront { gid: number; sightings: Sighting[]; quote_from?: Sighting | null }
export type PairStatus = 'proposed' | 'confirmed';
export interface KitchenPair { a: Sighting; b: Sighting; status: PairStatus; source?: 'carpenter' | 'auto' }
export interface KitchenDoc { v: 1; order: string[]; fronts: KitchenFront[]; pairs: KitchenPair[] }
/** The engine's answer: version 0 and doc null until the first save. */
export interface KitchenVersion { project_id: string; version: number; saved_at: string | null; doc: KitchenDoc | null }

export const emptyKitchen = (): KitchenDoc => ({ v: 1, order: [], fronts: [], pairs: [] });
export const sKey = (s: Sighting) => measureKey(s.photo, s.front);
const same = (a: Sighting, b: Sighting) => a.photo === b.photo && a.front === b.front;

/** Rows inside one photo, in numbering order: base (and tall) fronts, then upper ones, then plinths. */
export type KitchenRow = 0 | 1 | 2;
export interface PhotoFront { id: string; kind: LabelKind; row: KitchenRow; x: number; y: number }

/** The fronts of one photo that get a kitchen number (every labelled part: doors, drawers, panels, glass, plinths;
 * never appliances or openings), in numbering order: row, then left to right. */
export function photoFronts(pm: Pick<PhotoMap, 'map' | 'codes'>): PhotoFront[] {
  const labels = frontLabels(pm.map, pm.codes);
  const out: PhotoFront[] = [];
  for (const f of pm.map.fronts) {
    const l = labels.get(f.id);
    const q = quad(pm.map, f);
    if (!l || !q) continue;
    const upper = f.group === 'U' || l.code.startsWith('W');
    const row: KitchenRow = frontKind(f) === 'plinth' ? 2 : upper ? 1 : 0;
    out.push({ id: f.id, kind: l.kind, row, x: q.reduce((a, p) => a + p[0], 0) / 4, y: q.reduce((a, p) => a + p[1], 0) / 4 });
  }
  return out.sort((a, b) => a.row - b.row || Math.round(a.x) - Math.round(b.x) || a.y - b.y);
}

/** Photo order: the saved order (photos of the job only), then any newer photo in capture order. */
export function photoOrderOf(doc: KitchenDoc, photoIds: readonly string[]): string[] {
  const kept = doc.order.filter((p, i) => photoIds.includes(p) && doc.order.indexOf(p) === i);
  return [...kept, ...photoIds.filter((p) => !kept.includes(p))];
}

const fronts = (maps: readonly PhotoMap[]) => new Map(maps.map((m) => [m.photo, photoFronts(m)] as const));

/**
 * The kitchen as it stands now with these maps: sightings of photos / fronts that are gone are dropped (and fronts
 * left without one), a pick or a pair that lost its sighting goes, and every map front without a number gets the next
 * free one, in photo order and numbering order (D-212 answer 3). An empty kitchen comes out numbered 1..n from the
 * first photo on the left. `photoIds`: the job's photos in capture order.
 */
export function syncKitchen(doc: KitchenDoc, maps: readonly PhotoMap[], photoIds: readonly string[]): KitchenDoc {
  const order = photoOrderOf(doc, photoIds);
  const byPhoto = fronts(maps);
  // review finding 1: "gone" = the photo left the job, or its map is loaded and has no such front. A photo of the job
  // whose map is not loaded (not read yet, could not be read) keeps its sightings, links and picks as they are –
  // a later save never drops them.
  const alive = (s: Sighting) => {
    const here = byPhoto.get(s.photo);
    return here ? here.some((f) => f.id === s.front) : photoIds.includes(s.photo);
  };
  const seen = new Set<string>();
  const kept: KitchenFront[] = [];
  for (const f of doc.fronts) {
    const sightings = f.sightings.filter((s) => alive(s) && !seen.has(sKey(s)));
    sightings.forEach((s) => seen.add(sKey(s)));
    if (!sightings.length) continue;
    const qf = f.quote_from && sightings.some((s) => same(s, f.quote_from!)) ? f.quote_from : null;
    kept.push({ gid: f.gid, sightings, ...(qf ? { quote_from: qf } : {}) });
  }
  const frontOf = new Map<string, number>();
  kept.forEach((f) => f.sightings.forEach((s) => frontOf.set(sKey(s), f.gid)));
  const pairs = doc.pairs.filter((p) => {
    const a = frontOf.get(sKey(p.a)), b = frontOf.get(sKey(p.b));
    return a !== undefined && a === b && p.a.photo !== p.b.photo;
  });
  let next = kept.reduce((m, f) => Math.max(m, f.gid), 0);
  for (const photo of order) {
    for (const pf of byPhoto.get(photo) ?? []) {
      if (frontOf.has(measureKey(photo, pf.id))) continue;
      next += 1;
      kept.push({ gid: next, sightings: [{ photo, front: pf.id }] });
      frontOf.set(measureKey(photo, pf.id), next);
    }
  }
  kept.sort((a, b) => a.gid - b.gid);
  return { v: 1, order, fronts: kept, pairs };
}

/** Number the kitchen again 1..n: photos in order, each photo's fronts in numbering order; a front seen in several
 * photos takes its number where it is first met. */
export function renumber(doc: KitchenDoc, maps: readonly PhotoMap[]): KitchenDoc {
  const byPhoto = fronts(maps);
  const of = new Map<string, KitchenFront>();
  doc.fronts.forEach((f) => f.sightings.forEach((s) => of.set(sKey(s), f)));
  const gid = new Map<KitchenFront, number>();
  let n = 0;
  for (const photo of doc.order) {
    for (const pf of byPhoto.get(photo) ?? []) {
      const f = of.get(measureKey(photo, pf.id));
      if (f && !gid.has(f)) gid.set(f, ++n);
    }
  }
  for (const f of doc.fronts) if (!gid.has(f)) gid.set(f, ++n);   // sightings of photos without a map now (kept as they are)
  return { ...doc, fronts: doc.fronts.map((f) => ({ ...f, gid: gid.get(f)! })).sort((a, b) => a.gid - b.gid) };
}

export const frontOfSighting = (doc: KitchenDoc, s: Sighting): KitchenFront | undefined =>
  doc.fronts.find((f) => f.sightings.some((x) => same(x, s)));

/** Why two sightings can't be linked: the same front already, or both fronts are seen in one photo (a front is seen
 * once per photo). Null = they can. */
export type LinkRefusal = 'samePhoto' | 'already';
export function linkRefusal(doc: KitchenDoc, a: Sighting, b: Sighting): LinkRefusal | null {
  const fa = frontOfSighting(doc, a), fb = frontOfSighting(doc, b);
  if (!fa || !fb) return 'samePhoto';
  if (fa === fb) return 'already';
  const photos = new Set(fa.sightings.map((s) => s.photo));
  return fb.sightings.some((s) => photos.has(s.photo)) ? 'samePhoto' : null;
}

/** "Same front as …": one kitchen front from the two (it keeps the lower number; the other number stays free until
 * "Renumber"), with a confirmed pair – the carpenter made it (Q3). No other front is renumbered (Q4). */
export function link(doc: KitchenDoc, a: Sighting, b: Sighting): KitchenDoc {
  if (linkRefusal(doc, a, b)) return doc;
  const fa = frontOfSighting(doc, a)!, fb = frontOfSighting(doc, b)!;
  const keep = fa.gid <= fb.gid ? fa : fb, gone = keep === fa ? fb : fa;
  const merged: KitchenFront = { gid: keep.gid, sightings: [...keep.sightings, ...gone.sightings],
    ...(keep.quote_from ?? gone.quote_from ? { quote_from: keep.quote_from ?? gone.quote_from } : {}) };
  return { ...doc, fronts: doc.fronts.filter((f) => f !== fa && f !== fb).concat(merged).sort((x, y) => x.gid - y.gid),
    pairs: [...doc.pairs, { a, b, status: 'confirmed', source: 'carpenter' }] };
}

/** "Two different fronts" / "Split": the pair goes; the front falls apart into the parts still linked by the other
 * pairs. The part with the pair's first sighting keeps the front's number; every other part is a new front and gets
 * the next free number (Q4: nothing else is renumbered). The pick of the size photo stays with its part. */
export function split(doc: KitchenDoc, pairIndex: number): KitchenDoc {
  const p = doc.pairs[pairIndex];
  if (!p) return doc;
  const f = frontOfSighting(doc, p.a);
  const pairs = doc.pairs.filter((_, i) => i !== pairIndex);
  if (!f) return { ...doc, pairs };
  const parent = new Map(f.sightings.map((s) => [sKey(s), sKey(s)] as const));
  const root = (k: string): string => { const r = parent.get(k)!; return r === k ? k : root(r); };
  for (const q of pairs) {
    const a = sKey(q.a), b = sKey(q.b);
    if (parent.has(a) && parent.has(b)) parent.set(root(a), root(b));
  }
  const groups = new Map<string, Sighting[]>();
  for (const s of f.sightings) groups.set(root(sKey(s)), [...(groups.get(root(sKey(s))) ?? []), s]);
  const keepRoot = root(sKey(p.a));
  const pos = (ss: Sighting[]) => Math.min(...ss.map((s) => { const i = doc.order.indexOf(s.photo); return i < 0 ? 1e9 : i; }));
  const others = [...groups.entries()].filter(([r]) => r !== keepRoot).map(([, ss]) => ss).sort((x, y) => pos(x) - pos(y));
  let next = doc.fronts.reduce((m, x) => Math.max(m, x.gid), 0);
  const part = (sightings: Sighting[], gid: number): KitchenFront => {
    const qf = f.quote_from && sightings.some((s) => same(s, f.quote_from!)) ? f.quote_from : null;
    return { gid, sightings, ...(qf ? { quote_from: qf } : {}) };
  };
  const parts = [part(groups.get(keepRoot) ?? [], f.gid), ...others.map((ss) => part(ss, ++next))].filter((x) => x.sightings.length);
  return { ...doc, fronts: doc.fronts.filter((x) => x !== f).concat(parts).sort((x, y) => x.gid - y.gid), pairs };
}

export const confirmPair = (doc: KitchenDoc, i: number): KitchenDoc =>
  ({ ...doc, pairs: doc.pairs.map((p, j) => (j === i ? { ...p, status: 'confirmed' } : p)) });
export const confirmAll = (doc: KitchenDoc): KitchenDoc =>
  ({ ...doc, pairs: doc.pairs.map((p) => ({ ...p, status: 'confirmed' })) });
export const unchecked = (doc: KitchenDoc | null | undefined): number =>
  doc ? doc.pairs.filter((p) => p.status !== 'confirmed').length : 0;

/** Move a photo one place left (-1) or right (+1). The numbers stay (Q4); "Renumber" follows the new order. */
export function movePhoto(doc: KitchenDoc, photo: string, dir: -1 | 1): KitchenDoc {
  const i = doc.order.indexOf(photo), j = i + dir;
  if (i < 0 || j < 0 || j >= doc.order.length) return doc;
  const order = [...doc.order];
  [order[i], order[j]] = [order[j]!, order[i]!];
  return { ...doc, order };
}

/** The carpenter's "size from this photo" (null = back to the best photo). */
export function setQuoteFrom(doc: KitchenDoc, gid: number, s: Sighting | null): KitchenDoc {
  return { ...doc, fronts: doc.fronts.map((f) => {
    if (f.gid !== gid) return f;
    const out: KitchenFront = { gid: f.gid, sightings: f.sightings };
    if (s && f.sightings.some((x) => same(x, s))) out.quote_from = s;
    return out;
  }) };
}

// ---------------------------------------------------------------- the best photo for a front's size (D-212 answer 2)

/** How well a sighting shows its front, best first: every corner inside the photo, not partly behind another front,
 * seen straight on (the shorter of the two upright sides against the longer, and the same for top and bottom: 1 =
 * square to the camera), then bigger in the photo. Null = the front has no shape in that map. */
export function sightingScore(pm: PhotoMap, front: string): [number, number, number, number] | null {
  const f = pm.map.fronts.find((x) => x.id === front);
  const q = f && quad(pm.map, f);
  if (!f || !q) return null;
  const len = (i: number, j: number) => Math.hypot(q[j]![0] - q[i]![0], q[j]![1] - q[i]![1]);
  const [top, right, bottom, left] = [len(0, 1), len(1, 2), len(2, 3), len(3, 0)];
  const ratio = (a: number, b: number) => (Math.max(a, b) > 0 ? Math.min(a, b) / Math.max(a, b) : 0);
  const straight = Math.round(Math.min(ratio(left, right), ratio(top, bottom)) * 20) / 20;   // steps of 0.05
  const area = Math.abs(q.reduce((a, p, i) => { const n = q[(i + 1) % 4]!; return a + p[0] * n[1] - n[0] * p[1]; }, 0)) / 2;
  return [cornersOutside(q, { w: pm.w, h: pm.h }) === 0 ? 1 : 0, f.behind?.length ? 0 : 1, straight, area];
}

const better = (a: number[], b: number[]) => { for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i]! > b[i]!; return false; };

/** The width the carpenter typed for this sighting (it is its photo's scale front), else null. */
export function typedWidth(s: Sighting, scales?: Record<string, PhotoScale>): number | null {
  const sc = scales?.[s.photo];
  return sc && sc.frontId === s.front && sc.widthMm > 0 ? sc.widthMm : null;
}

/** The size photo when the carpenter picked none ("the best photo (automatic)" on the Kitchen screen AND the quote –
 * review finding 2: one function for both): a sighting with a typed width (exact, D-111) first, else the best-scored
 * sighting among the photos with a scale (all photos when none has). */
export function autoSighting(f: KitchenFront, maps: readonly PhotoMap[], scales?: Record<string, PhotoScale>): Sighting {
  const typed = f.sightings.find((s) => typedWidth(s, scales) !== null);
  if (typed) return typed;
  const scaled = (s: Sighting) => !scales || !!scales[s.photo];
  return bestSighting(f, maps, f.sightings.some(scaled) ? scaled : () => true);
}

/** The sighting a front is sized from: the carpenter's pick when its photo has a scale (or no photo has one), else
 * autoSighting. */
export function mainSighting(f: KitchenFront, maps: readonly PhotoMap[], scales?: Record<string, PhotoScale>): Sighting {
  const scaled = (s: Sighting) => !scales || !!scales[s.photo];
  if (f.quote_from && (!f.sightings.some(scaled) || scaled(f.quote_from))) return f.quote_from;
  return autoSighting(f, maps, scales);
}

export function bestSighting(f: KitchenFront, maps: readonly PhotoMap[], ok: (s: Sighting) => boolean = () => true): Sighting {
  const byPhoto = new Map(maps.map((m) => [m.photo, m] as const));
  // a sighting whose map is loaded before one whose map is not (finding 1 keeps those)
  let best = f.sightings.find((s) => byPhoto.has(s.photo)) ?? f.sightings[0]!, bestScore: number[] | null = null;
  for (const s of f.sightings) {
    if (!ok(s)) continue;
    const pm = byPhoto.get(s.photo);
    const sc = pm ? sightingScore(pm, s.front) : null;
    if (sc && (!bestScore || better(sc, bestScore))) { best = s; bestScore = sc; }
  }
  return best;
}

/** The quote counts each kitchen front once: `skip` = the keys (`photo/front`) of every other sighting of a front
 * seen in several photos, to leave out of the quote's front list; `typedW` = review finding 3: a width the carpenter
 * typed on a sighting that is not the one sized from (a pick of another photo) moves with the pick – one source of
 * truth for the front's width (main sighting key → mm). */
export function quotePlan(doc: KitchenDoc | null | undefined, maps: readonly PhotoMap[], scales?: Record<string, PhotoScale>):
  { skip: Set<string>; typedW: Map<string, number> } {
  const skip = new Set<string>(), typedW = new Map<string, number>();
  for (const f of doc?.fronts ?? []) {
    if (f.sightings.length < 2) continue;
    const main = mainSighting(f, maps, scales);
    for (const s of f.sightings) if (!same(s, main)) skip.add(sKey(s));
    const typed = typedWidth(main, scales) ?? f.sightings.map((s) => typedWidth(s, scales)).find((w) => w !== null) ?? null;
    if (typed !== null && typedWidth(main, scales) === null) typedW.set(sKey(main), typed);
  }
  return { skip, typedW };
}
export const quoteSkips = (doc: KitchenDoc | null | undefined, maps: readonly PhotoMap[], scales?: Record<string, PhotoScale>): Set<string> =>
  quotePlan(doc, maps, scales).skip;

/** The kitchen number of each sighting (`photo/front` → number). */
export const numbersBySighting = (doc: KitchenDoc): Map<string, number> =>
  new Map(doc.fronts.flatMap((f) => f.sightings.map((s) => [sKey(s), f.gid] as const)));

/** T-042 P1b: the same kitchen as the engine's document? The engine writes an empty size pick out as `quote_from:
 * null`, the app leaves it out – that alone is no change, so a kitchen read and found in line with its maps is not
 * saved again as a new version each time a screen opens it. */
export function sameKitchen(a: KitchenDoc | null | undefined, b: KitchenDoc | null | undefined): boolean {
  const norm = (d: KitchenDoc | null | undefined) => (d ? JSON.stringify({ ...d, fronts: d.fronts.map((f) => {
    const { quote_from, ...rest } = f;
    return quote_from ? { ...rest, quote_from } : rest;
  }) }) : null);
  return norm(a) === norm(b);
}

// ---------------------------------------------------------------- P1b: kitchen numbers on the quote screens (D-211)

/** T-137 (CTO go 12-27, Yuval's note: "the same front has a different name on the map, in the kitchen view and in the
 * quote"): the kitchen number is the ONE name of a front everywhere – editor, Fix step, kitchen view, quote, measure
 * sheet, drawing and PDF – from one photo up (before T-137: two photos and a saved kitchen, else the W/B codes). Same
 * rule as the engine (server/cloud/kitchen.py MIN_KITCHEN_PHOTOS, photo_numbers). The W/B code stays inside (row order,
 * the engine's drawing), never in a front's name. */
export const KITCHEN_MIN_PHOTOS = 1;
export const hasKitchen = (doc: KitchenDoc | null | undefined): doc is KitchenDoc =>
  !!doc && doc.order.length >= KITCHEN_MIN_PHOTOS;

/** The numbers a kitchen would hand out to these maps if none were saved yet (`syncKitchen` of an empty kitchen, photos
 * in the maps' order): what the screens show while the job's kitchen could not be read, and what the editor shows
 * when it edits a photo without a job (the local editor, the review's Fix step). Front id → number, per photo. */
export function localNumbers(maps: readonly PhotoMap[]): Map<string, Record<string, number>> {
  return byPhotoOf(syncKitchen(emptyKitchen(), maps, maps.map((m) => m.photo)));
}

function byPhotoOf(doc: KitchenDoc): Map<string, Record<string, number>> {
  const out = new Map<string, Record<string, number>>();
  for (const f of doc.fronts) for (const s of f.sightings) out.set(s.photo, { ...out.get(s.photo), [s.front]: f.gid });
  return out;
}

/** The maps with each front's kitchen number (`PhotoMap.gids`): from the job's kitchen when it was read (saved or
 * just numbered on this device – the job screens save it at once), else the numbers a new kitchen would give
 * (`localNumbers`, the screens say why the kitchen could not be read). A front with no number in the kitchen (drawn
 * a moment ago, before the next sync) has none. */
export function withKitchenNumbers(maps: PhotoMap[], doc: KitchenDoc | null | undefined): PhotoMap[] {
  const byPhoto = hasKitchen(doc) ? byPhotoOf(doc) : localNumbers(maps);
  return maps.map((m) => { const g = byPhoto.get(m.photo); return g ? { ...m, gids: g } : m; });
}

/** The editor's front names (T-137): the job kitchen's numbers of this photo's fronts when the kitchen holds the photo,
 * else the numbers a new kitchen of this photo alone would give. Appliances and openings get no number (they are
 * no part of the quote or the kitchen); the editor names those by their kind. */
export function editorNumbers(map: MapSpec | null | undefined, photo: string, doc?: KitchenDoc | null,
  codes?: Record<string, string>): Map<string, string> {
  if (!map) return new Map();
  const own = doc && hasKitchen(doc) && doc.order.includes(photo) ? byPhotoOf(doc).get(photo) : undefined;
  const nums = own ?? localNumbers([{ photo, map, w: 0, h: 0, ...(codes ? { codes } : {}) }]).get(photo) ?? {};
  return new Map(Object.entries(nums).map(([k, v]) => [k, String(v)] as const));
}
