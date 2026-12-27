__version__ = "T-144"
"""The worktop wins (T-144, the D-288 twin): a front is never painted over the worktop above it.

Seen from above, a base run's worktop lip (its vertical front edge and the thin dark line under it) shows as a band
between the worktop's upper front edge and the cabinet face. Automatic maps put a top-row front's top line on that upper
edge, so the render painted the lip as part of the door (T-139 point 4: B7 / B10 / B11 on the owner's high-angle photo).
Measured with this module on that photo (zoom crops checked): B7 10-12 px, B10 11-12 px, B11 18-22 px of a 2000 px
photo (8 / 8 / 15 px of a 1366 view). The diagnosis's 24-64 px (white-face test S < 40, V > 150) also counted the
shaded top of the white face under the lip, which is face, not worktop.

This step does NOT change the map (the quoted size stays; T-145 follows up). It returns a PAINTER MASK: the band of
each top-row base front between its top line and the face's real top edge, where the photo is kept (like keep_hidden /
standing_occluders in cloud/providers.py). Cut downward only, inside the front (plus the front's own edge band above
its line, UP_PX = the D-47 grow, so no painted row is left on the lip); never another (untrimmed) front's pixels. It
never adds paint.

Which fronts (`candidates`): painted fronts of group "B" (the automatic map's base run; never group "U" wall units; a
front without a group - hand maps, a front the editor added - is never touched, since a wall unit cannot be told apart
there), not plinths, whose top line no front uses as anything but its TOP side (a line shared between two fronts is
never cut), not a fixed line, and with no other front within ABOVE_CHECK_VIEW_PX over the top line (top row only).

Finding the edge (per front): COLS columns over 10-90 % of the top edge; each scans from the top line towards the
front's bottom line (inside the front). Colours are compared in Lab with the L difference weighted L_WEIGHT (the shade
under the lip is darker but the same colour). Face = median of the front's lower inner part (40-90 % of its height);
worktop = median of ABOVE_VIEW_PX just above the line, per column. A column shows a lip when the worktop and face differ
(>= MIN_CONTRAST) and the first LIP_VIEW_PX under the line are nearer the worktop than the face. Primary: the face starts
where RUN samples in a row are nearer the face than the worktop; a thin dark line (the lip's shadow) within SNAP_VIEW_PX
above that point is taken as the real edge (the face starts under it). Fallback (wood or same-colour fronts, where
worktop and face look alike): the strongest light-to-dark step along the scan (the lip's lower edge onto its shadow).
One robust straight line is fitted through the column hits.

Guard (all lengths in px of a 1366-wide view, scaled to the photo):
  - max band MAX_VIEW_PX = 25: the largest lip measured is 15 view px (B11); 25 = that x 1.7, room for a somewhat
    higher camera, but well short of a drawer's handle zone. (Tightened from the diagnosis's 40, which rested on the
    over-counted 24-64 px.)
  - max band MAX_H_SHARE = 0.15 of the front's height at that column: the largest share measured is 0.11 (B7, a
    105 px drawer); a band over 15 % of a front is more likely a handle, a reflection or a dark face than a lip.
  - column agreement MIN_AGREE = 0.6 of the columns are robust-fit inliers (handles / reflections drop columns); the
    three fronts measured 0.92-1.0.
  - fit rms MAX_RMS_VIEW = 2.0 view px: the lip's lower edge is straight; measured 0.7-1.3 view px.
  - occluded columns (the scan meets a map occluder) < MAX_OCC = 0.25.
A front where the columns show no lip (under MIN_LIP_SHARE of them) or the band's median is at most MIN_VIEW_PX = 4
view px is left alone without a flag. Why 4: on the owner-verified (D-290) eye-level maps, whose top lines are truth,
the finder reports 2-3.5 view px of "lip" on most top fronts (the face's top rows blend into the shade); bands that
small are inside its own error. Bench: no agent-map trim over 4 view px reaches more than 2.1 px into the truth face;
the lips it leaves (eye-level, under 4 view px = 6 px of a 2040 px photo) are the small ones. Known residual: a face
in deep shade under the worktop (D-290 own_hob_std N9 wood, N10 white; diagnostic run only, those fronts have no group
and are never touched) read as 10-14 px of lip; the agent map's front there (T7 hob_std D1) is refused (not straight).
The cut runs along the fitted straight line (owner's eye: per-column caps gave a stepped edge), is not extrapolated
past the measured columns (10-90 % of the width) and stops SAFE_VIEW_PX = 1.5 view px short of the found edge. Then
every pixel column whose uncovered pixels look like the face (FACE_RUN_VIEW_PX in a row nearer the face's colour than
the worktop's, and not a dark shadow) is painted back from there down (`face_shown`), so the cut never shows old face:
on the first eye-level renders (075318 C1a / C2a / C3a) an edge 1-2 px into the white face left a thin sliver of old
face, which shows far more than paint on the lip's shadow.
`trimmed_height_*` = the cut; `lip_height_*` = the measured lip (how far the map's top line is too high, for T-145).
Where a lip is seen but any guard fails, nothing changes and the front is listed in `refused` with the reason (the job
carries a flag). $0, numpy / OpenCV only, no network."""
import cv2
import numpy as np

from .quads import quads

VIEW_W = 1366.0
COLS = 25
SPAN = (0.10, 0.90)
MAX_VIEW_PX = 25.0
MAX_H_SHARE = 0.15
MIN_AGREE = 0.6
MAX_RMS_VIEW = 2.0
MAX_OCC = 0.25
MIN_VIEW_PX = 4.0            # band median at or under this: nothing to cut (the finder's own error on true lines)
SCAN_VIEW_PX = 60.0          # the scan reaches this far (past MAX_VIEW_PX, so a too-wide band is seen and refused)
SCAN_H_SHARE = 0.30
RUN_VIEW_PX = 4.0            # consecutive face-matching samples that mark the face (6 px on a 2000 px photo)
L_WEIGHT = 0.35
MIN_CONTRAST = 6.0           # lip (first LIP_VIEW_PX under the line) vs face, chroma-weighted Lab distance
LIP_VIEW_PX = 3.0
ABOVE_VIEW_PX = 6.0          # the worktop's colour = the median of this many px just above the top line
MIN_LIP_SHARE = 0.25         # under this share of columns showing the worktop's colour under the line: no band
SNAP_VIEW_PX = 12.0          # a dark line (the lip's shadow) up to this far above the colour hit is the real edge
MIN_STEP_L = 12.0            # fallback: the light-to-dark step is at least this many L* units
ABOVE_CHECK_VIEW_PX = 8.0    # another front within this far over the top line: not a top-row front
FACE_RUN_VIEW_PX = 1.5       # paint-back: this many face-like pixels in a row (2 px of a 2000 px photo) mark old face
BACK_SMOOTH_VIEW_PX = 8.0    # paint-back depth = running median over this many px of columns (no ragged edge)
CHROMA_L_MIN = 15.0          # below this L* the a* / b* ratio is noise
DARK_SHARE = 0.5             # a pixel under this share of the darker of face / worktop L* is shadow, never face
                             # (075318: the lip's shadow line L* 8-13; the shaded old face L* 37-45 is face)
SAFE_VIEW_PX = 1.5           # the cut stops this far above the found edge (old face showing is worse than paint on
                             # the lip's shadow: T-144 bench, 075318 C1a / C2a white slivers)
UP_PX = 3                    # the front's own edge band above its line that goes with the cut (= the D-47 grow)


def _lab(image_bgr):
    return cv2.cvtColor(image_bgr.astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)


def _sample(A, pts):
    H, W = A.shape[:2]
    x = np.clip(pts[..., 0], 0, W - 1.001)
    y = np.clip(pts[..., 1], 0, H - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    return (A[y0, x0] * (1 - fx) * (1 - fy) + A[y0, x0 + 1] * fx * (1 - fy)
            + A[y0 + 1, x0] * (1 - fx) * fy + A[y0 + 1, x0 + 1] * fx * fy)


def _dist(lab, ref):
    d = lab - ref
    return np.sqrt((L_WEIGHT * d[..., 0]) ** 2 + d[..., 1] ** 2 + d[..., 2] ** 2)


def _chroma(lab):
    """a*, b* scaled to L* = 60 (a* / b* fall with L* in shade; their ratio to L* stays): the colour without its shade."""
    L = np.maximum(lab[..., 0], CHROMA_L_MIN)
    return lab[..., 1:] * (60.0 / L)[..., None]


def facey(px, face, top):
    """Which pixels look like the front's face rather than the worktop: by shade-free colour (`_chroma`) when face and
    worktop differ in it (a face in the worktop's shade is darker but keeps its colour: 075318 C3a's sliver, L* 45-53,
    neutral, was nearer the beige worktop by lightness); by the lightness-weighted distance otherwise. Dark shadow
    (under DARK_SHARE of the darker of the two) never counts as face."""
    cf, ct = _chroma(face), _chroma(top)
    if float(np.linalg.norm(cf - ct)) >= MIN_CONTRAST:
        c = _chroma(px)
        f = np.linalg.norm(c - cf, axis=-1) < np.linalg.norm(c - ct, axis=-1)
    else:
        f = _dist(px, face) < _dist(px, top)
    return f & ~(px[..., 0] < DARK_SHARE * min(face[0], top[0]))


def _robust_fit(t, off, tol, it=4):
    keep = np.ones(len(t), bool)
    a, b = float(np.median(off)), 0.0
    for _ in range(it):
        if keep.sum() < 4:
            break
        b, a = np.polyfit(t[keep], off[keep], 1)
        res = off - (a + b * t)
        mad = 1.4826 * np.median(np.abs(res[keep] - np.median(res[keep]))) + 1e-6
        keep = np.abs(res) <= max(tol, 2.5 * mad)
    res = off - (a + b * t)
    rms = float(np.sqrt(np.mean(res[keep] ** 2))) if keep.any() else 99.0
    return float(a), float(b), keep, rms


def candidates(map_doc, paints=None, Q=None, scale=1.0, any_group=False):
    """Top-row BASE fronts: group "B" (the automatic map's base run; a front without a group - hand maps, a front the
    editor added - is never touched: a wall unit cannot be told apart there), painted, not a plinth, whose top line
    no front uses as anything but its top side (never a line shared between two fronts), not a fixed line, and with
    no other front right above it (ABOVE_CHECK_VIEW_PX over its top line). `any_group` = bench diagnostics only."""
    fronts = map_doc.get("fronts") or []
    fixed = set(map_doc.get("fixed_lines") or [])
    other_use = set()
    for f in fronts:
        for k in (f.get("sides") or [])[1:]:
            other_use.add(k)
    out = []
    for f in fronts:
        s = f.get("sides") or []
        if len(s) != 4 or f.get("kind") == "plinth" or f.get("type") == "plinth":
            continue
        if f.get("group") == "U" or (not any_group and f.get("group") != "B"):
            continue
        if f.get("type", "front") not in ("front", "panel") or (paints is not None and not paints(f)):
            continue
        if s[0] in other_use or s[0] in fixed or "~" in s[0]:
            continue
        if Q is not None and f.get("id") in Q:
            q = np.asarray(Q[f["id"]], float)
            TL, TR, BR, BL = q
            t = np.linspace(0.15, 0.85, 8)[:, None]
            P = TL + t * (TR - TL)
            Bm = BL + t * (BR - BL)
            u = (Bm - P) / np.maximum(np.linalg.norm(Bm - P, axis=1), 1e-6)[:, None]
            probe = P - ABOVE_CHECK_VIEW_PX * scale * u
            others = [Q[g["id"]] for g in fronts if g is not f and g.get("id") in Q
                      and g.get("kind") != "plinth" and g.get("type") != "plinth"]
            if _in_polys(others, probe).any():
                continue
        out.append(f)
    return out


def _in_polys(polys, pts):
    if not polys:
        return np.zeros(pts.shape[:-1], bool)
    inside = np.zeros(pts.shape[:-1], bool)
    flat = pts.reshape(-1, 2)
    for p in polys:
        c = np.asarray(p, np.float32).reshape(-1, 1, 2)
        r = np.array([cv2.pointPolygonTest(c, (float(x), float(y)), False) >= 0 for x, y in flat])
        inside |= r.reshape(pts.shape[:-1])
    return inside


def _occ_polys(map_doc):
    out = []
    for o in map_doc.get("occluders") or []:
        p = o.get("polygon") if isinstance(o, dict) else o
        try:
            p = np.asarray(p, float).reshape(-1, 2)
        except (TypeError, ValueError):
            continue
        if len(p) >= 3 and np.isfinite(p).all():
            out.append(p)
    return out


def measure_front(lab, q, occ, scale):
    """One front: (status, info). status in {"none", "trim", "refuse"}; info holds the fitted band and the numbers."""
    TL, TR, BR, BL = (np.asarray(v, float) for v in q)
    s = np.linspace(SPAN[0], SPAN[1], COLS)
    P = TL + s[:, None] * (TR - TL)
    B = BL + s[:, None] * (BR - BL)
    h = np.linalg.norm(B - P, axis=1)
    if h.min() < 8:
        return "none", {"why": "tiny"}
    U = (B - P) / h[:, None]
    # the face's colour: the front's lower inner part, clear of the shade under the lip
    gs, gv = np.meshgrid(np.linspace(0.15, 0.85, 15), np.linspace(0.40, 0.90, 11))
    Pg = TL + gs[..., None] * (TR - TL)
    Bg = BL + gs[..., None] * (BR - BL)
    face = np.median(_sample(lab, Pg + gv[..., None] * (Bg - Pg)).reshape(-1, 3), axis=0)
    scan = np.minimum(SCAN_VIEW_PX * scale, SCAN_H_SHARE * h)
    up = max(2, int(round(ABOVE_VIEW_PX * scale)))
    n = int(np.ceil(scan.max())) + 1
    d = np.arange(-up, n, dtype=float)
    pts = P[:, None, :] + d[None, :, None] * U[:, None, :]
    prof_all = _sample(lab, pts)                               # COLS x (up + n) x 3
    above = np.median(prof_all[:, :up - max(1, int(round(scale)))], axis=1)   # the worktop just above the line
    prof = prof_all[:, up:]
    d = d[up:]
    pts = pts[:, up:]
    valid = d[None, :] <= scan[:, None]
    run = max(2, int(round(RUN_VIEW_PX * scale)))
    top = max(2, int(round(LIP_VIEW_PX * scale)))
    occ_col = (_in_polys(occ, pts[:, :int(np.ceil(MAX_VIEW_PX * scale))]).any(axis=1) if occ
               else np.zeros(COLS, bool))
    d_face = _dist(prof, face)
    d_top = _dist(prof, above[:, None, :])
    contrast = _dist(above, face)                              # worktop vs face, per column
    lip = np.median(prof[:, :top], axis=1)
    lipcol = (contrast >= MIN_CONTRAST) & (_dist(lip, above) < _dist(lip, face)) & ~occ_col
    info = {"face_lab": [round(float(v), 1) for v in face], "occ_share": round(float(occ_col.mean()), 3),
            "contrast": round(float(np.median(contrast)), 1), "lip_share": round(float(lipcol.mean()), 3)}
    L = cv2.GaussianBlur(prof[..., 0].astype(np.float32), (1, 5), 0, sigmaY=1.0)

    def first_run(m):
        hits = np.full(len(m), np.nan)
        for i, row in enumerate(m):
            c = np.convolve(row.astype(int), np.ones(run, int), "valid")
            j = np.flatnonzero(c == run)
            if len(j):
                hits[i] = float(j[0])
        return hits

    def snap_valley(hv):
        """The lip's lower edge is often a thin dark line (its shadow): when one lies just above the colour hit, the
        face starts right under it."""
        out = hv.copy()
        back = int(round(SNAP_VIEW_PX * scale))
        for i in range(COLS):
            if np.isnan(hv[i]):
                continue
            j1 = int(hv[i])
            j0 = max(1, j1 - back)
            if j1 - j0 < 2:
                continue
            k = int(np.argmin(L[i, j0:j1])) + j0
            below = L[i, k:min(n, k + run + 2)].max()
            abv = L[i, max(0, k - run):k + 1].max()
            if min(below, abv) - L[i, k] >= MIN_STEP_L:
                w = k
                while w + 1 < n and L[i, w + 1] < L[i, k] + 0.5 * (below - L[i, k]):
                    w += 1
                out[i] = float(w + 1)
        return out

    def fit(hv):
        okc = ~np.isnan(hv) & ~occ_col
        if okc.sum() < 4:
            return None
        a, b, keep, rms = _robust_fit(s[okc], hv[okc], tol=1.5 * scale)
        return a, b, keep.sum() / float(COLS), rms

    r, method, seen = None, None, False
    if np.median(contrast) >= MIN_CONTRAST:
        # primary: the worktop's colour runs on under the line; the face starts where RUN samples in a row are nearer
        # the face's colour than the worktop's
        if lipcol.mean() < MIN_LIP_SHARE:
            return "none", dict(info, why="no_lip")
        seen = lipcol.mean() >= MIN_AGREE
        hits = first_run((d_face < d_top) & valid)
        hits[~lipcol] = np.nan
        r, method = fit(snap_valley(hits)), "colour"
    else:
        # fallback (wood or same-colour fronts: worktop and face look alike): the lip's lower edge = the strongest
        # light-to-dark step along the scan (its shadow)
        k = max(2, int(round(2 * scale)))
        step = np.full(L.shape, -np.inf)
        step[:, k:-k] = L[:, :-2 * k] - L[:, 2 * k:]            # light above, dark below
        step[~valid] = -np.inf
        j = np.argmax(step, axis=1)
        strong = step[np.arange(COLS), j] >= MIN_STEP_L
        r, method = fit(np.where(strong, j.astype(float) + k, np.nan)), "shadow"
        seen = r is not None and r[2] >= MIN_AGREE
    if r is None:
        return ("refuse" if seen else "none"), dict(info, why="no_edge")
    a, b, agree, rms = r
    tt = np.linspace(0.0, 1.0, 41)
    band = np.maximum(a + b * np.clip(tt, SPAN[0], SPAN[1]), 0.0)   # no extrapolation past the measured columns
    Pf = TL + tt[:, None] * (TR - TL)
    Bf = BL + tt[:, None] * (BR - BL)
    hf = np.linalg.norm(Bf - Pf, axis=1)
    info.update(method=method, agree=round(float(agree), 3), rms_px=round(float(rms), 2),
                band_px_max=round(float(band.max()), 1), band_px_median=round(float(np.median(band)), 1),
                band_view_px_max=round(float(band.max() / scale), 1),
                band_h_share_max=round(float((band / np.maximum(hf, 1e-6)).max()), 3))
    if np.median(band) <= MIN_VIEW_PX * scale:
        return "none", info
    why = ("occluded" if occ_col.mean() >= MAX_OCC else
           "columns_disagree" if agree < MIN_AGREE else
           "not_straight" if rms > MAX_RMS_VIEW * scale else
           "band_too_high" if band.max() > MAX_VIEW_PX * scale else
           "band_over_height_share" if (band > MAX_H_SHARE * hf).any() else None)
    if why:
        return ("refuse" if seen or why not in ("columns_disagree", "not_straight") else "none"), dict(info, why=why)
    Uf = (Bf - Pf) / np.maximum(hf, 1e-6)[:, None]
    # along the fitted straight line, stopping short of the face (worktop_band then paints back any pixel column
    # whose uncovered pixels look like the face)
    cut = np.maximum(band - SAFE_VIEW_PX * scale, 0.0)
    info["_face"], info["_top"] = face, np.median(above, axis=0)
    info.update(cut_px_max=round(float(cut.max()), 1), cut_px_median=round(float(np.median(cut)), 1),
                cut_view_px_max=round(float(cut.max() / scale), 1))
    info["_poly"] = np.vstack([Pf - UP_PX * Uf, (Pf + cut[:, None] * Uf)[::-1]])
    info["_cut"], info["_xs"] = cut, (Pf + 0.5 * cut[:, None] * Uf)[:, 0]
    return "trim", info


def face_shown(lab, cut, face, top, scale):
    """Pixels of `cut` to paint back: in each pixel column, from the first run of FACE_RUN_VIEW_PX pixels that look like
    the face (`facey`: nearer the face's colour than the worktop's, and not a dark shadow), or from just under the lip's
    dark shadow line (075318 C1a: a thin lit row of the door's top edge under it), down to the cut's end. The cut must
    uncover worktop or its shadow only, never old face (owner's eye T-144: 075318 C3a read as a chipped door top)."""
    back = np.zeros_like(cut)
    ys, xs = np.nonzero(cut)
    if not len(ys):
        return back
    run = max(1, int(round(FACE_RUN_VIEW_PX * scale)))
    fy = facey(lab[ys, xs], face, top)
    fm = np.zeros_like(cut)
    fm[ys[fy], xs[fy]] = True
    dm = np.zeros_like(cut)                                    # the lip's dark shadow line
    dk = lab[ys, xs, 0] < DARK_SHARE * min(face[0], top[0])
    dm[ys[dk], xs[dk]] = True
    x0, x1 = int(xs.min()), int(xs.max())
    depth = np.zeros(x1 - x0 + 1, int)                         # per pixel column: rows to paint back from the cut's end
    for x in range(x0, x1 + 1):
        col = np.flatnonzero(cut[:, x])
        if len(col) < run:
            continue
        dl = np.flatnonzero(dm[col, x])
        if len(dl):                                            # under the lip's shadow line is the face, never lip
            depth[x - x0] = len(col) - (dl[-1] + 1)
        f = fm[col, x].astype(int)
        if f.sum() < run:
            continue
        c = np.convolve(f, np.ones(run, int), "valid")
        j = np.flatnonzero(c == run)
        if len(j):
            depth[x - x0] = max(depth[x - x0], len(col) - j[0])
    # a running median across columns: the paint-back follows runs of columns (a sliver of old face), not single
    # columns (owner's eye: no ragged edge)
    k = max(3, int(round(BACK_SMOOTH_VIEW_PX * scale)) | 1)
    pad = np.pad(depth, k // 2, mode="edge")
    depth = np.array([int(np.median(pad[i:i + k])) for i in range(len(depth))])
    for x in range(x0, x1 + 1):
        d = depth[x - x0]
        if d > 0:
            col = np.flatnonzero(cut[:, x])
            back[col[max(0, len(col) - d):], x] = True
    return back


def worktop_band(image_bgr, map_doc, paints=None, any_group=False):
    """-> (keep mask HxW bool or None, report). report = {"trimmed": [...], "refused": [...]} per front id; each trimmed
    entry carries the band's height (px, max / median along the front) - the map's top line stays where it is."""
    H, W = image_bgr.shape[:2]
    rep = {"trimmed": [], "refused": []}
    try:
        Qall = quads({"lines": map_doc["lines"], "fronts": [f for f in map_doc.get("fronts", [])
                                                            if len(f.get("sides") or []) == 4]})
    except (KeyError, TypeError, ValueError, np.linalg.LinAlgError):
        return None, rep
    scale = W / VIEW_W
    cand = candidates(map_doc, paints, Qall, scale, any_group)
    if not cand:
        return None, rep
    lab = _lab(image_bgr)
    occ = _occ_polys(map_doc)
    keep = np.zeros((H, W), bool)
    cuts = []
    for f in cand:
        q = Qall.get(f["id"])
        if q is None or not np.isfinite(q).all():
            continue
        try:
            st, info = measure_front(lab, q, occ, scale)
        except (ValueError, IndexError, np.linalg.LinAlgError):
            st, info = "refuse", {"why": "error"}
        if st == "none":
            continue
        if st == "refuse":
            rep["refused"].append({"id": f["id"], **{k: v for k, v in info.items() if not k.startswith("_")}})
            continue
        band = np.zeros((H, W), np.uint8)
        cv2.fillPoly(band, [np.round(info["_poly"] * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        own = np.zeros((H, W), np.uint8)                       # inside the front's sides (and its edge band above)
        TL, TR, BR, BL = (np.asarray(v, float) for v in q)
        u0, u1 = (BL - TL) / max(np.linalg.norm(BL - TL), 1e-6), (BR - TR) / max(np.linalg.norm(BR - TR), 1e-6)
        cv2.fillPoly(own, [np.round(np.array([TL - UP_PX * u0, TR - UP_PX * u1, BR, BL]) * 16).astype(np.int32)],
                     1, cv2.LINE_8, 4)
        cuts.append((f["id"], (band > 0) & (own > 0), info))
    if not cuts:
        return None, rep
    done = {fid for fid, _, _ in cuts}
    others = np.zeros((H, W), np.uint8)                        # never the pixels of a front that is not trimmed
    for g, qg in Qall.items():
        if g not in done and np.isfinite(qg).all():
            cv2.fillPoly(others, [np.round(np.asarray(qg) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
    for fid, cut, info in cuts:
        cut &= others == 0
        pre = cut.sum(axis=0)
        cut &= ~face_shown(lab, cut, info["_face"], info["_top"], scale)
        keep |= cut
        # the trimmed height AFTER the paint-back: the fitted cut at each point along the top line, less the rows
        # painted back in that pixel column
        xs = np.clip(np.round(info["_xs"]).astype(int), 0, W - 1)
        hts = np.maximum(info["_cut"] - (pre - cut.sum(axis=0))[xs], 0.0)
        rep["trimmed"].append({"id": fid, "trimmed_height_px": round(float(hts.max()), 1),
                               "trimmed_height_median_px": round(float(np.median(hts)), 1),
                               "trimmed_height_view_px": round(float(hts.max() / scale), 1),
                               "lip_height_px": info["band_px_max"], "lip_height_median_px": info["band_px_median"],
                               "method": info["method"],
                               "agree": info["agree"], "rms_px": info["rms_px"], "cut_px": int(cut.sum())})
    return (keep if keep.any() else None), rep
