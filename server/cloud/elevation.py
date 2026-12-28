"""Elevation without measurements (D-91): Yuval's שרטוט-2 analysis on a map → numbered straight elevation per wall.

The analysis functions below are copied from Yuval's `שרטוט-2/code/draw.py` (see vendor/yuval/SOURCES.md); the
geometry is his `vendor/yuval/elev.py`, unchanged. Only JSON comes out: boxes are relative (not mm, not to scale).
The PDF / drawing part of draw.py is in `elevation_pdf.py` (T-012).
"""
import math
import time

import numpy as np

from vendor.yuval.elev import cut_sides, estimate_focal, front_quads, rectify_wall, snap, split_walls, vertical_vp

MAX_VIEW_DEG = 55      # a wall seen at a sharper angle is not drawn (needs one more photo) – Yuval's value


class ElevationError(ValueError):
    pass


# ---------- copied from draw.py (maths unchanged) ----------
def analyse(m, img_shape):
    Hh, W = img_shape[:2]
    t0 = time.time()
    q = front_quads(m); cut = cut_sides(m, W, Hh)
    walls = split_walls(q, W, Hh, cut=cut)
    vv = vertical_vp(q, W, Hh)
    f, est = estimate_focal(walls, vv, W, Hh)
    fmeta = {x['id']: x for x in m['fronts']}
    out = []
    for wi, w in enumerate(walls):
        boxes, sk, skmax, view = rectify_wall(q, w, vv, f, W, Hh)
        boxes = snap(boxes)
        out.append(dict(fronts=sorted(w['fronts']), boxes=boxes, skew=sk, skew_max=skmax, view=view,
                        drawn=(view <= MAX_VIEW_DEG and len(w['fronts']) >= 2)))
    drawn = [w for w in out if w['drawn']]

    def ref_h(w):
        hu = [b[3] - b[1] for k, b in w['boxes'].items() if fmeta[k].get('group') == 'U']
        if hu: return 'U', float(np.median(hu))
        hb = [b[3] - b[1] for k, b in w['boxes'].items()]
        return 'B', float(np.median(hb))
    if len(drawn) > 1:
        kind0, h0 = ref_h(drawn[0])
        for w in drawn[1:]:
            kind, h = ref_h(w)
            s = h0 / h if kind == kind0 else 1.0
            for k in w['boxes']: w['boxes'][k] = [v * s for v in w['boxes'][k]]
    for w in out:
        classify(w, fmeta)
        w['holes'] = find_holes(w, fmeta)
        w['base'] = base_info(w, fmeta)
        w['counts'] = counts(w, fmeta); w['units'] = units(w, fmeta)
    number(out, fmeta)
    return dict(walls=out, f=f, f_est=est, quads=q, cut=cut, seconds=time.time() - t0)


def classify(w, fmeta):
    B = {k: b for k, b in w['boxes'].items() if fmeta[k].get('group') != 'U'}
    hasU = any(fmeta[k].get('group') == 'U' for k in w['boxes'])
    w['cat'] = {}
    for k, b in w['boxes'].items():
        fm = fmeta[k]; kind = fm.get('kind', 'door'); typ = fm.get('type', 'front')
        if typ == 'glass' or kind == 'glass': c = 'G'
        elif kind == 'panel' or typ == 'appliance': c = 'P'
        elif fm.get('group') == 'U': c = 'W'
        else:
            wid = b[2] - b[0]
            col = [bb for kk, bb in B.items() if min(b[2], bb[2]) - max(b[0], bb[0]) > 0.6 * min(wid, bb[2] - bb[0])]
            col = col or [b]
            top = min(bb[1] for bb in col); bot = max(bb[3] for bb in col)
            if hasU:
                # ours (Vera T-009c): with a wall row, T only for a full-height part – its column rises into the wall
                # row (above the wall fronts' middle bottom) or meets the wall front over it; a narrow base pull-out
                # is no tall unit. Without a wall row Yuval's ratio rule stays.
                ubs = sorted(u[3] for kk, u in w['boxes'].items() if fmeta[kk].get('group') == 'U')
                tall = top < ubs[len(ubs) // 2]
                ub = [u for kk, u in w['boxes'].items() if fmeta[kk].get('group') == 'U'
                      and min(b[2], u[2]) - max(b[0], u[0]) > 0.3 * wid]
                if ub and top - max(u[3] for u in ub) < 0.08 * (bot - top): tall = True
            else:
                tall = (bot - top) / max(wid, 1e-6) > 2.6
            c = 'T' if tall else 'B'
        w['cat'][k] = c


def _r3(v):
    """x rounded to 3 places, halves up (not Python's banker's rounding): the same as web/src/core/quoteFlow.ts
    `frontCodes` (shared cases in schema/rules.cases.json "codes"; ours, Vera T-009c)."""
    return math.floor(v * 1000 + 0.5) / 1000


def _plinth(fm):
    return fm.get('kind') == 'plinth' or fm.get('type') == 'plinth'


def number(walls, fmeta):
    """Row codes (W1, B2 …), numbered per letter left to right across the walls. Ours (T-137, CTO go): a plinth takes
    no code ('') and never pushes the base fronts' numbers; the code is the row only, a front's name is its kitchen
    number (the app's twin: web/src/core/quoteFlow.ts frontCodes, shared cases in schema/rules.cases.json)."""
    cnt = {}
    for w in walls:
        w['label'] = {}
        if not w['drawn']: continue
        for k in sorted(w['boxes'], key=lambda k: (_r3(w['boxes'][k][0]), w['boxes'][k][1])):
            if _plinth(fmeta.get(k, {})):
                w['label'][k] = ''
                continue
            c = w['cat'][k]; cnt[c] = cnt.get(c, 0) + 1
            w['label'][k] = f'{c}{cnt[c]}'


def find_holes(w, fmeta):
    bx = w['boxes']
    xs = sorted(set(round(v, 4) for b in bx.values() for v in (b[0], b[2])))
    ys = sorted(set(round(v, 4) for b in bx.values() for v in (b[1], b[3])))
    nx, ny = len(xs) - 1, len(ys) - 1
    if nx < 1 or ny < 1: return []
    cov = np.zeros((ny, nx), bool); who = {}
    for j in range(ny):
        for i in range(nx):
            cx, cy = (xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2
            for k, b in bx.items():
                e = 0.015
                if b[0] - e < cx < b[2] + e and b[1] - e < cy < b[3] + e: cov[j, i] = True; who[(j, i)] = k; break
    seen = np.zeros_like(cov); holes = []
    minw = 0.25 * np.median([b[2] - b[0] for b in bx.values()])
    for j in range(ny):
        for i in range(nx):
            if cov[j, i] or seen[j, i]: continue
            st = [(j, i)]; comp = []; seen[j, i] = True
            while st:
                a, c = st.pop(); comp.append((a, c))
                for da, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    aa, cc = a + da, c + dc
                    if 0 <= aa < ny and 0 <= cc < nx and not cov[aa, cc] and not seen[aa, cc]:
                        seen[aa, cc] = True; st.append((aa, cc))
            js = [p[0] for p in comp]; is_ = [p[1] for p in comp]
            j0, j1, i0, i1 = min(js), max(js), min(is_), max(is_)
            if len(comp) != (j1 - j0 + 1) * (i1 - i0 + 1): continue
            left = i0 > 0 and all(cov[jj, i0 - 1] for jj in range(j0, j1 + 1))
            right = i1 < nx - 1 and all(cov[jj, i1 + 1] for jj in range(j0, j1 + 1))
            up = j0 > 0 and all(cov[j0 - 1, ii] for ii in range(i0, i1 + 1))
            down = j1 < ny - 1 and all(cov[j1 + 1, ii] for ii in range(i0, i1 + 1))
            r = [xs[i0], ys[j0], xs[i1 + 1], ys[j1 + 1]]
            if r[2] - r[0] < minw or r[3] - r[1] < 0.03: continue
            name = None
            # ours (owner's eye T-009c): an oven sits inside a run, a front beside it – a gap as wide as the run
            # between two rows is the backsplash, never an oven
            if up and down and (left or right) and fmeta[who[(j0 - 1, i0)]].get('group') != 'U' and fmeta[who[(j1 + 1, i0)]].get('group') != 'U':
                name = 'oven'
            elif left and right:
                touches_floor = j1 == ny - 1
                if touches_floor and (r[3] - r[1]) > 1.3 * (r[2] - r[0]): name = 'fridge'
                elif touches_floor: name = 'open'
            if name: holes.append(dict(box=r, name=name))
    return holes


def counts(w, fmeta):
    """Ours (T-137 owner's eye): a plinth is counted as a plinth, never as a door (the sheet read "7 doors" for 6 doors
    and a toe kick). `plinth` is in the result only when the wall has one (a wall without keeps its counts as before)."""
    d = dict(door=0, drawer=0, panel=0, tambour=0)
    pl = 0
    for k in w['boxes']:
        fm = fmeta[k]; kind = fm.get('kind', 'door')
        if _plinth(fm): pl += 1
        elif kind == 'panel' or fm.get('type') == 'appliance': d['panel'] += 1
        elif kind == 'drawer': d['drawer'] += 1
        elif kind == 'tambour': d['tambour'] = d.get('tambour', 0)
        else: d['door'] += 1
    d['tambour'] = sum(1 for k in w['boxes'] if fmeta[k].get('kind') == 'tambour')
    if pl:
        d['plinth'] = pl
    d['total'] = d['door'] + d['drawer'] + d['panel'] + d['tambour'] + pl
    return d


def units(w, fmeta):
    """Cabinet count estimate (low, high): columns of fronts; two equal adjacent doors may be one cabinet."""
    lo = hi = 0
    for upper in (True, False):
        ks = [k for k in w['boxes'] if (fmeta[k].get('group') == 'U') == upper and w['cat'][k] != 'P']
        if not ks: continue
        par = {k: k for k in ks}

        def fnd(k):
            while par[k] != k: k = par[k]
            return k
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                A, B = w['boxes'][a], w['boxes'][b]
                ov = min(A[2], B[2]) - max(A[0], B[0])
                if ov > 0.5 * min(A[2] - A[0], B[2] - B[0]): par[fnd(a)] = fnd(b)
        cols = {}
        for k in ks: cols.setdefault(fnd(k), []).append(k)
        cl = sorted(cols.values(), key=lambda c: min(w['boxes'][k][0] for k in c))
        hi += len(cl); merged = 0; i = 0
        while i < len(cl) - 1:
            a, b = cl[i], cl[i + 1]
            if len(a) == 1 and len(b) == 1 and fmeta[a[0]].get('kind', 'door') == 'door' and fmeta[b[0]].get('kind', 'door') == 'door':
                A, B = w['boxes'][a[0]], w['boxes'][b[0]]
                wa, wb = A[2] - A[0], B[2] - B[0]
                if abs(A[1] - B[1]) < 0.01 and abs(A[3] - B[3]) < 0.01 and min(wa, wb) / max(max(wa, wb), 1e-9) > 0.85 and abs(A[2] - B[0]) < 0.01:
                    merged += 1; i += 2; continue
            i += 1
        lo += len(cl) - merged
    return lo, hi


def base_info(w, fmeta):
    """Countertop and plinth line – only when there is a normal row of base cabinets.

    Ours (T-040, owner's kitchen v27): a mapped plinth is no part under the countertop – Yuval's rule counted it, so the
    countertop ran over the plinth's whole width and the floor went one more toe-kick band under the plinth. And the
    countertop is not one level for the whole wall: a lowered cooktop section with higher parts beside it gave one
    line at the low level, drawn across the higher door, which then rose above the countertop ("B2 above the
    countertop"). `counters` has one piece per level, each over the base parts whose column top is at that level;
    `ct_*` = the widest piece."""
    plinth = {k for k in w['boxes'] if fmeta[k].get('kind') == 'plinth'}
    base = {k: b for k, b in w['boxes'].items()
            if w['cat'][k] in ('B', 'P') and fmeta[k].get('group') != 'U' and k not in plinth}
    if not base:
        low = [b for k, b in w['boxes'].items() if fmeta[k].get('group') != 'U']
        if not low: return None
        allbot = max(b[3] for b in low)
        mw = float(np.median([b[2] - b[0] for b in low if abs(b[3] - allbot) < 0.02]))
        return dict(ct_y=None, ct_x0=None, ct_x1=None, ct_t=0, floor_y=allbot + 0.16 * mw, hb=0)
    tops = [b[1] for b in base.values()]; bots = [b[3] for b in base.values()]
    top = float(np.percentile(tops, 20)); bot = float(np.max(bots))
    hb = bot - top
    if hb <= 0: return None
    pieces = counter_pieces(base, hb)
    for h in w.get('holes', []):
        if h['name'] == 'open':
            for p in pieces:
                if abs(h['box'][1] - p['y']) < 0.15 * hb:
                    p['x0'] = min(p['x0'], h['box'][0]); p['x1'] = max(p['x1'], h['box'][2])
    main = max(pieces, key=lambda p: (p['x1'] - p['x0'], -p['x0']))     # the widest piece (T-040 follow-up)
    allbot = max(b[3] for b in w['boxes'].values())
    # a mapped plinth at the bottom already is the toe kick: the floor is its bottom, not one more band under it
    floor_y = allbot if any(abs(w['boxes'][k][3] - allbot) < 0.01 for k in plinth) else allbot + 0.14 * hb
    w['counters'] = [dict(x0=p['x0'], x1=p['x1'], y=p['y'], t=0.055 * hb) for p in pieces]
    return dict(ct_y=main['y'], ct_x0=main['x0'], ct_x1=main['x1'], ct_t=0.055 * hb, floor_y=floor_y, hb=hb)


def counter_pieces(base, hb, tol=0.15):
    """Ours (T-040): countertop pieces, left to right. A base part's level is its column's top (the highest base part
    over the same width, as classify's column); neighbours whose levels differ by less than tol × the base height
    share one piece (gaps between them included, as before), a step starts a new one. A piece's level is its highest
    column top. One level → one piece from the first base part to the last, as Yuval's single countertop (its level
    the row's top instead of the 20th percentile of all tops: equal when the tops line up)."""
    def col_top(b):
        wid = b[2] - b[0]
        return min(bb[1] for bb in base.values() if min(b[2], bb[2]) - max(b[0], bb[0]) > 0.6 * min(wid, bb[2] - bb[0]))
    out = []
    for b in sorted(base.values(), key=lambda b: (b[0], b[2])):
        y = col_top(b)
        if out and abs(y - out[-1]['y']) < tol * hb:
            out[-1]['x1'] = max(out[-1]['x1'], b[2])
            out[-1]['ys'].append(y)
        else:
            out.append(dict(x0=b[0], x1=b[2], y=y, ys=[y]))
    for p in out:
        # the level of a piece: its highest column top (the slab sits on the highest part under it). T-040 follow-up:
        # not the wall's 20th-percentile top – with higher parts on both sides that percentile falls between the two
        # levels, and the side piece was drawn below its door's top.
        p['y'] = min(p.pop('ys'))
    return out


# ---------- ours: JSON for the API ----------
def _num(v, nd=4):
    return None if v is None else round(float(v), nd)


def _runs(boxes, keys, tol):
    """Vertical runs of boxes (y down): [top, bottom, keys], boxes joined when they overlap or touch within tol."""
    out = []
    for k in sorted(keys, key=lambda k: (boxes[k][1], boxes[k][3])):
        b = boxes[k]
        if out and b[1] <= out[-1][1] + tol:
            out[-1][1] = max(out[-1][1], b[3]); out[-1][2].append(k)
        else:
            out.append([b[1], b[3], [k]])
    return out


def infer_groups(boxes: dict, fmeta: dict, override: str | None = None) -> dict:
    """Owner's eye F19 (CTO) + Vera's edge cases (T-009c): row groups for a map that has none, by the photo's boxes
    (y down). Same rule as web/src/core/openings.ts `inferUpper`; shared cases schema/rules.cases.json "codes".
    1. Tall parts: the tallest fronts are taken out one by one until an empty band shows (the backsplash); those
       that span it are tall (group B; classify makes them T only when they rise into the wall row).
    2. The rest falls into vertical runs. The lowest run is base, unless it has no floor sign (a drawer, a plinth
       under it, a tall part standing level with it) and the floor lies well below it or it is the only run.
    3. Going up, a run is base while it has a floor sign or sits close over the run below (a back run seen over an
       island); the first one over a clear gap is the wall row, and so is all above it.
    A photo of one row with no floor sign reads as W (Vera's case c: the photo of the upper row alone).
    `override` (the map's row_override, T-009d) sets the type of that guessed row only.
    → fmeta copies with group "U" / "B"."""
    if not boxes:
        return fmeta
    up, _ = infer_rows(boxes, fmeta, override)
    return {k: {**f, "group": "U" if k in up else "B"} for k, f in fmeta.items()}


def infer_rows(boxes: dict, fmeta: dict, override: str | None = None) -> tuple[set, set]:
    """`infer_groups`' rule → (wall-row keys, guessed keys). Guessed (T-009d, CTO): the only run, with no floor sign
    (no drawer, no plinth under it, no tall part level with it) and no tall part reaching well below it – its type is
    a guess (read as W). `override` "W" / "B" sets that guessed row's type; a row with a cue never changes. Same as
    web/src/core/openings.ts `inferRows`; shared cases schema/rules.cases.json "codes" (`guessed`, `row_override`)."""
    kind = lambda k: fmeta.get(k, {}).get("kind", "door")
    h = lambda k: boxes[k][3] - boxes[k][1]
    plinths = [k for k in boxes if kind(k) == "plinth"]
    fr = [k for k in boxes if kind(k) != "plinth"]
    up: set = set()
    guessed: set = set()
    if fr:
        hs = sorted(h(k) for k in fr)
        med = hs[len(hs) // 2] if len(hs) % 2 else (hs[len(hs) // 2 - 1] + hs[len(hs) // 2]) / 2
        tol, y0, y1 = 0.05 * med, min(boxes[k][1] for k in fr), max(boxes[k][3] for k in fr)

        def gaps(keys):
            g, at = [], y0
            for t, b, _ in _runs(boxes, keys, tol):
                if t - at > 0.15 * med: g.append((at, t))
                at = max(at, b)
            if y1 - at > 0.15 * med: g.append((at, y1))
            return g
        rest, cand = list(fr), sorted((k for k in fr if h(k) > 1.5 * hs[0]), key=lambda k: (-h(k), k))
        g = gaps(rest)
        while not g and cand and len(rest) > 1:
            rest.remove(cand.pop(0))
            g = gaps(rest)
        tall = {k for k in fr if k not in rest and any(boxes[k][1] <= a + tol and boxes[k][3] >= b - tol for a, b in g)} if g else set()
        runs = _runs(boxes, [k for k in fr if k not in tall], tol)
        floor = max(boxes[k][3] for k in boxes)

        def floor_sign(r):
            t, b, keys = r
            if any(kind(k) == "drawer" for k in keys):
                return True
            if any(abs(boxes[p][1] - b) < 0.3 * med and any(min(boxes[p][2], boxes[k][2]) - max(boxes[p][0], boxes[k][0]) > 0 for k in keys)
                   for p in plinths):
                return True
            return any(abs(boxes[k][3] - b) < 0.25 * (b - t) for k in tall)
        wall = False
        for i in range(len(runs) - 1, -1, -1):                    # bottom up
            t, b, keys = runs[i]
            if i == len(runs) - 1:
                wall = not floor_sign(runs[i]) and (len(runs) == 1 or floor - b > 0.5 * (b - t))
            elif not wall:
                below = runs[i + 1]
                wall = not floor_sign(runs[i]) and below[0] - b > 0.35 * (below[1] - below[0])
            if wall:
                up.update(keys)
        if len(runs) == 1:
            t, b, keys = runs[0]
            if not floor_sign(runs[0]) and not floor - b > 0.5 * (b - t):
                guessed.update(keys)
                if override == "B":
                    up.difference_update(keys)
                elif override == "W":
                    up.update(keys)
    return up, guessed


def row_override(map_doc: dict) -> str | None:
    """The map's row_override (T-009d) when it is "W" or "B", else None."""
    v = map_doc.get("row_override")
    return v if v in ("W", "B") else None


def analyse_map(map_doc: dict, width: int, height: int) -> dict:
    """`analyse` on a saved map (only fronts with 4 sides). Raises ElevationError when it can't be drawn. A map
    without row groups gets them inferred first (F19); a row guessed with no floor cue takes the map's row_override
    (T-009d), so the drawing, PDF codes and legend follow it."""
    # T-149: a wall cabinet's underside strip is no cabinet of the elevation (it would take a W code and push the
    # doors' numbers); its cover is a quote line of its own
    fronts = [f for f in map_doc.get("fronts", []) if len(f.get("sides", [])) >= 4 and f.get("type") != "underside"]
    m = {"lines": map_doc.get("lines", {}), "fronts": fronts}
    q = front_quads(m)
    if len(q) < 2:
        raise ElevationError("TOO_FEW_FRONTS")
    if not any("group" in f for f in fronts):
        boxes = {k: [float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 0].max()), float(v[:, 1].max())] for k, v in q.items()}
        g = infer_groups(boxes, {f["id"]: f for f in fronts}, row_override(map_doc))
        m = {"lines": m["lines"], "fronts": [g[f["id"]] for f in fronts]}
    try:
        return analyse(m, (height, width))
    except (ValueError, ZeroDivisionError, np.linalg.LinAlgError, KeyError, IndexError) as e:
        raise ElevationError(type(e).__name__) from e


def elevation_json(map_doc: dict, width: int, height: int, numbers: dict[str, int] | None = None) -> dict:
    """Elevation without measurements for one photo's map. Raises ElevationError when it can't be drawn.
    `numbers` (T-042 P1b): the job's kitchen-wide front numbers for this photo (front id → number); each front then
    carries its `gid` (null without a kitchen)."""
    a = analyse_map(map_doc, width, height)
    walls = []
    for w in a["walls"]:
        base = w.get("base")
        walls.append({
            "drawn": bool(w["drawn"]), "view_deg": _num(w["view"], 1),
            "fronts": [{"id": k, "label": w["label"].get(k), "category": w["cat"][k], "gid": (numbers or {}).get(k),
                        "box": [_num(v) for v in w["boxes"][k]]} for k in sorted(w["boxes"])],
            "holes": [{"name": h["name"], "box": [_num(v) for v in h["box"]]} for h in w["holes"]],
            "base": None if base is None else {k: _num(v) for k, v in base.items()},
            "counters": [{k: _num(v) for k, v in c.items()} for c in w.get("counters", [])] if base else [],
            "counts": w["counts"], "units": {"low": int(w["units"][0]), "high": int(w["units"][1])},
        })
    return {"measurements": False, "to_scale": False, "walls": walls,
            "seconds": round(float(a["seconds"]), 3)}
