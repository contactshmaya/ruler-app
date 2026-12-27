__version__ = "T13"
"""Near-edge refinement per front (T13, ruler-app T-132 A / T-126 C1). $0, no network, numpy / OpenCV only.

    from engine.edge_refine import refine_edges
    new_map, report = refine_edges(agent_map, photo_bgr, cfg)          # cfg = pack["edge_refine"]

The agent often gives a whole run one straight shared line (075332: one bottom line B for 13 fronts over 1780 px).
The photo's door bottoms bend away from it, so the error changes sign along the run: the quad reaches 2-3 px into the
dark gap at one front (a dark line in the render) and stops 2 px short of the door bottom at the next. This step fits
each OUTER side of each painted front on its own (never one long line for a whole run):

  1. outer side = no other painted front lies right across it (probe nb_probe_px). Seams between two painted fronts
     are left to seam_gap; a fixed line (the agent's "do not snap", `fixed_lines`) is never moved;
  2. n_samples profiles across the side (span of its length, averaged over +-along_px), from max_move inside to
     max_move outside, Lab L*; the face level = median L* of the front's inner half;
  3. a profile has an edge where L* falls from the face to a darker outside (gap, shadow, cubby, wall): the FIRST dark
     dip met going outward, >= min(min_step_L, min_step_rel x face L*) below the face (a dark wood door, 075332 B1,
     has a 13 L* step), or before it a thin dark line (>= thin_dL) with the face's level on both sides (a drawer in a
     frame of the same wood: the line is the drawer's edge, the frame's far side is not; 075445 U5, U6). The edge is
     where L* crosses edge_level of the step above that dip's level (the hand maps' rule: 30 % of the step from the
     outside level to the face level, so a soft edge band still gets paint). It must be sharp (from 70 % to 30 % of
     the step within sharp_px; a shading ramp is not an edge) and the profile must start on the face (face_tol_L);
  4. the side moves when >= min_share of the samples have an edge that agrees within agree_px of their median; the new
     side is the least-squares line through them (it may tilt; rms <= max_rms_px), its ends move <= max_move_px and
     at least min_move_px;
  5. per front, every corner of the new quad stays within max_move_px of the old one and the quad stays convex, or
     none of that front's sides move.

Bound: max_move_px = 10 px on a 2016 px long side (scaled to the photo). The agent's outer-edge errors on the T-132
maps reach 8 px (075445 U5's left side) and the D-42 bench corner p90 is ~10 px (T-070); further than that the nearest
strong edge is often a neighbour's (worktop lip, next panel: the T-070 crop re-ask). Same size as seam_gap's corner
bound (cloud/plinths.py SEAM_MOVE_MAX_PX).

Lines: a line only this front uses is moved in place; a line others use too gets a copy for this front
("<line>~<id>"), the others keep it. A copy of a line that was a joint (in config.shared or used by > 1 front) is
added to config.shared, so the renderer keeps treating that side as a joint: only the edge position changes.
Never adds, removes or renames a front; never touches another key. The input map is not changed.
"""
import copy

import cv2
import numpy as np

DEFAULTS = {
    "enabled": False, "types": ["front"],
    "max_move_px": 10.0, "long_ref_px": 2016.0,
    "n_samples": 21, "span": [0.12, 0.88], "along_px": 2,
    "min_step_L": 18.0, "min_step_rel": 0.4, "thin_dL": 8.0, "thin_flank_px": 3.0,
    "edge_level": 0.3, "sharp_px": 4.0, "face_tol_L": 8.0,
    "min_share": 0.6, "agree_px": 1.5, "max_rms_px": 1.0, "min_move_px": 0.5,
    "nb_probe_px": [2, 8],
}
SIDE_CORNERS = ((0, 1), (1, 2), (3, 2), (0, 3))           # T, R, B, L in quad order TL, TR, BR, BL
NAMES = ("T", "R", "B", "L")


def _quads(spec):
    from engine.harness import quads
    return quads(spec)


def _X(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    da, db = a[1] - a[0], b[1] - b[0]
    den = da[0] * db[1] - da[1] * db[0]
    if abs(den) < 1e-9:
        return None
    d = b[0] - a[0]
    return a[0] + da * ((d[0] * db[1] - d[1] * db[0]) / den)


def quad_from(lines, sides):
    t, r, b, l = (lines[s] for s in sides)
    c = [_X(t, l), _X(t, r), _X(r, b), _X(b, l)]
    return None if any(p is None for p in c) else np.array(c)


def _convex(q):
    s = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        s.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    return all(v > 0 for v in s) or all(v < 0 for v in s)


def _sample_L(L, pts):
    """Bilinear L* at float points (N, 2); NaN outside the photo."""
    H, W = L.shape[:2]
    x = pts[:, 0].astype(np.float32).reshape(-1, 1)
    y = pts[:, 1].astype(np.float32).reshape(-1, 1)
    v = cv2.remap(L, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=np.nan)[:, 0].astype(float)
    v[(pts[:, 0] < 0) | (pts[:, 0] > W - 1) | (pts[:, 1] < 0) | (pts[:, 1] > H - 1)] = np.nan
    return v


def face_level(L, q):
    c = q.mean(0)
    m = np.zeros(L.shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(c + 0.5 * (q - c)).astype(np.int32)], 1)
    sel = m.astype(bool)
    return float(np.median(L[sel])) if sel.sum() >= 20 else None


def profile_edge(prof, d, Lf, c):
    """prof: L* at offsets d (+ = outward). Returns the edge offset (px) or None (no sharp face-to-dark step)."""
    if np.isnan(prof).any() or abs(prof[0] - Lf) > c["face_tol_L"]:
        return None
    dark = prof <= Lf - min(c["min_step_L"], c["min_step_rel"] * Lf)
    dip = np.nonzero(dark)[0]
    if not len(dip):
        return None
    # the outside level is the FIRST dark dip met going outward (a thin shadow line between a drawer and its frame),
    # never a darker thing further out (the cubby behind the frame, the floor under the plinth)
    j0 = int(dip[0])
    win = int(round(2 * c["sharp_px"] / max(d[1] - d[0], 1e-6)))
    run = 0                                           # the dip's own dark run: a darker thing right past a thin line
    while run < win and j0 + run + 1 < len(prof) and dark[j0 + run + 1]:     # (075445 U5's cubby) is not its level
        run += 1
    win = run
    # a thin dark line with the face's colour on both sides before that dip is the front's own edge: a drawer in a
    # frame of the same wood (075445 U5, U6) shows only that line, and the frame's far edge is not the drawer's
    fl = int(round(c["thin_flank_px"] / max(d[1] - d[0], 1e-6)))
    for i in range(fl, j0 - fl):
        a_, b_ = prof[i - fl:i], prof[i + 1:i + fl + 1]
        if prof[i] > prof[i - fl:i + fl + 1].min():
            continue
        if (min(a_.max(), b_.max()) - prof[i] >= c["thin_dL"] and abs(a_.max() - Lf) <= c["face_tol_L"]
                and abs(b_.max() - Lf) <= c["face_tol_L"]):
            j0, win = i, 0
            break
    lo = float(prof[j0:j0 + win + 1].min())
    step = Lf - lo
    if step < c["thin_dL"]:
        return None
    thr = lo + c["edge_level"] * step
    hi = lo + 0.7 * step
    below = np.nonzero(prof <= thr)[0]
    if not len(below) or below[0] == 0:
        return None
    j = int(below[0])
    e = float(d[j - 1] + (prof[j - 1] - thr) / (prof[j - 1] - prof[j]) * (d[j] - d[j - 1]))
    above = np.nonzero(prof[:j] >= hi)[0]
    if not len(above) or e - float(d[above[-1]]) > c["sharp_px"]:
        return None                                   # a soft ramp (shading under an overhang), not an edge
    return e


def _outward(q, si):
    a, b = SIDE_CORNERS[si]
    p0, p1 = q[a], q[b]
    u = p1 - p0
    Ls = float(np.linalg.norm(u))
    u = u / max(Ls, 1e-9)
    n = np.array([-u[1], u[0]])
    if np.dot(q.mean(0) - (p0 + p1) / 2, n) > 0:
        n = -n
    return p0, p1, u, Ls, n


def _inside_any(pt, others):
    return any(cv2.pointPolygonTest(o.astype(np.float32), (float(pt[0]), float(pt[1])), False) >= 0 for o in others)


def side_fit(L, q, si, Lf, R, c, others):
    """One side: None (a seam or too short), {"skip": why} or {"move": [o0, o1], ...} (offsets of the side's two
    corners along the outward normal, px)."""
    p0, p1, u, Ls, n = _outward(q, si)
    if Ls < 12:
        return None
    k0, k1 = c["nb_probe_px"]
    hits = sum(any(_inside_any(p0 + t * Ls * u + k * n, others) for k in range(int(k0), int(k1) + 1))
               for t in (0.25, 0.5, 0.75))
    if hits >= 2:
        return None                                   # a painted front right across: a seam (seam_gap's job)
    d = np.arange(-(R + 2.0), R + 3.0 + 1e-6, 0.5)
    ts = np.linspace(c["span"][0], c["span"][1], int(c["n_samples"]))
    al = int(c["along_px"])
    es, tt = [], []
    for t in ts:
        base = p0 + t * Ls * u
        prof = np.nanmean(np.stack([_sample_L(L, base + s * u + d[:, None] * n) for s in range(-al, al + 1)]), 0) \
            if Ls * min(t, 1 - t) > al else None
        e = None if prof is None else profile_edge(prof, d, Lf, c)
        if e is not None and abs(e) <= R + 1.0:
            es.append(e)
            tt.append(t)
    need = c["min_share"] * len(ts)
    if len(es) < need:
        return {"skip": "edge on too few samples", "edges": len(es)} if es else None
    es, tt = np.array(es), np.array(tt)
    med = float(np.median(es))
    ok = np.abs(es - med) <= c["agree_px"]
    if ok.sum() < need:
        return {"skip": "samples disagree", "edges": len(es), "agree": int(ok.sum())}
    A = np.stack([np.ones(ok.sum()), tt[ok]], 1)
    coef, *_ = np.linalg.lstsq(A, es[ok], rcond=None)
    rms = float(np.sqrt(np.mean((A @ coef - es[ok]) ** 2)))
    o0, o1 = float(coef[0]), float(coef[0] + coef[1])
    info = {"edges": len(es), "agree": int(ok.sum()), "move_px": [round(o0, 2), round(o1, 2)], "rms": round(rms, 2)}
    if rms > c["max_rms_px"]:
        return dict(info, skip="edge not straight")
    if max(abs(o0), abs(o1)) > R:
        return dict(info, skip="over the move bound")
    if max(abs(o0), abs(o1)) < c["min_move_px"]:
        return dict(info, skip="already on the edge")
    return dict(info, move=[o0, o1], line=[(p0 + o0 * n).tolist(), (p1 + o1 * n).tolist()])


def refine_edges(spec, img, cfg=None):
    c = dict(DEFAULTS)
    c.update({k: v for k, v in (cfg or {}).items() if not k.startswith("_")})
    out = copy.deepcopy(spec)
    R = float(c["max_move_px"]) * max(img.shape[:2]) / float(c["long_ref_px"])
    rep = {"rule": "edge_refine", "version": __version__, "bound_px": round(R, 2), "moved": [], "skipped": [],
           "fronts_reverted": []}
    L = cv2.cvtColor(img.astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)[:, :, 0].copy()
    Q = _quads(spec)
    painted = [f for f in spec["fronts"] if f.get("type", "front") in c["types"] and f["id"] in Q]
    fixed = set(spec.get("fixed_lines") or [])
    use = {}
    for f in spec["fronts"]:
        for s in f["sides"]:
            use[s] = use.get(s, 0) + 1
    cfg_ = out.get("config") if isinstance(out.get("config"), dict) else None
    shared0 = set((cfg_ or {}).get("shared") or []) if isinstance((cfg_ or {}).get("shared"), list) else set()
    new_shared = []
    for f in painted:
        q = np.asarray(Q[f["id"]], float)
        others = [np.asarray(Q[g["id"]], float) for g in painted if g["id"] != f["id"]]
        Lf = face_level(L, q)
        if Lf is None:
            continue
        lines = {s: out["lines"][s] for s in f["sides"]}
        moves = []
        for si in range(4):
            name = f["sides"][si]
            if name in fixed:
                continue
            r = side_fit(L, q, si, Lf, R, c, others)
            if r is None:
                continue
            if "move" not in r:
                rep["skipped"].append({"id": f["id"], "side": NAMES[si], **r})
                continue
            moves.append((si, r))
        if not moves:
            continue
        sides = list(f["sides"])
        trial = dict(lines)
        for si, r in moves:
            trial["__%d" % si] = r["line"]
            sides[si] = "__%d" % si
        nq = quad_from(trial, sides)
        if nq is None or not _convex(nq) or float(np.max(np.linalg.norm(nq - q, axis=1))) > R:
            rep["fronts_reverted"].append({"id": f["id"], "why": "corner over the bound or not convex"})
            continue
        fsides = list(f["sides"])
        for si, r in moves:
            old = fsides[si]
            if use.get(old, 0) <= 1:
                nm = old
            else:
                nm = "%s~%s" % (old, f["id"])
                if old in shared0 or use.get(old, 0) > 1:
                    new_shared.append(nm)
            out["lines"][nm] = [[round(v, 2) for v in p] for p in r["line"]]
            fsides[si] = nm
            rep["moved"].append({"id": f["id"], "side": NAMES[si], "line": old, "new_line": nm,
                                 **{k: v for k, v in r.items() if k != "line"}})
        for g in out["fronts"]:
            if g["id"] == f["id"]:
                g["sides"] = fsides
    if new_shared and cfg_ is not None and isinstance(cfg_.get("shared"), list):
        cfg_["shared"] = list(cfg_["shared"]) + [s for s in new_shared if s not in cfg_["shared"]]
    elif new_shared:
        rep["joint_copies"] = new_shared              # no config.shared list: the copies count as outer sides
    rep["changed"] = bool(rep["moved"])
    return out, rep
