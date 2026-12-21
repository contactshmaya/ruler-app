__version__ = "T9e"
"""Plinth rule (D-173 rule 4, owner 2026-12-19 "Yes, start plinths"): add the plinth (toe-kick) strips to a map.

A deterministic post-step on a finished map (agent or hand), $0, pure numpy / OpenCV, no network. It never moves,
removes or retypes an existing line or front; it only appends lines and parts of type "plinth".

Steps
1. Floor-row parts: painted / appliance parts of the floor-standing groups (`groups`, default base B and tall T) with
   no other part below them in their column. Side / end panels (kind "panel") never start a plinth run: they usually
   run down to the floor. A floor-row part must reach below the highest base-row top (a tall-row cabinet over an
   unmapped fridge or niche does not stand on the floor).
2. Runs: floor-row parts are chained left to right while their bottom edges are one straight line (angle <= join_deg,
   next part's bottom-left corner <= join_tol of the run's line) and they touch (gap <= join_gap x column height).
   Anything else between them - a tall unit, a floor-standing appliance, a panel down to the floor, a corner - ends
   the run, so each run is one continuous straight plinth.
   An appliance whose bottom lies lower than its neighbours' (a free-standing cooker, fridge, dishwasher) breaks the
   chain (its bottom is not on the run's line); a run made only of appliances gets no plinth (standalone_types).
   A base-row column more than tall_factor x the photo's median base column is a tall unit labelled B.
3. Floor line: the plinth is the band between the run's bottom line (door bottoms, D-173 rule 2) and the floor. Its
   height prior is physical: plinth 80-200 mm under base fronts of ~700-800 mm -> ratio_min..ratio_max of the base
   column height measured in the photo (tall columns: tall_base_share of their height). Candidate floor lines point at
   the wall's vanishing point (vp_correct.fit_vp on the run parts' own top and bottom lines; +-tilt_px for lens / VP
   error) and are scored with line_fit.seam_response (brightness step or thin dark gap, median along the line).
   Occluder polygons of the map give no response.
4. Visible or not: a plinth is added only if the chosen floor line
   - is a line at all: median response >= min_resp (line_fit's "the photo shows no line here" floor),
   - stands out: >= prominence x the median score of all candidate lines in the band (texture, legs and clutter give
     flat scores),
   - runs along the plinth: >= support of the visible samples on it respond >= min_resp, with >= visible of the
     samples not hidden by an occluder,
   - the run is >= min_len_px long, its bottom edge is <= max_tilt_deg from horizontal, and the floor line lies
     inside the photo (border_px) along >= min_visible_share of the run; samples outside the photo give no response,
     like occluders, and the straight floor line found is carried along the whole run.
   Among the candidate heights, the FIRST local peak from the run's bottom down that passes these tests is the floor
   (a stronger edge further down - a tile joint, a mat, a table edge - must not win, as line_fit F2).
   Otherwise the run is reported with its reason and no part is added ("if none is visible, add none").
Switched by packs/<vertical>/rules.json -> "plinth_rule" (enabled false until the owner's review of the T9 sheets).
"""
import copy

import cv2
import numpy as np

from engine import vp_correct as V
from engine.line_fit import _path_scores, seam_response, work_image

DEFAULTS = {
    "enabled": False,
    "groups": ["B", "T"],              # floor-standing rows (map group); maps without groups: every part
    "part_types": ["front", "appliance", "glass"],
    "ratio_min": 0.07,                 # plinth height / base column height (80-200 mm under ~700-800 mm of fronts,
    "ratio_max": 0.32,                 # widened for perspective and worktop differences)
    "tall_base_share": 0.36,           # tall column (~2.1-2.3 m) -> base-height equivalent (~0.8 m)
    "tall_factor": 1.6,                # a base-row column > this x the photo's median base column is a tall unit
    "join_deg": 6.0,
    "join_tol_frac": 0.03, "join_tol_min_px": 4.0,
    "join_gap_frac": 0.15,
    "lower_frac": 0.5,                 # a part whose bottom is lower than the run line by > lower_frac x the smallest
                                       # plinth height stands on the floor (not a run member)
    "min_resp": 4.0,                   # line_fit's min_resp (L units 0-255)
    "prominence": 1.5,
    "support": 0.6,
    "visible": 0.5,
    "tilt_px": 2.0,
    "border_px": 6.0,
    "min_len_px": 40.0,
    "image": "L",
    "standalone_types": ["appliance"],  # a run of only these (a free-standing dishwasher, cooker, wine cooler)
                                       # stands on its own feet / kick plate: no cabinet plinth
    "max_tilt_deg": 50.0,              # a run whose bottom edge is steeper than this is no floor line (side views)
    "min_visible_share": 0.4,          # the plinth band must be in the photo along >= this share of the run
    # T9e geometry (owner review of the T9 sheets, OWNER_REVIEW_20261219.md); "T9" = the T9 geometry unchanged
    "geometry": "T9e",
    "ratio_min_t9e": 0.03,             # ref plinths measure 0.024-0.06 of the column height on bs05 / bs06 / bs07
    "min_plinth_px": 4.0,              # (T9's 0.07 forced the floor line below the real seam there)
    "top_share": 0.02, "top_min_px": 3.0, "top_gain": 1.25,       # trace_top: search depth, needs 1.25 x the map line
    "shade_ratio": 2.0,                # a later edge this much stronger, stepping the same way: first = shading
    "shade_dl": 5.0, "shade_chroma": 8.0, "shade_de": 8.0,        # shadow_over (see there)
    "cp_skip_px": 2.0,                 # plinth colour: rows from here (under the door gap) to 2 px above the seam
    "cp_floor_min_px": 8.0, "cp_floor_share": 0.5,                # floor colour: rows below the seam
    "trace_share": 0.25, "trace_min_cols": 0.3,                  # angle: per-column edge within +-share x height
    "tilt_share": 0.8, "mid_share": 0.25,                         # angle: ends apart by <= tilt_share x height
    "end_step_px": 2.0, "end_min_contrast": 8.0, "end_de": 15.0,  # ends: plinth vs floor colour (Lab dE)
    "end_reach": 0.15, "end_gap_steps": 2, "end_trim": 0.25,      # x column height out / in
    "corner_reach": 0.5, "corner_in_share": 0.5,                  # corner meeting point within reach of both ends
    "corner_max_lean_deg": 35.0,       # the corner seam (top crossing -> floor crossing) stands roughly upright and is
                                       # 0.4-2.5 x the plinth height long; otherwise the two plinths are not one corner
}


def _quads(spec):
    from engine.harness import quads
    return quads(spec)


def _y_at(a, b, x):
    """y of segment a-b's line at x (a, b: 2-vectors)."""
    if abs(b[0] - a[0]) < 1e-6:
        return float(max(a[1], b[1]))
    t = (x - a[0]) / (b[0] - a[0])
    return float(a[1] + t * (b[1] - a[1]))


def _xov(qa, qb):
    a0, a1 = qa[:, 0].min(), qa[:, 0].max()
    b0, b1 = qb[:, 0].min(), qb[:, 0].max()
    ov = min(a1, b1) - max(a0, b0)
    return ov / max(min(a1 - a0, b1 - b0), 1e-6)


def _parts(spec, Q, c):
    has_groups = any(f.get("group") for f in spec["fronts"])
    out = []
    for f in spec["fronts"]:
        if f["id"] not in Q or f.get("type", "front") not in c["part_types"]:
            continue
        if has_groups and f.get("group") not in c["groups"]:
            continue
        out.append(f)
    return out


def _column_height(f, q, cand, Q, H, c):
    """Base-equivalent height (px) above the part's bottom middle, and whether its top is cut by the photo."""
    xm = float((q[2][0] + q[3][0]) / 2)
    yb = _y_at(q[3], q[2], xm)
    top = _y_at(q[0], q[1], xm)
    cut = min(q[0][1], q[1][1]) <= c["border_px"]
    for o in cand:
        if o["id"] == f["id"] or o.get("group") != f.get("group"):
            continue
        qo = Q[o["id"]]
        if _xov(q, qo) < 0.5 or qo[:, 1].mean() > q[:, 1].mean():
            continue
        yt = _y_at(qo[0], qo[1], xm)
        if yt < top:
            top = yt
            cut = min(qo[0][1], qo[1][1]) <= c["border_px"]
    h = yb - top
    if f.get("group") == "T":
        h *= c["tall_base_share"]
    return max(h, 1.0), bool(cut)


def _below(q, qo):
    """Is part qo below part q: its centre lies beyond q's bottom line, on the side away from q (works on slanted
    side walls, where a lower drawer's top corner can be higher in the photo than the upper drawer's centre)."""
    a, b = q[3].astype(float), q[2].astype(float)
    d = b - a
    side = lambda pt: d[0] * (pt[1] - a[1]) - d[1] * (pt[0] - a[0])  # noqa: E731
    return np.sign(side(qo.mean(0))) != np.sign(side(q.mean(0))) and np.sign(side(qo.mean(0))) != 0


def floor_row(spec, Q, H, c):
    """Parts with nothing below them in their column (any map part counts as 'below')."""
    cand = _parts(spec, Q, c)
    # a floor-standing part reaches below the highest base front top (a tall-row part over an unmapped fridge or
    # an open niche does not stand on the floor)
    btops = [float(min(Q[f["id"]][0][1], Q[f["id"]][1][1])) for f in cand if f.get("group") == "B"]
    ymin = min(btops) if btops else -np.inf
    rows = []
    for f in cand:
        q = Q[f["id"]]
        if float(max(q[2][1], q[3][1])) <= ymin:
            continue
        below = False
        for o in spec["fronts"]:
            if o["id"] == f["id"] or o["id"] not in Q:
                continue
            qo = Q[o["id"]]
            if _xov(q, qo) >= 0.5 and _below(q, qo):
                below = True
                break
        if below:
            continue
        h, cut = _column_height(f, q, cand, Q, H, c)
        rows.append({"f": f, "q": q, "h": h, "cut": cut})
    good = [r["h"] for r in rows if not r["cut"] and r["f"].get("group") != "T"]
    med = float(np.median(good)) if good else None
    for r in rows:
        if med and r["f"].get("group") != "T" and r["h"] > c["tall_factor"] * med:
            r["h"] *= c["tall_base_share"]          # a tall unit labelled as base row: base-height equivalent
            r["tall_by_height"] = True
        if r["cut"] and med:
            r["h"] = max(r["h"], med)
    return rows


def build_runs(rows, c):
    """Chain floor-row parts into straight, touching runs (left to right)."""
    mem = [r for r in rows if r["f"].get("kind") != "panel"]
    mem.sort(key=lambda r: float(r["q"][3][0] + r["q"][2][0]) / 2)
    # floor-standing parts: bottom clearly lower than both neighbours' line -> not members (break the run)
    runs, cur = [], []
    for r in mem:
        if not cur:
            cur = [r]
            continue
        last = cur[-1]
        a, b = last["q"][3], last["q"][2]
        u = (b - a) / max(np.hypot(*(b - a)), 1e-6)
        v2 = r["q"][2] - r["q"][3]
        ang = np.degrees(np.arccos(np.clip(abs(u @ v2) / max(np.hypot(*v2), 1e-6), -1, 1)))
        nrm = np.array([-u[1], u[0]])
        h = min(last["h"], r["h"])
        dist = abs((r["q"][3] - a) @ nrm)
        gap = (r["q"][3] - b) @ u
        tol = max(c["join_tol_min_px"], c["join_tol_frac"] * h)
        if ang <= c["join_deg"] and dist <= tol and gap <= c["join_gap_frac"] * h and gap >= -0.5 * h:
            cur.append(r)
        else:
            runs.append(cur)
            cur = [r]
    if cur:
        runs.append(cur)
    # drop members that stand lower than the run (a floor-standing appliance inside a chain is caught by dist;
    # a run of one floor-standing part is judged by the photo like any other)
    return runs


def _occ_mask(spec, shape):
    occ = spec.get("occluders") or []
    if not occ:
        return None
    m = np.zeros(shape[:2], np.uint8)
    for o in occ:
        try:
            cv2.fillPoly(m, [np.round(np.asarray(o, float)).astype(np.int32)], 1)
        except Exception:
            continue
    return m


def _run_vp(run, W, H):
    cen, sc = np.array([W / 2, H / 2]), float(np.hypot(W, H))
    ul = []
    for r in run:
        q = r["q"]
        for a, b in ((q[0], q[1]), (q[3], q[2])):
            if np.hypot(*(b - a)) > 10:
                ul.append(V.unit_line(a, b, cen, sc))
    if len(ul) < 2:
        return None, cen, sc
    return V.fit_vp(ul), cen, sc


def search_floor(run, Lw, occ, W, H, c, lab=None):
    """Find the floor line under one run. Returns a dict (accepted or not, with evidence).
    T9e (c["geometry"] == "T9e" and lab given): the top follows the real door bottom (trace_top, never up into the
    door), heights from ratio_min_t9e, the floor seam by a two-region split of the colour (_select_t9e)."""
    pts = np.vstack([np.vstack([r["q"][3], r["q"][2]]) for r in run]).astype(float)
    p0, q0 = run[0]["q"][3].astype(float), run[-1]["q"][2].astype(float)
    # top line T: total least squares through the bottom corners, ends = projections of the run's ends
    m = pts.mean(0)
    _, _, Vt = np.linalg.svd(pts - m)
    u = Vt[0] if Vt[0][0] >= 0 else -Vt[0]
    p = m + ((p0 - m) @ u) * u
    q = m + ((q0 - m) @ u) * u
    L = float(np.hypot(*(q - p)))
    rep = {"parts": [r["f"]["id"] for r in run], "top": [p.round(1).tolist(), q.round(1).tolist()],
           "length_px": round(L, 1), "accepted": False}
    if L < c["min_len_px"]:
        rep["reason"] = "run too short"
        return rep
    if np.degrees(np.arctan2(abs(u[1]), abs(u[0]))) > c["max_tilt_deg"]:
        rep["reason"] = "bottom edge too steep"
        return rep
    nrm = np.array([-u[1], u[0]])                   # seam_response's normal; u points right -> nrm points down
    hp, hq = run[0]["h"], run[-1]["h"]
    hm = (hp + hq) / 2
    t9e = c["geometry"] == "T9e" and lab is not None
    rmin = c["ratio_min_t9e"] if t9e else c["ratio_min"]
    if t9e:
        p, q, sh = trace_top(Lw, p, q, nrm, hm, occ, c)
        rep["top"] = [p.round(1).tolist(), q.round(1).tolist()]
        rep["top_shift_px"] = sh
    vp, cen, sc = _run_vp(run, W, H)
    mid = (p + q) / 2
    os_ = np.arange(np.floor(max(rmin * hm, c["min_plinth_px"] if t9e else 0)), np.ceil(c["ratio_max"] * hm) + 1e-9, 1.0)
    e0, e1, oi = [], [], []
    for io, o in enumerate(os_):
        mo = mid + o * nrm
        if vp is not None:
            d = vp[:2] - vp[2] * ((mo - cen) / sc)
            if np.hypot(*d) < 1e-9:
                d = u.copy()
        else:
            d = u.copy()
        d = d / np.hypot(*d)
        if d @ u < 0:
            d = -d
        A = np.array([d, -nrm]).T
        try:
            sp = np.linalg.solve(A, p - mo)[1]
            sq = np.linalg.solve(A, q - mo)[1]
        except np.linalg.LinAlgError:
            continue
        for dt in np.arange(-c["tilt_px"], c["tilt_px"] + 1e-9, 1.0):
            e0.append(sp - dt / 2)
            e1.append(sq + dt / 2)
            oi.append(io)
    e0, e1, oi = np.array(e0), np.array(e1), np.array(oi)
    tl = c["tilt_px"]
    keep = ((e0 >= rmin * hp - tl) & (e0 <= c["ratio_max"] * hp + tl)
            & (e1 >= rmin * hq - tl) & (e1 <= c["ratio_max"] * hq + tl))
    if not keep.any():
        rep["reason"] = "no candidate in the height range"
        return rep
    e0, e1, oi = e0[keep], e1[keep], oi[keep]
    # the photo frame: samples outside the photo give no response (like occluders); a candidate floor line is
    # judged on its part inside the photo, which must be >= min_visible_share of the run
    half = float(np.ceil(max(np.abs(e0).max(), np.abs(e1).max()))) + 2
    R, offs, ts = seam_response(Lw, p, q, half, occ)
    bd = c["border_px"]
    P = p[None, None] + ts[:, None, None] * (q - p)[None, None] + offs[None, :, None] * nrm[None, None]
    R = R.copy()
    R[(P[..., 0] < bd) | (P[..., 0] > W - 1 - bd) | (P[..., 1] < bd) | (P[..., 1] > H - 1 - bd)] = np.nan
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    o_all = e0[:, None] + (e1 - e0)[:, None] * tt[None]
    j_all = np.clip(np.rint((o_all - offs[0]) / (offs[1] - offs[0])).astype(int), 0, len(offs) - 1)
    inside = np.isfinite(R[np.arange(len(ts))[None], j_all]).mean(1)
    sc_ = _path_scores(R, offs, e0, e1, ts)
    sc_[inside < c["min_visible_share"]] = np.nan
    f0, f1 = e0, e1
    rep["visible_share"] = round(float(inside.max()), 2)
    if not np.isfinite(sc_).any():
        rep["reason"] = "floor band outside the photo or hidden"
        return rep
    best = float(np.nanmax(sc_))
    base = float(np.nanmedian(sc_))

    def stats(k):
        o = f0[k] + (f1[k] - f0[k]) * tt
        j = np.clip(np.rint((o - offs[0]) / (offs[1] - offs[0])).astype(int), 0, len(offs) - 1)
        vals = R[np.arange(len(ts)), j]
        vis = np.isfinite(vals)
        sup = float((vals[vis] >= c["min_resp"]).mean()) if vis.any() else 0.0
        ch = float(sc_[k])
        why = []
        if not np.isfinite(ch) or ch < c["min_resp"]:
            why.append("no line")
        if not np.isfinite(ch) or ch < c["prominence"] * base:
            why.append("not prominent")
        if vis.mean() < c["visible"]:
            why.append("hidden")
        elif sup < c["support"]:
            why.append("weak support")
        return why, ch, sup, float(vis.mean())

    if c["geometry"] == "T9e" and lab is not None:
        return _select_t9e(rep, run, p, q, u, nrm, hm, e0, e1, oi, sc_, base, best, R, offs, ts, lab, occ, W, H, c)
    # score per height (best tilt); peaks from the run's bottom downward: the FIRST peak that passes is the floor
    # (line_fit F2: a stronger edge further down - a tile joint, a mat, a table edge - must not win)
    ks = {}
    for k in range(len(sc_)):
        if np.isfinite(sc_[k]) and (oi[k] not in ks or sc_[k] > sc_[ks[oi[k]]]):
            ks[oi[k]] = k
    levels = sorted(ks)
    s_o = np.array([sc_[ks[i]] for i in levels])
    pick, first_why = None, None
    for n_, i in enumerate(levels):
        lo_ = s_o[max(0, n_ - 2):n_]
        hi_ = s_o[n_ + 1:n_ + 3]
        if (lo_.size and s_o[n_] < lo_.max()) or (hi_.size and s_o[n_] < hi_.max()):
            continue
        why, ch, sup, vis = stats(ks[i])
        if not why:
            pick = ks[i]
            break
        if first_why is None and s_o[n_] >= c["min_resp"]:
            first_why = why
    if pick is None:
        k = int(np.nanargmax(sc_))
        why, ch, sup, vis = stats(k)
    else:
        k, why = pick, []
        _, ch, sup, vis = stats(k)
    rep.update({"floor": [(p + e0[k] * nrm).round(1).tolist(), (q + e1[k] * nrm).round(1).tolist()],
                "height_px": [round(float(e0[k]), 1), round(float(e1[k]), 1)],
                "height_ratio": round(float((e0[k] + e1[k]) / 2 / hm), 3),
                "resp": round(ch, 2), "resp_best": round(best, 2), "band_median": round(base, 2),
                "prominence": round(ch / max(base, 1e-6), 2), "support": round(sup, 2),
                "visible": round(vis, 2), "vp": vp is not None})
    if why:
        rep["reason"] = ", ".join(why)
        return rep
    rep["accepted"] = True
    return rep


# ---------------------------------------------------------------- T9e geometry (owner review of the T9 sheets)
def _lab(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)


def _sample_lab(lab, pts):
    x = np.clip(pts[..., 0], 0, lab.shape[1] - 1).astype(np.float32)
    y = np.clip(pts[..., 1], 0, lab.shape[0] - 1).astype(np.float32)
    return np.stack([cv2.remap(np.ascontiguousarray(lab[..., i]), x, y, cv2.INTER_LINEAR) for i in range(3)], -1)


def _inside(pts, W, H, bd):
    return (pts[..., 0] >= bd) & (pts[..., 0] <= W - 1 - bd) & (pts[..., 1] >= bd) & (pts[..., 1] <= H - 1 - bd)


def trace_top(Lw, p, q, nrm, hm, occ, c):
    """Owner point 3 (top edge must not rise into the door): move the plinth's top line DOWN onto the real door bottom
    edge when the photo shows it clearly below the map's line (within top_share x column height, >= top_min_px).
    Never moves it up. Returns (p, q, [shift at p, shift at q])."""
    w = max(c["top_min_px"], c["top_share"] * hm)
    R, offs, ts = seam_response(Lw, p, q, w + 2, occ)
    g = np.arange(0.0, w + 1e-9, 0.5)
    d0, d1 = np.meshgrid(g, g, indexing="ij")
    d0, d1 = d0.ravel(), d1.ravel()
    ok = np.abs(d0 - d1) <= c["tilt_px"]
    d0, d1 = d0[ok], d1[ok]
    sc = _path_scores(R, offs, d0, d1, ts)
    if not np.isfinite(sc).any():
        return p, q, [0.0, 0.0]
    k = int(np.nanargmax(sc))
    s0 = float(sc[0]) if np.isfinite(sc[0]) else 0.0          # (0, 0) = the map's own line
    if sc[k] >= c["min_resp"] and sc[k] >= c["top_gain"] * max(s0, 1e-6) and (d0[k] > 0 or d1[k] > 0):
        return p + d0[k] * nrm, q + d1[k] * nrm, [float(d0[k]), float(d1[k])]
    return p, q, [0.0, 0.0]


def _judge(R, offs, ts, e0, e1, base, c):
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    o = e0 + (e1 - e0) * tt
    j = np.clip(np.rint((o - offs[0]) / (offs[1] - offs[0])).astype(int), 0, len(offs) - 1)
    vals = R[np.arange(len(ts)), j]
    vis = np.isfinite(vals)
    sup = float((vals[vis] >= c["min_resp"]).mean()) if vis.any() else 0.0
    ch = float(np.nanmedian(vals)) if vis.any() else float("nan")
    why = []
    if not np.isfinite(ch) or ch < c["min_resp"]:
        why.append("no line")
    if not np.isfinite(ch) or ch < c["prominence"] * base:
        why.append("not prominent")
    if vis.mean() < c["visible"]:
        why.append("hidden")
    elif sup < c["support"]:
        why.append("weak support")
    return why, ch, sup, float(vis.mean())


def _path_pts(p, q, nrm, ts, e0, e1, o_extra):
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    o = e0 + (e1 - e0) * tt
    return p[None] + ts[:, None] * (q - p)[None] + (o + o_extra)[:, None] * nrm[None]


def _region(lab, p, q, nrm, ts, e0, e1, o_from, o_to, W, H, c, occ):
    """Median Lab of the rows between offsets e(t)+o_from and e(t)+o_to (photo frame and occluders left out)."""
    vals = []
    for o in np.arange(o_from, o_to + 1e-9, 1.0):
        P = _path_pts(p, q, nrm, ts, e0, e1, o)
        ok = _inside(P, W, H, c["border_px"])
        if occ is not None:
            xi = np.clip(np.rint(P[:, 0]).astype(int), 0, W - 1)
            yi = np.clip(np.rint(P[:, 1]).astype(int), 0, H - 1)
            ok &= occ[yi, xi] == 0
        if ok.any():
            vals.append(_sample_lab(lab, P[ok][None])[0])
    if not vals:
        return None
    return np.median(np.vstack(vals), 0)


def _trace_fit(R, offs, ts, f0, f1, base, c):
    """Owner point 8 (follow the floor line's angle): along the run, the strongest edge within +-trace_share x the plinth
    height of the chosen line, per column; a straight line through those points (least squares, points > 2 px off
    dropped, twice). Kept only if >= trace_min_cols of the columns found the edge and the new line is still a clear line
    (>= 0.8 x the chosen line's response). Returns (f0, f1, report)."""
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    # 1. tilt: the agent's lines (and so the vanishing point) can be off; keep the seam's mean height (+-mid_share x
    #    height) but let the two ends move apart by up to +-tilt_share x height each, best median response wins
    h = max((f0 + f1) / 2, 1.0)
    g = np.arange(-c["tilt_share"] * h, c["tilt_share"] * h + 1e-9, 1.0)
    d0, d1 = np.meshgrid(g, g, indexing="ij")
    d0, d1 = d0.ravel(), d1.ravel()
    ok = (np.abs((d0 + d1) / 2) <= c["mid_share"] * h)
    c0, c1 = f0 + d0[ok], f1 + d1[ok]
    ok2 = (np.minimum(c0, c1) >= max(c["min_plinth_px"], offs[0])) & (np.maximum(c0, c1) <= offs[-1])
    tilt = None
    if ok2.any():
        sc2 = _path_scores(R, offs, c0[ok2], c1[ok2], ts)
        s_old = _path_scores(R, offs, np.array([f0]), np.array([f1]), ts)[0]
        if np.isfinite(sc2).any() and np.nanmax(sc2) > s_old:
            kk = int(np.nanargmax(sc2))
            n0, n1 = float(c0[ok2][kk]), float(c1[ok2][kk])
            # never trade a line that passes the visibility tests for one that does not
            if not _judge(R, offs, ts, n0, n1, base, c)[0] or _judge(R, offs, ts, f0, f1, base, c)[0]:
                tilt = [round(n0 - f0, 1), round(n1 - f1, 1)]
                f0, f1 = n0, n1
    o_line = f0 + (f1 - f0) * tt
    w = max(c["tilt_px"] + 1, c["trace_share"] * (f0 + f1) / 2)
    pts_t, pts_o = [], []
    for i_, o_ in enumerate(o_line):
        m = np.abs(offs - o_) <= w
        r = R[i_, m]
        if not np.isfinite(r).any() or np.nanmax(r) < c["min_resp"]:
            continue
        pts_t.append(tt[i_])
        pts_o.append(offs[m][int(np.nanargmax(r))])
    out = {"cols": len(pts_t), "of": len(ts), "tilt_moved_px": tilt}
    if len(pts_t) < max(4, c["trace_min_cols"] * len(ts)):
        out["used"] = False
        return f0, f1, out
    T, O = np.array(pts_t), np.array(pts_o)
    keep = np.ones(len(T), bool)
    for _ in range(3):
        A = np.vstack([np.ones(keep.sum()), T[keep]]).T
        a, b = np.linalg.lstsq(A, O[keep], rcond=None)[0]
        res = np.abs(O - (a + b * T))
        keep = res <= 2.0
        if keep.sum() < max(4, c["trace_min_cols"] * len(ts)):
            out["used"] = False
            return f0, f1, out
    n0, n1 = float(a), float(a + b)
    s_old = _path_scores(R, offs, np.array([f0]), np.array([f1]), ts)[0]
    s_new = _path_scores(R, offs, np.array([n0]), np.array([n1]), ts)[0]
    if not np.isfinite(s_new) or s_new < 0.8 * s_old or min(n0, n1) < c["min_plinth_px"] \
            or (_judge(R, offs, ts, n0, n1, base, c)[0] and not _judge(R, offs, ts, f0, f1, base, c)[0]):
        out["used"] = False
        return f0, f1, out
    out.update({"used": True, "moved_px": [round(n0 - f0, 1), round(n1 - f1, 1)]})
    return n0, n1, out


def _select_t9e(rep, run, p, q, u, nrm, hm, e0, e1, oi, sc_, base, best, R, offs, ts, lab, occ, W, H, c):
    """Owner point 2 (the bottom edge lies on the plinth-floor seam, not down in the tiles, not halfway up).
    Candidate floor lines are the TRUE local peaks of the seam response over the heights (a peak at the end of the
    height range is not an edge: T9 took the range floor on hp08 / hp03, halfway up the plinth). From the top, the
    first peak that passes the visibility tests is the floor (T9: a tile joint, mat or table edge further down must not
    win) - unless a passing edge further down is >= shade_ratio x stronger AND steps the same way (darker -> lighter
    or lighter -> darker): then the first edge is shading inside the plinth (the shadow under the doors, hp08: L 70
    -> 88 -> 130) and the stronger edge is the floor. A mat or table edge steps back the other way (floor lighter
    than the plinth, mat darker). The two ends are then re-fitted to the photo (owner point 8: the floor line's angle)."""
    ks = {}
    for k in range(len(sc_)):
        if np.isfinite(sc_[k]) and (oi[k] not in ks or sc_[k] > sc_[ks[oi[k]]]):
            ks[oi[k]] = k
    levels = sorted(ks)
    if not levels:
        rep["reason"] = "floor band outside the photo or hidden"
        return rep
    s_o = np.array([sc_[ks[i]] for i in levels])
    peaks = []
    for n_, i in enumerate(levels):
        if n_ < 1 or n_ > len(levels) - 2:
            continue
        lo_ = s_o[max(0, n_ - 2):n_]
        hi_ = s_o[n_ + 1:n_ + 3]
        if s_o[n_] < lo_.max() or s_o[n_] < hi_.max():
            continue
        why, ch, sup, vis = _judge(R, offs, ts, float(e0[ks[i]]), float(e1[ks[i]]), base, c)
        if not why:
            peaks.append(ks[i])

    def step(k):
        a = _region(lab, p, q, nrm, ts, e0[k], e1[k], -4, -1, W, H, c, occ)
        b = _region(lab, p, q, nrm, ts, e0[k], e1[k], 1, 4, W, H, c, occ)
        return 0.0 if a is None or b is None else float(b[0] - a[0])

    def shadow_over(k, j):
        """Is edge k shading on the plinth itself, with the plinth going on down to edge j? The rows above k (A) are
        the darkest of the three - the shadow under the doors - and the same material as the rows between k and j
        (B: a / b within shade_chroma, L higher by >= shade_dl), and B differs from the rows under j (C, dE >=
        shade_de), so j is a real change of surface: hp08 (A L 60-70, B 85-100, C 108-130), own_hob_low (A 60, B 86,
        C floor). Not skipped: a plinth over a lighter floor with a tile joint further down (B and C both floor,
        bs05), a dark mat below (A is not the darkest: tests/test_plinth.py), or a dark joint line at k (sh08)."""
        ek, ej = (e0[k] + e1[k]) / 2, (e0[j] + e1[j]) / 2
        A = _region(lab, p, q, nrm, ts, np.float64(0), np.float64(0), c["cp_skip_px"], max(c["cp_skip_px"], ek - 2),
                    W, H, c, occ)
        B = _region(lab, p, q, nrm, ts, e0[k], e1[k], 2, max(2.0, ej - ek - 2), W, H, c, occ)
        Cc = _region(lab, p, q, nrm, ts, e0[j], e1[j], 2, max(4.0, 0.5 * (ej - ek)), W, H, c, occ)
        if A is None or B is None or Cc is None:
            return False
        # a dark line AT the edge (the shadow gap of a plinth-floor joint, sh08) is a seam, never shading
        mid = [_region(lab, p, q, nrm, ts, e0[k], e1[k], o, o, W, H, c, occ) for o in (-2, -1, 0, 1, 2)]
        na = _region(lab, p, q, nrm, ts, e0[k], e1[k], -7, -4, W, H, c, occ)
        nb = _region(lab, p, q, nrm, ts, e0[k], e1[k], 4, 7, W, H, c, occ)
        if na is not None and nb is not None and all(m is not None for m in mid):
            if min(m[0] for m in mid) <= min(na[0], nb[0]) - c["shade_dl"]:
                return False
        return bool(B[0] - A[0] >= c["shade_dl"] and Cc[0] - A[0] >= c["shade_dl"]
                    and np.linalg.norm(A[1:] - B[1:]) <= c["shade_chroma"]
                    and np.linalg.norm(B - Cc) >= c["shade_de"])

    rep["edges_px"] = [round(float((e0[x] + e1[x]) / 2), 1) for x in peaks]
    if peaks:
        k = peaks[0]
        shaded = []
        while True:
            later = sorted([x for x in peaks if (e0[x] + e1[x]) > (e0[k] + e1[k])], key=lambda x: e0[x] + e1[x])
            if not later:
                break
            j = max(later, key=lambda x: sc_[x])
            if sc_[j] >= c["shade_ratio"] * sc_[k] and step(j) * step(k) > 0:
                shaded.append(round(float((e0[k] + e1[k]) / 2), 1))
                k = j
                continue
            nxt = next((x for x in later if shadow_over(k, x)), None)
            if nxt is not None:
                shaded.append(round(float((e0[k] + e1[k]) / 2), 1))
                k = nxt
                continue
            break
        rep["shading_edges_skipped_px"] = shaded
    else:
        k = int(np.nanargmax(sc_))
    f0, f1 = float(e0[k]), float(e1[k])
    if peaks:
        f0, f1, rep["angle_fit"] = _trace_fit(R, offs, ts, f0, f1, base, c)
    why, ch, sup, vis = _judge(R, offs, ts, f0, f1, base, c)
    em = (f0 + f1) / 2
    mu_p = _region(lab, p, q, nrm, ts, np.float64(0), np.float64(0), c["cp_skip_px"],
                   max(c["cp_skip_px"], em - 2), W, H, c, occ)
    mu_f = _region(lab, p, q, nrm, ts, f0, f1, 2, max(c["cp_floor_min_px"], c["cp_floor_share"] * em), W, H, c, occ)
    rep.update({"floor": [(p + f0 * nrm).round(1).tolist(), (q + f1 * nrm).round(1).tolist()],
                "height_px": [round(f0, 1), round(f1, 1)],
                "height_ratio": round(em / hm, 3),
                "resp": round(ch, 2), "resp_best": round(best, 2), "band_median": round(base, 2),
                "prominence": round(ch / max(base, 1e-6), 2), "support": round(sup, 2),
                "visible": round(vis, 2), "hm": round(hm, 1),
                "lab_plinth": None if mu_p is None else mu_p.round(1).tolist(),
                "lab_floor": None if mu_f is None else mu_f.round(1).tolist()})
    if why:
        rep["reason"] = ", ".join(why)
        return rep
    rep["accepted"] = True
    return rep


def _seg_x(a, b, c_, d):
    """Intersection of the infinite lines a-b and c-d, or None."""
    A = np.array([b - a, c_ - d]).T
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    t = np.linalg.solve(A, c_ - a)
    return a + t[0] * (b - a)


class _Pl:
    """One plinth being finished: top line T0-T1 and floor line F0-F1, ends as parameters s on the top line."""

    def __init__(self, r, hm):
        self.r = r
        self.T0, self.T1 = (np.array(x, float) for x in r["top"])
        self.F0, self.F1 = (np.array(x, float) for x in r["floor"])
        self.L = float(np.hypot(*(self.T1 - self.T0)))
        self.u = (self.T1 - self.T0) / max(self.L, 1e-9)
        self.s = [0.0, self.L]
        self.hm = hm
        self.mu_p = np.array(r.get("lab_plinth") or [np.nan] * 3, float)
        self.mu_f = np.array(r.get("lab_floor") or [np.nan] * 3, float)
        self.ends = [{"action": "kept"}, {"action": "kept"}]
        self.corner = [None, None]

    def top(self, s):
        return self.T0 + s * self.u

    def floor(self, s):
        return self.F0 + (s / max(self.L, 1e-9)) * (self.F1 - self.F0)


def _band_colour(lab, pl, s, W, H, c):
    t, f = pl.top(s), pl.floor(s)
    pts = np.array([t + a * (f - t) for a in (0.3, 0.45, 0.6, 0.75)])
    if not _inside(pts, W, H, c["border_px"]).all():
        return None
    return np.median(_sample_lab(lab, pts[None])[0], 0)


def _stopper(parts, pl, s):
    """A map part over the plinth band at s: (id, passable) or None. Panels never stop a plinth (it runs under /
    behind them, owner point 4). A part whose bottom stays above the floor line - a built-in dishwasher whose door
    reaches into the band - is passed: the plinth runs on behind it (owner points 6, 7). A part down to the floor
    (a free-standing cooker, a fridge, a tall unit) stops it, as does a plinth already in the map."""
    t, f = pl.top(s), pl.floor(s)
    for fid, typ, kind, q in parts:
        if kind == "panel":
            continue
        qq = q.astype(np.float32)
        if not any(cv2.pointPolygonTest(qq, (float(m[0]), float(m[1])), False) >= 0
                   for m in (t + 0.15 * (f - t), t + 0.5 * (f - t))):
            continue
        if typ == "plinth":
            return fid, False
        bot = _y_at(q[3], q[2], float(f[0]))
        return fid, bool(bot < f[1] - 0.3 * max(f[1] - t[1], 1.0))
    return None


def _walk(lab, parts, pl, side, W, H, c):
    """Find one end (side 0 = start, 1 = end) from the photo: extend outward while the band keeps the plinth's colour
    (through panels and built-in appliances), trim inward while it shows floor (owner points 4, 5: reach the corner,
    do not overshoot the cabinet end)."""
    sgn = -1.0 if side == 0 else 1.0
    s_end = pl.s[side]
    step = c["end_step_px"]
    contrast = float(np.linalg.norm(pl.mu_p - pl.mu_f))
    if not contrast >= c["end_min_contrast"]:
        return s_end, {"action": "kept", "why": "plinth and floor colours too close (dE %.1f)" % contrast}

    lim_p = c["end_de"]
    lim_f = max(c["end_de"], 0.5 * contrast)
    nrm = np.array([-pl.u[1], pl.u[0]])

    def seam(s):
        f = pl.floor(s)
        a = _sample_lab(lab, np.array([[f - k * nrm for k in (2, 3, 4)]]))[0][:, 0]
        b = _sample_lab(lab, np.array([[f + k * nrm for k in (2, 3, 4)]]))[0][:, 0]
        return abs(float(np.median(b) - np.median(a))) >= c["min_resp"]

    def look(s):
        """'plinth' / 'floor' / 'other' (neither: a dark corner, a wall, an object) / None (outside the photo).
        'plinth' needs the plinth's own colour (dE <= end_de) AND the floor seam under it."""
        col = _band_colour(lab, pl, s, W, H, c)
        if col is None:
            return None
        dp, df = np.linalg.norm(col - pl.mu_p), np.linalg.norm(col - pl.mu_f)
        if dp < df and dp <= lim_p and seam(s):
            return "plinth"
        if df < dp and df <= lim_f:
            return "floor"
        return "other"

    # outward: while the band keeps the plinth's colour (or passes behind a built-in appliance)
    reach = c["end_reach"] * pl.hm
    last, miss, bridged, s, free_from = s_end, 0, [], s_end, s_end
    while abs(s - free_from) < reach:
        s += sgn * step
        st = _stopper(parts, pl, s)
        if st is not None:
            if st[1]:
                if st[0] not in bridged:
                    bridged.append(st[0])
                last, miss, free_from = s, 0, s
                continue
            break
        lk = look(s)
        if lk is None:
            break
        if lk == "plinth":
            last, miss = s, 0
        else:
            miss += 1
            if miss > c["end_gap_steps"]:
                break
    if abs(last - s_end) > 2 * step:
        return last, {"action": "extended", "px": round(abs(last - s_end), 1), "bridged": bridged}
    # inward: trim only where the band clearly shows FLOOR (the plinth ends before the cabinet end); the photo frame,
    # a dark corner or an object is no reason to trim
    lim = c["end_trim"] * pl.hm
    s, n_floor = s_end, 0
    while abs(s - s_end) < lim:
        if look(s) != "floor":
            break
        n_floor += 1
        s -= sgn * step
    if n_floor >= 2 and abs(s - s_end) > 2 * step:
        return s, {"action": "trimmed", "px": round(abs(s - s_end), 1)}
    return s_end, {"action": "kept"}


def finish_t9e(spec, accepted, lab, W, H, c):
    """Ends (photo), merges across built-in appliances, corners. accepted: list of (search report, hm)."""
    Q = _quads(spec)
    parts = [(f["id"], f.get("type", "front"), f.get("kind"), np.asarray(Q[f["id"]], float))
             for f in spec["fronts"] if f["id"] in Q]
    pls = [_Pl(r, hm) for r, hm in accepted]
    for pl in pls:
        for side in (0, 1):
            pl.s[side], pl.ends[side] = _walk(lab, parts, pl, side, W, H, c)
    # merge colinear neighbours that now touch or overlap (one plinth under a run broken by a built-in appliance)
    merged = True
    while merged:
        merged = False
        for a in pls:
            for b in pls:
                if a is b:
                    continue
                ang = np.degrees(np.arccos(np.clip(abs(a.u @ b.u), -1, 1)))
                if ang > c["join_deg"]:
                    continue
                ea, sb = a.top(a.s[1]), b.top(b.s[0])
                gap = (sb - ea) @ a.u
                nrm = np.array([-a.u[1], a.u[0]])
                tol = max(c["join_tol_min_px"], c["join_tol_frac"] * a.hm)
                fa, fb = a.floor(a.s[1]), b.floor(b.s[0])
                ahead = (sb - a.top(a.s[0])) @ a.u > 0 and (b.top(b.s[1]) - ea) @ a.u > 0
                if ahead and gap <= c["end_step_px"] * 2 and abs((sb - ea) @ nrm) <= tol \
                        and abs((fb - fa) @ nrm) <= 2 * tol:
                    pts_t = np.array([a.top(a.s[0]), a.top(a.s[1]), b.top(b.s[0]), b.top(b.s[1])])
                    pts_f = np.array([a.floor(a.s[0]), a.floor(a.s[1]), b.floor(b.s[0]), b.floor(b.s[1])])
                    r = dict(a.r)
                    r["parts"] = a.r["parts"] + b.r["parts"]
                    r["top"] = [pts_t[0].tolist(), pts_t[3].tolist()]
                    r["floor"] = [pts_f[0].tolist(), pts_f[3].tolist()]
                    m = _Pl(r, (a.hm + b.hm) / 2)
                    m.ends = [a.ends[0], b.ends[1]]
                    m.merged = getattr(a, "merged", [a.r.get("id_run", "")]) + [b.r.get("id_run", "")]
                    pls = [x for x in pls if x is not a and x is not b] + [m]
                    merged = True
                    break
            if merged:
                break
    # corners (owner point 5): two plinths at an angle whose ends lie near the crossing of their floor lines meet there
    for i, a in enumerate(pls):
        for b in pls[i + 1:]:
            ang = np.degrees(np.arccos(np.clip(abs(a.u @ b.u), -1, 1)))
            if ang <= c["join_deg"]:
                continue
            xb = _seg_x(a.F0, a.F1, b.F0, b.F1)
            xt = _seg_x(a.T0, a.T1, b.T0, b.T1)
            if xb is None or xt is None:
                continue
            sa, sb_ = float((xt - a.T0) @ a.u), float((xt - b.T0) @ b.u)
            ia = 0 if abs(sa - a.s[0]) < abs(sa - a.s[1]) else 1
            ib = 0 if abs(sb_ - b.s[0]) < abs(sb_ - b.s[1]) else 1
            ra = c["corner_reach"] * a.hm
            rb = c["corner_reach"] * b.hm
            # the corner must lie outside (or just inside) both plinths' ends, within reach of each
            out_a = (sa - a.s[ia]) * (1 if ia == 1 else -1)
            out_b = (sb_ - b.s[ib]) * (1 if ib == 1 else -1)
            seam = xb - xt
            hmean = (np.linalg.norm(a.floor(sa) - a.top(sa)) + np.linalg.norm(b.floor(sb_) - b.top(sb_))) / 2
            upright = np.degrees(np.arctan2(abs(seam[0]), abs(seam[1]))) <= c["corner_max_lean_deg"]
            sized = 0.4 * hmean <= np.linalg.norm(seam) <= 2.5 * hmean
            if upright and sized and -c["corner_in_share"] * ra <= out_a <= ra \
                    and -c["corner_in_share"] * rb <= out_b <= rb:
                a.s[ia], b.s[ib] = sa, sb_
                a.corner[ia] = b.corner[ib] = (xt, xb)
                a.ends[ia] = dict(a.ends[ia], action="corner")
                b.ends[ib] = dict(b.ends[ib], action="corner")
    return pls


def _convex(lines, sides):
    from engine.harness import quads
    try:
        q = quads({"lines": lines, "fronts": [{"id": "x", "sides": sides}]})["x"]
    except Exception:
        return False
    def cross(u_, v_):
        return float(u_[0] * v_[1] - u_[1] * v_[0])
    cr = [cross(q[(i + 1) % 4] - q[i], q[(i + 2) % 4] - q[(i + 1) % 4]) for i in range(4)]
    return all(x > 0 for x in cr) or all(x < 0 for x in cr)


def _line_through(a, b, ext=1.0):
    d = b - a
    if np.hypot(*d) < 4:
        n = d / max(np.hypot(*d), 1e-9)
        b = a + 6 * n
        d = b - a
    return [(a - ext * d).round(2).tolist(), (b + ext * d).round(2).tolist()]


def add_plinths(spec, img, cfg=None):
    """Returns (new_spec, report). spec is not changed. With cfg["enabled"] false: unchanged copy, empty report."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    new = copy.deepcopy(spec)
    rep = {"rule": "plinth_rule", "version": __version__, "geometry": c["geometry"], "runs": []}
    if not c["enabled"]:
        return new, rep
    H, W = img.shape[:2]
    Q = _quads(spec)
    rows = floor_row(spec, Q, H, c)
    runs = build_runs(rows, c)
    Lw = work_image(img, c["image"])
    lab = _lab(img) if c["geometry"] == "T9e" else None
    occ = _occ_mask(spec, img.shape)
    ids = {f["id"] for f in spec["fronts"]}
    accepted = []
    for run in runs:
        if all(x["f"].get("type", "front") in c["standalone_types"] for x in run):
            rep["runs"].append({"parts": [x["f"]["id"] for x in run], "accepted": False,
                                "reason": "appliance on its own (stands on the floor)"})
            continue
        r = search_floor(run, Lw, occ, W, H, c, lab)
        rep["runs"].append(r)
        if r["accepted"]:
            accepted.append((run, r))
    n = 0

    def next_id():
        nonlocal n
        n += 1
        pid = f"PL{n}"
        while pid in ids or pid + "_t" in new["lines"] or pid + "_b" in new["lines"]:
            n += 1
            pid = f"PL{n}"
        ids.add(pid)
        return pid

    if c["geometry"] != "T9e":
        for run, r in accepted:
            pid = next_id()
            first, last = run[0]["f"], run[-1]["f"]
            bots = {f["sides"][2] for f in (x["f"] for x in run)}
            if len(bots) == 1:
                top = bots.pop()
            else:
                top = pid + "_t"
                new["lines"][top] = r["top"]
            bot = pid + "_b"
            new["lines"][bot] = r["floor"]
            new["fronts"].append({"id": pid, "type": "plinth", "kind": "plinth", "plinth": "auto",
                                  "group": first.get("group", "B"), "run": pid,
                                  "sides": [top, last["sides"][1], bot, first["sides"][3]],
                                  "source": f"plinth_rule {__version__}"})
            r["id"] = pid
        return new, rep
    groups = {r["parts"][0]: run[0]["f"].get("group", "B") for run, r in accepted}
    pls = finish_t9e(spec, [(r, r["hm"]) for run, r in accepted], lab, W, H, c)
    pls.sort(key=lambda pl: float(min(pl.top(pl.s[0])[0], pl.top(pl.s[1])[0])))
    corner_lines = {}
    out = []
    for pl in pls:
        pid = next_id()
        a, b = pl.top(pl.s[0]), pl.top(pl.s[1])
        fa, fb = pl.floor(pl.s[0]), pl.floor(pl.s[1])
        new["lines"][pid + "_t"] = _line_through(a, b, 0.25)
        new["lines"][pid + "_b"] = _line_through(fa, fb, 0.25)
        sides = []
        for side, (tp, fp) in enumerate(((a, fa), (b, fb))):
            if pl.corner[side] is not None:
                key = tuple(np.round(pl.corner[side][1], 1))
                if key not in corner_lines:
                    cname = pid + ("_l" if side == 0 else "_r")
                    corner_lines[key] = cname
                    new["lines"][cname] = _line_through(pl.corner[side][0], pl.corner[side][1], 0.5)
                sides.append(corner_lines[key])
            else:
                cname = pid + ("_l" if side == 0 else "_r")
                new["lines"][cname] = _line_through(tp, fp, 0.5)
                sides.append(cname)
        if a[0] > b[0]:                                  # keep [top, right, bottom, left] in the photo
            sides = sides[::-1]
        if not _convex(new["lines"], [pid + "_t", sides[1], pid + "_b", sides[0]]):
            for side, (tp, fp) in enumerate(((a, fa), (b, fb))):     # corner line unusable here: own end lines
                cname = pid + ("_l" if side == 0 else "_r")
                new["lines"][cname] = _line_through(tp, fp, 0.5)
            sides = [pid + "_l", pid + "_r"] if a[0] <= b[0] else [pid + "_r", pid + "_l"]
            pl.corner = [None, None]
            pl.ends = [dict(e, action="kept" if e.get("action") == "corner" else e["action"]) for e in pl.ends]
        new["fronts"].append({"id": pid, "type": "plinth", "kind": "plinth", "plinth": "auto",
                              "group": groups.get(pl.r["parts"][0], "B"), "run": pid,
                              "sides": [pid + "_t", sides[1], pid + "_b", sides[0]],
                              "source": f"plinth_rule {__version__}"})
        out.append({"id": pid, "parts": pl.r["parts"], "ends": pl.ends,
                    "corner": [x is not None for x in pl.corner]})
    for run, r in accepted:
        r["id"] = next((o["id"] for o in out if r["parts"][0] in o["parts"]), None)
    rep["plinths"] = out
    return new, rep
