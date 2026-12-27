__version__ = "T9p"
"""Thin panel rule (T9p r2, T-113 follow-up, owner's verdict point 10 on own_075418: "the gap between the two drawers
is filled with front colour"). The fresh agent map put a "panel" S2 (x 131-156, ~22 px wide, y 1012-1511) in the wood
gap between drawer L2 and door F2; the engine painted it like a front, with a stripy light. A real side / end panel is
much wider on the photo, or stands at the end of a run (a front on one side only).

Rule: a part of kind "panel" (type front) is dropped from a fresh auto map when
  - it is narrow: its width (between its left and right side lines, at mid height) < max_w_frac x the photo's long
    side (30 px on a 2016 px photo),
  - it is a strip: its height >= min_aspect x its width, and
  - it stands between fronts: on BOTH sides a front (not a panel / plinth / appliance) lies against it - that front's
    facing side within touch_px (or half the panel's width) of the panel's side on >= side_share of the samples,
  - and, with the photo, it is a gap: its median L is below both neighbours' by >= gap_dl (a real filler or a carcass
    edge beside an open cabinet has the fronts' colour or is lighter: sh08 t7A B8 stays).
The lines only it used go with it; nothing else moves. $0, pure geometry, no photo. Run by engine/map_post.py
(before the plinth rule, so plinth runs see the map without it); switched by packs/<vertical>/rules.json ->
"thin_panel" (engine default off; the kitchens pack turns it on)."""
import copy

import numpy as np

DEFAULTS = {
    "enabled": False,
    "max_w_frac": 30.0 / 2016.0,       # narrower than this x the photo's long side (owner's verdict: "under ~30 px")
    "min_aspect": 4.0,                 # height >= this x width
    "touch_px": 4.0,                   # a neighbour's side this close (or half the panel's width) touches it
    "side_share": 0.6,                 # ... on this share of the samples along the panel's side
    "kinds": ["panel"],
    "gap_dl": 10.0,                    # photo: the strip is a gap (a dark recess), its median L (Lab, 0-255) below both
                                       # neighbours' by >= this - a real filler / carcass edge has the fronts' colour or
                                       # is lighter (sh08 t7A B8: the open sink cabinet's light side edge is kept)
}


def _quads(spec):
    from engine.harness import quads
    return quads(spec)


def _x_on(a, b, y):
    """x of the segment a-b's line at row y (None for a flat segment)."""
    if abs(b[1] - a[1]) < 1e-9:
        return None
    return float(a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]))


def _touches(edge, other_edge, tol, share):
    """edge, other_edge: (top point, bottom point). Share of 9 samples along edge (10-90 %) where other_edge's line
    is within tol in x and the sample lies within other_edge's y span."""
    (a, b), (c, d) = edge, other_edge
    lo, hi = min(c[1], d[1]), max(c[1], d[1])
    hit = 0
    for t in np.linspace(0.1, 0.9, 9):
        p = a + t * (b - a)
        x = _x_on(c, d, p[1])
        if x is not None and lo - 1 <= p[1] <= hi + 1 and abs(x - p[0]) <= tol:
            hit += 1
    return hit / 9.0 >= share


def _median_L(L, q, inset):
    """Median L inside quad q, its sides pulled in by inset (share of width / height) - None if empty."""
    tl, tr, br, bl = q
    u0, u1 = inset
    pts = []
    for t in np.linspace(u1, 1 - u1, 25):
        a, b = tl + t * (bl - tl), tr + t * (br - tr)
        for v in np.linspace(u0, 1 - u0, 7):
            pts.append(a + v * (b - a))
    P = np.rint(np.array(pts)).astype(int)
    ok = (P[:, 0] >= 0) & (P[:, 0] < L.shape[1]) & (P[:, 1] >= 0) & (P[:, 1] < L.shape[0])
    if not ok.any():
        return None
    return float(np.median(L[P[ok, 1], P[ok, 0]]))


def drop_thin_panels(spec, shape, cfg=None, img=None):
    """Returns (new_spec, report). spec is not changed. report["dropped"]: [{id, w_px, h_px}]. img (BGR): with it, a
    strip is dropped only when it is darker than both neighbours by gap_dl (a gap); without it, geometry only."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    new = copy.deepcopy(spec)
    rep = {"rule": "thin_panel", "version": __version__, "dropped": []}
    if not c["enabled"]:
        return new, rep
    Q = _quads(spec)
    max_w = c["max_w_frac"] * max(shape[0], shape[1])
    fronts = [f for f in spec["fronts"] if f.get("type", "front") == "front"
              and f.get("kind") not in set(c["kinds"]) | {"plinth"} and f["id"] in Q]
    drop = []
    L = None
    for f in spec["fronts"]:
        if f.get("type", "front") != "front" or f.get("kind") not in c["kinds"] or f["id"] not in Q:
            continue
        tl, tr, br, bl = np.asarray(Q[f["id"]], float)
        w = float(np.hypot(*(0.5 * (tr + br) - 0.5 * (tl + bl))))
        h = 0.5 * float(np.hypot(*(bl - tl)) + np.hypot(*(br - tr)))
        if not (w < max_w and h >= c["min_aspect"] * w):
            continue
        tol = max(c["touch_px"], 0.5 * w)
        left = right = None
        for g in fronts:
            gtl, gtr, gbr, gbl = np.asarray(Q[g["id"]], float)
            if left is None and _touches((tl, bl), (gtr, gbr), tol, c["side_share"]):
                left = g["id"]
            if right is None and _touches((tr, br), (gtl, gbl), tol, c["side_share"]):
                right = g["id"]
        if left is None or right is None:
            continue
        d = {"id": f["id"], "w_px": round(w, 1), "h_px": round(h, 1), "between": [left, right]}
        if img is not None:
            if L is None:
                import cv2
                L = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
            lp = _median_L(L, np.asarray(Q[f["id"]], float), (0.3, 0.1))
            ln = [_median_L(L, np.asarray(Q[g], float), (0.1, 0.1)) for g in (left, right)]
            if lp is None or any(x is None for x in ln):
                continue
            d["L"] = [round(lp, 1)] + [round(x, 1) for x in ln]
            if lp > min(ln) - c["gap_dl"]:
                rep.setdefault("kept", []).append(d)
                continue
        drop.append(f["id"])
        rep["dropped"].append(d)
    if not drop:
        return new, rep
    new["fronts"] = [f for f in new["fronts"] if f["id"] not in drop]
    used = {s for f in new["fronts"] for s in f["sides"]}
    gone = {s for f in spec["fronts"] if f["id"] in drop for s in f["sides"]} - used - set(new.get("fixed_lines") or [])
    for k in gone:
        new["lines"].pop(k, None)
    sh = (new.get("config") or {}).get("shared")
    if isinstance(sh, list):
        new["config"]["shared"] = [k for k in sh if k not in gone]
    return new, rep
