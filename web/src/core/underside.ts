// T-149 (D-295, design product-governance/design/2026-12-27_underside-part-type.md rev 2): the wall-cabinet underside
// cover. Two parts: the strip (type "underside", drawn on the photo, for the picture) and the mark per wall cabinet
// (`underside_covers`, for the quote). Pure logic, no DOM; strings live in web/messages (codes only here).
//
// Rules (assumptions written in the card T-149 where the design leaves a choice):
// - a strip no entry names counts as cover on (the map found it): `coverEntries` adds that entry (no depth: no price);
// - one cabinet = the wall-row doors / panels that share the front's bottom line (the proposal; the carpenter changes it);
// - the cover is priced by area (width = Σ its fronts' widths on the quote's scale, depth typed), never from the photo.
import type { Front, Line, MapSpec, Pt, UndersideCover } from './schema';
import { frontKind, uniqueName } from './ops';
import { quad, signedDist } from './geom';
import { rowCodes } from './quoteFlow';
import { round1 } from './rows';

export const isUnderside = (f: Front): boolean => (f.type ?? 'front') === 'underside';
/** Soft check: the strip's top side further than this from the cabinet's bottom line (design §1). */
export const UNDERSIDE_OFF_PX = 6;
/** "Mark it on the photo": the new strip's lower line starts this far under the doors' bottom line (photo px; the
 * carpenter drags it onto the wall edge). A share of the doors' height, at least MIN px. */
export const NEW_STRIP_SHARE = 0.06;
export const NEW_STRIP_MIN_PX = 12;

const CABINET_KINDS = ['door', 'drawer', 'panel', 'glass'];

/** Wall-row fronts a cover can belong to (doors, drawers, panels, glass with a W code). */
export function wallFronts(map: MapSpec): Set<string> {
  const codes = rowCodes(map);
  return new Set(map.fronts.filter((f) => CABINET_KINDS.includes(frontKind(f)) && (codes.get(f.id) ?? '').startsWith('W'))
    .map((f) => f.id));
}

/** The proposed cabinet of a wall-row front: the wall-row fronts sharing its bottom line, left to right. */
export function proposedCabinet(map: MapSpec, frontId: string): string[] {
  const f = map.fronts.find((x) => x.id === frontId);
  if (!f) return [];
  const wall = wallFronts(map);
  if (!wall.has(frontId)) return [frontId];
  const ids = map.fronts.filter((x) => wall.has(x.id) && x.sides[2] === f.sides[2]).map((x) => x.id);
  const cx = (id: string) => { const q = quad(map, map.fronts.find((x) => x.id === id)!); return q ? (q[0]![0] + q[1]![0]) / 2 : 0; };
  return ids.sort((a, b) => cx(a) - cx(b));
}

/** The fronts a strip sits under: the wall-row fronts whose bottom line is its top line, else whose bottom edge lies
 * on its top side (within UNDERSIDE_OFF_PX) over its width. */
export function frontsAbove(map: MapSpec, strip: Front): string[] {
  const wall = wallFronts(map);
  const same = map.fronts.filter((x) => wall.has(x.id) && x.sides[2] === strip.sides[0]).map((x) => x.id);
  if (same.length) return same;
  const sq = quad(map, strip);
  const top = map.lines[strip.sides[0]];
  if (!sq || !top) return [];
  const [x0, x1] = [Math.min(sq[0]![0], sq[3]![0]), Math.max(sq[1]![0], sq[2]![0])];
  return map.fronts.filter((x) => {
    if (!wall.has(x.id)) return false;
    const q = quad(map, x);
    if (!q) return false;
    const mx = (q[2]![0] + q[3]![0]) / 2;
    return mx > x0 && mx < x1 && Math.max(Math.abs(signedDist(q[2]!, top)), Math.abs(signedDist(q[3]!, top))) <= UNDERSIDE_OFF_PX;
  }).map((x) => x.id);
}

export interface CoverEntry extends UndersideCover { implied?: boolean; index: number }

/** The map's cover marks plus one implied entry (cover on, no depth) for each strip no entry names. `index` = the
 * position in `underside_covers` (-1 for an implied entry). Same rule as cloud/providers.py `underside_painted`. */
export function coverEntries(map: MapSpec): CoverEntry[] {
  const own = (map.underside_covers ?? []).map((c, index) => ({ ...c, index }));
  const named = new Set(own.map((c) => c.strip).filter((s): s is string => s !== undefined));
  const implied = map.fronts.filter((f) => isUnderside(f) && !named.has(f.id))
    .map((f) => ({ fronts: frontsAbove(map, f), cover: true, strip: f.id, implied: true, index: -1 }));
  return [...own, ...implied];
}

/** Is this strip painted (its cabinet's mark on)? Same as the server's `underside_painted`. */
export function stripPainted(map: MapSpec, stripId: string): boolean {
  const f = map.fronts.find((x) => x.id === stripId);
  if (!f || !isUnderside(f)) return false;
  const cs = (map.underside_covers ?? []).filter((c) => c.strip === stripId);
  return cs.length === 0 || cs.every((c) => c.cover === true);
}

/** The entry a front (door / panel or the strip itself) belongs to, explicit or implied. */
export function coverOf(map: MapSpec, id: string): CoverEntry | null {
  return coverEntries(map).find((c) => c.fronts.includes(id) || c.strip === id) ?? null;
}

/** Can this part carry the mark (inspector switch)? A wall-row door / drawer / panel / glass, or an underside strip. */
export function canMark(map: MapSpec, id: string): boolean {
  const f = map.fronts.find((x) => x.id === id);
  return !!f && (isUnderside(f) || wallFronts(map).has(id));
}

export type CoverPatch = Partial<Pick<UndersideCover, 'cover' | 'depth_mm' | 'extra_work' | 'strip' | 'fronts'>>;

/** Write the mark of the cabinet of `id` (a door / panel or the strip): updates its entry, or writes one (an implied
 * entry becomes explicit; a front without one gets its proposed cabinet). `depth_mm: undefined` clears the depth. */
export function setCover(map: MapSpec, id: string, patch: CoverPatch): MapSpec {
  const list = [...(map.underside_covers ?? [])];
  const cur = coverOf(map, id);
  let entry: UndersideCover;
  if (cur && cur.index >= 0) entry = { ...list[cur.index]! };
  else if (cur) entry = { fronts: cur.fronts.length ? cur.fronts : [], cover: true, ...(cur.strip ? { strip: cur.strip } : {}) };
  else entry = { fronts: proposedCabinet(map, id), cover: false };
  for (const [k, v] of Object.entries(patch) as [keyof CoverPatch, unknown][]) {
    if (v === undefined) delete (entry as Record<string, unknown>)[k];
    else (entry as Record<string, unknown>)[k] = v;
  }
  if (!entry.fronts.length) return map;                      // a strip under no wall front: nothing to mark yet
  if (cur && cur.index >= 0) list[cur.index] = entry; else list.push(entry);
  return { ...map, underside_covers: list };
}

/** "Which doors?": tap a wall-row front to add it to / take it out of this cabinet (never the last one). A front
 * taken from another cabinet leaves that one. */
export function toggleCabinetFront(map: MapSpec, id: string, frontId: string): MapSpec {
  const cur = coverOf(map, id);
  if (!cur || !wallFronts(map).has(frontId)) return map;
  const has = cur.fronts.includes(frontId);
  if (has && cur.fronts.length === 1) return map;
  const fronts = has ? cur.fronts.filter((x) => x !== frontId) : [...cur.fronts, frontId];
  const m = setCover(map, id, { fronts });
  if (has) return m;
  const all = m.underside_covers ?? [];
  const mine = cur.index >= 0 ? cur.index : all.length - 1;
  const list = all.map((c, i) => (i === mine ? c : { ...c, fronts: c.fronts.filter((x) => x !== frontId) }))
    .filter((c) => c.fronts.length > 0);
  return { ...m, underside_covers: list };
}

/** "Mark it on the photo": a strip under the cabinet of `id` - top = the doors' bottom line (shared, so no photo line
 * is left between), sides = the outer doors' sides, a new lower line NEW_STRIP_SHARE of the door height below (the
 * carpenter drags it onto the wall edge). The cabinet's entry gets the strip and stays on. null = no shape. */
export function addStrip(map: MapSpec, id: string): { map: MapSpec; id: string } | null {
  const cab = (coverOf(map, id)?.fronts ?? proposedCabinet(map, id)).filter((x) => map.fronts.some((f) => f.id === x));
  if (!cab.length) return null;
  const fs = cab.map((x) => map.fronts.find((f) => f.id === x)!);
  const qs = fs.map((f) => quad(map, f));
  if (qs.some((q) => !q)) return null;
  const xs = qs.map((q) => (q![0]![0] + q![3]![0]) / 2);
  const left = fs[xs.indexOf(Math.min(...xs))]!, right = fs[xs.indexOf(Math.max(...xs))]!;
  const bottom = fs[0]!.sides[2];
  const bl = map.lines[bottom];
  if (!bl) return null;
  const h = Math.max(...qs.map((q) => Math.hypot(q![3]![0] - q![0]![0], q![3]![1] - q![0]![1])));
  const d = Math.max(NEW_STRIP_MIN_PX, NEW_STRIP_SHARE * h);
  const lower: Line = [[round1(bl[0][0]), round1(bl[0][1] + d)] as Pt, [round1(bl[1][0]), round1(bl[1][1] + d)] as Pt];
  const line = uniqueName(Object.keys(map.lines), 'E');
  const sid = uniqueName(map.fronts.map((f) => f.id), 'UD');
  const strip: Front = { id: sid, type: 'underside', kind: 'underside', facing: 'under', sides: [bottom, right.sides[1], line, left.sides[3]] };
  let m: MapSpec = { ...map, lines: { ...map.lines, [line]: lower }, fronts: [...map.fronts, strip] };
  m = setCover(m, cab[0]!, { cover: true, strip: sid, fronts: cab });
  return quad(m, strip) ? { map: m, id: sid } : null;
}

// ---------- soft checks ("To check") ----------

export type UndersideCheck = { code: 'underside.check.noDepth' | 'underside.check.off' | 'underside.check.notWall'; id: string };

/** Soft checks (shown under "To check", never a block): a cover on with no depth; a front of a cover not in the wall
 * row; a strip whose top side is more than UNDERSIDE_OFF_PX from its cabinet's bottom line. `id` = the cabinet's
 * first front (or the strip). */
export function undersideChecks(map: MapSpec): UndersideCheck[] {
  const out: UndersideCheck[] = [];
  const wall = wallFronts(map);
  for (const c of coverEntries(map)) {
    const id = c.fronts[0] ?? c.strip ?? '';
    if (c.cover && !(c.depth_mm !== undefined && c.depth_mm > 0)) out.push({ code: 'underside.check.noDepth', id });
    for (const f of c.fronts) if (!wall.has(f)) out.push({ code: 'underside.check.notWall', id: f });
    const s = c.strip ? map.fronts.find((f) => f.id === c.strip) : undefined;
    const sq = s && quad(map, s);
    const top = c.fronts.map((x) => map.fronts.find((f) => f.id === x)).find((f) => f)?.sides[2];
    const bl = top ? map.lines[top] : undefined;
    if (s && sq && bl && s.sides[0] !== top && Math.max(Math.abs(signedDist(sq[0]!, bl)), Math.abs(signedDist(sq[1]!, bl))) > UNDERSIDE_OFF_PX) {
      out.push({ code: 'underside.check.off', id });
    }
  }
  return out;
}

// ---------- quote ----------

/** One cover line of a photo: width = Σ its fronts' widths (the quote's sizes), depth typed (null = no price). */
export interface CoverLine { key: string; fronts: string[]; widthMm: number; depthMm: number | null; extra: boolean }

/** The photo's cover lines (mark on only). `widthOf` = a front's width on the quote's scale (a carpenter-set size
 * when there is one); a front without one adds nothing. key = the cabinet's first front. */
export function coverLines(map: MapSpec, widthOf: (frontId: string) => number | undefined): CoverLine[] {
  return coverEntries(map).filter((c) => c.cover && c.fronts.length > 0).map((c) => ({
    key: c.fronts[0]!,
    fronts: c.fronts,
    widthMm: c.fronts.reduce((a, f) => a + (widthOf(f) ?? 0), 0),
    depthMm: c.depth_mm !== undefined && c.depth_mm > 0 ? c.depth_mm : null,
    extra: c.extra_work === true,
  }));
}
