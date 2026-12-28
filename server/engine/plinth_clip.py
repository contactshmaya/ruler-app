__version__ = "T-147"
"""A front never paints over a measured plinth (T-147, the D-288 mirror; CTO call 2026-12-28).

D-288 says a plinth never draws over a front. This is the other half: where a painted front's quad runs down past the
top line of a plinth part (the automatic map drew the front to the photo border, or past the door bottom), the front's
painted bottom stops at that plinth's top line - but only where the photo itself shows the front ending there.
Case: the owner's high-angle demo photo, door B11, drawn to the photo border, so its paint covered the run-on plinth
(T-143) at about (1546, 1467).

How (render only; the saved map and the quote are not changed):
- Candidates: painted fronts with a map group (type "front", not a side / end panel - those run down to the floor beside the plinth - and
  not a plinth) whose bottom side is not a line another front uses as its top (a front under it: not the bottom row),
  and a plinth part whose top line lies inside the front: the front's quad reaches more than MIN_VIEW_PX below the
  plinth's top line within the plinth's span.
- The photo must show the edge there ("measured with confidence", the T-144 pattern): COLS samples along the plinth's
  top line over the overlap (SPAN of it, never extrapolated). Each sample reads a profile at right angles to the line:
  the face's colour (median a few px above the line, inside the front) against the plinth's colour (median in the
  plinth band under the line), MIN_CONTRAST apart. In each column the edge is where RUN_VIEW_PX samples in a row turn
  plinth-like; a column agrees when that edge lies within TOL_VIEW_PX of the plinth's line and no face-like run comes
  back under it inside the plinth band (the colour check that stands in for T-144's paint-back: if the face goes on
  under the line, the front really does run down there and nothing is cut). Then, as T-144: at least MIN_AGREE of the
  columns agree, the straight line fitted through their edges has rms <= MAX_RMS_VIEW and sits within TOL_VIEW_PX of
  the plinth's line at both ends of the measured part, and under MAX_OCC of the samples are behind an occluder.
- Bounds on the cut itself: only the bottom moves, upward along the front's own left and right side lines (top and
  sides never move); the cut is at most MAX_H_SHARE of the front's height; inside the photo the clipped quad never reaches past the
  old one (a corner may move off the photo, as B11's on the photo border); the cut may not reach into the
  photo outside the plinth's span by more than MIN_VIEW_PX (a front wider than its plinth is not cut beside it).
- The clip: in the render copy of the map the front's bottom side is the plinth's top line (a new line key
  "t147_<id>_b"). So the engine draws the plinth there, as under the other fronts, and the D-47 mask, the D-115 edge
  limit and the 0.00 % bleed assert all follow the clipped quad. Where the guard refuses, nothing changes and the report
  says why; the job carries a flag.
All sizes in "view px" are on a 1366 pt wide view (the T-144 convention), scaled to the photo.
Bounds and their reasons (T-147 bench over all maps, CTO card): see the constants.
"""
import copy

import cv2
import numpy as np

from engine.quads import intersect, quads
from engine.worktop_band import _dist, _lab, _occ_polys, _in_polys, _robust_fit, _sample

VIEW_W = 1366.0
COLS = 25
SPAN = (0.10, 0.90)          # sampled share of the overlap (never extrapolated past it)
MIN_VIEW_PX = 4.0            # the front reaches at most this far under the plinth's top line: nothing to cut (T-144's
                             # MIN_VIEW_PX: under it is the line finder's own error on true lines, 2-3.5 view px; the
                             # T-147 bench's owner-verified maps overlap their plinths by 2.1-3.9 view px)
TOL_VIEW_PX = 3.0            # the photo's edge within this of the plinth's line counts as "the front ends there"
                             # (= T-144's line-finder error on true lines, 2-3.5 view px)
MAX_RMS_VIEW = 2.0           # T-144: the fitted edge is a straight line
MIN_AGREE = 0.6              # T-144
MAX_OCC = 0.25               # T-144
MIN_CONTRAST = 6.0           # face vs plinth colour (T-144's MIN_CONTRAST, same chroma-weighted Lab distance)
MAX_H_SHARE = 0.25           # the cut (deepest point under the plinth line) is at most this share of the front's height
MIN_LEN_VIEW_PX = 12.0       # an overlap shorter than this along the plinth cannot be measured: refused
RUN_VIEW_PX = 1.5            # samples in a row that mark plinth (2 px on a 2000 px photo)
SCAN_VIEW_PX = 8.0           # the profile starts this far above the plinth's line (inside the front)
FACE_VIEW_PX = (3.0, 10.0)   # the face's colour: median of this band above the line
BAND_SHARE = 0.8             # the plinth band read under the line: this share of the plinth's height there


def _unit(a, b):
    d = np.asarray(b, float) - np.asarray(a, float)
    L = float(np.linalg.norm(d))
    return (d / L if L > 1e-9 else np.array([1.0, 0.0])), L


def _clip_poly(poly, n, c):
    """Sutherland-Hodgman: the part of poly where p . n >= c."""
    out = []
    P = [np.asarray(p, float) for p in poly]
    for i in range(len(P)):
        a, b = P[i], P[(i + 1) % len(P)]
        da, db = float(a @ n) - c, float(b @ n) - c
        if da >= 0:
            out.append(a)
        if (da >= 0) != (db >= 0):
            out.append(a + (b - a) * (da / (da - db)))
    return out


def _box(poly, W, H):
    for n, c in ((np.array([1.0, 0]), 0.0), (np.array([-1.0, 0]), -(W - 1.0)),
                 (np.array([0, 1.0]), 0.0), (np.array([0, -1.0]), -(H - 1.0))):
        poly = _clip_poly(poly, n, c)
        if not poly:
            break
    return poly


def _plinth_frame(q):
    """Plinth quad [TL, TR, BR, BL] -> (origin, u along the top line, n down into the plinth, top length)."""
    TL, TR, BR, BL = (np.asarray(p, float) for p in q)
    u, L = _unit(TL, TR)
    n = np.array([-u[1], u[0]])
    if float((0.5 * (BL + BR) - TL) @ n) < 0:
        n = -n
    return TL, u, n, L


def _is_plinth(f):
    return "plinth" in (f.get("type"), f.get("kind"))


def candidates(map_doc, paints=None, Q=None):
    """Painted fronts that may be cut: type "front" (a side / end panel runs to the floor beside the plinth), 4 sides,
    a bottom side no other front uses as its top side (the bottom row; a "~" line never), and a map group (as T-144:
    a front without a group - hand / owner-verified maps, a front the editor added - is never touched; those lines are
    the owner's truth). The bottom may be a fixed line: B11's is the photo border (the line itself never moves)."""
    fronts = map_doc.get("fronts") or []
    tops = {(f.get("sides") or [None])[0] for f in fronts if not _is_plinth(f)}
    out = []
    for f in fronts:
        s = f.get("sides") or []
        if len(s) != 4 or _is_plinth(f) or f.get("type", "front") != "front" or f.get("kind") == "panel":
            continue
        if paints is not None and not paints(f):
            continue
        if not f.get("group") or s[2] in tops or "~" in s[2]:
            continue
        if Q is not None and f.get("id") not in Q:
            continue
        out.append(f)
    return out


def overlap(fq, pq, W, H, scale):
    """How the front quad fq reaches under the plinth quad pq's top line, inside the photo. Returns None when it does
    not reach more than MIN_VIEW_PX, else {s0, s1 (span along the top line), depth_px, outside_px}."""
    O, u, n, L = _plinth_frame(pq)
    c0 = float(O @ n)
    below = _clip_poly(list(fq), n, c0 + MIN_VIEW_PX * scale)        # deeper than the noise floor
    below = _box(below, W, H) if below else []
    if len(below) < 3:
        return None
    tol = MIN_VIEW_PX * scale
    cu = float(O @ u)
    inside = _clip_poly(_clip_poly(below, u, cu - tol), -u, -(cu + L + tol))
    left = _clip_poly(below, -u, -(cu - tol))
    right = _clip_poly(below, u, cu + L + tol)
    out_px = 0.0
    for part in (left, right):
        if len(part) >= 3:
            out_px = max(out_px, max(float(p @ n) - c0 for p in part))
    if len(inside) < 3:
        return {"s0": 0.0, "s1": 0.0, "depth_px": 0.0, "outside_px": out_px}
    ss = [float(p @ u) - cu for p in inside]
    return {"s0": max(0.0, min(ss)), "s1": min(L, max(ss)),
            "depth_px": max(float(p @ n) - c0 for p in inside), "outside_px": out_px}


def measure(lab, fq, pq, ov, occ, scale):
    """Does the photo show the front ending on the plinth's top line over the overlap? -> dict with ok / why."""
    H, W = lab.shape[:2]
    O, u, n, L = _plinth_frame(pq)
    TL, TR, BR, BL = (np.asarray(p, float) for p in pq)
    s0, s1 = ov["s0"], ov["s1"]
    rep = {"span_px": round(s1 - s0, 1)}
    if s1 - s0 < MIN_LEN_VIEW_PX * scale:
        return dict(rep, ok=False, why="overlap too short to measure")
    ts = s0 + (s1 - s0) * np.linspace(SPAN[0], SPAN[1], COLS)
    P = O + ts[:, None] * u
    inph = (P[:, 0] >= 1) & (P[:, 0] <= W - 2) & (P[:, 1] >= 1) & (P[:, 1] <= H - 2)
    # the plinth's height at each sample (top line -> its bottom side, along n)
    bu, _ = _unit(BL, BR)
    bn = np.array([-bu[1], bu[0]])
    denom = float(n @ bn)
    ph = np.abs(((BL - P) @ bn) / denom) if abs(denom) > 1e-6 else np.full(len(P), 0.0)
    step = 0.5
    up = SCAN_VIEW_PX * scale
    offs = np.arange(-up, up + 1e-9, step)
    prof = _sample(lab, P[:, None, :] + offs[None, :, None] * n[None, None, :])          # COLS x K x 3
    fa = (offs >= -FACE_VIEW_PX[1] * scale) & (offs <= -FACE_VIEW_PX[0] * scale)
    face_in = _in_polys([fq], P[:, None, :] + offs[None, fa, None] * n).all(axis=1)
    occd = _in_polys(occ, P) if occ else np.zeros(len(P), bool)
    use = inph & face_in & ~occd & (ph >= 2.0)
    rep["occluded"] = round(float(occd.mean()), 2)
    if rep["occluded"] >= MAX_OCC:
        return dict(rep, ok=False, why="occluded")
    if use.sum() < max(4, MIN_AGREE * COLS * 0.5):
        return dict(rep, ok=False, why="too few columns to read")
    band = np.zeros(prof.shape[:2], bool)
    for i in range(len(P)):
        band[i] = (offs >= 1.0) & (offs <= max(1.0, BAND_SHARE * ph[i]))
    face = np.median(prof[use][:, fa].reshape(-1, 3), axis=0)
    pl = np.median(prof[use][band[use]].reshape(-1, 3), axis=0)
    contrast = float(_dist(face[None], pl)[0])
    rep["contrast"] = round(contrast, 1)
    if contrast < MIN_CONTRAST:
        return dict(rep, ok=False, why="face and plinth look alike")
    plike = _dist(prof, pl) < _dist(prof, face)
    run = max(2, int(round(RUN_VIEW_PX * scale / step)))
    tol = TOL_VIEW_PX * scale
    edge = np.full(len(P), np.nan)
    agree = np.zeros(len(P), bool)
    for i in np.nonzero(use)[0]:
        lim = offs <= max(1.0, BAND_SHARE * ph[i])
        pi = plike[i] & lim
        k = next((j for j in range(len(offs) - run + 1) if pi[j:j + run].all()), None)
        if k is None:
            continue
        edge[i] = offs[k]
        under = (~plike[i]) & lim & (offs > offs[k])
        back = any(under[j:j + run].all() for j in range(len(offs) - run + 1))
        agree[i] = abs(edge[i]) <= tol and not back
    rep["agree"] = round(float(agree.sum() / max(1, use.sum())), 2)
    if rep["agree"] < MIN_AGREE:
        return dict(rep, ok=False, why="photo edge not on the plinth line")
    a, b, keep, rms = _robust_fit(ts[agree], edge[agree], tol)
    rep["rms_px"] = round(rms, 2)
    ends = [a + b * ts[agree].min(), a + b * ts[agree].max()]
    rep["fit_off_px"] = [round(float(e), 1) for e in ends]
    if rms > MAX_RMS_VIEW * scale:
        return dict(rep, ok=False, why="not straight")
    if max(abs(e) for e in ends) > tol:
        return dict(rep, ok=False, why="fitted edge off the plinth line")
    return dict(rep, ok=True)


def _side_cut(top_c, old_c, new_c, W, H):
    """px the bottom corner moves up its side (only the part inside the photo counts; a corner off the photo moves
    nothing visible)."""
    seg = [p for p in (np.asarray(top_c, float), np.asarray(old_c, float)) if 0 <= p[0] <= W - 1 and 0 <= p[1] <= H - 1]
    d = old_c - top_c
    L = float(np.linalg.norm(d))
    if L < 1e-6:
        return 0.0
    t_new = float((new_c - top_c) @ d) / (L * L)
    t_end = min(1.0, max(float((np.asarray(q) - top_c) @ d) / (L * L) for q in seg)) if seg else 1.0
    return max(0.0, (t_end - min(t_new, t_end)) * L)


def _raster(q, W, H):
    m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(q, float) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
    return m


def _adds_px(old_q, new_q, W, H):
    """Inside the photo, does the clipped quad reach past the old one (by more than 1 px)? Then nothing is cut: the
    clip may only take paint away. (A corner may move off the photo, as B11's on the photo border.)"""
    old = cv2.dilate(_raster(old_q, W, H), np.ones((3, 3), np.uint8))
    return bool(((_raster(new_q, W, H) > 0) & (old == 0)).any())


def plinth_clip(image_bgr, map_doc, paints=None):
    """-> (map for the render, report {"clipped": [...], "refused": [...]}). The map is the same object when nothing is
    clipped; else a copy whose clipped fronts' bottom side is the plinth's top line ("t147_<id>_b")."""
    rep = {"clipped": [], "refused": []}
    fronts = map_doc.get("fronts") or []
    plinths = [f for f in fronts if _is_plinth(f) and len(f.get("sides") or []) == 4]
    if not plinths:
        return map_doc, rep
    H, W = image_bgr.shape[:2]
    scale = W / VIEW_W
    lines = map_doc.get("lines") or {}
    Q = {}
    for f in fronts:
        try:
            Q[f["id"]] = quads({"lines": lines, "fronts": [f]})[f["id"]]
        except (KeyError, TypeError, ValueError, np.linalg.LinAlgError):
            continue
    cands = candidates(map_doc, paints, Q)
    if not cands:
        return map_doc, rep
    lab = None
    occ = _occ_polys(map_doc)
    new = None
    for f in cands:
        fq = np.asarray(Q[f["id"]], float)
        hits = []
        for p in plinths:
            if p.get("id") not in Q:
                continue
            ov = overlap(fq, np.asarray(Q[p["id"]], float), W, H, scale)
            if ov is not None and ov["depth_px"] > MIN_VIEW_PX * scale:
                hits.append((ov["depth_px"], p, ov))
        if not hits:
            continue
        hits.sort(key=lambda h: -h[0])
        _, p, ov = hits[0]
        base = {"id": f["id"], "plinth": p["id"], "depth_px": round(ov["depth_px"], 1),
                "depth_view_px": round(ov["depth_px"] / scale, 1)}
        if len(hits) > 1:
            rep["refused"].append(dict(base, why="under more than one plinth"))
            continue
        if ov["outside_px"] > MIN_VIEW_PX * scale:
            rep["refused"].append(dict(base, why="front reaches below the plinth line beside the plinth",
                                       outside_px=round(ov["outside_px"], 1)))
            continue
        top_line = lines[p["sides"][0]]
        sl, sr = lines[f["sides"][3]], lines[f["sides"][1]]
        try:
            nbr, nbl = intersect(sr, top_line), intersect(top_line, sl)
        except np.linalg.LinAlgError:
            rep["refused"].append(dict(base, why="side parallel to the plinth line"))
            continue
        TLf, TRf, BRf, BLf = fq
        nq = np.array([TLf, TRf, nbr, nbl])
        _, _, n, _ = _plinth_frame(Q[p["id"]])
        hgt = float(max(fq @ n) - min(fq @ n))
        base.update(cut_share=round(ov["depth_px"] / max(hgt, 1.0), 3),
                    cut_left_px=round(_side_cut(TLf, BLf, nbl, W, H), 1),
                    cut_right_px=round(_side_cut(TRf, BRf, nbr, W, H), 1))
        if _adds_px(fq, nq, W, H):
            rep["refused"].append(dict(base, why="would move the bottom down"))
            continue
        if base["cut_share"] > MAX_H_SHARE:
            rep["refused"].append(dict(base, why="cut over the bound"))
            continue
        if lab is None:
            lab = _lab(image_bgr)
        m = measure(lab, fq, np.asarray(Q[p["id"]], float), ov, occ, scale)
        base.update({k: v for k, v in m.items() if k not in ("ok", "why")})
        if not m["ok"]:
            rep["refused"].append(dict(base, why=m["why"]))
            continue
        if new is None:
            new = copy.deepcopy(map_doc)
        key = "t147_%s_b" % f["id"]
        new["lines"][key] = [list(map(float, top_line[0])), list(map(float, top_line[1]))]
        g = next(x for x in new["fronts"] if x.get("id") == f["id"])
        g["sides"] = [g["sides"][0], g["sides"][1], key, g["sides"][3]]
        rep["clipped"].append(dict(base, line=key, was=f["sides"][2]))
    return (new if new is not None else map_doc), rep


def clipped_area_px(map_doc, new_doc, shape):
    """Pixels the clip took out of the fronts' quads (bench / info)."""
    if new_doc is map_doc:
        return 0
    H, W = shape[:2]
    a = np.zeros((H, W), np.uint8)
    b = np.zeros((H, W), np.uint8)
    for doc, m in ((map_doc, a), (new_doc, b)):
        ids = {x["id"] for x in new_doc["fronts"] if str(x.get("sides", ["", "", ""])[2]).startswith("t147_")}
        for i, q in quads({"lines": doc["lines"], "fronts": [x for x in doc["fronts"] if x.get("id") in ids]}).items():
            cv2.fillPoly(m, [np.round(np.asarray(q) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
    return int(((a > 0) & ~(b > 0)).sum())
