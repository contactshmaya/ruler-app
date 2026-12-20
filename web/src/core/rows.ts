// Which lines move together: seam partners, parallel twins and whole rows (fix plan 2026-12-02 §10: the remaining
// map errors are whole rows on the wrong straight edge, so one drag must move a whole row). No DOM.
import type { Line, MapSpec, Pt } from './schema';
import { add, angleBetween, dir, dot, lineExtent, maxOffset, mul, normal, quads, sub, usedLines } from './geom';
import { isPlinthRuleLine } from './plinthLines';

export const ROW_ANGLE_DEG = 2;   // editor grouping only (not a QA threshold)
export const ROW_DIST_PX = 4;
export const JOIN_ANGLE_DEG = 1;
export const JOIN_DIST_PX = 1;
export const JOIN_GAP_PX = 40;

/** Lines of the same seam (centre line + its two edge lines, map format d42-1). */
export function seamPartners(map: MapSpec, name: string): string[] {
  for (const s of map.seams ?? []) {
    const all = [s.line, ...Object.values(s.edges)];
    if (all.includes(name)) return all.filter((n) => n !== name);
  }
  return [];
}

/** Overlap of two extents along direction u, as a share of the shorter one (negative = gap, in px / shorter). */
function along(a: Line, b: Line, u: Pt): { overlap: number; gap: number; shorter: number } {
  const ta = [dot(a[0], u), dot(a[1], u)].sort((x, y) => x - y) as [number, number];
  const tb = [dot(b[0], u), dot(b[1], u)].sort((x, y) => x - y) as [number, number];
  const ov = Math.min(ta[1], tb[1]) - Math.max(ta[0], tb[0]);
  const shorter = Math.max(1e-9, Math.min(ta[1] - ta[0], tb[1] - tb[0]));
  return { overlap: ov / shorter, gap: -ov, shorter };
}

function near(map: MapSpec, a: string, b: string, angDeg: number, distPx: number, qs = quads(map)): boolean {
  const la = map.lines[a], lb = map.lines[b];
  const ea = lineExtent(map, a, qs), eb = lineExtent(map, b, qs);
  if (!la || !lb || !ea || !eb) return false;
  return angleBetween(la, lb) <= angDeg && maxOffset(eb, la) <= distPx && maxOffset(ea, lb) <= distPx;
}

export interface MoveGroup {
  /** Lines the photo snap places one by one (the grabbed line first, then its row partners). */
  snap: string[];
  /** Lines that keep their offset to the grabbed line (seam edges, a twin line beside it). */
  follow: string[];
}

/**
 * The lines a drag of `name` moves. rowMode adds every line in line with it (same row, end to end).
 * edgeOnly (D-78): a seam edge moves alone, without its partner edge and centre line (to set the gap).
 */
export function moveGroup(map: MapSpec, name: string, rowMode: boolean, edgeOnly = false): MoveGroup {
  const qs = quads(map);
  const partners = seamPartners(map, name);
  const centre = (map.seams ?? []).some((s) => s.line === name);
  // edge only (owner 12-10, I29): just this line - no row, no line beside it; a seam centre still carries its edges
  if (edgeOnly) return { snap: [name], follow: centre ? partners : [] };
  const alone = false;
  const follow = new Set(alone ? [] : partners);
  const snap = [name];
  const base = map.lines[name];
  const eb = lineExtent(map, name, qs);
  if (!base || !eb) return { snap, follow: [...follow] };
  const u = dir(base);
  for (const n of usedLines(map)) {
    if (n === name || follow.has(n) || (alone && partners.includes(n))) continue;
    if (!near(map, name, n, ROW_ANGLE_DEG, ROW_DIST_PX, qs)) continue;
    const en = lineExtent(map, n, qs)!;
    if (along(eb, en, u).overlap > 0.3) {
      follow.add(n);                                      // side by side: one edge pair, keeps its gap
      for (const p of seamPartners(map, n)) if (!(alone && partners.includes(p)) && p !== name) follow.add(p);
    } else if (rowMode) {
      snap.push(n);                                       // end to end: same row
      for (const p of seamPartners(map, n)) if (!(alone && partners.includes(p)) && p !== name) follow.add(p);
    }
  }
  return { snap, follow: [...follow].filter((n) => !snap.includes(n)) };
}

/**
 * Join collinear sides into one shared line (for maps with one line per front side, e.g. the "best" maps), so a
 * row can be moved with one drag. Strict tolerances: only sides that are already the same line within 1 px / 1°.
 */
export function joinCollinear(
  map: MapSpec,
  angDeg = JOIN_ANGLE_DEG,
  distPx = JOIN_DIST_PX,
  gapPx = JOIN_GAP_PX,
): { map: MapSpec; removed: number; groups: string[][] } {
  const qs = quads(map);
  // T-029: the engine's plinth lines (PLn_t / _b / _l / _r) keep their names: never joined into another line
  const names = usedLines(map).filter((n) => seamPartners(map, n).length === 0 && !isPlinthRuleLine(n));
  const parent = new Map(names.map((n) => [n, n] as const));
  const find = (n: string): string => {
    let r = n;
    while (parent.get(r) !== r) r = parent.get(r)!;
    return r;
  };
  for (let i = 0; i < names.length; i++)
    for (let j = i + 1; j < names.length; j++) {
      const a = names[i]!, b = names[j]!;
      if (!near(map, a, b, angDeg, distPx, qs)) continue;
      const g = along(lineExtent(map, a, qs)!, lineExtent(map, b, qs)!, dir(map.lines[a]!)).gap;
      if (g <= gapPx) parent.set(find(a), find(b));
    }
  const groups = new Map<string, string[]>();
  for (const n of names) {
    const r = find(n);
    groups.set(r, [...(groups.get(r) ?? []), n]);
  }
  const lines = { ...map.lines };
  const rename = new Map<string, string>();
  const out: string[][] = [];
  for (const g of groups.values()) {
    if (g.length < 2) continue;
    g.sort();
    const keep = g[0]!;
    const pts: Pt[] = g.flatMap((n) => lineExtent(map, n, qs)!);
    lines[keep] = fitLine(pts, map.lines[keep]!);
    for (const n of g.slice(1)) { rename.set(n, keep); delete lines[n]; }
    out.push(g);
  }
  const fronts = map.fronts.map((f) => ({
    ...f,
    sides: f.sides.map((s) => rename.get(s) ?? s) as [string, string, string, string],
  }));
  const fixed = map.fixed_lines?.map((s) => rename.get(s) ?? s);
  return {
    map: { ...map, lines, fronts, ...(fixed ? { fixed_lines: [...new Set(fixed)] } : {}) },
    removed: rename.size,
    groups: out,
  };
}

/** Total-least-squares line through points, returned as the segment spanning them, oriented like `like`. */
export function fitLine(pts: Pt[], like: Line): Line {
  const n = pts.length;
  const m: Pt = [pts.reduce((s, p) => s + p[0], 0) / n, pts.reduce((s, p) => s + p[1], 0) / n];
  let sxx = 0, syy = 0, sxy = 0;
  for (const p of pts) {
    const d = sub(p, m);
    sxx += d[0] * d[0]; syy += d[1] * d[1]; sxy += d[0] * d[1];
  }
  const th = 0.5 * Math.atan2(2 * sxy, sxx - syy);
  let u: Pt = [Math.cos(th), Math.sin(th)];
  if (dot(u, dir(like)) < 0) u = mul(u, -1);
  const ts = pts.map((p) => dot(sub(p, m), u));
  return [add(m, mul(u, Math.min(...ts))), add(m, mul(u, Math.max(...ts)))].map(
    (p) => [round1(p[0]), round1(p[1])] as Pt,
  ) as Line;
}

export const round1 = (x: number): number => Math.round(x * 10) / 10 || 0;   // || 0: no -0 in saved maps

/** Point on line `to` at the same along-position and the same offset that p has relative to line `from`. */
export function carry(p: Pt, from: Line, to: Line): Pt {
  const uf = dir(from), ut = dir(to);
  const t = dot(sub(p, from[0]), uf);
  const o = dot(sub(p, from[0]), normal(from));
  // along-position measured from the foot of from[0] on `to`, so a pure shift carries points straight across
  const foot = add(to[0], mul(ut, dot(sub(from[0], to[0]), ut)));
  return add(add(foot, mul(ut, t)), mul(normal(to), o));
}

/**
 * With "move whole row" off, a press moves only the fronts at the pressed spot: a line shared by fronts that sit end
 * to end along it (one above the other) is split there, and the pressed fronts get their own copy. Fronts side by side
 * on the line (its two neighbours) are both at the spot, so they still move together. Seam lines are never split.
 */
type Detached = { map: MapSpec; name: string; from: string | null };

/**
 * Split the fronts pressed at p off a shared line. edgeOnly (I29): also split by side - when fronts on both sides of
 * the line use it, only the side of `prefer` (the selected front) or, without one, the side the finger is on moves.
 */
export function detachAt(map: MapSpec, name: string, p: Pt, tol: number, edgeOnly = false, prefer?: string | null): Detached {
  const l = map.lines[name];
  const same = { map, name, from: null };
  const seam = seamPartners(map, name).length > 0;
  if (!l || (seam && !edgeOnly)) return same;
  const qs = quads(map);
  const u = dir(l);
  const tp = dot(sub(p, l[0]), u);
  const users = map.fronts.flatMap((f) => f.sides.flatMap((s, i) => (s === name ? [{ f, i }] : [])));
  let at = new Set<string>();
  for (const { f, i } of users) {
    const q = qs.get(f.id);
    if (!q) continue;
    const ts = [q[i]!, q[(i + 1) % 4]!].map((c) => dot(sub(c, l[0]), u));
    if (tp >= Math.min(...ts) - tol && tp <= Math.max(...ts) + tol) at.add(f.id);
  }
  if (edgeOnly) {
    const side = sideOf(map, name, qs);
    const mine = prefer && side.has(prefer) ? side.get(prefer)! : Math.sign(dot(sub(p, l[0]), normal(l)));
    const signs = new Set([...at].map((id) => side.get(id)));
    if (signs.size > 1) at = mine ? new Set([...at].filter((id) => side.get(id) === mine)) : new Set();
  }
  return seam ? detachSeamEdge(map, name, at) : detachFronts(map, name, at);
}

/** Side (+1 / -1 along the line's normal) of every front that uses the line, by its centre. */
function sideOf(map: MapSpec, name: string, qs = quads(map)): Map<string, number> {
  const l = map.lines[name]!;
  const n = normal(l);
  const out = new Map<string, number>();
  for (const f of map.fronts) {
    const q = qs.get(f.id);
    if (!q || !f.sides.includes(name)) continue;
    const c: Pt = [q.reduce((a, v) => a + v[0], 0) / 4, q.reduce((a, v) => a + v[1], 0) / 4];
    out.set(f.id, Math.sign(dot(sub(c, l[0]), n)) || 1);
  }
  return out;
}

/**
 * One edge only on a seam edge (owner 12-12, own_075318: N1's bottom moved N6's too). The fronts `ids` get their own
 * copy of the edge; the fronts facing them across the seam get their own copy of the other edge, and the two copies
 * become a seam of their own (copy of the centre line). The rest of the seam is unchanged. When the fronts across also
 * face the fronts left behind, the copy is a plain line (no seam). A centre line or a non-seam line: no change.
 */
export function detachSeamEdge(map: MapSpec, name: string, ids: Set<string>): Detached {
  const same = { map, name, from: null };
  const s = (map.seams ?? []).find((x) => Object.values(x.edges).includes(name));
  const l = map.lines[name];
  if (!s || !l) return same;
  const key = Object.keys(s.edges).find((k) => s.edges[k] === name)!;
  const oKey = Object.keys(s.edges).find((k) => k !== key);
  const o = oKey ? s.edges[oKey] : undefined;
  const users = map.fronts.filter((f) => f.sides.includes(name)).map((f) => f.id);
  const at = new Set([...ids].filter((id) => users.includes(id)));
  if (!at.size || at.size === users.length) return same;
  const qs = quads(map);
  const u = dir(l);
  const span = (f: MapSpec['fronts'][number], line: string): [number, number] | null => {
    const i = f.sides.indexOf(line);
    const q = qs.get(f.id);
    if (i < 0 || !q) return null;
    const ts = [q[i]!, q[(i + 1) % 4]!].map((c) => dot(sub(c, l[0]), u));
    return [Math.min(...ts), Math.max(...ts)];
  };
  const spans = map.fronts.filter((f) => at.has(f.id)).map((f) => span(f, name)).filter((x): x is [number, number] => !!x);
  const oUsers = o ? map.fronts.filter((f) => f.sides.includes(o)) : [];
  const across = new Set(oUsers.filter((f) => {
    const sp = span(f, o!);
    return !!sp && spans.some(([a, b]) => Math.min(b, sp[1]) - Math.max(a, sp[0]) > 1);
  }).map((f) => f.id));
  const lines = { ...map.lines };
  const free = (base: string) => {
    let k = 1;
    while (`${base}.d${k}` in lines) k++;
    return `${base}.d${k}`;
  };
  const swap = (f: MapSpec['fronts'][number], from: string, to: string) =>
    ({ ...f, sides: f.sides.map((x) => (x === from ? to : x)) as [string, string, string, string] });
  const nn = free(name);
  lines[nn] = l;
  let fronts = map.fronts.map((f) => (at.has(f.id) ? swap(f, name, nn) : f));
  let seams = map.seams;
  if (o && oKey && across.size && across.size < oUsers.length && map.lines[o] && map.lines[s.line]) {
    const no = free(o);
    lines[no] = map.lines[o]!;
    const nc = free(s.line);
    lines[nc] = map.lines[s.line]!;
    fronts = fronts.map((f) => (across.has(f.id) ? swap(f, o, no) : f));
    seams = [...(map.seams ?? []), { ...s, line: nc, edges: { [key]: nn, [oKey]: no } }];
  }
  const fixed = map.fixed_lines;
  return {
    map: { ...map, lines, fronts, ...(seams ? { seams } : {}), ...(fixed?.includes(name) ? { fixed_lines: [...fixed, nn] } : {}) },
    name: nn,
    from: name,
  };
}

/** Give the fronts `ids` their own copy of a shared line (no change when none or all of its fronts are named). */
export function detachFronts(map: MapSpec, name: string, ids: Set<string>): Detached {
  const l = map.lines[name];
  const same = { map, name, from: null };
  if (!l || seamPartners(map, name).length) return same;
  const users = new Set(map.fronts.filter((f) => f.sides.includes(name)).map((f) => f.id));
  const at = new Set([...ids].filter((id) => users.has(id)));
  if (!at.size || at.size === users.size) return same;
  let k = 1;
  while (`${name}.d${k}` in map.lines) k++;
  const nn = `${name}.d${k}`;
  const fronts = map.fronts.map((f) =>
    at.has(f.id) ? { ...f, sides: f.sides.map((s) => (s === name ? nn : s)) as [string, string, string, string] } : f);
  const fixed = map.fixed_lines;
  return {
    map: { ...map, lines: { ...map.lines, [nn]: l }, fronts, ...(fixed?.includes(name) ? { fixed_lines: [...fixed, nn] } : {}) },
    name: nn,
    from: name,
  };
}
