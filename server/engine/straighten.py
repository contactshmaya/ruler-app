__version__ = "T10b"
"""Step 2 of the preview, "Align fronts" (D-176 / D-177; engine name: straighten). Pure numpy / OpenCV, no network.

Public call for the app:
    image, qa = straighten(photo, spec, asis_render, pack)
photo = BGR array or a file path; spec = the finished map; asis_render = the step-1 image (None: rendered here with
`target_hex`); pack = merged rule-pack (pack["straighten"] holds the keys). The image is the straightened view, or the
step-1 image unchanged when a guard or a hard QA check says no (qa["shown"] is False and qa["reason"] says why).

Pipeline (plan: output/T10_straighten_plan_20261219/PLAN.md, ported from experiments/straighten/):
  1. guards: checked map only (D-177), lens (0.5x skipped), weak vertical VP (< min_vert_lines lines) = no straighten;
  2. per wall (facet): vertical VP + the wall's horizontal VP from the map's own lines; walls with a near horizontal VP
     (steep side runs) are skipped (their fronts stay as is);
  3. affine rectification of the wall; each painted front -> axis-aligned box; rows share top / bottom lines, columns are
     centred and equalised only within 5 %, gap = the photo's own median gap (a shared seam line stays 0);
  4. per-front guards: corner move > max_move_pt (S4) or occluder share > occluder_max_share -> front stays as is;
  5. each front's step-1 pixels are warped old quad -> new quad; old outlines not covered are filled with fill B
     (body colour between fronts, slivers next to the outside continued from the outside by inpainting);
  6. occluders go back on top (original pixels); QA S1-S4, S6 hard; S5, S7 flags.
Glass and other unpainted parts (engine.masks.paints, pack rule "opt_in") do not move and are never filled.
T10b: a moved front's own unpainted rim (step-1 snap + shrink) is painted with the front's nearest painted colour within
`rim_fill_pt` of its new outline (owner: no white edge at the sides of a moved front); `min_move_pt` > 0 leaves fronts
whose largest corner move is below it as they are (owner question on own_075418: move only clearly sagging fronts).
"""
import copy

import cv2
import numpy as np

from . import vp_correct as vc
from .masks import build_mask, opt_in_types, paints
from .masks import poly_mask as step1_poly_mask
from .renderer import render, to_lab

MOVABLE_KINDS = ("door", "drawer")
DEFAULTS = {
    "row_tol": 0.05, "centre_tol": 0.05, "equal_tol": 0.05, "col_overlap": 0.6,
    "max_move_pt": 14.0, "max_fill_share": 0.08, "extend_px": 6, "occluder_max_share": 0.25,
    "steep_vp_widths": 1.5, "min_vert_lines": 3, "min_focal_35mm": 20.0, "require_checked": True,
    "view_long_pt": 1366.0, "aa": True, "col_gap_share": 0.15, "off_wall_share": 0.10,
    "rim_fill_pt": 4.0, "min_move_pt": 0.0,
}


def nearest_fill(img, known, hole):
    """Each `hole` pixel takes the colour of the nearest `known` pixel (crop to the hole's box). Returns a copy."""
    out = img.copy()
    if not hole.any() or not known.any():
        return out
    H, W = hole.shape
    ys, xs = np.nonzero(hole)
    m = 12
    y0, y1, x0, x1 = max(0, ys.min() - m), min(H, ys.max() + m + 1), max(0, xs.min() - m), min(W, xs.max() + m + 1)
    k = known[y0:y1, x0:x1]
    if not k.any():
        k = known
        y0, y1, x0, x1 = 0, H, 0, W
    _, lab = cv2.distanceTransformWithLabels((~k).astype(np.uint8), cv2.DIST_L2, 3, labelType=cv2.DIST_LABEL_PIXEL)
    ky, kx = np.nonzero(k)
    h = hole[y0:y1, x0:x1]
    idx = lab[h] - 1
    sub = out[y0:y1, x0:x1]
    sub[h] = img[y0:y1, x0:x1][ky[idx], kx[idx]]
    return out


# ------------------------------------------------------------------ geometry helpers
def _X(a, b):
    da, db = a[1] - a[0], b[1] - b[0]
    den = da[0] * db[1] - da[1] * db[0]
    if abs(den) < 1e-9:
        return None
    d = b[0] - a[0]
    return a[0] + da * ((d[0] * db[1] - d[1] * db[0]) / den)


def quad(spec, f):
    """tl, tr, br, bl from sides [top, right, bottom, left]."""
    t, r, b, l = (np.asarray(spec["lines"][s], float) for s in f["sides"])
    c = [_X(t, l), _X(t, r), _X(r, b), _X(b, l)]
    return None if any(p is None for p in c) else np.array(c)


def poly_alpha(shape, q, aa=True):
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(q) * 16).astype(np.int32)], 255,
                 lineType=cv2.LINE_AA if aa else cv2.LINE_8, shift=4)
    return m.astype(np.float32) / 255.0


def poly_mask(shape, q):
    return poly_alpha(shape, q, aa=False) > 0.5


def old_mask(shape, q):
    """A front's old outline: this module's raster OR step 1's raster (engine.masks.poly_mask, 1/4 px), so that every
    step-1 painted pixel lies inside it (T10 fix: own_075318 had 40 px of step-1 paint on the 1/4-px raster only)."""
    return poly_mask(shape, q) | step1_poly_mask(shape, q)


def app(Hm, pts):
    p = np.column_stack([pts, np.ones(len(pts))]) @ Hm.T
    return p[:, :2] / p[:, 2:3]


def _to_px(v, c, s):
    return np.array([s * v[0] + c[0] * v[2], s * v[1] + c[1] * v[2], v[2]])


def vanishing(spec, W, H, types):
    """Vertical VP + one horizontal VP per wall (homogeneous px); facet_of(front); info incl. vertical lines used."""
    cfg = dict(vc.DEFAULTS)
    cfg["painted_types"] = tuple(types)
    cls, fronts = vc.classify(spec, W, H, cfg)
    c, s = np.array([W / 2, H / 2]), float(max(W, H))
    UL = {n: vc.unit_line(*spec["lines"][n], c, s) for n in cls if cls[n] in ("vert", "hor")}
    rng = np.random.default_rng(0)
    vert = sorted(n for n in cls if cls[n] == "vert")
    hor = sorted(n for n in cls if cls[n] == "hor")
    found, _ = vc.multi_vp([UL[n] for n in vert], rng, cfg["tol_px"]) if len(vert) >= 3 else ([], 0)
    if found:
        vv, idx = max(found, key=lambda t: len(t[1]))
        vv = vc.fit_vp([UL[vert[i]] for i in idx]) if len(idx) >= 2 else vv
        n_vert = len(idx)
    elif len(vert) >= 2:
        vv, n_vert = vc.fit_vp([UL[n] for n in vert]), len(vert)
    else:
        vv, n_vert = np.array([0.0, 1.0, 0.0]), 0
    vps, member, _, _ = vc._facets(hor, UL, fronts, rng, cfg) if len(hor) >= 3 else ([], {}, [], [])
    if not vps and len(hor) >= 2:
        vps, member = [vc.fit_vp([UL[n] for n in hor])], {n: 0 for n in hor}
    if not vps:
        vps, member = [np.array([1.0, 0.0, 0.0])], {}

    def facet_of(f):
        votes = [member.get(f["sides"][i]) for i in (0, 2)]
        votes = [v for v in votes if v is not None]
        if votes:
            return max(set(votes), key=votes.count)
        best, br = 0, np.inf
        for j, v in enumerate(vps):
            r = sum(vc.residual_px([vc.unit_line(*spec["lines"][f["sides"][i]], c, s)], v)[0] for i in (0, 2))
            if r < br:
                best, br = j, r
        return best
    info = {"vert_lines": len(vert), "vert_in_vp": int(n_vert), "hor_lines": len(hor), "walls": len(vps)}
    return _to_px(vv, c, s), [_to_px(v, c, s) for v in vps], facet_of, info


def rectifier(vh, vv, centre):
    """Homography sending the wall's horizontal VP to x-infinity and the vertical VP to y-infinity, scaled so one
    rectified unit ~ one photo px along both axes at `centre`."""
    l = np.cross(vh, vv)
    l = l / (l @ np.array([centre[0], centre[1], 1.0]))
    P = np.array([[1, 0, 0], [0, 1, 0], l], float)
    dh, dv = (P @ vh)[:2], (P @ vv)[:2]
    dh = dh if dh[0] >= 0 else -dh
    dv = dv if dv[1] >= 0 else -dv
    A = np.eye(3)
    if np.linalg.norm(dh) > 1e-12 and np.linalg.norm(dv) > 1e-12:
        A[:2, :2] = np.linalg.inv(np.column_stack([dh / np.linalg.norm(dh), dv / np.linalg.norm(dv)]))
    Hm = A @ P
    Hi = np.linalg.inv(Hm)
    pc = app(Hm, centre[None])[0]
    sx = np.linalg.norm(app(Hi, (pc + [1, 0])[None])[0] - centre)
    sy = np.linalg.norm(app(Hi, (pc + [0, 1])[None])[0] - centre)
    Hm = np.diag([sx, sy, 1.0]) @ Hm
    pc = app(Hm, centre[None])[0]
    return np.array([[1, 0, centre[0] - pc[0]], [0, 1, centre[1] - pc[1]], [0, 0, 1.0]]) @ Hm


def steep_wall(vh, W, H, widths):
    """A wall whose horizontal VP lies within `widths` photo widths of the photo centre is seen steeply."""
    if abs(vh[2]) < 1e-9:
        return False
    p = vh[:2] / vh[2]
    return float(np.linalg.norm(p - [W / 2, H / 2])) < widths * W


# ------------------------------------------------------------------ ideal layout in the rectified frame
def _groups(pairs, ids):
    parent = {i: i for i in ids}

    def r(a):
        while parent[a] != a:
            a = parent[a]
        return a
    for a, b in pairs:
        parent[r(a)] = r(b)
    g = {}
    for i in ids:
        g.setdefault(r(i), []).append(i)
    return [sorted(v) for v in g.values() if len(v) > 1]


def ideal_boxes(rq, kinds, cfg):
    """rq: id -> rectified quad. Returns id -> [x0, y0, x1, y1] and a log."""
    box = {i: [(q[0, 0] + q[3, 0]) / 2, (q[0, 1] + q[1, 1]) / 2, (q[1, 0] + q[2, 0]) / 2, (q[3, 1] + q[2, 1]) / 2]
           for i, q in rq.items()}
    log = {"rows_top": [], "rows_bottom": [], "columns": [], "pairs": []}
    mov = [i for i in box if kinds[i] in MOVABLE_KINDS]

    def ov(a, b, lo, hi):
        A, B = box[a], box[b]
        return (min(A[hi], B[hi]) - max(A[lo], B[lo])) / max(1e-6, min(A[hi] - A[lo], B[hi] - B[lo]))

    def within(vals, tol):
        vals = np.asarray(vals, float)
        return vals.max() - vals.min() <= tol * max(1e-6, abs(vals).min())

    # rows: side-by-side tops (bottoms) within row_tol of the row height -> one line
    for edge, key in ((1, "rows_top"), (3, "rows_bottom")):
        pairs = []
        for ai, a in enumerate(mov):
            for b in mov[ai + 1:]:
                if ov(a, b, 0, 2) > 0.2:
                    continue
                h = min(box[a][3] - box[a][1], box[b][3] - box[b][1])
                if abs(box[a][edge] - box[b][edge]) <= cfg["row_tol"] * h:
                    pairs.append((a, b))
        for g in _groups(pairs, mov):
            v = float(np.median([box[i][edge] for i in g]))
            log[key].append({"ids": g, "moved_px": [round(box[i][edge] - v, 1) for i in g]})
            for i in g:
                box[i][edge] = v

    # columns: stacked fronts; centre / equalise only within 5 %; gap = the photo's own median gap
    def stacked_gap(a, b):
        u, d = (a, b) if box[a][1] <= box[b][1] else (b, a)
        return box[d][1] - box[u][3], min(box[a][3] - box[a][1], box[b][3] - box[b][1])

    # T10 fix: only fronts stacked right on top of each other (gap -2 px .. col_gap_share of the smaller height)
    # form a column; a wall door far above a base door is not one column (own_075332 N1 / N6, gap 230 px)
    pairs = [(a, b) for ai, a in enumerate(mov) for b in mov[ai + 1:]
             if ov(a, b, 0, 2) >= cfg["col_overlap"] and ov(a, b, 1, 3) < 0.2
             and -2.0 <= stacked_gap(a, b)[0] <= cfg["col_gap_share"] * stacked_gap(a, b)[1]]
    for g in _groups(pairs, mov):
        g = sorted(g, key=lambda i: box[i][1])
        ws = np.array([box[i][2] - box[i][0] for i in g])
        cxs = np.array([(box[i][0] + box[i][2]) / 2 for i in g])
        centre = (cxs.max() - cxs.min()) <= cfg["centre_tol"] * ws.min()
        same_w = within(ws, cfg["equal_tol"])
        wv = np.full(len(g), np.median(ws)) if same_w else ws
        cx = np.full(len(g), np.median(cxs)) if centre else cxs
        top, bot = box[g[0]][1], box[g[-1]][3]
        gaps = [box[g[k + 1]][1] - box[g[k]][3] for k in range(len(g) - 1)]
        g_med = float(np.median(gaps))
        gap = 0.0 if g_med < 0.5 else g_med
        hs = np.array([box[i][3] - box[i][1] for i in g])
        if within(hs, cfg["equal_tol"]):
            hs = np.full(len(g), hs.mean())
        hs = hs * (bot - top - gap * (len(g) - 1)) / hs.sum()
        y = top
        for i, c, w, h in zip(g, cx, wv, hs):
            box[i] = [c - w / 2, y, c + w / 2, y + h]
            y += h + gap
        log["columns"].append({"ids": g, "gap_px": round(gap, 1), "gaps_before": [round(v, 1) for v in gaps],
                               "centred": bool(centre), "equal_width": bool(same_w)})

    # door pairs: one shared top AND bottom line, touching -> equal widths within 5 %, the pair's own gap
    pairs = [(a, b) for ai, a in enumerate(mov) for b in mov[ai + 1:]
             if abs(box[a][1] - box[b][1]) < 0.5 and abs(box[a][3] - box[b][3]) < 0.5 and ov(a, b, 0, 2) < 0.2]
    for g in _groups(pairs, mov):
        g = sorted(g, key=lambda i: box[i][0])
        ws = np.array([box[i][2] - box[i][0] for i in g])
        gaps = [box[g[k + 1]][0] - box[g[k]][2] for k in range(len(g) - 1)]
        if max(gaps) > 30 or not within(ws, cfg["equal_tol"]):
            continue
        gap = float(max(0.0, np.median(gaps)))
        x0, x1 = box[g[0]][0], box[g[-1]][2]
        w = (x1 - x0 - gap * (len(g) - 1)) / len(g)
        x = x0
        for i in g:
            box[i][0], box[i][2] = x, x + w
            x += w + gap
        log["pairs"].append({"ids": g, "gap_px": round(gap, 1), "gaps_before": [round(v, 1) for v in gaps]})
    return box, log


# ------------------------------------------------------------------ body colour
def body_colour(img, Q, painted_union, body_ids=(), seam_px=6):
    """Carcass colour seen between fronts (pixels near two quads, on neither) and in parts named as body;
    brighter half -> median Lab. Fallback: cabinet hull minus fronts."""
    H, W = img.shape[:2]
    allq = np.zeros((H, W), bool)
    near = np.zeros((H, W), np.uint8)
    k = np.ones((2 * seam_px + 1, 2 * seam_px + 1), np.uint8)
    for i, q in Q.items():
        if i in body_ids:
            continue
        m = poly_mask(img.shape, q)
        allq |= m
        near += cv2.dilate(m.astype(np.uint8), k)
    samp = (near >= 2) & ~allq & ~painted_union
    how = "seams"
    for i in body_ids:
        if i in Q:
            samp |= poly_mask(img.shape, Q[i]) & ~painted_union
            how = "seams+body_parts"
    if samp.sum() < 200:
        pts = np.concatenate(list(Q.values()))
        samp = poly_mask(img.shape, cv2.convexHull(pts.astype(np.float32))[:, 0, :]) & ~allq & ~painted_union
        how = "fallback_hull"
    lab = to_lab(img)
    if samp.sum() == 0:
        samp = painted_union.copy()
        how = "fronts"
    L = lab[..., 0][samp]
    sel = samp & (lab[..., 0] >= np.percentile(L, 50)) & (lab[..., 0] <= np.percentile(L, 95))
    if not sel.any():
        sel = samp
    med = np.median(lab[sel], axis=0)
    bgr = cv2.cvtColor(med[None, None].astype(np.float32), cv2.COLOR_LAB2BGR)[0, 0]
    return np.clip(np.round(bgr * 255), 0, 255).astype(np.uint8), {
        "body_lab": [round(float(v), 1) for v in med], "sample_px": int(sel.sum()), "how": how}


# ------------------------------------------------------------------ guards
def map_checked(spec):
    """D-177: a map the owner or carpenter checked (app: map-level "owner_checked" timestamp or "checked": true).
    ruler-app copy (T-023 r2): the carpenter's "finish" mark `carpenter_checked` (ISO time) counts too."""
    return bool(spec.get("owner_checked") or spec.get("carpenter_checked") or spec.get("checked") is True)


def focal_35mm(path):
    """35 mm-equivalent focal length from EXIF, or None."""
    try:
        from PIL import Image
        ex = Image.open(path).getexif()
        sub = ex.get_ifd(0x8769) if hasattr(ex, "get_ifd") else {}
        v = sub.get(0xA405) or ex.get(0xA405)
        return float(v) if v else None
    except Exception:
        return None


# ------------------------------------------------------------------ main
def straighten(photo, spec, asis_render, pack, target_hex=None, body_ids=(), lens_focal_35mm=None,
               allow_unchecked=False, debug=False):
    """-> (image, qa). See the module doc. `allow_unchecked` is for review runs only (D-177: the app must not set it)."""
    cfg = dict(DEFAULTS)
    cfg.update({k: v for k, v in (pack.get("straighten") or {}).items() if not k.startswith("_")})
    if isinstance(photo, str):
        if lens_focal_35mm is None:
            lens_focal_35mm = focal_35mm(photo)
        img = cv2.imread(photo)
    else:
        img = photo
    H, W = img.shape[:2]
    spec = copy.deepcopy(spec)
    qa = {"shown": False, "reason": None, "map_checked": map_checked(spec), "focal_35mm": lens_focal_35mm}

    # step-1 pieces: the as-is image, its paint mask, handles and occluders
    if asis_render is None:
        if target_hex is None:
            raise ValueError("straighten: give asis_render or target_hex")
        out1, paint, info1 = render(img, spec, target_hex, pack)
        aux = info1.pop("_aux", {})
    else:
        out1 = asis_render
        paint, _, info1 = build_mask(img, to_lab(img), spec, pack)
        aux = info1.pop("_aux", {})
    occ = aux.get("occ", np.zeros((H, W), bool))
    handles = aux.get("handles", np.zeros((H, W), bool))

    def no(reason, extra=None):
        qa["reason"] = reason
        qa.update(extra or {})
        return (out1, qa, None) if debug else (out1, qa)

    if cfg["require_checked"] and not qa["map_checked"] and not allow_unchecked:
        return no("map not checked (D-177)")
    if lens_focal_35mm is not None and lens_focal_35mm < cfg["min_focal_35mm"]:
        return no(f"wide-angle lens ({lens_focal_35mm:.0f} mm equivalent): not straightened")

    opt = opt_in_types(pack)
    Q = {f["id"]: q for f in spec["fronts"] if (q := quad(spec, f)) is not None}
    painted = [f for f in spec["fronts"] if f["id"] in Q and paints(f, pack["paint_types"], opt)]
    if not painted:
        return no("no painted fronts")
    vtypes = tuple(set(pack["paint_types"]) | {f.get("type", "front") for f in painted})
    vvp, hvps, facet_of, vinfo = vanishing(spec, W, H, vtypes)
    qa["vp"] = vinfo
    if vinfo["vert_in_vp"] < cfg["min_vert_lines"]:
        return no(f"weak vertical vanishing point ({vinfo['vert_in_vp']} lines < {cfg['min_vert_lines']})")
    scale_pt = cfg["view_long_pt"] / max(H, W)

    new_q, logs, skipped = {}, [], []
    behind_any = {b for f in spec["fronts"] for b in (f.get("behind") or [])}
    by_wall = {}
    for f in painted:
        by_wall.setdefault(facet_of(f), []).append(f)
    for j, fs in by_wall.items():
        if steep_wall(hvps[j], W, H, cfg["steep_vp_widths"]):
            skipped.append({"wall": j, "ids": [f["id"] for f in fs], "rule": "steep_wall"})
            for f in fs:
                new_q[f["id"]] = Q[f["id"]].copy()
            continue
        pts = np.concatenate([Q[f["id"]] for f in fs])
        Hr = rectifier(hvps[j], vvp, pts.mean(0))
        Hi = np.linalg.inv(Hr)
        rq, keep = {}, []
        for f in fs:
            i = f["id"]
            r = app(Hr, Q[i])
            # T10 fix: parts that are behind another or have one in front stay as is (D-66 marks)
            if f.get("behind") or i in behind_any:
                skipped.append({"id": i, "rule": "behind"})
                new_q[i] = Q[i].copy()
                continue
            # T10 fix: a part that is not a rectangle in this wall's frame is not on this wall (side panel, side-run
            # door seen edge-on: h01 W2, h06 FL, own_075348 N3): it stays as is
            x0, x1 = (r[0, 0] + r[3, 0]) / 2, (r[1, 0] + r[2, 0]) / 2
            y0, y1 = (r[0, 1] + r[1, 1]) / 2, (r[3, 1] + r[2, 1]) / 2
            dev = float(np.max(np.abs(r - [[x0, y0], [x1, y0], [x1, y1], [x0, y1]])))
            side = max(1e-6, min(abs(x1 - x0), abs(y1 - y0)))
            if dev > cfg["off_wall_share"] * side:
                skipped.append({"id": i, "rule": "off_wall", "dev_share": round(dev / side, 3)})
                new_q[i] = Q[i].copy()
                continue
            rq[i] = r
            keep.append(f)
        fs = keep
        if not fs:
            continue
        boxes, log = ideal_boxes(rq, {f["id"]: f.get("kind", "door") for f in fs}, cfg)
        log["wall"] = j
        logs.append(log)
        for f in fs:
            x0, y0, x1, y1 = boxes[f["id"]]
            new_q[f["id"]] = app(Hi, np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]))

    # per-front guards: S4 corner move, occluders
    flags, moves = [], {}
    oldm = {f["id"]: old_mask(img.shape, Q[f["id"]]) for f in painted}
    for f in painted:
        i = f["id"]
        mv = float(np.max(np.linalg.norm(new_q[i] - Q[i], axis=1)))
        moves[i] = round(mv, 1)
        if 0 < mv and mv * scale_pt < cfg["min_move_pt"]:
            skipped.append({"id": i, "rule": "small_move", "move_pt": round(mv * scale_pt, 2)})
            new_q[i] = Q[i].copy()
            continue
        if mv * scale_pt > cfg["max_move_pt"]:
            flags.append({"id": i, "rule": "S4_max_move", "move_px": round(mv, 1), "move_pt": round(mv * scale_pt, 1)})
            new_q[i] = Q[i].copy()
            continue
        share = float((occ & oldm[i]).sum()) / max(1, int(oldm[i].sum()))
        crosses = bool((occ & (oldm[i] ^ poly_mask(img.shape, new_q[i]))).any())
        if mv > 0 and (share > cfg["occluder_max_share"] or crosses):
            skipped.append({"id": i, "rule": "occluder", "share": round(share, 3), "crosses": crosses})
            new_q[i] = Q[i].copy()

    old_u = np.zeros((H, W), bool)
    for m in oldm.values():
        old_u |= m
    body, binfo = body_colour(img, Q, old_u, body_ids)

    # composite: old outlines -> body, then each front warped on top (AA edge)
    out2 = out1.astype(np.float32)
    newm, new_a = {}, np.zeros((H, W), np.float32)
    for f in painted:
        newm[f["id"]] = poly_alpha(img.shape, new_q[f["id"]], cfg["aa"])
        new_a = np.maximum(new_a, newm[f["id"]])
    new_hard = new_a > 0.5
    # T10 fix: fronts that do not move keep their step-1 pixels exactly (no 1-px raster slivers around them)
    static = {f["id"] for f in painted if float(np.max(np.abs(new_q[f["id"]] - Q[f["id"]]))) < 0.05}
    static_u = np.zeros((H, W), bool)
    for i in static:
        static_u |= oldm[i]
    fill = old_u & ~new_hard & ~static_u
    out2[old_u & ~static_u] = body
    hand2 = np.zeros((H, W), bool)
    rim_filled = {}
    for f in painted:
        i = f["id"]
        if i in static:
            hand2 |= handles & oldm[i]
            continue
        Hf = cv2.getPerspectiveTransform(Q[i].astype(np.float32), new_q[i].astype(np.float32))
        w = cv2.warpPerspective(out1, Hf, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        if cfg["rim_fill_pt"] > 0:
            # T10b: the front's own unpainted rim travels with it; paint it with the front's nearest painted colour
            pw = cv2.warpPerspective((paint & oldm[i]).astype(np.uint8), Hf, (W, H), flags=cv2.INTER_NEAREST) > 0
            pw = cv2.erode(pw.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0 if pw.sum() > 200 else pw
            hw = cv2.warpPerspective((handles & oldm[i]).astype(np.uint8), Hf, (W, H), flags=cv2.INTER_NEAREST) > 0
            newi = newm[i] > 0
            dm = cv2.distanceTransform(np.pad(newi, 1).astype(np.uint8), cv2.DIST_L2, 3)[1:-1, 1:-1]
            hole = newi & ~pw & ~hw & (dm <= cfg["rim_fill_pt"] / scale_pt + 1)
            hole_n = int(hole.sum())
            if hole_n and pw.any():
                w = nearest_fill(w, pw, hole)
            rim_filled[i] = hole_n
        a = newm[i][..., None]
        out2 = out2 * (1 - a) + w.astype(np.float32) * a
        hand2 |= cv2.warpPerspective((handles & oldm[i]).astype(np.uint8), Hf, (W, H), flags=cv2.INTER_NEAREST) > 0
    new_hard = new_hard | static_u
    out2 = np.clip(np.round(out2), 0, 255).astype(np.uint8)

    # fill B: slivers within extend_px of the outside continue the outside (inpaint from the photo)
    known_out = ~(old_u | new_hard)
    d_out = cv2.distanceTransform((~known_out).astype(np.uint8), cv2.DIST_L2, 3)
    ext = fill & (d_out <= cfg["extend_px"])
    if ext.any():
        y0, x0 = np.argwhere(ext).min(0)
        y1, x1 = np.argwhere(ext).max(0) + 1
        m = cfg["extend_px"] * 4
        y0, x0, y1, x1 = max(0, y0 - m), max(0, x0 - m), min(H, y1 + m), min(W, x1 + m)
        unknown = (~known_out[y0:y1, x0:x1]).astype(np.uint8)
        inp = cv2.inpaint(np.ascontiguousarray(img[y0:y1, x0:x1]), unknown, cfg["extend_px"], cv2.INPAINT_TELEA)
        sub = out2[y0:y1, x0:x1]
        e = ext[y0:y1, x0:x1]
        sub[e] = inp[e]
    occ_top = occ & (old_u | new_hard)          # occluders stay on top, unmoved
    out2[occ_top] = img[occ_top]

    qa_body = straighten_qa(img, out1, out2, paint, painted, Q, new_q, old_u, new_a, new_hard, fill, handles, hand2,
                            body, cfg, flags)
    qa.update(qa_body)
    qa.update({"skipped": skipped, "moves_px": moves, "align": logs, "body": binfo, "fill_B_extend_px": int(ext.sum()),
               "rim_filled_px": rim_filled,
               "scale_pt_per_px": round(scale_pt, 4)})
    hard = [k for k in ("S1_outside_allowed_px", "S2_fill_outside_old_px", "S3_old_outline_uncovered_px",
                        "S6_handles_outside_new_px") if qa[k] > 0]
    qa["hard_fail"] = hard
    if hard:
        qa["reason"] = "hard QA failed: " + ", ".join(hard)
        return (out1, qa, None) if debug else (out1, qa)
    qa["shown"] = True
    if debug:
        return out2, qa, {"out1": out1, "fill": fill, "extend": ext, "old_q": Q, "new_q": new_q, "paint": paint}
    return out2, qa


def straighten_qa(img, out1, out2, paint, painted, Q, new_q, old_u, new_a, new_hard, fill, handles, hand2, body, cfg,
                  flags):
    """Straightened-view QA (D-177 plan section 8). Hard: S1, S2, S3, S6 (and S4 per front, applied before the warp).
    Flags: S5 (fill share per front), S7 (old-front residue just outside the new fronts; noisy)."""
    H, W = img.shape[:2]
    allowed = old_u | (new_a > 0)
    changed = np.any(out2 != img, axis=2)
    qa = {"S1_outside_allowed_px": int((changed & ~allowed).sum()),
          "S2_fill_outside_old_px": int((fill & ~old_u).sum()),
          "S3_old_outline_uncovered_px": int((old_u & ~(new_hard | fill)).sum()),
          "S4_flags": [x for x in flags if x["rule"] == "S4_max_move"],
          "S6_handles_outside_new_px": int((hand2 & ~new_hard).sum()),
          "fill_px": int(fill.sum()), "new_outside_old_px": int((new_hard & ~old_u).sum())}
    labo = to_lab(img)
    bl = to_lab(body[None, None])[0, 0]
    k9 = np.ones((9, 9), np.uint8)
    ring = cv2.dilate(new_hard.astype(np.uint8), k9).astype(bool) & ~new_hard & ~changed
    res = np.zeros((H, W), bool)
    per, s5 = [], []
    for f in painted:
        i = f["id"]
        om = old_mask(img.shape, Q[i])
        sel = paint & om
        if sel.sum() >= 50:
            fc = np.median(labo[sel], axis=0)
            near = ring & cv2.dilate(poly_mask(img.shape, new_q[i]).astype(np.uint8), k9).astype(bool)
            res |= near & (np.linalg.norm(labo - fc, axis=2) < 6) & (np.linalg.norm(fc - bl) > 10)
        fi = int((fill & om).sum())
        share = fi / max(1, int(om.sum()))
        if share > cfg["max_fill_share"]:
            s5.append({"id": i, "rule": "S5_fill_share", "share": round(share, 3)})
        per.append({"id": i, "kind": f.get("kind"), "fill_px": fi, "fill_share": round(share, 4)})
    qa["S5_flags"] = s5
    qa["S7_old_front_residue_px"] = int(res.sum())
    qa["S7_blind"] = bool(np.linalg.norm(np.median(labo[paint], axis=0) - bl) <= 10) if paint.any() else True
    qa["per_front"] = per
    return qa
