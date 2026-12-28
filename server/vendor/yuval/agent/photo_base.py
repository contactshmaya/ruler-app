# -*- coding: utf-8 -*-
"""20.11 (מחקר 10, גרסה 3 "מתחילים מהצילום" - יובל אישר לבנות מאחורי מתג כבוי, 19.11 23:32): PHOTO_BASE.
The new front = THE PHOTO ITSELF in the new colour; only what changes is taken off it (the old handle, the old
profile, the old gloss).  No joint is drawn - every joint is the one that was photographed, where it really is.
Per run of fronts:  result = w x (this) + (1 - w) x (the render of version 2, real_look);  w = 0 on an old dark
front and on a jump to a much lighter colour; always the engine's drawing on a virtual / closed door and a repair.
Built from kitchen\\bench-מחקר-10\\סבב-3\\קוד\\r10_v3.py (the reference: render_v3, decompose, robust_mid, grain_fit,
groove_from_seam) and מתכון-גרסה-3.md - the same formulas and numbers.  Page size, numpy + cv2 only.
Called from export_web.measure() after real_look.page; the call is wrapped: any error = the look of version 2.
Switches: PHOTO_BASE (off) and PHOTO_BASE_MODE ("clean" = חלק ונקי, the default / "color" = רק הצבע)."""
import time
import zlib
import hashlib
import numpy as np
import cv2

import real_look as K
from real_look import WY, R10, _lin, _srgb, _mblur

V3 = dict(
    beta=0.5,            # כמה מהקפיצה בין חזיתות שכנות נשאר (0 = אחיד לגמרי, 1 = כמו בצילום)
    gloss=0.6,           # כמה מהברק / ההבהרות של החזית הישנה נשאר (חומר חדש מט)
    pos_cap=0.35, kan_cap=2.5,
    gain_lo=2.5, gain_hi=5.0,     # בהירות חדשה / ישנה: עד lo - הצילום; מעל hi - הרינדור של גרסה 2
    old_lo=0.06, old_hi=0.14,     # בהירות ליניארית של החזית הישנה: מתחת ל-lo תמיד גרסה 2
    edge_px=2.0,         # "חלק ונקי": ברוחב הזה מקצה החזית נשאר הצילום (התפר האמיתי)
    mid_keep=0.5,        # "חלק ונקי": כמה מהצל הרך נשאר בפנים החזית
    mid_win=61,          # חלון החציון (px בדף של 1280)
    seam_gain=1.0,
    seam_reach=5.0,      # מנוע 4: תפר אמיתי שהמפה מפספסת עד כך (px בדף של 1280) נשאר ולא נמחק עם הפרופיל (0 = כמו בייחוס)
    seam_dark=0.07,      # ...מה נחשב תפר: כהה מהצל הרך של החזית ביותר מזה (log)
    chroma_keep_cap=0.15, chroma_flat_cap=0.08,
    outlier_l=0.45, outlier_c=0.12,
    grain_tol=0.10, grain_steps=6,
    groove_reach=4.0,    # הידית האינטגרלית: התפר האמיתי נמצא עד כך (px בדף של 1280) מהקו של המפה
    groove_core_px=1.3,  # 20.11 (יובל: "זה חריץ, רווח אמיתי - צריך להיות חד"): הקו הכהה של הידית, לפחות כך (px בדף של 1280)
    groove_lip=0.5,      # כמה מהשפה המוארת של המנוע (על חזית שכבר לא בהירה "עד הסוף" היא נראתה קו לבן מצויר)
    seam_sharp=2.2,      # 20.11: התפר שצולם - מועמק (חזקה על ההחזר; 1 = כמו בצילום) ...
    seam_close=7,        # ... ורציף: קטעים חסרים לאורכו (עד כך, px בדף של 1280) נסגרים ("טוש שנגמר לו הצבע")
)

_CACHE = {}              # one photo at a time (the renders of a photo share the decomposition)
_CACHE_CH = {}

# RULER-APP (T-086, h09 D1, D-242 "no detail of the old door may show through"). Yuval's original: P["mid_keep"]
# (0.5). The "soft shade" kept inside a front is the 61 px median of the photo's detail layer; an old door's own
# detail bigger than half that window (a cup handle, a lighter louvre / shaker panel and its slats) survives the
# median and printed a soft blob / banded rectangle on the new front. The photo's real light and shade stay with the
# light field (base + the front's level) and the real joints near the edges; None = Yuval's value.
RULER_MID_KEEP = 0.0

# RULER-APP (T-091): the map's own extra elements (a plinth, a strip) are not part of any front here. Yuval's: what the
# engine painted within 6 px of a front - a plinth under a base run - was given to the nearest front, so the front's
# photo statistics (its level, its grain strength) changed when a plinth was added, and every front's render moved a
# little (web010: ~2k px after the T-091 grain seed). Now they keep the engine's own drawing. False = Yuval's.
RULER_PB_EXTRAS_OWN = True

# RULER-APP (T-093): the grain on each front is measured and fitted on that front alone. Yuval's: one grain strength
# for the whole page (the photo's noise over all fronts' insides) and one gain after the JPEG (fitted over all fronts
# together), so moving one door or adding a plinth changed every front's grain (synthetic door move: up to 14 levels
# on the other fronts). Now each front's strength is the photo's own noise inside that front, and its gain is fitted
# on that front's own pixels (fronts under PB_GRAIN_MIN_PX inside px: the photo's whole-page noise, the median gain).
# False = Yuval's behaviour.
RULER_PB_GRAIN_PER_FRONT = True
PB_GRAIN_MIN_PX = 500
PB_GRAIN_FLOOR = 0.5         # a front's grain is never below this x the page's (a lit front beside grainy ones)
PB_GRAIN_CAP = 1.5           # ... and never above this x the page's (a noisy old door beside calm ones)
PB_GAIN_CAP = 2.0            # the fitted gain at most this: a faint grain layer that the JPEG wipes is not blown up
                             # (its photo texture would come up with it - erez2 U4 at gain 4.9)


def _mad(v):
    return float(1.4826 * np.median(np.abs(v - np.median(v)))) if v.size else 0.0


def _sig_by_label(gray, lbl, mask, ids):
    """{label: the photo-noise sigma (K.noise_sigma) over mask & label} for labels with >= PB_GRAIN_MIN_PX px"""
    hp = gray - cv2.GaussianBlur(gray, (0, 0), 1.2)
    act = cv2.GaussianBlur(np.abs(cv2.Laplacian(cv2.GaussianBlur(gray, (0, 0), 2.0), cv2.CV_32F)), (0, 0), 3)
    out = {}
    for i in ids:
        mk = mask & (lbl == i)
        if mk.sum() < PB_GRAIN_MIN_PX:
            continue
        thr = np.percentile(act[mk], 40)
        out[i] = _mad(hp[mk & (act <= thr)])
    return out


def _extras_mask(spec, shape, work_w):
    """the map's plinths / strips at the page size (bool). RULER_PLINTH_RECESSED: minus the fronts' quads where a
    plinth overlaps them."""
    sc = shape[1] / float(work_w)
    m = np.zeros(shape[:2], np.uint8)
    for f in spec.get("fronts", []) or []:
        if f.get("type") in ("plinth", "strip") and f.get("quad") is not None:
            cv2.fillPoly(m, [np.round(np.asarray(f["quad"], np.float64) * sc).astype(np.int32)], 1)
    if RULER_PLINTH_RECESSED and m.any():
        m &= ~plinth_under_fronts(spec, shape, sc)
    if RULER_UNDERSIDE_FRONT_WINS and m.any():
        und, fr = _underside_and_fronts(spec, shape, sc)
        if und.any():
            cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
            spill = cv2.dilate(und, cross) & ~cv2.dilate(fr, cross)   # the strip's own 1-px spill (not beside a door)
            m = (m | spill) & ~(und & fr)
    return m > 0


# RULER-APP (T-149): a wall cabinet's underside strip (type "strip", kind "underside") shares the doors' bottom line, so
# its quad and the doors' quads both cover that pixel row. _extras_mask took the row away from the doors (painted minus
# the extras), the doors lost their bottom row in the labels, and each door's own-noise sample (T-093 per-front grain)
# and its edge distance shifted: on the synthetic kitchen door U2 changed in a 5 x 5 synthetic-grain patch (13 px, up to
# 8 levels). And the engine's 1-px anti-aliased spill beside the strip's ends (painted, outside its quad) was labelled
# to the nearest door, so that door's light fit (decompose) and the 61-px median beside it moved by 1 level. On: the
# strip's mask takes its 1-px spill (pixels 4-adjacent to the strip and not to a front), and where it meets a front's or panel's quad the front keeps those pixels (as
# RULER_PLINTH_RECESSED does for plinths). Maps without an underside strip: unchanged. False = as before.
RULER_UNDERSIDE_FRONT_WINS = True


def _underside_and_fronts(spec, shape, sc=1.0):
    """(underside strips, fronts and panels) as uint8 0/1 masks at `shape` (quads scaled by sc). A front's mask is
    every pixel the engine's anti-aliased fill of its quad touches (render._poly_full > 0, T-149 r4): on a sloped
    shared line the door's partly covered bottom pixels are painted as door with or without the strip"""
    us = np.zeros(shape[:2], np.uint8)
    fr = np.zeros(shape[:2], np.uint8)
    fq = []
    for f in spec.get("fronts", []) or []:
        if f.get("quad") is None:
            continue
        t = f.get("type", "front")
        under = t == "strip" and f.get("kind") == "underside"
        if under or t in ("front", "panel"):
            if under:
                cv2.fillPoly(us, [np.round(np.asarray(f["quad"], np.float64) * sc).astype(np.int32)], 1)
            else:
                fq.append(np.asarray(f["quad"], np.float64) * sc)
    if fq and us.any():
        import render as _R
        fr = (_R._poly_full(fq, shape[:2]) > 0).astype(np.uint8)
    return us, fr


# RULER-APP (T-129 r3, owner rule D-288 "a plinth is never in front of a front; it is recessed by definition"): where a
# plinth's quad overlaps a front's quad, the front wins, whatever the map's `behind` lists say. Here: the overlap stays
# the front's (it is labelled, measured and drawn with the front; Yuval's / T-091: the whole plinth quad kept the
# engine's drawing, so the plinth's top line became the front's edge and the photo's edge shade was drawn there - a
# dark line across the bottom of the door above it, own_hob_low N8 under N7). Panels (type "panel") win too
# (T-129 r3 follow-up; render.RULER_PLINTH_UNDER_PANELS keeps the plinth's paint off them). Strips are not changed.
# False = as before.
RULER_PLINTH_RECESSED = True


def plinth_under_fronts(spec, shape, sc=1.0):
    """uint8 0/1 at `shape`: the fronts' and panels' quads (map type "front" or "panel", quads scaled by sc) over any
    plinth's quad"""
    pl = np.zeros(shape[:2], np.uint8)
    fr = np.zeros(shape[:2], np.uint8)
    for f in spec.get("fronts", []) or []:
        if f.get("quad") is None:
            continue
        t = f.get("type", "front")
        if t in ("plinth", "front", "panel"):
            cv2.fillPoly(pl if t == "plinth" else fr,
                         [np.round(np.asarray(f["quad"], np.float64) * sc).astype(np.int32)], 1)
    return pl & fr


# ------------------------------------------------------------------ small helpers
def _boxes(lbl):
    """{label: (y0, y1, x0, x1)} - the bounding box of every label (so per-front work is done in its own window)"""
    ys, xs = np.nonzero(lbl)
    if not len(ys):
        return {}
    v = lbl[ys, xs]
    o = np.argsort(v, kind="stable")
    v, ys, xs = v[o], ys[o], xs[o]
    st = np.flatnonzero(np.r_[True, v[1:] != v[:-1]])
    y0, y1 = np.minimum.reduceat(ys, st), np.maximum.reduceat(ys, st)
    x0, x1 = np.minimum.reduceat(xs, st), np.maximum.reduceat(xs, st)
    return {int(v[s]): (int(a), int(b) + 1, int(c), int(d) + 1) for s, a, b, c, d in zip(st, y0, y1, x0, x1)}


def page_fronts(spec, shape, work_w, painted, skip=()):
    """(lbl0, grp0, ids): the fronts of the map at the page size.  A painted appliance panel counts as a front
    (as in the reference); a virtual front and the ids in `skip` (kept as photographed) do not."""
    sc = shape[1] / float(work_w)
    lbl = np.zeros(shape[:2], np.int32)
    grp = np.zeros(shape[:2], np.int32)
    names, ids = {}, {}
    for i, f in enumerate(spec["fronts"]):
        if f.get("quad") is None or f.get("virtual") or f.get("id") in skip:
            continue
        m = np.zeros(shape[:2], np.uint8)
        cv2.fillPoly(m, [np.round(np.asarray(f["quad"], np.float64) * sc).astype(np.int32)], 1)
        if f.get("type", "front") != "front":
            if f.get("type") != "appliance" or m.sum() < 50 or float(painted[m > 0].mean()) < 0.6:
                continue
        g = str(f.get("group") or "?")[:1].upper() + ("s" if f.get("facing") == "side" else "")
        lbl[m > 0] = i + 1
        grp[m > 0] = names.setdefault(g, len(names) + 1)
        ids[f.get("id")] = i + 1
    return lbl, grp, ids


def full_labels(lbl, grp, painted):
    """a label for every painted pixel: the joints and strips between the fronts get the nearest front"""
    z = (lbl == 0).astype(np.uint8)
    _, lab = cv2.distanceTransformWithLabels(z, cv2.DIST_L2, 3, labelType=cv2.DIST_LABEL_PIXEL)
    n = int(lab.max()) + 1
    lut = np.zeros(n, np.int32)
    lut[lab[lbl > 0]] = lbl[lbl > 0]
    lutg = np.zeros(n, np.int32)
    lutg[lab[lbl > 0]] = grp[lbl > 0]
    lf, gf = lut[lab], lutg[lab]
    lf[~painted] = 0
    gf[~painted] = 0
    return lf, gf


def robust_mid(d, k=1.0, win=61):
    """the soft shade of the face without handles, profile and glints: a big median, then a light blur"""
    lo, hi = -0.30, 0.20
    d8 = (np.clip((d - lo) / (hi - lo), 0, 1) * 255 + 0.5).astype(np.uint8)
    big = cv2.medianBlur(d8, int(win * k) | 1).astype(np.float32) / 255.0 * (hi - lo) + lo
    return cv2.GaussianBlur(big, (0, 0), 3.0 * k).astype(np.float32)


# ------------------------------------------------------------------ step 0: once per photo
def decompose(before, lbl, grp, P, R):
    """l = base + j_i + d (log luminance on the fronts, page size) - as the reference, per-front work in windows"""
    H, W = lbl.shape
    k = max(H, W)
    w = lbl > 0
    lb = _lin(before)
    y = (lb @ WY).astype(np.float32)
    ly = np.log(np.maximum(y, 2e-3)).astype(np.float32)
    lc = (np.log(np.maximum(lb, 2e-3)) - ly[:, :, None]).astype(np.float32)
    bx = _boxes(lbl)
    ids = sorted(bx)
    k7, k3 = np.ones((7, 7), np.uint8), np.ones((3, 3), np.uint8)
    med, cmed, area, gof = {}, {}, {}, {}
    for i in ids:
        y0, y1, x0, x1 = bx[i]
        m = lbl[y0:y1, x0:x1] == i
        er = cv2.erode(m.astype(np.uint8), k7, borderValue=0) > 0
        mm = er if er.sum() > 60 else m
        lyw = ly[y0:y1, x0:x1]
        lo, hi = np.percentile(lyw[mm], [35, 90])
        sel = mm & (lyw >= lo) & (lyw <= hi)
        if not sel.any():
            sel = mm
        med[i] = float(np.median(lyw[sel]))
        cmed[i] = np.median(lc[y0:y1, x0:x1][sel], axis=0)
        area[i] = int(m.sum())
        gof[i] = int(np.bincount(grp[y0:y1, x0:x1][m]).argmax())
    # a front whose OLD colour differs from its run (two-tone, wood beside paint): moved to the level of its neighbours
    outl, shift = {i: False for i in ids}, {i: 0.0 for i in ids}
    sig_s = 0.06 * k
    for g in sorted(set(gof.values())):
        gi = [i for i in ids if gof[i] == g]
        cg = np.median(np.array([cmed[i] for i in gi]), axis=0)
        ar_ = np.array([float(area[i]) for i in gi])
        md_ = np.array([med[i] for i in gi])
        o_ = np.argsort(md_)
        gm_ = float(md_[o_][np.searchsorted(np.cumsum(ar_[o_]), 0.5 * ar_.sum())])     # the area-weighted median
        for i in gi:
            # (מנוע 4: also by brightness against the run's own median - a big glass flap is its own neighbour in the
            # smooth field below and was not found there)
            outl[i] = float(np.abs(cmed[i] - cg).max()) > P["outlier_c"] or abs(med[i] - gm_) > P["outlier_l"]
        omap = np.zeros((H, W), np.float32)
        for i in gi:
            y0, y1, x0, x1 = bx[i]
            omap[y0:y1, x0:x1][lbl[y0:y1, x0:x1] == i] = med[i]
        mg_all = float(np.median([med[i] for i in gi]))
        for it in range(3):
            reg = np.zeros((H, W), bool)
            for i in gi:
                if not outl[i]:
                    y0, y1, x0, x1 = bx[i]
                    reg[y0:y1, x0:x1] |= lbl[y0:y1, x0:x1] == i
            if not reg.any():
                s_f = np.full((H, W), mg_all, np.float32)
            else:
                den = cv2.GaussianBlur(reg.astype(np.float32), (0, 0), sig_s)
                s_f = cv2.GaussianBlur(omap * reg, (0, 0), sig_s) / np.maximum(den, 1e-4)
                s_f = np.where(den > 1e-3, s_f, float(np.median(omap[reg])))
            ch = False
            for i in gi:
                y0, y1, x0, x1 = bx[i]
                dev = med[i] - float(np.median(s_f[y0:y1, x0:x1][lbl[y0:y1, x0:x1] == i]))
                shift[i] = dev
                if not outl[i] and abs(dev) > P["outlier_l"]:
                    outl[i] = True
                    ch = True
            if not ch:
                break
    lfix = ly.copy()
    smap = np.zeros((H, W), np.float32)
    for i in ids:
        if outl[i]:
            y0, y1, x0, x1 = bx[i]
            m = lbl[y0:y1, x0:x1] == i
            lfix[y0:y1, x0:x1][m] -= shift[i]
            smap[y0:y1, x0:x1][m] = shift[i]
        else:
            shift[i] = 0.0
    lw = lfix.copy()
    for i in ids:
        y0, y1, x0, x1 = bx[i]
        m = lbl[y0:y1, x0:x1] == i
        er = cv2.erode(m.astype(np.uint8), k3, borderValue=0) > 0
        lfw = lfix[y0:y1, x0:x1]
        v = lfw[er] if er.sum() > 40 else lfw[m]
        a, b = np.percentile(v, [R["win_lo"], R["win_hi"]])
        lw[y0:y1, x0:x1][m] = np.clip(lfw[m], a, b)
    a_old = float(np.exp(np.median(ly[w])))
    sig = R["sig_lo"] * k * (R["dark_sig"] if a_old < R["dark_y"] else 1.0)
    base = np.zeros((H, W), np.float32)
    G = np.zeros((H, W), np.float32)
    grng, gar = {}, {}
    for g in sorted(set(gof.values())):
        reg = (grp == g) & w
        f = _mblur(lw, reg.astype(np.float32), sig)
        base[reg] = f[reg]
        v = f[reg]
        G[reg] = np.median(v)
        grng[g] = float(np.percentile(v, 95) - np.percentile(v, 5)) / np.log(2.0)
        gar[g] = int(reg.sum())
    Rr = max(float(np.average(list(grng.values()), weights=[gar[g] for g in grng])), 1e-3)
    g0 = max(gar, key=gar.get)
    G0 = float(np.median(G[(grp == g0) & w]))
    gamma = min(R["gamma_max"], float(np.clip(R["gamma0"] * Rr, R["range_lo"], R["range_hi"])) / Rr)
    dG = np.clip(R["beta_grp"] * (G - G0), -R["grp_cap"], R["grp_cap"])
    sh = dG + gamma * (base - G)
    ref = float(np.percentile(sh[w], R["ref_pct"]))
    sh = np.clip(sh - ref, np.log(R["lo"]), np.log(R["hi"])).astype(np.float32)
    sh[~w] = 0.0
    jmap = np.zeros((H, W), np.float32)
    for i in ids:
        y0, y1, x0, x1 = bx[i]
        m = lbl[y0:y1, x0:x1] == i
        er = cv2.erode(m.astype(np.uint8), k7, borderValue=0) > 0
        mm = er if er.sum() > 60 else m
        jmap[y0:y1, x0:x1][m] = float(np.median((lw[y0:y1, x0:x1] - base[y0:y1, x0:x1])[mm]))
    d = (lfix - base - jmap).astype(np.float32)
    d[~w] = 0.0
    return dict(y=y, lc=lc, base=base, sh=sh, j=jmap, d=d, shift=smap, med=med, cmed=cmed, area=area, outl=outl,
                gof=gof, bx=bx, gamma=gamma, range_stops=Rr, a_old=a_old)


def _photo(before, eng, spec, work_w, force_eng, skip, mode, P, R):
    """everything that depends on the photo and the map only (cached for all the colours of the photo)"""
    H, W = before.shape[:2]
    kp = W / 1280.0
    painted = np.any(eng != before, axis=2)
    # (the colours of a photo share this preparation, made from the first one rendered: its chance holes - a new
    # colour close to the old one - are closed here; page() then keeps only what each render itself painted)
    painted = cv2.morphologyEx(painted.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)) > 0
    if force_eng is not None:
        painted &= ~force_eng
    if RULER_PB_EXTRAS_OWN:                                    # RULER-APP (T-091): extras keep the engine's drawing
        painted &= ~_extras_mask(spec, (H, W), work_w)
    lbl0, grp0, ids = page_fronts(spec, (H, W), work_w, painted, skip)
    lbl0 = np.where(painted, lbl0, 0)
    grp0 = np.where(painted, grp0, 0)
    if (lbl0 > 0).sum() < 500:
        return None
    # מנוע 4: what the engine painted away from every front of the map (a glass door, a strip, a plinth) is not a
    # front's joint - it stays with the engine's drawing
    far = cv2.distanceTransform((lbl0 == 0).astype(np.uint8), cv2.DIST_L2, 3) > 6.0 * kp
    painted = painted & ~far
    lbl, grp = full_labels(lbl0, grp0, painted)
    w = lbl > 0
    D = decompose(before, lbl, grp, P, R)
    bx0 = _boxes(lbl0)
    edge = np.zeros((H, W), np.float32)                        # the distance from the front's own edge (inside it)
    for i, (y0, y1, x0, x1) in bx0.items():
        y0, y1, x0, x1 = max(y0 - 1, 0), min(y1 + 1, H), max(x0 - 1, 0), min(x1 + 1, W)
        dt = cv2.distanceTransform((lbl0[y0:y1, x0:x1] == i).astype(np.uint8), cv2.DIST_L2, 3)
        edge[y0:y1, x0:x1] = np.maximum(edge[y0:y1, x0:x1], dt)
    d0 = D["d"]
    yb = D["y"]
    hp = yb - cv2.GaussianBlur(yb, (0, 0), 1.0)                 # the photo's own grain
    inner = edge > 4
    sg = float(1.4826 * np.median(np.abs(hp[inner] - np.median(hp[inner])))) if inner.sum() > 500 else 0.0
    if RULER_PB_GRAIN_PER_FRONT:                               # RULER-APP (T-093): each front's own noise
        sg_all = _mad(hp[::3, ::3].ravel())                    # the whole page (no map in it): small fronts
        sgm = np.full((H, W), sg_all, np.float32)
        own = K._inner_by_label(lbl0)                          # each front, past the JPEG's reach from its edge
        for i in _boxes(lbl0):
            mk = own & (lbl0 == i)
            if mk.sum() >= PB_GRAIN_MIN_PX:
                sgm[lbl == i] = float(np.clip(_mad(hp[mk]), PB_GRAIN_FLOOR * sg_all, PB_GRAIN_CAP * sg_all))
        sg = sg_all if sg_all > 0 else sg
    if RULER_PB_GRAIN_PER_FRONT and sg > 0:
        bad = cv2.dilate((np.abs(hp) > 3.0 * sgm).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        rs = np.random.RandomState(zlib.crc32(np.ascontiguousarray(before[::61, ::59]).tobytes()) % (2 ** 31))
        syn = cv2.GaussianBlur(rs.standard_normal((H, W)).astype(np.float32), (0, 0), 0.55)
        syn *= sgm / max(float(syn.std()), 1e-6)
        grain = np.where(bad, syn, hp).astype(np.float32)
    elif sg > 0:                                               # beside structure it is not grain: synthetic, same strength
        bad = cv2.dilate((np.abs(hp) > 3.0 * sg).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        rs = np.random.RandomState(zlib.crc32(np.ascontiguousarray(before[::61, ::59]).tobytes()) % (2 ** 31))
        syn = cv2.GaussianBlur(rs.standard_normal((H, W)).astype(np.float32), (0, 0), 0.55)
        syn *= sg / max(float(syn.std()), 1e-6)
        grain = np.where(bad, syn, hp).astype(np.float32)
    else:
        grain = np.zeros_like(hp)
    rs2 = np.random.RandomState(12345)                         # + a wider grain (survives the JPEG), same strength
    syn2 = cv2.GaussianBlur(rs2.standard_normal((H, W)).astype(np.float32), (0, 0), 0.9)
    syn2 *= (sgm if RULER_PB_GRAIN_PER_FRONT else sg) / max(float(syn2.std()), 1e-6)
    glayer0 = (0.6 * grain + 0.8 * syn2).astype(np.float32)
    mid = robust_mid(d0, kp, P["mid_win"])
    a_ = np.zeros((H, W), np.float32)                          # 0 = the photo stays, 1 = smoothed
    if mode == "clean":
        a_ = np.clip((edge - P["edge_px"] * kp) / (1.5 * kp), 0.0, 1.0)
        a_[lbl0 == 0] = 0.0                                    # between the fronts: the photo (the real joint)
        if P["seam_reach"] > 0:
            # מנוע 4: a real joint the map misses by a few px must not be wiped with the old profile - a dark line
            # (against the soft shade of the face) within seam_reach of a front's edge stays as photographed
            res_ = cv2.GaussianBlur(d0 - mid, (0, 0), 0.6 * kp)
            emax = np.zeros(int(lbl0.max()) + 1, np.float32)   # ...but not the old frame of a small shaker front:
            np.maximum.at(emax, lbl0.ravel(), edge.ravel())    # no farther than 5% of the front's smaller side
            reach_ = np.minimum(P["seam_reach"] * kp, 0.10 * emax)[lbl0] + P["edge_px"] * kp
            near = (edge > 0) & (edge <= reach_)
            sk = near & (res_ < -P["seam_dark"])
            sk = cv2.morphologyEx(sk.astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, 3), np.uint8)) | \
                cv2.morphologyEx(sk.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 1), np.uint8))
            n_, cc, st, _ = cv2.connectedComponentsWithStats(sk, connectivity=8)
            keep = np.zeros(n_, bool)                          # a line, not a blob: long and thin
            for j in range(1, n_):
                bw, bh, ar = st[j, cv2.CC_STAT_WIDTH], st[j, cv2.CC_STAT_HEIGHT], st[j, cv2.CC_STAT_AREA]
                keep[j] = max(bw, bh) >= 14 * kp and ar <= 4.5 * kp * max(bw, bh)
                if keep[j]:
                    # 20.11 (שיר: שאריות מקווקוות של מסגרת השייקר): where the map's own edge already sits on a dark
                    # joint, a second dark line just inside it is the old frame, not a missed joint - it goes
                    pad = int(np.ceil((P["seam_reach"] + P["edge_px"] + 1) * kp))
                    xa, ya = st[j, cv2.CC_STAT_LEFT], st[j, cv2.CC_STAT_TOP]
                    y0, y1, x0, x1 = max(ya - pad, 0), min(ya + bh + pad, H), max(xa - pad, 0), min(xa + bw + pad, W)
                    band = ((edge[y0:y1, x0:x1] <= P["edge_px"] * kp) & painted[y0:y1, x0:x1])
                    if band.sum() >= 8 and float(np.percentile(d0[y0:y1, x0:x1][band], 25)) < np.log(0.88):
                        keep[j] = False
            sk = keep[cc]
            if sk.any():
                sk = cv2.GaussianBlur(cv2.dilate(sk.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32),
                                      (0, 0), 0.7 * kp)
                a_ = a_ * (1.0 - np.clip(sk, 0.0, 1.0))
    mid_keep = P["mid_keep"] if RULER_MID_KEEP is None else RULER_MID_KEEP     # RULER-APP (T-086)
    dd = d0 * (1 - a_) + mid_keep * mid * a_
    cm = np.zeros((H, W, 3), np.float32)                       # the photo's own fine changes of hue (where it stays)
    for i, v in D["cmed"].items():
        y0, y1, x0, x1 = D["bx"][i]
        cm[y0:y1, x0:x1][lbl[y0:y1, x0:x1] == i] = v
    cdev = np.clip(cv2.GaussianBlur(D["lc"] - cm, (0, 0), 0.7), -P["chroma_keep_cap"], P["chroma_keep_cap"]) * \
        (1.0 - a_)[:, :, None]
    oldY = np.exp(D["base"] + D["j"] + D["shift"]).astype(np.float32)
    return dict(painted=painted, lbl0=lbl0, lbl=lbl, grp=grp, w=w, ids=ids, D=D, edge=edge, d0=d0, mid=mid, a=a_,
                d=dd.astype(np.float32), cdev=cdev.astype(np.float32), glayer0=glayer0, sg=sg, oldY=oldY, kp=kp)


# ------------------------------------------------------------------ the routed pull, anchored to the real joint
def _seam_fit(dbl, cols, e0, slope0, reach, kp, H):
    """the photographed joint near the line e0 (per column): a robust straight line - parallel to the map's cut up to
    a small tilt.  Returns the correction per column, or None when the photo does not agree on a line."""
    offs = np.arange(-reach, reach + 1)
    rows = np.clip(np.round(e0 - 0.5).astype(int)[None, :] + offs[:, None], 0, H - 1)
    vals = dbl[rows, cols[None, :]]
    best = offs[np.argmin(vals, axis=0)].astype(np.float64)
    ok = vals.min(axis=0) < np.log(0.93)
    if ok.sum() < max(8, 0.35 * len(cols)):
        return None
    xs_, ys_ = cols[ok].astype(np.float64), best[ok]
    xm = float(xs_.mean())
    wt = np.ones(len(xs_))
    co = np.array([0.0, float(np.median(ys_))])
    deg = 1 if np.ptp(xs_) > 30 * kp else 0
    for _ in range(6):
        co = np.polyfit(xs_ - xm, ys_, deg, w=wt)
        co = np.r_[0.0, co] if len(co) == 1 else co
        co[0] = float(np.clip(co[0], -0.03, 0.03))             # a tilt against the map's cut: a little only
        co[1] = float(np.average(ys_ - co[0] * (xs_ - xm), weights=wt))
        rs = ys_ - np.polyval(co, xs_ - xm)
        wt = 1.0 / (1.0 + (rs / 0.7) ** 2)
    if float((np.abs(ys_ - np.polyval(co, xs_ - xm)) <= 1.0).mean()) < 0.55:
        return None
    fit = np.polyval(co, cols - xm)
    return fit if np.abs(fit).max() <= reach + 0.5 else None


def grooves(S, plan, sc, P, R_, rep=None):
    """(mult, lip, core): the engine's own profile (render._groove_mult) laid from the REAL joint of the photo.
    20.11 (יובל: "הקווים נראים מצוירים, עם סטייה"): PER FRONT - the joint of every front is found in the photo (a robust
    straight line, up to groove_reach px from the engine's cut) and the pull runs parallel to it, so its lines never
    drift against the photographed gap; a front the photo says nothing about follows its run.  core = soft coverage
    of the cut itself (the photographed gap, kept dark and sharp by page())."""
    H, W = S["lbl"].shape
    kp = S["kp"]
    mult = np.ones((H, W), np.float32)
    lip = np.zeros((H, W), np.float32)
    core = np.zeros((H, W), np.float32)
    dbl = cv2.GaussianBlur(S["d0"], (0, 0), 0.8 * kp)
    reach = int(round(P["groove_reach"] * kp))
    bx = S["D"]["bx"]
    n, moved, own = 0, [], 0
    for run in plan.get("runs", []):
        lab = [S["ids"][i] for i in run["ids"] if i in S["ids"] and S["ids"][i] in bx]
        if not lab:
            continue
        bottom = run["bottom"]
        sg = -1.0 if bottom else 1.0
        rx0 = int(max(0, np.floor(run["x0"] * sc) - 1))
        rx1 = int(min(W, np.ceil(run["x1"] * sc) + 2))
        if rx1 - rx0 < 8:
            continue
        rcols = np.arange(rx0, rx1)
        rtop = R_._run_top(run, (rcols + 0.5) / sc) * sc
        rfit = _seam_fit(dbl, rcols, rtop, 0.0, reach, kp, H)   # the run's own correction (for a front without one)
        for li in lab:
            fy0, fy1, fx0, fx1 = bx[li]
            x0, x1 = max(fx0, rx0), min(fx1, rx1)
            if x1 - x0 < 6:
                continue
            cols = np.arange(x0, x1)
            xs = cols + 0.5
            top = R_._run_top(run, xs / sc) * sc
            Wc = (run["W"][0] * (xs / sc) + run["W"][1]) * sc
            inner = cols[2:-2] if len(cols) > 12 else cols
            fit = _seam_fit(dbl, inner, R_._run_top(run, (inner + 0.5) / sc) * sc, 0.0, reach, kp, H)
            if fit is not None:
                co = np.polyfit(inner.astype(np.float64), fit, 1) if len(inner) > 1 else np.array([0.0, float(fit[0])])
                delta = np.polyval(co, cols)
                own += 1
            elif rfit is not None:
                delta = rfit[x0 - rx0:x1 - rx0]
            else:
                delta = np.zeros(len(cols))
            moved.append(round(float(np.abs(delta).max()) / kp, 1))
            seam = (top + delta).astype(np.float32)
            Wmax = float(Wc.max())
            if Wmax < 2.0:
                continue
            if bottom:
                y0 = int(max(0, np.floor((seam - Wc).min()) - 4))
                y1 = int(min(H, np.ceil(seam.max()) + 5))
            else:
                y0 = int(max(0, np.floor(seam.min()) - 5))
                y1 = int(min(H, np.ceil((seam + Wc).max()) + 4))
            if y1 <= y0:
                continue
            yy = np.arange(y0, y1)[:, None] + 0.5
            dpx = sg * (yy - seam[None, :])
            Wb = np.broadcast_to(Wc[None, :].astype(np.float32), dpx.shape)
            mu = np.zeros(dpx.shape, np.float32)               # supersampled across the cut: no stair-steps on a slope
            lc_ = np.zeros(dpx.shape, np.float32)
            cc_ = np.zeros(dpx.shape, np.float32)
            cw = np.maximum(0.075 * Wb, P["groove_core_px"] * kp)
            for o_ in (-0.375, -0.125, 0.125, 0.375):
                m1, l1, _ = R_._groove_mult(np.maximum(dpx + o_, 0.0), Wb, bottom)   # the recess starts AT the gap
                mu += 0.25 * np.where(dpx + o_ >= -1.0 * kp, m1, 1.0)
                lc_ += 0.25 * l1
                cc_ += 0.25 * ((dpx + o_ >= -0.5 * kp) & (dpx + o_ < cw))
            lw_ = S["lbl"][y0:y1, x0:x1]                       # the front itself + the few px between the map's edge
            okm = (lw_ == li) | ((lw_ > 0) & (dpx >= -1.5 * kp) &                # and the photographed joint
                                 (dpx < float(np.abs(delta).max()) + 2.0 * kp))
            mu = np.where(okm, mu, 1.0)
            sub = mult[y0:y1, x0:x1]
            mult[y0:y1, x0:x1] = np.where(np.abs(mu - 1) > np.abs(sub - 1), mu, sub)
            lip[y0:y1, x0:x1] = np.maximum(lip[y0:y1, x0:x1], lc_ * okm)
            core[y0:y1, x0:x1] = np.maximum(core[y0:y1, x0:x1], cc_ * okm)
            n += 1
    for vg in plan.get("vgrooves") or []:                       # מנוע 17: a tall door - the vertical pull, from the
        li = S["ids"].get(vg["id"])                              # engine's edge (no joint fit across x)
        if li is None or li not in bx:
            continue
        fy0, fy1, fx0, fx1 = bx[li]
        Wv = float(vg["W"]) * sc
        sg = float(vg["sg"])
        if Wv < 2.0:
            continue
        ex = [vg["a"][0] * sc, vg["b"][0] * sc]
        x0 = int(max(0, np.floor(min(ex) - (4 if sg > 0 else Wv + 4))))
        x1 = int(min(W, np.ceil(max(ex) + (Wv + 4 if sg > 0 else 4))))
        y0, y1 = int(max(0, fy0)), int(min(H, fy1))
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        yy = (np.arange(y0, y1)[:, None] + 0.5) / sc
        xe = R_._vg_edge_x(vg, yy) * sc
        dpx = sg * ((np.arange(x0, x1)[None, :] + 0.5) - xe)
        Wb = np.full(dpx.shape, Wv, np.float32)
        mu = np.zeros(dpx.shape, np.float32)
        lc_ = np.zeros(dpx.shape, np.float32)
        cc_ = np.zeros(dpx.shape, np.float32)
        cw = np.maximum(0.075 * Wb, P["groove_core_px"] * kp)
        for o_ in (-0.375, -0.125, 0.125, 0.375):
            m1, l1, _ = R_._groove_mult(np.maximum(dpx + o_, 0.0), Wb, False)
            mu += 0.25 * np.where(dpx + o_ >= -1.0 * kp, m1, 1.0)
            lc_ += 0.25 * l1
            cc_ += 0.25 * ((dpx + o_ >= -0.5 * kp) & (dpx + o_ < cw))
        lw_ = S["lbl"][y0:y1, x0:x1]
        okm = (lw_ == li) | ((lw_ > 0) & (dpx >= -1.5 * kp) & (dpx < 2.0 * kp))
        mu = np.where(okm, mu, 1.0)
        sub = mult[y0:y1, x0:x1]
        mult[y0:y1, x0:x1] = np.where(np.abs(mu - 1) > np.abs(sub - 1), mu, sub)
        lip[y0:y1, x0:x1] = np.maximum(lip[y0:y1, x0:x1], lc_ * okm)
        core[y0:y1, x0:x1] = np.maximum(core[y0:y1, x0:x1], cc_ * okm)
        n += 1
    if rep is not None:
        rep["grooves"] = n
        rep["groove_own_joint"] = own
        rep["groove_moved_px"] = [float(np.median(moved)) if moved else 0.0, float(max(moved)) if moved else 0.0]
    return mult, lip, core


# ------------------------------------------------------------------ the grain, in a closed loop after the JPEG
def grain_fit(base, before, glayer, w, codec, P, lbl=None, lbl0=None):
    """after the JPEG the noise on the fronts = the noise that was on them in the "before" (the same pixels)"""
    if RULER_PB_GRAIN_PER_FRONT and lbl is not None:
        return _grain_fit_per_front(base, before, glayer, w, codec, P, lbl, lbl0)
    inner = cv2.erode(w.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0
    if inner.sum() < 500:
        return base, dict(g=0.0)
    gray = lambda x: cv2.cvtColor(codec(x), cv2.COLOR_BGR2GRAY).astype(np.float32)
    lb = _lin(base)
    sb = K.noise_sigma(gray(before), inner)
    s0 = K.noise_sigma(gray(base), inner)
    if sb <= s0 * 1.08:
        return base, dict(g=0.0, before=round(sb, 2), after=round(s0, 2), steps=0)

    def comp(g):
        o = base.copy()
        o[w] = _srgb(lb + g * glayer[:, :, None])[w]
        return o
    g = 1.0
    best = (1e9, base, s0, 0.0)
    it = 0
    for it in range(int(P["grain_steps"])):
        r = comp(g)
        s1 = K.noise_sigma(gray(r), inner)
        err = abs(np.log(max(s1, 1e-6) / max(sb, 1e-6)))
        if err < best[0]:
            best = (err, r, s1, g)
        if err <= P["grain_tol"] or (s1 < sb and g >= 8.0):
            break
        g = float(np.clip(g * np.clip(sb / max(s1, 1e-6), 0.78, 1.30), 0.05, 8.0))
    _, r, s1, g = best
    return r, dict(g=round(g, 2), before=round(sb, 2), after=round(s1, 2), steps=it + 1)


def _grain_fit_per_front(base, before, glayer, w, codec, P, lbl, lbl0=None):
    """RULER-APP (T-093): grain_fit with one gain per front, each fitted on that front's own pixels (the JPEG runs over
    the whole page, once per step, as before). A front too small to measure gets the measured fronts' median gain."""
    # measured inside each front's own outline (lbl0: its quad, not the joints / strips full_labels gives it, which
    # change when a part is painted next to it), eroded on its own past the JPEG's reach
    inner = K._inner_by_label(np.where(w, lbl if lbl0 is None else lbl0, 0))
    if inner.sum() < 500:
        return base, dict(g=0.0)
    gray = lambda x: cv2.cvtColor(codec(x), cv2.COLOR_BGR2GRAY).astype(np.float32)
    ids = sorted(int(i) for i in np.unique(lbl[w]) if i > 0)
    sb = _sig_by_label(gray(before), lbl, inner, ids)
    sb_page = K.noise_sigma(gray(before), np.ones(lbl.shape, bool))     # the whole page: no map in it
    sb = {i: float(np.clip(v, PB_GRAIN_FLOOR * sb_page, PB_GRAIN_CAP * sb_page)) for i, v in sb.items()}   # floor, cap
    s0 = _sig_by_label(gray(base), lbl, inner, ids)
    lb = _lin(base)
    small = [i for i in ids if i not in sb or i not in s0]                 # too small to measure
    gains = {}
    todo = [i for i in ids if i in sb and i in s0]
    g = {i: 1.0 for i in todo}

    def comp(gd):
        gm = np.zeros(lbl.shape, np.float32)
        for i, v in gd.items():
            gm[lbl == i] = v
        o = base.copy()
        m = w & (gm > 0)
        o[m] = _srgb(lb + gm[:, :, None] * glayer[:, :, None])[m]
        return o
    # continuous in the measurements (no stop / skip thresholds that flip when a neighbour changes): noise adds in
    # quadrature, so the gain that brings s0 to sb is sqrt(sb^2 - s0^2) / (the grain's own sigma at gain 1), from one
    # probe at gain 1 and refined by two fixed steps; a front already as grainy as its photo gets none
    it = 0
    for it in range(3 if todo else 0):
        s1 = _sig_by_label(gray(comp(g)), lbl, inner, todo)
        for i in todo:
            need = max(sb[i] ** 2 - s0[i] ** 2, 0.0)
            have = max(s1.get(i, 0.0) ** 2 - s0[i] ** 2, 1e-6)
            if it == 0:
                g[i] = float(np.clip(g[i] * np.sqrt(need / have), 0.0, PB_GAIN_CAP))
            elif g[i] > 0:
                g[i] = float(np.clip(g[i] * np.clip(np.sqrt(need / have), 0.78, 1.30), 0.0, PB_GAIN_CAP))
    gains.update({i: g[i] for i in todo})
    fit = [v for v in gains.values() if v > 0]
    gains.update({i: float(np.median(fit)) if fit else 0.0 for i in small})   # small: the fronts' median
    if not any(v > 0 for v in gains.values()):
        return base, dict(g=0.0, fronts=0)
    return comp(gains), dict(g=round(float(np.median([v for v in gains.values() if v > 0])), 2), fronts=len(todo),
                             steps=it + 1)


# ------------------------------------------------------------------ the entry point export_web calls
def page(X, eng, before, spec, work_w, code, quality, force_eng=None, plan=None, mode="clean", skip=(), P=None,
         rep=None):
    """eng: the page of version 2 (real_look.page WITHOUT its grain); before: the page of the exposed photo.
    Returns the page of version 3 (grain included), or None when the photo is not used anywhere (old dark fronts,
    a jump to a much lighter colour) - the caller then keeps version 2 as it is.
    force_eng (page size, bool): where the engine's drawing always stays (a virtual / closed door, a repair).
    plan: render.groove_plan when the routed pull was drawn (mode "clean" only)."""
    import render as R_
    from colorlib import resolve
    P = dict(V3, **(P or {}))
    R = R10
    t0 = time.time()
    mode = "color" if str(mode).lower() in ("color", "colour", "keep") else "clean"
    H, W = before.shape[:2]
    key = (before.shape, hashlib.sha256(np.ascontiguousarray(before[::37, ::41]).tobytes()).hexdigest(),
           R_._spec_key(spec), mode, tuple(sorted(skip)),
           None if force_eng is None else hashlib.sha256(np.ascontiguousarray(force_eng[::5, ::7]).tobytes()).hexdigest())
    if _CACHE.get("key") != key:
        _CACHE.clear()
        _CACHE["key"] = key
        _CACHE["S"] = _photo(before, eng, spec, work_w, force_eng, set(skip), mode, P, R)
    S = _CACHE["S"]
    t_photo = time.time() - t0
    if S is None:
        return None
    D, lbl, w = S["D"], S["lbl"], S["w"]
    cat = R_.hex_lin(resolve(code)[0]).astype(np.float32)       # BGR, linear
    if "L" not in _CACHE:
        _CACHE["L"] = K.level_for(D["y"], lbl, spec, R)
    L, lrep = _CACHE["L"]
    face_l = D["sh"] + P["beta"] * D["j"]
    newY = (float(cat @ WY) * L * np.exp(face_l)).astype(np.float32)
    oldY = S["oldY"]
    # the photo or the drawing - one decision per run (no patches); an odd front: for itself
    wph = np.zeros((H, W), np.float32)
    olds, gains = {}, {}
    for i, (y0, y1, x0, x1) in D["bx"].items():
        m = lbl[y0:y1, x0:x1] == i
        olds[i] = float(np.median(oldY[y0:y1, x0:x1][m]))
        gains[i] = float(np.median(newY[y0:y1, x0:x1][m]) / max(olds[i], 1e-4))
    wv = {}
    for g in sorted(set(D["gof"].values())):
        reg = [i for i in D["med"] if D["gof"][i] == g and not D["outl"][i]]
        if reg:
            ar = np.array([D["area"][i] for i in reg], np.float64)
            go = float(np.average([olds[i] for i in reg], weights=ar))
            gg = float(np.average([gains[i] for i in reg], weights=ar))
        for i in D["med"]:
            if D["gof"][i] != g:
                continue
            o_, g_ = (olds[i], gains[i]) if (D["outl"][i] or not reg) else (go, gg)
            wv[i] = float(np.clip((o_ - P["old_lo"]) / (P["old_hi"] - P["old_lo"]), 0.0, 1.0) *
                          np.clip((P["gain_hi"] - g_) / (P["gain_hi"] - P["gain_lo"]), 0.0, 1.0))
            if D["outl"][i] and not P.get("outlier_photo"):   # מנוע 4: an odd front (glass, wood in a painted run) stays
                wv[i] = 0.0                                    # with the drawing - its old look is not light and shade
            y0, y1, x0, x1 = D["bx"][i]
            wph[y0:y1, x0:x1][lbl[y0:y1, x0:x1] == i] = wv[i]
    if not P.get("outlier_photo"):                              # מנוע 4: no patchwork - a run where many fronts are
        for g in sorted(set(D["gof"].values())):               # odd (over a quarter of its area) stays whole with the
            gi = [i for i in D["med"] if D["gof"][i] == g]     # drawing of version 2
            a_all = float(sum(D["area"][i] for i in gi))
            a_odd = float(sum(D["area"][i] for i in gi if D["outl"][i]))
            if a_all > 0 and 0.25 * a_all < a_odd:
                for i in gi:
                    wv[i] = 0.0
                    y0, y1, x0, x1 = D["bx"][i]
                    wph[y0:y1, x0:x1][lbl[y0:y1, x0:x1] == i] = 0.0
    share = float(wph[w].mean())
    if rep is not None:
        rep["photo"] = dict(share=round(share, 2), mode=mode, fronts=len(D["med"]), outliers=int(sum(D["outl"].values())),
                            L=round(float(L), 3), gamma=round(D["gamma"], 3), a_old=round(D["a_old"], 3),
                            gain=round(float(np.median(list(gains.values()))), 2), photo_s=round(t_photo, 2))
    if share <= 0.004:
        return None
    k_an = oldY / np.maximum(newY, 1e-4)
    rho = np.exp(S["d"])
    neg = np.clip(1.0 - rho, 0.0, 1.0)
    pos = np.maximum(rho - 1.0, 0.0)
    if "seamz" not in S:                                       # (photo only: kept with the photo's preparation)
        kp_ = S["kp"]
        z = ((S["edge"] < (P["edge_px"] + P["seam_reach"] + 2.0) * kp_) | (S["lbl0"] == 0)) & w
        S["seamz"] = (z * (1.0 - S["a"])).astype(np.float32)
        nz = neg * S["seamz"]
        n_ = int(P["seam_close"] * kp_) | 1
        if n_ >= 3:                                            # a joint is one unbroken line: its missing stretches close
            ch = cv2.morphologyEx(nz, cv2.MORPH_CLOSE, np.ones((1, n_), np.uint8))
            cv_ = cv2.morphologyEx(nz, cv2.MORPH_CLOSE, np.ones((n_, 1), np.uint8))
            S["negc"] = (np.maximum(ch, cv_) * (S["seamz"] > 0.5)).astype(np.float32)   # (inside the joint's own zone)
        else:
            S["negc"] = nz
    if mode == "clean":
        neg = np.maximum(neg, S["negc"])
        g_ = 1.0 + (P["seam_sharp"] * P["seam_gain"] - 1.0) * np.maximum(S["seamz"], (S["negc"] > 0.08).astype(np.float32))
        neg = np.where(neg > 0.06, 1.0 - (1.0 - neg) ** g_, neg)   # ... and it is a gap: dark and sharp
    else:
        # 20.11 (יובל, מטבח-E ב"רק הצבע": "הקו של המגירות לא נראה רווח"): the same gap here - only on the joint itself (a
        # narrow zone on the fronts' edges and between them), so the handles and the old profile stay as photographed
        if "seamz_c" not in S:
            kp_ = S["kp"]
            zc = ((S["edge"] < (P["edge_px"] + 1.0) * kp_) | (S["lbl0"] == 0)) & w
            S["seamz_c"] = cv2.GaussianBlur(zc.astype(np.float32), (0, 0), 0.5 * kp_)
            nz = neg * zc
            n_ = int(P["seam_close"] * kp_) | 1
            S["negc_c"] = (np.maximum(cv2.morphologyEx(nz, cv2.MORPH_CLOSE, np.ones((1, n_), np.uint8)),
                                      cv2.morphologyEx(nz, cv2.MORPH_CLOSE, np.ones((n_, 1), np.uint8))) * zc
                           ).astype(np.float32) if n_ >= 3 else nz
        neg = np.maximum(neg, S["negc_c"])
        g_ = 1.0 + (P["seam_sharp"] * P["seam_gain"] - 1.0) * S["seamz_c"]
        neg = np.where(neg > 0.06, 1.0 - (1.0 - neg) ** g_, neg)
    pos2 = np.minimum(P["gloss"] * np.minimum(k_an, P["kan_cap"]) * pos, P["pos_cap"])
    faceY = (L * np.exp(face_l)).astype(np.float32)
    face = cat[None, None, :] * faceY[:, :, None]
    out = face * (1.0 - neg)[:, :, None] + (pos2 * newY)[:, :, None]
    grep = {}
    if mode == "clean" and plan and (plan.get("runs") or plan.get("vgrooves")):
        gm, glip, gcore = grooves(S, plan, W / float(work_w), P, R_, grep)
        if grep.get("grooves"):
            prof = R_.GROOVE_PROFILE
            m_core = R_._y_of_lratio(prof["core"])
            gl_ = P["groove_lip"]
            gm = np.where(gm > 1.0, 1.0 + gl_ * (gm - 1.0), gm)
            out = out * gm[:, :, None] + (gl_ * R_.GROOVE_LIP_ADD * glip)[:, :, None]
            dark = face * (m_core * 0.6)                       # the cut itself is a gap: never lighter than this (soft
            c3 = gcore[:, :, None]                             # coverage - a sharp, even line), a photographed joint
            out = out * (1 - c3) + np.minimum(out, dark) * c3  # darker than it stays as it is
            hi = (out > 0.8) & (glip[:, :, None] > 0.02)        # the lit lip on a white face: rolled off, not clipped
            out = np.where(hi, 0.8 + 0.2 * np.tanh((out - 0.8) / 0.2), out)
    y0_ = out @ WY                                             # where the photo stays: its own fine changes of hue
    out = out * np.exp(S["cdev"])
    out = out * (y0_ / np.maximum(out @ WY, 1e-5))[:, :, None]
    gs = np.clip(np.sqrt(np.maximum(newY, 1e-3) / np.maximum(oldY, 1e-3)), 0.5, 2.0)
    glayer = (S["glayer0"] * gs).astype(np.float32)
    res = eng.copy()
    cur = cv2.morphologyEx(np.any(eng != before, axis=2).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
    w = w & cur                                                # only what THIS render painted
    if w.sum() < 500:
        return None
    res[w] = _srgb(out)[w]
    if float(S["a"].max()) > 0:                                # where it was smoothed: the smooth colour of the light
        Rc = dict(R, chroma=True, chroma_cap=P["chroma_flat_cap"], chroma_gamma=1.0)
        res2 = K.chroma_light(res, before, lbl, S["grp"], Rc, _CACHE_CH)
        a3 = (S["a"] * w)[:, :, None]
        res = (res2 * a3 + res * (1 - a3) + 0.5).astype(np.uint8)
    if float(wph[w].min()) < 1.0:                              # a run that stays with the drawing of version 2
        a3 = wph[:, :, None]
        mix = _srgb(_lin(res) * a3 + _lin(eng) * (1 - a3))
        res = np.where(w[:, :, None], mix, res)
    codec = lambda x: X._decode(X._encode(x, quality))
    res, g = grain_fit(res, before, glayer, w, codec, P, S["lbl"], S["lbl0"])
    if rep is not None:
        rep["photo"].update(grain=g, color_s=round(time.time() - t0 - t_photo, 2), **grep)
    return res
