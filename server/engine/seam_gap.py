__version__ = "T12"
"""Seam gap centre + gap width (T12, T-128, CTO decision D-286; the middle step of the own-edges study
product-governance/design/2026-12-27_own-edges-per-front-study.md, Q5). The owner: the automatic maps use one line
between two neighbouring fronts, "so it can never be exact" - on 7 of 19 seams of his two walls the single line sat on
one side of the real gap, so one front was 4-11 px too wide, and on the others the photo's gap was painted over.

For each SAME-MATERIAL seam of a fresh automatic map - a line that fronts use on both of its sides and nothing else -
the photo is read across the line (NS cross profiles over the shared part, L* blurred 0.8 px). In each profile the dark
valley nearest the line (depth >= min_depth L) gives the gap's two borders at half depth. A robust straight line is fitted
through each border. When the measurement is CONFIDENT:
  - most profiles found the valley (>= min_ok_share), both borders fit straight (rms <= max_rms px, inliers >=
    min_inlier_share), the fitted borders sit on the photo's edge peaks (>= min_on_peak of the samples within 1 px),
  - the borders are parallel (the width changes <= max_width_change px over the shared part) and even (p90 - p10 of the
    width <= max_width_spread px), the width is min_gap_px .. max_gap_px (12, the renderer's cap),
  - the two sides are one material (photo Lab dE76 of the faces just beside the gap <= max_de; differing "finish"
    labels never) - between white and wood the border is a colour step, not a dark gap (study: RL, C3R),
  - the gap has a real DARK CORE (T12 r2, owner's eye on own_075318 RR): its darkest band (median over the profiles of
    the darkest unblurred L* within gap_px / 2 - 1 px of the gap's centre) is <= max_core_ratio (0.25) x the L* of the darker of
    the two fronts' faces beside it (3-9 px past each border). RR's "gap" was the old fronts' warm edge band, no dark
    core: core 21.9 L vs faces 68.2 (0.32); the gaps kept on the owner's walls measure 0.02-0.14,
  - and the centre line moves the map's line by <= max_move_px anywhere along the fronts that use it,
the shared line moves onto the gap's centre line and the map gets one entry in its top-level "seam_gaps" list:
    {"line": <name>, "gap_px": <median width>, "at": <the new line's two points>, "source": "seam_gap T12"}
The renderer then keeps the photo within gap_px / 2 of that line, so each front is painted up to its own side of the
gap and the gap stays as photographed (engine/masks.py here, the app's render step there). "at" lets a renderer ignore
an entry once someone moved the line (the editor keeps unknown keys).
FAIL-SAFE: anything unsure - no dark gap, a weak or tilted border, a material step, a line a plinth, a fixed line or a
two-edge seam ("~" names, "seams" entries) uses, a front on the line itself, any error - keeps today's one line exactly,
with the reason in the report. $0, no network, numpy / OpenCV only. Run last by engine/map_post.py (after the plinth
rule); switched by packs/<vertical>/rules.json -> "seam_gap" (engine default off)."""
import copy

import cv2
import numpy as np

DEFAULTS = {
    "enabled": False,
    "max_off_px": 10.0,          # valley search, px either side of the map's line (on a 2016 px photo)
    "profile_px": 18.0,          # profile half length, px
    "step_px": 0.25,
    "samples": 25,               # cross profiles over the shared part
    "min_len_px": 15.0,          # shared part shorter than this: no seam to read
    "min_depth": 5.0,            # L* (0-100) between the darker plateau and the valley floor
    "min_ok_share": 0.8,         # profiles that found the valley
    "max_rms": 0.6,              # px, robust fit of each border (study: clean seams 0.02-0.5)
    "min_inlier_share": 0.7,
    "min_on_peak": 0.94,         # share of border samples within 1 px of the photo's edge peak (study: clean >= 0.94)
    "max_width_change": 1.0,     # px, width at one end of the shared part minus the other (parallel borders)
    "max_width_spread": 2.0,     # px, p90 - p10 of the measured widths
    "min_gap_px": 1.5,
    "max_gap_px": 12.0,          # = the renderer's cap (D-286: "capped at about 12 px")
    "max_de": 12.0,              # Lab dE76 between the two faces beside the gap (= render.py _refine_pairs max_dE)
    "face_px": (3.0, 12.0),      # the faces are sampled this far from the gap's borders
    "max_move_px": 8.0,          # the centre line moves the map's line at most this much along its fronts' span
    "max_core_ratio": 0.25,      # T12 r2: gap core L* <= this x the darker face's L* (a real dark core, not an edge
                                 # band). Owner's eye FIX own_075318 RR: 0.32 (core 21.9 / faces 68.2) -> one line
                                 # again; the passed gaps C1M C2M C3M R1 R2 DR G1 G2 D2 M1: 0.02-0.14
    "core_face_px": (3.0, 9.0),  # the faces for the core check: this far past each border
    "kinds_skip": ["plinth"],
}
MAX_GAP_CAP = 12.0               # no seam_gaps entry is ever wider (any reader of the map applies the same cap)


def _quads(spec):
    from engine.harness import quads
    return quads(spec)


def is_plinth(f):
    return f.get("type") == "plinth" or f.get("kind") == "plinth"


def _bil(A, pts):
    H, W = A.shape[:2]
    x = np.clip(pts[:, 0], 0, W - 1.001)
    y = np.clip(pts[:, 1], 0, H - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    if A.ndim == 3:
        fx, fy = fx[:, None], fy[:, None]
    return (A[y0, x0] * (1 - fx) * (1 - fy) + A[y0, x0 + 1] * fx * (1 - fy)
            + A[y0 + 1, x0] * (1 - fx) * fy + A[y0 + 1, x0 + 1] * fx * fy)


def _robust_fit(t, off, tol=1.2, it=4):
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


def _valley(sm, offs, max_off, min_depth):
    """The deep local minimum nearest the line: (i, depth, left plateau, right plateau) or None."""
    win = np.abs(offs) <= max_off
    best = None
    for i in range(2, len(sm) - 2):
        if not (win[i] and sm[i] <= sm[i - 1] and sm[i] <= sm[i + 1]):
            continue
        left = sm[:i][offs[:i] < offs[i] - 1.5]
        right = sm[i + 1:][offs[i + 1:] > offs[i] + 1.5]
        if len(left) < 4 or len(right) < 4:
            continue
        pl, pr = np.percentile(left, 80), np.percentile(right, 80)
        d = min(pl, pr) - sm[i]
        if d < min_depth:
            continue
        score = d - 0.6 * abs(offs[i])
        if best is None or score > best[0]:
            best = (score, i, d, pl, pr)
    return None if best is None else best[1:]


def seam_candidates(spec, Q, c):
    """Lines with fronts on both sides: [(name, {+1: ids, -1: ids}, spans {id: (t0, t1)})] plus [(name, why)] for the
    shared lines that are never measured."""
    fixed = set(spec.get("fixed_lines") or [])
    two_edge = {s.get("line") for s in spec.get("seams") or [] if isinstance(s, dict)}
    two_edge |= {v for s in spec.get("seams") or [] if isinstance(s, dict)
                 for v in (s.get("edges") or {}).values() if isinstance(v, str)}
    users = {}
    for f in spec["fronts"]:
        for k in f.get("sides", []):
            users.setdefault(k, []).append(f)
    out, skipped = [], []
    for name, us in users.items():
        if len(us) < 2 or name not in spec["lines"]:
            continue
        if any(is_plinth(f) or f.get("kind") in c["kinds_skip"] for f in us):
            skipped.append((name, "plinth_line"))
            continue
        if name in fixed or "~" in name or name in two_edge:
            skipped.append((name, "fixed_or_two_edge"))
            continue
        if any(f["id"] not in Q for f in us):
            skipped.append((name, "no_quad"))
            continue
        l = np.asarray(spec["lines"][name], float)
        if np.linalg.norm(l[1] - l[0]) < 1e-6:
            skipped.append((name, "degenerate"))
            continue
        u = (l[1] - l[0]) / np.linalg.norm(l[1] - l[0])
        n = np.array([-u[1], u[0]])
        sides, spans = {}, {}
        for f in us:
            q = np.asarray(Q[f["id"]], float)
            s = float(np.dot(q.mean(0) - l[0], n))
            sides.setdefault(0 if abs(s) < 1.0 else int(np.sign(s)), []).append(f["id"])
            i = f["sides"].index(name)
            a, b = q[i], q[(i + 1) % 4]
            spans[f["id"]] = tuple(sorted([float(np.dot(a - l[0], u)), float(np.dot(b - l[0], u))]))
        if 1 not in sides or -1 not in sides:
            continue                                           # an outer edge shared by fronts on one side: no seam
        if 0 in sides:
            skipped.append((name, "front_on_line"))
            continue
        out.append((name, sides, spans))
    return out, skipped


def measure_seam(name, sides, spans, spec, Lf, lab, gx, gy, c, scale=1.0):
    """One seam: (record, new_line or None). record["why"] = the reason a line is kept."""
    l = np.asarray(spec["lines"][name], float)
    u = (l[1] - l[0]) / np.linalg.norm(l[1] - l[0])
    n = np.array([-u[1], u[0]])
    rec = {"line": name, "plus": sorted(sides[1]), "minus": sorted(sides[-1])}
    fr = {f["id"]: f for f in spec["fronts"]}
    fin = {fr[i].get("finish") for i in sides[1] + sides[-1] if fr[i].get("finish")}
    if len(fin) > 1:
        return dict(rec, why="finish_differs"), None

    def union(ids):
        return min(spans[i][0] for i in ids), max(spans[i][1] for i in ids)
    p0, p1 = union(sides[1]), union(sides[-1])
    t0, t1 = max(p0[0], p1[0]), min(p0[1], p1[1])
    if t1 - t0 < c["min_len_px"] * scale:
        return dict(rec, why="short"), None
    m = 0.08 * (t1 - t0) + 3
    NS = int(c["samples"])
    ts = np.linspace(t0 + m, t1 - m, NS)
    R, ST, MO = c["profile_px"] * scale, c["step_px"], c["max_off_px"] * scale
    offs = np.arange(-R, R + 1e-6, ST)
    lo, hi, depth = np.full(NS, np.nan), np.full(NS, np.nan), np.zeros(NS)
    profs = [None] * NS
    for j, t in enumerate(ts):
        pts = (l[0] + u * t)[None] + offs[:, None] * n[None]
        sm = np.convolve(_bil(Lf, pts), np.ones(3) / 3, mode="same")
        profs[j] = _bil(lab[..., 0], pts)                      # unblurred L* for the dark-core check
        v = _valley(sm, offs, MO, c["min_depth"])
        if v is None:
            continue
        i, d, pl, pr = v
        hl, hr = sm[i] + 0.5 * (pl - sm[i]), sm[i] + 0.5 * (pr - sm[i])
        a = i
        while a > 0 and sm[a] < hl:
            a -= 1
        b = i
        while b < len(sm) - 1 and sm[b] < hr:
            b += 1
        lo[j] = offs[a] + ST * (hl - sm[a]) / (sm[a + 1] - sm[a] + 1e-6)
        hi[j] = offs[b - 1] + ST * (hr - sm[b - 1]) / (sm[b] - sm[b - 1] + 1e-6)
        depth[j] = d
    ok = np.isfinite(lo) & np.isfinite(hi)
    rec["n_ok"] = int(ok.sum())
    if ok.sum() < c["min_ok_share"] * NS:
        return dict(rec, why="no_dark_gap"), None
    tt = ts[ok]
    al, bl, kl, rl = _robust_fit(tt, lo[ok])
    ah, bh, kh, rh = _robust_fit(tt, hi[ok])
    w = hi[ok] - lo[ok]
    rec.update(fit_rms_px=[round(rl, 2), round(rh, 2)], inliers=[int(kl.sum()), int(kh.sum())],
               depth_L=round(float(np.median(depth[ok])), 1))
    if max(rl, rh) > c["max_rms"] or min(kl.sum(), kh.sum()) < c["min_inlier_share"] * NS:
        return dict(rec, why="border_not_straight"), None

    def peak_dist(a0, b0, sign):
        dd = []
        for t in ts:
            o = a0 + b0 * t
            oo = np.arange(o - 3, o + 3.01, 0.25)
            pts = (l[0] + u * t)[None] + oo[:, None] * n[None]
            gg = (_bil(gx, pts) * n[0] + _bil(gy, pts) * n[1]) * sign
            dd.append(abs(oo[int(np.argmax(gg))] - o))
        return np.array(dd)
    on_peak = float(np.mean(np.r_[peak_dist(al, bl, -1), peak_dist(ah, bh, +1)] <= 1.0))
    rec["on_peak"] = round(on_peak, 2)
    if on_peak < c["min_on_peak"]:
        return dict(rec, why="border_off_edge"), None
    wch = abs((ah - al) + (bh - bl) * ts[-1] - (ah - al) - (bh - bl) * ts[0])
    gap = float(np.median(w))
    spread = float(np.percentile(w, 90) - np.percentile(w, 10))
    rec.update(gap_px=round(gap, 2), width_change_px=round(float(wch), 2), width_spread_px=round(spread, 2))
    if wch > c["max_width_change"] or spread > c["max_width_spread"]:
        return dict(rec, why="borders_not_parallel"), None
    if not (c["min_gap_px"] <= gap <= min(c["max_gap_px"], MAX_GAP_CAP)):
        return dict(rec, why="gap_width_out_of_range"), None
    # a real dark core (T12 r2): the gap's darkest band against the darker face beside it
    r_core = max(0.5, 0.5 * gap - 1.0)
    g0, g1 = c["core_face_px"]
    cores, faces = [], []
    for j in np.nonzero(ok)[0]:
        sm, a0, b0 = profs[j], lo[j], hi[j]                  # (raw profile: blur would lift a 3-4 px core)
        mid = 0.5 * (a0 + b0)
        cz = sm[np.abs(offs - mid) <= r_core]
        fl = sm[(offs >= a0 - g1) & (offs <= a0 - g0)]
        fr = sm[(offs >= b0 + g0) & (offs <= b0 + g1)]
        if len(cz) and len(fl) and len(fr):
            cores.append(float(cz.min()))
            faces.append(min(float(np.median(fl)), float(np.median(fr))))
    if not cores:
        return dict(rec, why="no_dark_core"), None
    core, face = float(np.median(cores)), float(np.median(faces))
    ratio = core / max(face, 1e-6)
    rec.update(core_L=round(core, 1), face_L=round(face, 1), core_ratio=round(ratio, 2))
    if ratio > c["max_core_ratio"]:
        return dict(rec, why="no_dark_core"), None
    # one material: the faces just beside the gap (face_px from each border), median Lab per side
    f0, f1 = c["face_px"]
    side_lab = []
    for sgn, (a0, b0) in ((-1, (al, bl)), (1, (ah, bh))):
        pts = []
        for t in ts:
            for o in np.arange(f0, f1 + 1e-6, 1.0):
                pts.append(l[0] + u * t + n * (a0 + b0 * t + sgn * o))
        side_lab.append(np.median(_bil(lab, np.array(pts)), axis=0))
    de = float(np.linalg.norm(side_lab[0] - side_lab[1]))
    rec["face_de"] = round(de, 1)
    if de > c["max_de"]:
        return dict(rec, why="material_step"), None
    ac, bc = 0.5 * (al + ah), 0.5 * (bl + bh)
    lo_t = min(s[0] for s in spans.values())
    hi_t = max(s[1] for s in spans.values())
    move = max(abs(ac + bc * lo_t), abs(ac + bc * hi_t))
    rec["move_px"] = round(float(move), 2)
    if move > c["max_move_px"] * scale:
        return dict(rec, why="move_too_far"), None
    L = float(np.linalg.norm(l[1] - l[0]))
    new = [[round(float(v), 2) for v in l[0] + n * ac],
           [round(float(v), 2) for v in l[0] + u * L + n * (ac + bc * L)]]
    return rec, new


def add_seam_gaps(spec, img, cfg=None):
    """Returns (new_spec, report). spec is not changed. report["gaps"]: one record per seam that got a gap (its line
    moved onto the gap's centre); report["kept"]: [{line, why, ...}] - shared lines that keep today's one line."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    rep = {"rule": "seam_gap", "version": __version__, "gaps": [], "kept": []}
    new = copy.deepcopy(spec)
    if not c["enabled"]:
        return new, rep
    try:
        Q = _quads(spec)
    except Exception as e:                                       # noqa: BLE001 - never lose a map for a seam
        rep["error"] = type(e).__name__
        return new, rep
    cands, skipped = seam_candidates(spec, Q, c)
    rep["kept"] += [{"line": k, "why": why} for k, why in skipped]
    if not cands:
        return new, rep
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab[..., 0] *= 100.0 / 255.0
    lab[..., 1:] -= 128.0
    Lf = cv2.GaussianBlur(lab[..., 0], (0, 0), 0.8)
    gx = cv2.Sobel(Lf, cv2.CV_32F, 1, 0, ksize=3) / 8
    gy = cv2.Sobel(Lf, cv2.CV_32F, 0, 1, ksize=3) / 8
    scale = max(img.shape[:2]) / 2016.0
    moved = {}
    for name, sides, spans in cands:
        try:
            rec, line = measure_seam(name, sides, spans, spec, Lf, lab, gx, gy, c, scale)
        except Exception as e:                                   # noqa: BLE001 - fail-safe: keep the line
            rec, line = {"line": name, "why": "error " + type(e).__name__}, None
        if line is None:
            rep["kept"].append(rec)
            continue
        moved[name] = (line, rec)
    if not moved:
        return new, rep
    for name, (line, rec) in moved.items():
        new["lines"][name] = line
    try:
        Qn = _quads(new)
        bad = [f["id"] for f in new["fronts"] if f["id"] in Q and f["id"] not in Qn]
        bad += [i for i, q in Qn.items() if not np.isfinite(np.asarray(q, float)).all()]
    except Exception:                                            # noqa: BLE001
        bad = ["*"]
    if bad:                                                      # the moved lines break a quad: keep every line
        rep["kept"] += [dict(rec, why="quads_broke") for _, rec in moved.values()]
        rep["error"] = "quads_broke"
        return copy.deepcopy(spec), rep
    gaps = [g for g in (new.get("seam_gaps") or []) if isinstance(g, dict) and g.get("line") not in moved]
    for name, (line, rec) in moved.items():
        gaps.append({"line": name, "gap_px": round(float(rec["gap_px"]), 2), "at": line,
                     "source": "seam_gap " + __version__})
        rep["gaps"].append(rec)
    new["seam_gaps"] = gaps
    return new, rep


def valid_seam_gaps(spec, cap=MAX_GAP_CAP, at_tol=0.5):
    """The map's seam_gaps a renderer may use: {line: gap_px} for each entry naming a line of the map, with
    0 < gap_px <= cap and, when the entry has "at", the line still where the step put it (within at_tol px)."""
    out = {}
    lines = spec.get("lines") or {}
    for g in spec.get("seam_gaps") or []:
        if not isinstance(g, dict):
            continue
        k, w = g.get("line"), g.get("gap_px")
        if not isinstance(k, str) or k not in lines or isinstance(w, bool) or not isinstance(w, (int, float)):
            continue
        if not (np.isfinite(w) and 0 < w <= cap):
            continue
        at = g.get("at")
        if at is not None:
            try:
                a, b = np.asarray(at, float), np.asarray(lines[k], float)
                if a.shape != (2, 2) or b.shape != (2, 2) or np.abs(a - b).max() > at_tol:
                    continue
            except (TypeError, ValueError):
                continue
        out[k] = float(w)
    return out


def seam_gap_band(shape, spec, Q=None, cap=MAX_GAP_CAP):
    """Pixels whose centre lies within gap_px / 2 of a valid seam gap's line, inside the fronts that use that line:
    the photo's gap, which the renderer keeps. Empty when the map has no valid seam_gaps."""
    H, W = shape[:2]
    band = np.zeros((H, W), bool)
    gaps = valid_seam_gaps(spec, cap)
    if not gaps:
        return band
    if Q is None:
        Q = _quads(spec)
    for k, w in gaps.items():
        l = np.asarray(spec["lines"][k], float)
        u = (l[1] - l[0]) / max(np.linalg.norm(l[1] - l[0]), 1e-9)
        n = np.array([-u[1], u[0]])
        users = np.zeros((H, W), np.uint8)
        for f in spec["fronts"]:
            if k in f.get("sides", []) and f["id"] in Q:
                cv2.fillPoly(users, [np.round(np.asarray(Q[f["id"]], float) * 16).astype(np.int32)], 1,
                             cv2.LINE_8, 4)
        ys, xs = np.nonzero(cv2.dilate(users, np.ones((3, 3), np.uint8)))
        if not len(ys):
            continue
        d = np.abs((xs - l[0][0]) * n[0] + (ys - l[0][1]) * n[1])
        sel = d < 0.5 * w
        band[ys[sel], xs[sel]] = True
    return band
