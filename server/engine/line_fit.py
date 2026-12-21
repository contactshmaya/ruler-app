__version__ = "T7"
"""Line fitting on top of a map (owner 2026-12-02, failure atlas fixes F1-F3; all OFF unless asked for in cfg).

The agent usually finds the right parts but places a line 8-40 px off (83 % of its failures). The VP corrector
(vp_correct.py) cannot fix that by design: it only turns a line onto its VP inside the band the line already covers
and never moves a line more than 12 px. This module re-places every line of a map, keeping the map's structure
(which fronts exist, which lines they share):

  F1 `wall_angle`  every vertical line points at the vertical VP and every horizontal line at its wall's VP (VPs found
                   from the map's own lines with vp_correct's RANSAC + rectangle rule, looser tolerance). The line is
                   turned fully about its midpoint (no band).
  F2 `search_px`   the photo decides where the line runs: both ends may move up to search_px across the line (with F1
                   on: only a parallel shift, the angle stays the wall's). Score of a candidate = median, along the
                   line, of a seam response (a step in brightness OR a thin dark gap). Among candidates scoring at
                   least `keep_share` of the best, the one closest to the map line wins (a wider search must not jump
                   to a stronger but wrong edge: handle, countertop, shadow). No move if the best is weak or not
                   clearly stronger than where the line already is. Handle pixels give no response (they are strong,
                   parallel and wrong). `fixed_lines` (agent: "do not snap") are never moved by the photo.
  F3 `outer_base`  base runs (all fronts on the line are group B): for an outer horizontal line (fronts only on one
                   side: the plinth / floor edge or the countertop's underside) the OUTERMOST qualifying candidate wins
                   instead of the closest - the agent stops at the first shadow line (atlas: base bottom / top too
                   short 55 vs too long 31).
Image variants for the search (`image`): "L" (plain), "stretch" (owner: dark range 0-60 -> 0-240, black stays black),
and `along_px` > 0 smooths the response along the line before the median (owner: the stretch "only in the directions
of the vanishing points" - a seam is long and straight, grain is not).
Pure numpy / OpenCV, no network.
"""
import copy

import cv2
import numpy as np

from engine import vp_correct as V

DEFAULTS = {
    "wall_angle": False,     # F1
    "search_px": 0.0,        # F2 (0 = off); atlas: 83 % of placement errors are within 25 px
    "outer_base": False,     # F3
    "image": "L",            # "L" | "stretch"
    "along_px": 0.0,         # smoothing of the seam response along the line (px); 0 = off
    "keep_share": 0.7,       # candidates >= this share of the best score compete on distance (or outermost, F3)
    "min_resp": 4.0,         # best median response (L units 0-255) below this: the photo shows no line here, keep
    "min_gain": 1.0,         # the chosen candidate must beat the current line by this much (L units), else keep
    "vp_tol_px": 3.0,        # F1: RANSAC tolerance at the line end (agent lines are rougher than hand maps)
    "min_len_px": 30.0,      # shorter lines: not moved
    "border_px": 4.0,        # crop lines on the photo border: not moved
    "t_margin": 0.06,        # ignore this share of the line at each end (other lines cross there)
}
_LUT_STRETCH = np.clip(np.arange(256) * 4.0, 0, 255).astype(np.float32)


def work_image(img, kind):
    L = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[..., 0]
    L = cv2.GaussianBlur(L, (3, 3), 0)
    if kind == "stretch":
        return _LUT_STRETCH[L]
    return L.astype(np.float32)


def _sample(img, pts, interp=cv2.INTER_LINEAR):
    x = np.clip(pts[..., 0], 0, img.shape[1] - 1).astype(np.float32)
    y = np.clip(pts[..., 1], 0, img.shape[0] - 1).astype(np.float32)
    return cv2.remap(img, x, y, interp)


def seam_response(Lw, p, q, half, handles=None, along_px=0.0, t_margin=0.06):
    """Strip across the line p-q: rows = positions along the line (every 2 px), columns = offsets -half..half (0.5 px).
    Returns (R, offs, ts): R = max(brightness step, thin dark gap) at each (row, offset)."""
    d = q - p
    n = float(np.hypot(*d))
    u = d / n
    nrm = np.array([-u[1], u[0]])
    ts = np.linspace(t_margin, 1 - t_margin, max(8, int(n * (1 - 2 * t_margin) / 2)))
    offs = np.arange(-half - 4, half + 4 + 1e-9, 0.5)
    pts = p[None, None] + ts[:, None, None] * d[None, None] + offs[None, :, None] * nrm[None, None]
    S = _sample(Lw, pts)
    if along_px > 0:
        k = max(1, int(round(along_px / (n * (1 - 2 * t_margin) / max(len(ts) - 1, 1)))))
        S = cv2.blur(S, (1, 2 * (k // 2) + 1))          # box along rows (= along the line), not across
    sh = 3                                               # 1.5 px at 0.5 px steps
    step = np.zeros_like(S)
    step[:, sh:-sh] = np.abs(S[:, 2 * sh:] - S[:, :-2 * sh])
    g = 6                                                # 3 px
    valley = np.zeros_like(S)
    valley[:, g:-g] = np.maximum(0, np.minimum(S[:, 2 * g:], S[:, :-2 * g]) - S[:, g:-g])
    R = np.maximum(step, valley)
    if handles is not None:
        hm = _sample(handles.astype(np.float32), pts, cv2.INTER_NEAREST) > 0.5
        R[hm] = np.nan
    keep = (offs >= -half - 1e-9) & (offs <= half + 1e-9)
    return R[:, keep], offs[keep], ts


def _path_scores(R, offs, e0, e1, ts):
    """Median response along straight paths whose offset goes e0 -> e1 (arrays of candidates)."""
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    o = e0[:, None] + (e1 - e0)[:, None] * tt[None]
    j = np.clip(np.rint((o - offs[0]) / (offs[1] - offs[0])).astype(int), 0, len(offs) - 1)
    vals = R[np.arange(len(ts))[None], j]
    with np.errstate(all="ignore"):
        return np.nanmedian(vals, axis=1)


def _vp_targets(spec, W, H, c, rng):
    cfgv = dict(V.DEFAULTS)
    cfgv.update({"tol_px": c["vp_tol_px"], "min_len_px": c["min_len_px"], "border_px": c["border_px"],
                 "painted_types": ("front", "glass", "strip", "panel")})
    cls, fronts = V.classify(spec, W, H, cfgv)
    cen, sc = np.array([W / 2, H / 2]), float(np.hypot(W, H))
    vert = [n for n, k in cls.items() if k == "vert"]
    hor = [n for n, k in cls.items() if k == "hor"]
    UL = {n: V.unit_line(*V._pts(spec["lines"][n]), cen, sc) for n in vert + hor}
    target = {}
    if len(vert) >= 3:
        fv, _ = V.multi_vp([UL[n] for n in vert], rng, c["vp_tol_px"], max_vp=1)
        vv = fv[0][0] if fv else V.fit_vp([UL[n] for n in vert])
        target.update({n: vv for n in vert})
    if len(hor) >= 3:
        vps, member, _, _ = V._facets(hor, UL, fronts, rng, cfgv)
        target.update({n: vps[j] for n, j in member.items() if j is not None})
    return target, cen, sc


def _line_sides(spec):
    """name -> (fronts using it, sides on which those fronts lie: set of +1/-1 relative to the line normal)."""
    from engine.quads import quads   # ruler-app copy: was engine.harness (Yuval's baseline), see SOURCES.md
    Q = quads(spec)
    out = {}
    for f in spec["fronts"]:
        if f["id"] not in Q:
            continue
        cen = np.asarray(Q[f["id"]], float).mean(0)
        for n in f["sides"]:
            p, q = (np.asarray(x, float) for x in spec["lines"][n])
            d = q - p
            s = np.sign(d[0] * (cen[1] - p[1]) - d[1] * (cen[0] - p[0]))   # side of the front centre
            fr, ss = out.setdefault(n, ([], set()))
            fr.append(f)
            ss.add(int(s))
    return out


def fit_lines(spec, img, cfg=None, handles=None, seed=0):
    """Returns (new_spec, report). spec is not changed."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    H, W = img.shape[:2]
    new = copy.deepcopy(spec)
    rep = {"lines": []}
    rng = np.random.default_rng(seed)
    fixed = set(spec.get("fixed_lines", []))
    target, cen, sc = _vp_targets(spec, W, H, c, rng) if c["wall_angle"] else ({}, None, None)
    Lw = work_image(img, c["image"]) if c["search_px"] > 0 else None
    sides = _line_sides(spec)
    b = c["border_px"]
    for n in sorted(sides):
        p, q = (np.asarray(x, float) for x in spec["lines"][n])
        e = {"name": n, "action": "keep"}
        xs, ys = (p[0], q[0]), (p[1], q[1])
        if max(xs) <= b or min(xs) >= W - 1 - b or max(ys) <= b or min(ys) >= H - 1 - b:
            e["action"] = "skip_border"
            rep["lines"].append(e)
            continue
        if np.hypot(*(q - p)) < c["min_len_px"]:
            e["action"] = "skip_short"
            rep["lines"].append(e)
            continue
        moved_angle = False
        if n in target:                                         # F1: turn fully onto the VP direction
            v = target[n]
            mid = (p + q) / 2
            dvec = v[:2] - v[2] * ((mid - cen) / sc)
            dvec = dvec / np.linalg.norm(dvec)
            if dvec @ (q - p) < 0:
                dvec = -dvec
            p2 = mid + ((p - mid) @ dvec) * dvec
            q2 = mid + ((q - mid) @ dvec) * dvec
            e["angle_end_move_px"] = round(float(max(np.hypot(*(p2 - p)), np.hypot(*(q2 - q)))), 1)
            p, q = p2, q2
            moved_angle = e["angle_end_move_px"] > 0.05
        if Lw is not None and n not in fixed:                   # F2 / F3: the photo places the line
            lim = float(c["search_px"])
            R, offs, ts = seam_response(Lw, p, q, lim, handles, c["along_px"], c["t_margin"])
            grid = np.arange(-lim, lim + 1e-9, 1.0)
            if moved_angle or n in target:                      # wall angle fixed: parallel shift only
                e0 = e1 = grid
            else:
                e0, e1 = (a.ravel() for a in np.meshgrid(grid, grid))
            sc_ = _path_scores(R, offs, e0, e1, ts)
            cur = float(_path_scores(R, offs, np.array([0.0]), np.array([0.0]), ts)[0])
            best = float(np.nanmax(sc_)) if np.isfinite(sc_).any() else np.nan
            e.update({"resp_now": round(cur, 2) if np.isfinite(cur) else None,
                      "resp_best": round(best, 2) if np.isfinite(best) else None})
            if np.isfinite(best) and best >= c["min_resp"]:
                ok = np.flatnonzero(sc_ >= c["keep_share"] * best)
                fr, ss = sides[n]
                d = q - p
                nrm = np.array([-d[1], d[0]]) / np.hypot(*d)
                hor = abs(d[0]) > abs(d[1])
                outer = len(ss) == 1
                if (c["outer_base"] and hor and outer and fr and all(f.get("group") == "B" for f in fr)):
                    out_sign = -next(iter(ss))                  # fronts on side s: outward is -s
                    k = ok[np.argmax(out_sign * (e0[ok] + e1[ok]))]
                    e["rule"] = "outer_base"
                else:
                    k = ok[np.argmin(np.abs(e0[ok]) + np.abs(e1[ok]))]
                # T7 fix (unit test 2026-12-02): the chosen candidate may lie only half on the edge (a tilted path
                # still passing keep_share); climb to the best candidate within +-4 px of each end
                near = np.flatnonzero((np.abs(e0 - e0[k]) <= 4) & (np.abs(e1 - e1[k]) <= 4))
                k = near[np.nanargmax(sc_[near])]
                ch = float(sc_[k])
                if (abs(e0[k]) + abs(e1[k]) > 0) and (not np.isfinite(cur) or ch >= cur + c["min_gain"]):
                    p = p + e0[k] * nrm
                    q = q + e1[k] * nrm
                    e.update({"action": "moved", "shift_px": [float(e0[k]), float(e1[k])], "resp_new": round(ch, 2)})
        if e["action"] == "keep" and moved_angle:
            e["action"] = "angle_only"
        if e["action"] != "keep":
            new["lines"][n] = [[round(float(p[0]), 1), round(float(p[1]), 1)],
                               [round(float(q[0]), 1), round(float(q[1]), 1)]]
        rep["lines"].append(e)
    return new, rep
