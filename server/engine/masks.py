__version__ = "T10b"
"""
Generic paint-mask construction (vertical-agnostic; switched on/off and tuned by a rule-pack).

Ported from experiment/recolor.py v2 (build_mask / refine_handles), plus T1 rules:
  * erode_px_for(shape, edges)  - perimeter shrink scaled to the photo's long side
  * occluder subtraction by class (map occluders may be bare polygons or {"class", "polygon"})
  * vegetation_mask             - ivy / foliage on a front (excess-green + saturation), subtracted like an occluder
  * bottom_cavity_mask          - dark gap under a slightly open (garage) door, cut off from the bottom of the front
  * quote marks from the app editor (T7, owner feedback I6 / I8, D-66): a front with "quote": false is not painted;
    a front with "behind": [ids] loses the area of the fronts standing in front of it (never painted, also when the
    covering front itself is not painted, e.g. an appliance)
  * opt_in rule (T10, D-178): parts of an opt-in type (kitchens: glass, matched on "type" or "kind") are not painted
    unless the carpenter put them in by hand: "quote": true, or "not_quoted": "paint_only" (app D-96 classes)
  * seam_fill (T10b, owner rule 2026-12-19): the band along a line shared by a painted front and another mapped part
    is split at the line - the half inside the front is painted (no old-colour line left between painted areas); the
    other half belongs to the neighbour. Never outside the front's own quad, so rule 4 is unchanged.
  * handles.paint_over (T10b, D-185): handles are painted over (not cut out); the renderer smooths the shading over the
    detected handle so the front reads as painted whole.
  * plinths are recessed (T12 r3, owner rule D-288): a plinth never covers a front - a front's "behind" entry naming
    a plinth is ignored (RECESSED_TYPES / recessed_ids), so where they overlap the front is painted
Everything subtracted here is subtracted BEFORE the guided-filter snap and the shrink, so the shrink also pulls the
paint away from leaf edges and the cavity line.
"""
import cv2
import numpy as np

from .harness import handle_mask, quads


# ---------------------------------------------------------------- basics
def poly_mask(shape, poly):
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(poly, float) * 4).astype(np.int32)], 1, cv2.LINE_8, shift=2)
    return m.astype(bool)


def scale_px(shape, px, ref_long_side=2016, lo=1, hi=None):
    v = int(round(px * max(shape[:2]) / float(ref_long_side)))
    v = max(lo, v)
    return min(hi, v) if hi is not None else v


def erode_px_for(shape, edges):
    if not edges.get("erode_scale", True):
        return int(edges["erode_px"])
    if edges.get("erode_mode") == "screen_pt":
        # T2: the shrink alone never exceeds the visible-rim limit at the reference view (CLAUDE.md §4):
        # floor(erode_screen_pt / (view_long_pt / long side)) -> 1 px at 1600-2016 px, 0 px on small (upscaled) photos
        scale = edges.get("view_long_pt", 1366) / float(max(shape[:2]))
        return int(min(edges["erode_max_px"], np.floor(edges.get("erode_screen_pt", 1.0) / scale + 1e-9)))
    return scale_px(shape, edges["erode_px"], edges["erode_ref_long_side"], edges["erode_min_px"],
                    edges["erode_max_px"])


def occluder_polys(ref_map, classes=None):
    """Map occluders: kitchen refs use bare polygons; packs may use {"class": "ivy", "polygon": [...]}."""
    out = []
    for o in ref_map.get("occluders", []) or []:
        if isinstance(o, dict):
            cls, poly = o.get("class"), o.get("polygon") or o.get("poly")
        else:
            cls, poly = None, o
        if classes is None or cls is None or cls in classes:
            out.append(poly)
    return out


def _clean(mask, open_px, close_px, min_area):
    m = mask.astype(np.uint8)
    if open_px > 0:
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * open_px + 1,) * 2))
    if close_px > 0:
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * close_px + 1,) * 2))
    n, cc, st, _ = cv2.connectedComponentsWithStats(m)
    keep = np.zeros(m.shape, bool)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] >= min_area:
            keep |= cc == i
    return keep


def _dilate(mask, px):
    if px <= 0:
        return mask
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(mask.astype(np.uint8), k) > 0


# ---------------------------------------------------------------- garage / outdoor rules
def vegetation_mask(image_bgr, region, rule, ref_long_side=2016):
    """Climbing ivy / foliage: green-dominant (excess-green chromaticity) AND saturated, cleaned, dilated."""
    f = image_bgr.astype(np.float32)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    s = b + g + r + 1e-3
    exg = (2 * g - r - b) / s
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    h, sat, val = hsv[..., 0].astype(np.int32), hsv[..., 1], hsv[..., 2]
    hlo, hhi = rule.get("hue_range", [25, 95])                       # OpenCV hue 0..180
    cand = (exg > rule.get("exg_min", 0.08)) & (sat >= rule.get("sat_min", 45)) & (val >= rule.get("val_min", 18)) \
        & (h >= hlo) & (h <= hhi) & region
    sh = image_bgr.shape
    min_area = max(4, int(rule.get("min_area_frac", 2e-4) * sh[0] * sh[1]))
    veg = _clean(cand, scale_px(sh, rule.get("open_px", 1), ref_long_side, 0),
                 scale_px(sh, rule.get("close_px", 4), ref_long_side, 1), min_area)
    return _dilate(veg, scale_px(sh, rule.get("dilate_px", 3), ref_long_side, 1)) & region


def bottom_cavity_mask(image_bgr, front_mask, rule, ref_long_side=2016):
    """Slightly open door: rows at the bottom of the front whose median luminance is far below the door's are the
    dark cavity under the door. Returns the rows (within the front) from the cavity top - margin down to the bottom."""
    out = np.zeros(front_mask.shape, bool)
    ys = np.nonzero(front_mask.any(1))[0]
    if ys.size < 8:
        return out, None
    y0, y1 = int(ys[0]), int(ys[-1])
    hgt = y1 - y0 + 1
    band = max(2, int(rule.get("search_frac", 0.2) * hgt))
    L = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32) * (100.0 / 255.0)
    upper = front_mask.copy()
    upper[y1 - band + 1:] = False
    if upper.sum() < 50:
        return out, None
    L_door = float(np.median(L[upper]))
    dark_L = min(rule.get("max_L", 25.0), rule.get("ratio", 0.45) * L_door)
    tol = scale_px(image_bgr.shape, rule.get("start_tolerance_px", 4), ref_long_side, 0)
    top, started, skipped = None, False, 0
    for y in range(y1, y1 - band, -1):
        row = front_mask[y]
        if row.sum() < 3:
            continue
        dark = float(np.median(L[y][row])) < dark_L
        if dark:
            started, top = True, y
        elif started:
            break
        else:
            skipped += 1
            if skipped > tol:
                break
    min_h = scale_px(image_bgr.shape, rule.get("min_height_px", 4), ref_long_side, 1)
    if top is None or (y1 - top + 1) < min_h:
        return out, {"L_door": round(L_door, 1), "fired": False}
    cut = max(y0, top - scale_px(image_bgr.shape, rule.get("margin_px", 2), ref_long_side, 0))
    out[cut:y1 + 1] = True
    return out & front_mask, {"L_door": round(L_door, 1), "fired": True, "cavity_rows": int(y1 - top + 1),
                              "cut_from_y": int(cut)}


# ---------------------------------------------------------------- handles (v2 port, unchanged logic)
def refine_handles(lab, hm, door, p):
    """Keep only handle pixels that really differ from the door; drop same-hue darker blobs (grooves)."""
    out = np.zeros_like(hm)
    plain = door & ~hm
    if not hm.any() or plain.sum() < 50:
        return hm, 0
    Ld, ad, bd = (float(np.median(lab[..., i][plain])) for i in range(3))
    door_chroma = float(np.hypot(ad, bd))
    n, cc = cv2.connectedComponents(hm.astype(np.uint8))
    dropped = 0
    Ls = lab[..., 0] + 16.0
    dchrom = np.hypot(lab[..., 1] / Ls - ad / (Ld + 16), lab[..., 2] / Ls - bd / (Ld + 16)) * (Ld + 16)
    door_shadow = (lab[..., 0] < Ld) & (dchrom < p["handle_shadow_dab"])
    if door_chroma <= p["handle_shadow_min_chroma"]:
        door_shadow &= (Ld - lab[..., 0]) <= p["handle_shadow_neutral_dL"]
    for i in range(1, n):
        comp = cc == i
        core = comp & (np.abs(lab[..., 0] - Ld) > p["handle_core_dL"]) & ~door_shadow
        if core.sum() < 15:
            dropped += 1
            continue
        Lc = float(np.median(lab[..., 0][core]))
        dab = float(np.hypot(np.median(lab[..., 1][core]) - ad, np.median(lab[..., 2][core]) - bd))
        core = (cv2.morphologyEx(core.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0) & comp \
            & ~door_shadow | core
        groove = (door_chroma > p["handle_wood_chroma"] and dab <= p["handle_keep_dab"]
                  and abs(Ld - Lc) <= p["handle_keep_dark"])
        if groove:
            dropped += 1
        else:
            out |= core
    out = cv2.dilate(out.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return out & door, dropped


# ---------------------------------------------------------------- T3: handle halo (door seen around a handle + its cast shadow)
def _shift(m, dx, dy):
    out = np.zeros_like(m)
    H, W = m.shape
    ys, yd = (slice(0, H - dy), slice(dy, H)) if dy >= 0 else (slice(-dy, H), slice(0, H + dy))
    xs, xd = (slice(0, W - dx), slice(dx, W)) if dx >= 0 else (slice(-dx, W), slice(0, W + dx))
    out[yd, xd] = m[ys, xs]
    return out


def _segments(boxes, min_overlap):
    """Group fronts into horizontal segments (rows of units): union of fronts whose y-ranges overlap enough."""
    ids = list(boxes)
    parent = {i: i for i in ids}

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for a in range(len(ids)):
        for b in range(a + 1, len(ids)):
            (ya0, ya1), (yb0, yb1) = boxes[ids[a]], boxes[ids[b]]
            ov = min(ya1, yb1) - max(ya0, yb0)
            if ov > min_overlap * min(ya1 - ya0, yb1 - yb0):
                parent[root(ids[a])] = root(ids[b])
    seg = {}
    for i in ids:
        seg.setdefault(root(i), []).append(i)
    return list(seg.values())


def handle_halo(lab, per_front, cfg, shape, ref_long_side=2016):
    """Shrink the handle cut-out to the handle itself (kitchens, T3). Two named sub-rules:

    door_reclaim  - a handle-mask pixel whose lightness is within `door_dL` of the door (and, on coloured doors, whose
                    chromaticity matches it) is door seen around / through the handle: paint it.
    shadow_dir    - a handle's cast shadow is the handle's own shape shifted along the light direction. Per handle, the
                    shift (dx, dy) that best lays the metal core onto darker-than-door pixels is found; per segment (a
                    row of fronts, so one light direction) the median shift of the handles that agree is used. Pixels
                    swept between the core and its shifted copy that are darker than the door by `shadow_min_dL`..
                    `shadow_max_dL` are cast shadow: paint them (the renderer keeps their shading). This is the cue
                    chromaticity cannot give on near-neutral doors, where metal and shadow are both grey.
    Metal (|L - door| > `metal_dL`) is never reclaimed. Returns (handle mask, info)."""
    L, A, B = (lab[..., i].astype(np.float32) for i in range(3))
    s_px = lambda v: scale_px(shape, v, ref_long_side, 1)  # noqa: E731
    R = s_px(cfg.get("max_shift_px", 14))
    out = np.zeros(shape[:2], bool)
    per = []
    for fid, door, hr in per_front:
        plain = door & ~hr
        if not hr.any() or plain.sum() < 50:
            out |= hr
            continue
        Ld, ad, bd = (float(np.median(c[plain])) for c in (L, A, B))
        dL = L - Ld
        metal = hr & (np.abs(dL) > cfg.get("metal_dL", 25.0))
        chroma_ok = np.hypot(A - ad, B - bd) <= cfg.get("door_dab", 6.0)
        door_like = hr & (np.abs(dL) <= cfg.get("door_dL", 8.0)) & chroma_ok & ~metal
        dark = hr & (dL < -cfg.get("shadow_min_dL", 6.0)) & (dL >= -cfg.get("shadow_max_dL", 30.0)) & ~metal
        ys = np.nonzero(door.any(1))[0]
        per.append(dict(id=fid, door=door, hr=hr, metal=metal, door_like=door_like, dark=dark,
                        y=(int(ys[0]), int(ys[-1])) if ys.size else (0, 0), shifts=[]))
    info = {"door_reclaimed_px": 0, "shadow_px": 0, "segments": []}
    # per-handle shift estimate
    for p in per:
        n, cc = cv2.connectedComponents(p["metal"].astype(np.uint8))
        for i in range(1, n):
            core = cc == i
            if core.sum() < cfg.get("min_core_px", 30):
                continue
            yy, xx = np.nonzero(core)
            y0, y1, x0, x1 = max(0, yy.min() - R), yy.max() + R + 1, max(0, xx.min() - R), xx.max() + R + 1
            c, d = core[y0:y1, x0:x1], p["dark"][y0:y1, x0:x1]
            best, bs = None, 0.0
            for dy in range(-R, R + 1):
                for dx in range(-R, R + 1):
                    if max(abs(dx), abs(dy)) < 2:
                        continue
                    sc = float((_shift(c, dx, dy) & d).sum()) / c.sum()
                    if sc > bs:
                        best, bs = (dx, dy), sc
            if best is not None and bs >= cfg.get("min_shadow_overlap", 0.25):
                p["shifts"].append(best)
    # one light direction per segment
    segs = _segments({p["id"]: p["y"] for p in per}, cfg.get("segment_overlap", 0.5))
    byid = {p["id"]: p for p in per}
    for seg in segs:
        sh = [s for i in seg for s in byid[i]["shifts"]]
        off = None
        if len(sh) >= cfg.get("min_handles_agree", 2):
            med = np.median(np.array(sh, float), 0)
            agree = [s for s in sh if np.hypot(s[0] - med[0], s[1] - med[1]) <= cfg.get("agree_px", 3.0)]
            if len(agree) >= cfg.get("min_handles_agree", 2):
                off = tuple(int(round(v)) for v in np.median(np.array(agree, float), 0))
        info["segments"].append({"fronts": sorted(seg), "handles": len(sh), "shift": off})
        for i in seg:
            p = byid[i]
            keep = p["hr"] & ~p["door_like"]
            info["door_reclaimed_px"] += int((p["hr"] & p["door_like"]).sum())
            if off is not None and p["metal"].any():
                k = max(abs(off[0]), abs(off[1]))
                swept = np.zeros_like(p["metal"])
                for t in range(1, k + 1):
                    swept |= _shift(p["metal"], int(round(off[0] * t / k)), int(round(off[1] * t / k)))
                swept = cv2.dilate(swept.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
                sh_px = keep & p["dark"] & swept
                info["shadow_px"] += int(sh_px.sum())
                keep &= ~sh_px
            out |= keep
    return out, info


# ---------------------------------------------------------------- the mask
def opt_in_types(pack):
    """Pack rule "opt_in" (T10, D-178): types that are painted only when the carpenter opts them in. () when off."""
    r = (pack or {}).get("opt_in") or {}
    return tuple(r.get("types", ())) if r.get("enabled") else ()


def opted_in(f):
    """The carpenter's manual choice in the app (D-96): quoted, or "paint, don't quote"."""
    return f.get("quote") is True or f.get("not_quoted") == "paint_only"


def paints(f, paint_types, opt_in=()):
    """A front is painted if its type is a paint type and the carpenter did not leave it out of the quote.
    Opt-in types (rule "opt_in", e.g. glass) are painted only when opted in, whatever paint_types says."""
    if opt_in and (f.get("type") in opt_in or f.get("kind") in opt_in):
        return opted_in(f)
    return f.get("type", "front") in paint_types and f.get("quote", True) is not False


# D-288 (owner, T-129 r3): "a plinth is never in front of a front; it is recessed by definition". Types listed here
# never cover a front: a front's "behind" entry naming one is ignored, so where a front and a plinth overlap the front
# wins, whatever the map's lists say (a plinth's own "behind" list never took anything from a front and still does not).
RECESSED_TYPES = ("plinth",)


def recessed_ids(ref_map):
    """Ids of the map's parts that never stand in front of a front (RECESSED_TYPES)."""
    return frozenset(p.get("id") for p in ref_map.get("fronts", []) or [] if p.get("type") in RECESSED_TYPES)


def visible_quad_mask(shape, f, Q, recessed=frozenset()):
    """The front's quad minus the quads of the fronts marked as standing in front of it ("behind": [ids]); ids in
    `recessed` (D-288: plinths, `recessed_ids`) never cover it."""
    m = poly_mask(shape, Q[f["id"]])
    for b in f.get("behind") or []:
        if b in Q and b not in recessed:
            m &= ~poly_mask(shape, Q[b])
    return m


def seam_band(shape, ref_map, Q, fronts, src, painted, cfg, view_long_pt=1366):
    """T10b seam split. For each painted front: the pixels of its own (visible) quad within `band_pt` (on screen) of a
    stretch of its outline that touches (within touch_pt) another mapped part (any type: front, plinth, panel, appliance) are painted,
    if they are paintable (not occluded) and not painted yet. Outer edges (wall, countertop, floor, unmapped areas) keep
    the snap + shrink. Returns the added band (bool, inside the union of painted quads)."""
    H, W = shape[:2]
    scale = view_long_pt / float(max(H, W))
    w = max(1.0, cfg.get("band_pt", 3.0) / scale)
    # two parts "share" a line when their outlines are within touch_pt on screen (hand maps leave 3-5 px gaps)
    t = max(1, int(cfg.get("touch_px", 2)), int(round(cfg.get("touch_pt", 0.0) / scale)))
    types = cfg.get("neighbour_types")
    painted_ids = {g["id"] for g, _ in fronts}
    allm = {}
    for f in ref_map["fronts"]:
        if f["id"] in Q and (types is None or f.get("type", "front") in types or f["id"] in painted_ids):
            allm[f["id"]] = poly_mask(shape, Q[f["id"]])
    cnt = np.zeros((H, W), np.uint8)
    for m in allm.values():
        cnt += m.astype(np.uint8)
    out = np.zeros((H, W), bool)
    pad = int(np.ceil(w)) + t + 3
    kt = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * t + 1, 2 * t + 1))
    for f, qm in fronts:
        ys, xs = np.nonzero(qm)
        if ys.size == 0:
            continue
        y0, y1 = max(0, ys.min() - pad), min(H, ys.max() + pad + 1)
        x0, x1 = max(0, xs.min() - pad), min(W, xs.max() + pad + 1)
        sl = (slice(y0, y1), slice(x0, x1))
        q = qm[sl]
        own = allm[f["id"]][sl]
        others = (cnt[sl] - own.astype(np.uint8)) > 0
        strip = (cv2.dilate(q.astype(np.uint8), kt) > 0) & ~q & others
        if not strip.any():
            continue
        d = cv2.distanceTransform((~strip).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        out[sl] |= q & (d <= w + t) & src[sl] & ~painted[sl]
    return out


def build_mask(image_bgr, lab, ref_map, pack):
    """Returns (final hard mask, [(front_id, quad_mask)], info). Pack keys: paint_types, handles, edges, occluders,
    vegetation, bottom_cavity, handle_refine."""
    H, W = image_bgr.shape[:2]
    edges, hp = pack["edges"], pack["handle_refine"]
    rls = edges["erode_ref_long_side"]
    Q = quads(ref_map)

    occ = np.zeros((H, W), bool)
    oc = pack["occluders"]
    if oc.get("subtract", True):
        for poly in occluder_polys(ref_map, oc.get("classes")):
            occ |= poly_mask(image_bgr.shape, poly)
        occ = _dilate(occ, scale_px(image_bgr.shape, oc.get("dilate_px", 0), rls, 0)) if oc.get("dilate_px") else occ
    for poly in ref_map.get("cavities", []) or []:          # explicit cavities from a map / provider
        occ |= poly_mask(image_bgr.shape, poly)

    union = np.zeros((H, W), bool)
    fronts = []
    rec = recessed_ids(ref_map)                              # D-288: a plinth never covers a front
    for f in ref_map["fronts"]:
        if not paints(f, pack["paint_types"], opt_in_types(pack)):
            continue
        qm = visible_quad_mask(image_bgr.shape, f, Q, rec)
        if qm.any():
            union |= qm
            fronts.append((f, qm))

    info = {"erode_px": None, "vegetation_px": 0, "cavity_px": 0, "cavity_fronts": []}
    if pack["vegetation"].get("enabled"):
        veg = vegetation_mask(image_bgr, union, pack["vegetation"], rls)
        info["vegetation_px"] = int((veg & ~occ).sum())
        occ |= veg
    if pack["bottom_cavity"].get("enabled"):
        kinds = pack["bottom_cavity"].get("kinds")
        for f, qm in fronts:
            if kinds and f.get("kind") not in kinds and f.get("type") not in kinds:
                continue
            cav, cinfo = bottom_cavity_mask(image_bgr, qm & ~occ, pack["bottom_cavity"], rls)
            if cav.any():
                info["cavity_px"] += int((cav & ~occ).sum())
                info["cavity_fronts"].append({"id": f["id"], **cinfo})
                occ |= cav

    handles = np.zeros((H, W), bool)
    raw_handles, dropped = 0, 0
    per_front = []
    if pack["handles"].get("enabled", True):
        for f, qm in fronts:
            hm = (handle_mask(image_bgr, Q[f["id"]], f.get("kind", "door"), exclude=occ) > 0) & qm
            raw_handles += int(hm.sum())
            hr, d = refine_handles(lab, hm, qm & ~occ, hp)
            dropped += d
            handles |= hr
            per_front.append((f["id"], qm & ~occ, hr))
    handles_raw = handles.copy()
    hh = pack.get("handle_halo", {})
    if hh.get("enabled") and per_front:
        handles, info["handle_halo"] = handle_halo(lab, per_front, hh, image_bgr.shape)

    src = union & ~occ
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    g = cv2.ximgproc.guidedFilter(gray, src.astype(np.float32), edges["guided_r"], edges["guided_eps"])
    snapped = (g > 0.5) & src
    e = erode_px_for(image_bgr.shape, edges)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * e + 1, 2 * e + 1))
    # the photo frame is not a material edge: by default (T1) a front cut by the frame is painted up to it
    bv = 0 if edges.get("shrink_at_image_border", False) else 1
    eroded = cv2.erode(snapped.astype(np.uint8), k, borderType=cv2.BORDER_CONSTANT, borderValue=bv) > 0
    seam = np.zeros((H, W), bool)
    sf = pack.get("seam_fill") or {}
    if sf.get("enabled") and fronts:
        seam = seam_band(image_bgr.shape, ref_map, Q, fronts, src, eroded, sf, edges.get("view_long_pt", 1366))
    paint_over = bool(pack["handles"].get("paint_over"))
    over = np.zeros((H, W), bool)
    if paint_over:
        # D-185: the handle is painted over; keep the detection (metal + cast shadow) for the renderer's shading fill
        over = (handles | handles_raw) & (eroded | seam)
        # the cast shadow and the soft halo round the metal go too: grow by over_pt on screen (kitchens 3 pt)
        grow = int(round(pack["handles"].get("over_pt", 3.0) * max(H, W) / edges.get("view_long_pt", 1366)))
        over = _dilate(over, max(1, grow)) & (eroded | seam)
        final = eroded | seam
        info["handles_painted_over_px"] = int(over.sum())
        handles = np.zeros((H, W), bool)
    else:
        final = (eroded | seam) & ~handles
    info["seam_fill_px"] = int((seam & ~eroded).sum())
    info.update({"erode_px": e, "union_px": int(union.sum()), "occluded_px": int((union & occ).sum()),
                 "guided_removed_px": int(src.sum() - snapped.sum()), "eroded_px": int(snapped.sum() - eroded.sum()),
                 "handles_raw_px": raw_handles, "handles_px": int((handles & eroded).sum()),
                 "handle_blobs_dropped": dropped})
    info["_aux"] = {"occ": occ, "handles": handles, "src": src, "snapped": snapped, "eroded": eroded, "seam": seam,
                    "handles_over": over}          # not JSON - popped by callers (qa.front_coverage)
    return final, [(f["id"], qm) for f, qm in fronts], info


def reference_region(image_shape, ref_map, paint_types, opt_in=()):
    """Union of the paintable reference quads minus occluders - the 'true exterior' is everything else."""
    Q = quads(ref_map)
    rec = recessed_ids(ref_map)
    reg = np.zeros(image_shape[:2], bool)
    for f in ref_map["fronts"]:
        if paints(f, paint_types, opt_in):
            reg |= visible_quad_mask(image_shape, f, Q, rec)
    for poly in occluder_polys(ref_map):
        reg &= ~poly_mask(image_shape, poly)
    return reg
