__version__ = "T7"
"""Vanishing-point corrector for maps (owner decision 2026-11-30: "corrector first").

Rules (product-governance/design/2026-11-30_next-session_kitchen-geometry.md, G2-G4):
  G2  every vertical front edge points at ONE vertical vanishing point (VP);
  G3  horizontal edges point at their wall's (facet's) VP; any number of facets, found from the map's own lines;
  G4  angle first, position second: an off line is turned to its VP; the photo may only SHIFT it sideways, inside the
      band the old line already covered (+1 px) – it can never tilt onto a shadow or a seam.
A front is a rectangle on one surface, so its top and bottom share a facet: that groups lines into walls and merges
VP clusters that are only scatter of one wall. `fixed_lines` (Yuval: "the photo snap must not move it") get the angle fix
about their midpoint but no photo shift and no photo veto (owner 2026-11-30). Lines on the photo border, short lines
and lines further off than `max_fix_px` are never moved (the last are flagged for the editor / a human).
With a photo, a move is applied only if the photo edge under the new line is clearly stronger; otherwise it is reported
as `suggest_unconfirmed` with the `suggested` line and the map keeps the old one (owner 2026-11-30: unconfirmed moves
were right only half the time).
VP band (owner 2026-11-30, `vp_band`): old kitchens are not perfectly true, so a line is turned only until its end is
`tol_px` from the VP direction (the edge of the band it already counts as "ok" in), not onto the exact VP.
Handles (owner 2026-11-30, hard rule): given a handle mask, a new line that crosses more handle pixels than the old one
is never applied (`flag_handle`, with the `suggested` line for the editor). Exception (owner 2026-12-01): in a side
view a protruding handle can hide a joint that runs beneath it; the crossing is allowed when the photo shows the joint
on both sides of the handle along the new line, at least as clearly as along the old line (`handle_pass_under`).
Per half (owner 2026-12-01, D-40, `per_half`, off until reviewed): the photo veto is also applied to each half of the
line; if either half leaves a clear photo edge for a weaker one, the move is not applied (`flag_half_disagrees`).
Pure numpy / OpenCV, no network. Pixel units are the map's (photo) pixels.
"""
import copy

import numpy as np

DEFAULTS = {
    "tol_px": 1.5,          # on its VP if the line end is within this (hand-map precision, check of 2026-11-30)
    "max_fix_px": 12.0,     # further off than this: flag only (likely another surface or a receding edge)
    "min_len_px": 40.0,     # shorter lines barely constrain an angle: left alone
    "border_px": 4.0,       # a line this close to the photo edge along its whole length is a crop line
    "vert_deg": 15.0,       # within this of vertical = vertical edge
    "hor_deg": 30.0,        # within this of horizontal = horizontal edge
    "shift_step_px": 0.25,
    "merge_share": 0.8,     # two VP clusters linked by a front merge only if one VP fits >= 80 % of both (2 x tol)
    "veto_edge_L": 10.0,    # photo veto: the map line already sits on a clear edge (median step, L 0-100) ...
    "veto_ratio": 0.8,      # ... and the VP version would sit on a weaker one: do not move, flag
    "confirm_gain_L": 0.5,  # owner 2026-11-30: a move is applied only if the photo edge gets stronger by more than
                            # this; otherwise it is a suggestion (editor), not applied. Fixed lines: angle only, exempt.
    "vp_band": True,        # owner 2026-11-30: the VP is a band, not a line. Real edges spread around their VP
                            # (T6_misalign: p90 1.6 px at the line end), so an off line is turned only to the band's
                            # edge (tol_px from the VP, on its own side), never past it onto the exact VP.
    "under_min_px": 20.0,   # owner 2026-12-01: a line may cross a handle that hides the joint only if the joint is seen
    "under_margin_px": 3.0, # on both sides of it (each side >= under_min_px, this margin off the handle; _passes_under)
    "per_half": False,      # owner 2026-12-01 (D-40), built in T7, adopting waits for review: the photo veto
                            # (veto_edge_L / veto_ratio) applied to each half of the line, so a long line can't trade
                            # a lost edge on one half for a gain on the other (erez2 UB, agent map)
    "painted_types": ("front", "glass", "strip"),
}


# ---------- vanishing-point maths (homogeneous; normalised coords so VPs at infinity work) ----------
def unit_line(p, q, c, s):
    p, q = np.asarray(p, float), np.asarray(q, float)
    d = q - p
    L = float(np.hypot(*d))
    d = d / L
    m = ((p + q) / 2 - c) / s
    return np.array([-d[1], d[0], d[1] * m[0] - d[0] * m[1]]), m, d, L


def residual_px(lines, v):
    """Deviation (px) at the line's end if it were turned (about its midpoint) to point at VP v."""
    out = []
    for l, m, d, L in lines:
        dirv = v[:2] - v[2] * m
        n = np.hypot(*dirv)
        sin = abs(l @ v) / n if n > 1e-12 else 1.0
        out.append(min(sin, 1.0) * L / 2)
    return np.array(out)


def fit_vp(lines, iters=30):
    """IRLS: minimise sum (L * sin(angle))^2 over homogeneous v."""
    A = np.array([l for l, *_ in lines])
    w = np.array([L for *_, L in lines])
    v = None
    for _ in range(iters):
        if v is None:
            ww = w
        else:
            dn = np.array([np.hypot(*(v[:2] - v[2] * m)) for _, m, _, _ in lines])
            ww = w / np.maximum(dn, 1e-9)
        _, _, Vt = np.linalg.svd(A * ww[:, None])
        v_new = Vt[-1]
        if v is not None and min(np.linalg.norm(v_new - v), np.linalg.norm(v_new + v)) < 1e-10:
            return v_new
        v = v_new
    return v


def multi_vp(lines, rng, tol, max_vp=6, min_in=3, trials=400, rects=None):
    """Greedy RANSAC. Returns [(vp, [indices])], leftover indices.
    rects: optional [(top_idx, bottom_idx)] of fronts. Then a VP must explain the top AND bottom of at least one front
    (a front is a rectangle on one wall) and is ranked by such fronts first – a chance fit across walls loses."""
    def nrect(inl):
        if rects is None:
            return 0
        s = set(inl)
        return sum(t in s and b in s for t, b in rects)
    idx = list(range(len(lines)))
    found = []
    while len(idx) >= min_in and len(found) < max_vp:
        best, best_sum, best_r = [], np.inf, -1
        pairs = [(a, b) for ai, a in enumerate(idx) for b in idx[ai + 1:]]
        if len(pairs) > trials * 5:                          # large maps: random pairs; small: every pair
            pairs = [tuple(rng.choice(idx, 2, replace=False)) for _ in range(trials)]
        for i, j in pairs:
            v = np.cross(lines[i][0], lines[j][0])
            if np.linalg.norm(v) < 1e-12:
                continue
            r = residual_px([lines[k] for k in idx], v / np.linalg.norm(v))
            ok = r <= tol
            inl = [idx[k] for k in np.flatnonzero(ok)]
            key = (nrect(inl), len(inl), -float(r[ok].sum()))
            if key > (best_r, len(best), -best_sum):
                best, best_sum, best_r = inl, float(r[ok].sum()), key[0]
        if len(best) < min_in or (rects is not None and best_r < 1):
            break
        for _ in range(3):
            v = fit_vp([lines[k] for k in best])
            r = residual_px([lines[k] for k in idx], v)
            new = [idx[k] for k in np.flatnonzero(r <= tol)]
            if len(new) < min_in or (rects is not None and nrect(new) < 1):
                break
            best = new
        found.append((v, best))
        idx = [k for k in idx if k not in best]
    return found, idx


# ---------- map helpers ----------
def _pts(L):
    return np.asarray(L[0], float), np.asarray(L[1], float)


def classify(spec, W, H, cfg):
    """-> dict name -> 'vert' | 'hor' | 'border' | 'short' | 'other' for lines used by painted fronts."""
    fronts = [f for f in spec["fronts"] if f.get("type", "front") in cfg["painted_types"]]
    out = {}
    b = cfg["border_px"]
    for n in sorted({s for f in fronts for s in f["sides"]}):
        p, q = _pts(spec["lines"][n])
        ang = abs(np.degrees(np.arctan2(q[1] - p[1], q[0] - p[0]))) % 180
        xs, ys = (p[0], q[0]), (p[1], q[1])
        if max(xs) <= b or min(xs) >= W - 1 - b or max(ys) <= b or min(ys) >= H - 1 - b:
            out[n] = "border"
        elif np.hypot(*(q - p)) < cfg["min_len_px"]:
            out[n] = "short"
        elif abs(ang - 90) < cfg["vert_deg"]:
            out[n] = "vert"
        elif ang < cfg["hor_deg"] or ang > 180 - cfg["hor_deg"]:
            out[n] = "hor"
        else:
            out[n] = "other"
    return out, fronts


def _facets(hor, UL, fronts, rng, cfg):
    """Horizontal facets: RANSAC clusters, merged when a front has its top in one and its bottom in another
    (a rectangle lies on one surface). Returns (facet_vps, name -> facet index or None, merges)."""
    pos = {n: i for i, n in enumerate(hor)}
    rects = [(pos[f["sides"][0]], pos[f["sides"][2]]) for f in fronts
             if f["sides"][0] in pos and f["sides"][2] in pos]
    found, _ = multi_vp([UL[n] for n in hor], rng, cfg["tol_px"], rects=rects)
    lab = {}
    for j, (_, idx) in enumerate(found):
        for i in idx:
            lab[hor[i]] = j
    parent = list(range(len(found)))

    def root(a):
        while parent[a] != a:
            a = parent[a]
        return a
    merges = []

    def consistent(ra, rb):
        """One VP must really fit both clusters (else they are two walls and the linking front is a map error)."""
        names = [n for n, j in lab.items() if root(j) in (ra, rb)]
        r = residual_px([UL[n] for n in names], fit_vp([UL[n] for n in names]))
        return (r <= 2 * cfg["tol_px"]).mean() >= cfg["merge_share"]
    for f in fronts:
        t, b = f["sides"][0], f["sides"][2]
        if t in lab and b in lab and root(lab[t]) != root(lab[b]) and consistent(root(lab[t]), root(lab[b])):
            merges.append((f["id"], lab[t], lab[b]))
            parent[root(lab[b])] = root(lab[t])
    groups = {}
    for n, j in lab.items():
        groups.setdefault(root(j), []).append(n)
    keys = sorted(groups)
    vps = [fit_vp([UL[n] for n in groups[k]]) for k in keys]
    member = {n: keys.index(root(j)) for n, j in lab.items()}
    # rectangle rule outranks a chance fit: when every front partner (the other horizontal side of each front that
    # uses the line) sits on one other facet, and that facet is the stronger one, the line belongs to it (l1234 `LT`,
    # 2026-11-30). Strength = fronts whose top AND bottom both lie on the facet (the rectangle rule itself; a line
    # count can be won by a chance cluster). Decided from the original grouping all at once, so partners never swap.
    size = {j: sum(1 for f in fronts if member.get(f["sides"][0]) == j and member.get(f["sides"][2]) == j)
            for j in set(member.values())}
    moves = {}
    for n in member:
        votes = set()
        for f in fronts:
            if n in (f["sides"][0], f["sides"][2]):
                other = f["sides"][2] if f["sides"][0] == n else f["sides"][0]
                if other in member and other != n:
                    votes.add(member[other])
        if len(votes) == 1:
            to = next(iter(votes))
            if to != member[n] and size[to] > size[member[n]]:
                moves[n] = to
    member.update(moves)
    reassigned = sorted(moves)
    # unexplained horizontals: the facet of the other horizontal side(s) of their fronts (same rectangle)
    for n in hor:
        if n in member:
            continue
        votes = set()
        for f in fronts:
            if n in (f["sides"][0], f["sides"][2]):
                other = f["sides"][2] if f["sides"][0] == n else f["sides"][0]
                if other in member:
                    votes.add(member[other])
        member[n] = votes.pop() if len(votes) == 1 else None          # none or conflicting: leave alone
    return vps, member, merges, reassigned


def _edge_profile_score(Lgray, p, q, n, off):
    """Median |L(+1) - L(-1)| across the line shifted by `off` along unit normal n (photo-only position cue)."""
    import cv2
    k = max(8, int(np.hypot(*(q - p)) / 3))
    t = np.linspace(0.05, 0.95, k)[:, None]
    base = p[None] + t * (q - p)[None] + off * n[None]
    a, b = base + n[None], base - n[None]

    def smp(pts):
        x = np.clip(pts[:, 0], 0, Lgray.shape[1] - 1).astype(np.float32)[None]
        y = np.clip(pts[:, 1], 0, Lgray.shape[0] - 1).astype(np.float32)[None]
        return cv2.remap(Lgray, x, y, cv2.INTER_LINEAR)[0]
    return float(np.median(np.abs(smp(a) - smp(b))))


def _mask_hits(mask, p, q):
    """Number of sample points (about 1 per px) along p-q that fall on True pixels of mask."""
    k = max(2, int(np.hypot(*(q - p))) + 1)
    t = np.linspace(0.0, 1.0, k)[:, None]
    pts = np.rint(p[None] + t * (q - p)[None]).astype(int)
    pts[:, 0] = np.clip(pts[:, 0], 0, mask.shape[1] - 1)
    pts[:, 1] = np.clip(pts[:, 1], 0, mask.shape[0] - 1)
    return int(mask[pts[:, 1], pts[:, 0]].sum())


def _passes_under(Lg, mask, p, q, pn, qn, nrm, c):
    """Owner 2026-12-01: in a side view a protruding handle can hide a joint that really runs beneath it. The new line
    p n-q n may cross the handle only if the joint is seen on BOTH sides of it: each side (outside the handle run, minus
    a margin) is at least under_min_px long, sits on a clear photo edge (>= veto_edge_L) and is not weaker there than
    the old line on the same stretch."""
    L = float(np.hypot(*(qn - pn)))
    k = max(2, int(L) + 1)
    t = np.linspace(0.0, 1.0, k)
    pts = np.rint(pn[None] + t[:, None] * (qn - pn)[None]).astype(int)
    pts[:, 0] = np.clip(pts[:, 0], 0, mask.shape[1] - 1)
    pts[:, 1] = np.clip(pts[:, 1], 0, mask.shape[0] - 1)
    idx = np.flatnonzero(mask[pts[:, 1], pts[:, 0]])
    if not len(idx):
        return True
    gap, need = c["under_margin_px"] / L, c["under_min_px"] / L
    no = np.array([-(q - p)[1], (q - p)[0]]) / np.hypot(*(q - p))
    for a, b in ((0.0, t[idx[0]] - gap), (t[idx[-1]] + gap, 1.0)):
        if b - a < need:
            return False
        sn = _edge_profile_score(Lg, pn + a * (qn - pn), pn + b * (qn - pn), nrm, 0.0)
        so = _edge_profile_score(Lg, p + a * (q - p), p + b * (q - p), no, 0.0)
        if sn < c["veto_edge_L"] or sn < so:
            return False
    return True


def correct_map(spec, size, img=None, cfg=None, seed=0, handles=None):
    """spec: map dict (refs format). size: (W, H). img: BGR photo or None (then: turn about the midpoint).
    handles: bool mask (H, W) of detected handles or None; a new line may never cross more of it than the old one.
    Returns (new_spec, report). The input spec is not changed."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    W, H = size
    cen, sc = np.array([W / 2, H / 2]), float(np.hypot(W, H))
    rng = np.random.default_rng(seed)
    cls, fronts = classify(spec, W, H, c)
    fixed = set(spec.get("fixed_lines", []))
    vert = [n for n, k in cls.items() if k == "vert"]
    hor = [n for n, k in cls.items() if k == "hor"]
    UL = {n: unit_line(*_pts(spec["lines"][n]), cen, sc) for n in vert + hor}
    rep = {"lines": [], "facets": 0, "merges": [], "vertical_vp": None}
    target = {}
    if len(vert) >= 3:
        fv, _ = multi_vp([UL[n] for n in vert], rng, c["tol_px"], max_vp=1)
        vv = fv[0][0] if fv else fit_vp([UL[n] for n in vert])
        rep["vertical_vp"] = [round(float(x), 6) for x in vv]
        target.update({n: vv for n in vert})
    if len(hor) >= 3:
        vps, member, merges, reassigned = _facets(hor, UL, fronts, rng, c)
        rep["facets"], rep["merges"], rep["reassigned"] = len(vps), merges, reassigned
        target.update({n: vps[j] for n, j in member.items() if j is not None})
    Lg = None
    if img is not None:
        import cv2
        Lg = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32) * (100 / 255),
                              (3, 3), 0)
    new = copy.deepcopy(spec)
    for n, kind in sorted(cls.items()):
        entry = {"name": n, "kind": kind}
        if kind not in ("vert", "hor"):
            entry["action"] = "skip_" + kind
        elif n not in target:
            entry["action"] = "flag_no_facet"
        else:
            v = target[n]
            dev = float(residual_px([UL[n]], v)[0])
            entry["dev_px"] = round(dev, 2)
            if dev <= c["tol_px"]:
                entry["action"] = "ok"
            elif dev > c["max_fix_px"]:
                entry["action"] = "flag_too_far"
            else:
                p, q = _pts(spec["lines"][n])
                mid = (p + q) / 2
                m = (mid - cen) / sc
                dvec = v[:2] - v[2] * m                      # direction to the VP (normalised coords = px dir)
                dvec = dvec / np.linalg.norm(dvec)
                if dvec @ (q - p) < 0:
                    dvec = -dvec
                if c["vp_band"]:                             # turn only to the band's edge, on the old line's side
                    dold = (q - p) / np.linalg.norm(q - p)
                    th = np.arctan2(dvec[0] * dold[1] - dvec[1] * dold[0], dvec @ dold)
                    tb = np.sign(th) * np.arcsin(min(1.0, c["tol_px"] / (np.hypot(*(q - p)) / 2)))
                    cs, sn = np.cos(tb), np.sin(tb)
                    dvec = np.array([cs * dvec[0] - sn * dvec[1], sn * dvec[0] + cs * dvec[1]])
                nrm = np.array([-dvec[1], dvec[0]])
                is_fixed = n in fixed                        # fixed_lines: angle yes, photo shift / veto no
                offs = [0.0]
                if Lg is not None and not is_fixed:          # photo decides the position, inside the old band
                    lim = dev + 1.0
                    offs = np.arange(-lim, lim + 1e-9, c["shift_step_px"])
                pa = mid + ((p - mid) @ dvec) * dvec          # old ends projected on the new direction
                qa = mid + ((q - mid) @ dvec) * dvec
                if Lg is not None:
                    scores = [_edge_profile_score(Lg, pa, qa, nrm, o) for o in offs]
                    best = max(scores)
                    cand = [o for o, s in zip(offs, scores) if s >= best - 1e-6]
                    off = float(min(cand, key=abs))
                    entry["edge_old"] = round(_edge_profile_score(Lg, p, q, np.array([-(q - p)[1], (q - p)[0]])
                                                                  / np.hypot(*(q - p)), 0.0), 2)
                    entry["edge_new"] = round(best, 2)
                else:
                    off = 0.0
                if (Lg is not None and not is_fixed and entry["edge_old"] >= c["veto_edge_L"]
                        and entry["edge_new"] < c["veto_ratio"] * entry["edge_old"]):
                    entry["action"] = "flag_photo_disagrees"      # map sits on a clear photo edge: keep it
                    rep["lines"].append(entry)
                    continue
                pn, qn = pa + off * nrm, qa + off * nrm
                moved = [[round(float(pn[0]), 1), round(float(pn[1]), 1)],
                         [round(float(qn[0]), 1), round(float(qn[1]), 1)]]
                ends = [round(float(np.hypot(*(pn - p))), 2), round(float(np.hypot(*(qn - q))), 2)]
                if handles is not None:
                    h_old, h_new = _mask_hits(handles, p, q), _mask_hits(handles, pn, qn)
                    if h_new > h_old:                        # owner 2026-11-30: never cut through a handle ...
                        if Lg is not None and _passes_under(Lg, handles, p, q, pn, qn, nrm, c):
                            entry["handle_pass_under"] = [h_old, h_new]   # ... unless it runs under it (2026-12-01)
                        else:
                            entry.update({"action": "flag_handle", "suggested": moved, "shift_px": round(off, 2),
                                          "end_move_px": ends, "handle_px": [h_old, h_new]})
                            rep["lines"].append(entry)
                            continue
                if Lg is not None and not is_fixed and c["per_half"]:   # owner 2026-12-01 (D-40)
                    no = np.array([-(q - p)[1], (q - p)[0]]) / np.hypot(*(q - p))
                    halves = []
                    for a, b in ((0.0, 0.5), (0.5, 1.0)):
                        so = _edge_profile_score(Lg, p + a * (q - p), p + b * (q - p), no, 0.0)
                        sn = _edge_profile_score(Lg, pn + a * (qn - pn), pn + b * (qn - pn), nrm, 0.0)
                        halves.append([round(so, 2), round(sn, 2)])
                    entry["edge_halves"] = halves             # [old, new] per half
                    if any(so >= c["veto_edge_L"] and sn < c["veto_ratio"] * so for so, sn in halves):
                        entry.update({"action": "flag_half_disagrees", "suggested": moved, "shift_px": round(off, 2),
                                      "end_move_px": ends})   # one half leaves a clear photo edge: keep the map line
                        rep["lines"].append(entry)
                        continue
                if (Lg is not None and not is_fixed
                        and entry["edge_new"] <= entry["edge_old"] + c["confirm_gain_L"]):
                    entry.update({"action": "suggest_unconfirmed", "suggested": moved, "shift_px": round(off, 2),
                                  "end_move_px": ends})   # geometry only: the photo does not back it
                    rep["lines"].append(entry)
                    continue
                new["lines"][n] = [[round(float(pn[0]), 1), round(float(pn[1]), 1)],
                                   [round(float(qn[0]), 1), round(float(qn[1]), 1)]]
                entry.update({"action": "fixed_angle_only" if is_fixed else "fixed", "shift_px": round(off, 2),
                              "end_move_px": ends})
        rep["lines"].append(entry)
    return new, rep
