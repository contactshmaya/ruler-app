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
            tall = (bot - top) / max(wid, 1e-6) > 2.6
            if hasU and not tall:
                ub = [u for kk, u in w['boxes'].items() if fmeta[kk].get('group') == 'U'
                      and min(b[2], u[2]) - max(b[0], u[0]) > 0.3 * wid]
                if ub and top - max(u[3] for u in ub) < 0.08 * (bot - top): tall = True
            c = 'T' if tall else 'B'
        w['cat'][k] = c


def _r3(v):
    """x rounded to 3 places, halves up (not Python's banker's rounding): the same as web/src/core/quoteFlow.ts
    `frontCodes` (shared cases in schema/rules.cases.json "codes"; ours, Vera T-009c)."""
    return math.floor(v * 1000 + 0.5) / 1000


def number(walls, fmeta):
    cnt = {}
    for w in walls:
        w['label'] = {}
        if not w['drawn']: continue
        for k in sorted(w['boxes'], key=lambda k: (_r3(w['boxes'][k][0]), w['boxes'][k][1])):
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
            if up and down and fmeta[who[(j0 - 1, i0)]].get('group') != 'U' and fmeta[who[(j1 + 1, i0)]].get('group') != 'U':
                name = 'oven'
            elif left and right:
                touches_floor = j1 == ny - 1
                if touches_floor and (r[3] - r[1]) > 1.3 * (r[2] - r[0]): name = 'fridge'
                elif touches_floor: name = 'open'
            if name: holes.append(dict(box=r, name=name))
    return holes


def counts(w, fmeta):
    d = dict(door=0, drawer=0, panel=0, tambour=0)
    for k in w['boxes']:
        fm = fmeta[k]; kind = fm.get('kind', 'door')
        if kind == 'panel' or fm.get('type') == 'appliance': d['panel'] += 1
        elif kind == 'drawer': d['drawer'] += 1
        elif kind == 'tambour': d['tambour'] = d.get('tambour', 0)
        else: d['door'] += 1
    d['tambour'] = sum(1 for k in w['boxes'] if fmeta[k].get('kind') == 'tambour')
    d['total'] = d['door'] + d['drawer'] + d['panel'] + d['tambour']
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
    """Countertop and plinth line – only when there is a normal row of base cabinets."""
    base = {k: b for k, b in w['boxes'].items() if w['cat'][k] in ('B', 'P') and fmeta[k].get('group') != 'U'}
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
    x0 = min(b[0] for b in base.values()); x1 = max(b[2] for b in base.values())
    for h in w.get('holes', []):
        if h['name'] == 'open' and abs(h['box'][1] - top) < 0.15 * hb:
            x0 = min(x0, h['box'][0]); x1 = max(x1, h['box'][2])
    allbot = max(b[3] for b in w['boxes'].values())
    return dict(ct_y=top, ct_x0=x0, ct_x1=x1, ct_t=0.055 * hb, floor_y=allbot + 0.14 * hb, hb=hb)


# ---------- ours: JSON for the API ----------
def _num(v, nd=4):
    return None if v is None else round(float(v), nd)


def infer_groups(boxes: dict, fmeta: dict) -> dict:
    """Owner's eye F19 (CTO): a map without row groups gets them inferred, so its upper row is W (wall), not T (tall).
    Upper = entirely above the top of the floor-standing parts (by the photo's boxes, y down). Same rule as
    web/src/core/openings.ts `inferUpper` (shared cases "codes"). → fmeta copies with group "U" / "B"."""
    if not boxes:
        return fmeta
    floor = max(b[3] for b in boxes.values())
    standing = sorted(b[1] for b in boxes.values() if floor - b[3] <= 0.1 * max(b[3] - b[1], 1))
    n = len(standing)                                   # the median top: a tall unit standing on the floor is no row
    top = standing[n // 2] if n % 2 else (standing[n // 2 - 1] + standing[n // 2]) / 2
    out = {}
    for k, f in fmeta.items():
        b = boxes.get(k)
        up = b is not None and b[3] < top - 0.02 * max(b[3] - b[1], 1)
        out[k] = {**f, "group": "U" if up else "B"}
    return out


def analyse_map(map_doc: dict, width: int, height: int) -> dict:
    """`analyse` on a saved map (only fronts with 4 sides). Raises ElevationError when it can't be drawn. A map
    without row groups gets them inferred first (F19)."""
    fronts = [f for f in map_doc.get("fronts", []) if len(f.get("sides", [])) >= 4]
    m = {"lines": map_doc.get("lines", {}), "fronts": fronts}
    q = front_quads(m)
    if len(q) < 2:
        raise ElevationError("TOO_FEW_FRONTS")
    if not any("group" in f for f in fronts):
        boxes = {k: [float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 0].max()), float(v[:, 1].max())] for k, v in q.items()}
        g = infer_groups(boxes, {f["id"]: f for f in fronts})
        m = {"lines": m["lines"], "fronts": [g[f["id"]] for f in fronts]}
    try:
        return analyse(m, (height, width))
    except (ValueError, ZeroDivisionError, np.linalg.LinAlgError, KeyError, IndexError) as e:
        raise ElevationError(type(e).__name__) from e


def elevation_json(map_doc: dict, width: int, height: int) -> dict:
    """Elevation without measurements for one photo's map. Raises ElevationError when it can't be drawn."""
    a = analyse_map(map_doc, width, height)
    walls = []
    for w in a["walls"]:
        base = w.get("base")
        walls.append({
            "drawn": bool(w["drawn"]), "view_deg": _num(w["view"], 1),
            "fronts": [{"id": k, "label": w["label"].get(k), "category": w["cat"][k],
                        "box": [_num(v) for v in w["boxes"][k]]} for k in sorted(w["boxes"])],
            "holes": [{"name": h["name"], "box": [_num(v) for v in h["box"]]} for h in w["holes"]],
            "base": None if base is None else {k: _num(v) for k, v in base.items()},
            "counts": w["counts"], "units": {"low": int(w["units"][0]), "high": int(w["units"][1])},
        })
    return {"measurements": False, "to_scale": False, "walls": walls,
            "seconds": round(float(a["seconds"]), 3)}
