"""Geometry for the kitchen-4 front map: lines -> front quads, masks, handles."""
import json
import cv2
import re
import numpy as np


def intersect(l1, l2):
    (a1, a2), (b1, b2) = np.array(l1, float), np.array(l2, float)
    da, db = a2 - a1, b2 - b1
    t = np.linalg.solve(np.array([da, -db]).T, b1 - a1)
    return a1 + da * t[0]


def apply_merge(spec):
    """מנוע 1 (14.11, מסירת מנוע 3 §5): map field "merge": [["U1", "U5"], ...] - a design choice (4 tall doors instead of
    8 squares): each pair becomes one front - the first one's top, right and left lines, the second one's bottom line;
    the second front goes.  The merged front keeps the first id (_merged = the ids it took in).  In place; no field =
    no change."""
    # 15.11 (שמעיה: "הכוורת – השוליים בצד נצבעו"): an open shelf is never painted, its edges neither (11.11) -
    # kind "shelf" in the map = not a front.
    if any(f.get("kind") == "shelf" for f in spec.get("fronts", []) or []):
        spec["fronts"] = [f for f in spec["fronts"] if f.get("kind") != "shelf"]
    pairs = spec.get("merge") or []
    if not pairs:
        return spec
    byid = {f.get("id"): f for f in spec.get("fronts", [])}
    gone = set()
    for pr in pairs:
        ids = [i for i in (pr or []) if i in byid and i not in gone]
        if len(ids) < 2:
            continue
        a = byid[ids[0]]
        for b_id in ids[1:]:
            b = byid[b_id]
            if not a.get("sides") or not b.get("sides"):
                continue
            a["sides"] = [a["sides"][0], a["sides"][1], b["sides"][2], a["sides"][3]]
            a["_merged"] = list(a.get("_merged", [])) + [b_id]
            gone.add(b_id)
    if gone:
        spec["fronts"] = [f for f in spec["fronts"] if f.get("id") not in gone]
    return spec


def load(path):
    with open(path, encoding="utf-8") as fh:      # ruler-app 2026-12-19 (T-027 note 8): UTF-8, not the Windows code page
        spec = json.load(fh)
    apply_merge(spec)
    lines = spec["lines"]
    for f in spec["fronts"]:
        t, r, b, l = (lines[k] for k in f["sides"])
        f["quad"] = np.array([intersect(t, l), intersect(t, r),
                              intersect(r, b), intersect(b, l)])
        # 14.11 (מנהל 8): the agent labels tall units "T" and integrated-appliance panels kind "appliance".  The
        # engine calibrates light per U / B and paints by door / drawer / panel - so it sees T as B and appliance as
        # door; the labels themselves stay in _group_label / _kind_label (underscore: not part of the render seed) (fronts json, quantities, מוצר 1).
        engine_labels(f)
    if FILLER_FRONT:
        _filler_front(spec)
    _plinth_clamp(spec)
    door_states(spec)
    return spec


DOOR_STATES = True      # 18.11 (בקרה 1, יובל: "לא משאירים פתוחה. מציירים דלת ועושים אחרי מושלם")


def door_states(spec):
    """The render shows the kitchen AFTER the replacement: every front closed and in line.  A front's "sides" are
    always where it sits when CLOSED (its opening on the cabinet line).  "state":
      "closed" (default) - as photographed;
      "ajar"    - a little open: painted at its closed place from its own surface; "leaf" = the door as photographed;
      "open"    - wide open: drawn new at its closed place (virtual - the neighbours' light), "leaf" = the door as
                  photographed (what of it lies outside the fronts is filled with the background behind it);
      "missing" - a cabinet without a door: drawn new (virtual).
    In place: open / missing -> "virtual"; the lines of such fronts are fixed (there is no real gap to snap to);
    spec["_leaves"] = [{"id", "poly"}].  Maps without "state": nothing changes."""
    if not DOOR_STATES:
        return spec
    leaves, fixed = [], set(spec.get("fixed_lines") or [])
    for f in spec.get("fronts", []):
        st = f.get("state")
        if st not in ("ajar", "open", "missing") or f.get("type", "front") != "front":
            continue
        if st in ("open", "missing"):
            f["virtual"] = True
        fixed.update(f.get("sides") or [])
        lf = f.get("leaf")
        if st != "missing" and isinstance(lf, (list, tuple)) and len(lf) >= 3:
            leaves.append({"id": f.get("id"), "poly": [[float(x), float(y)] for x, y in lf]})
    if leaves or len(fixed) != len(spec.get("fixed_lines") or []):
        spec["fixed_lines"] = sorted(fixed)
    if leaves:
        spec["_leaves"] = leaves
    return spec


FILLER_FRONT = True     # 15.11 (יובל 12:57): a filler = a front - its colour and finish, no handle, no side light


def _filler_front(spec):
    """15.11 (ליד 12:15, הפילר הפינתי): a narrow panel the map marked "facing": "side" but that stands BETWEEN two
    fronts (both its vertical sides are sides of other fronts) is a filler, not an end panel: it is painted like the
    fronts next to it (their light, no side falloff - that turned it metallic grey).  End panels (one free side) and
    wide panels keep their side look.  In place; the map's word stays in _facing_label."""
    fr = [f for f in spec.get("fronts", []) if f.get("type", "front") == "front" and f.get("sides")
          and len(f["sides"]) == 4]
    for f in fr:
        if f.get("kind") != "panel" or f.get("facing") != "side" or f.get("quad") is None:
            continue
        l_, r_ = f["sides"][3], f["sides"][1]
        others = [g for g in fr if g is not f]
        if not any(r_ in (g["sides"][1], g["sides"][3]) for g in others) or \
                not any(l_ in (g["sides"][1], g["sides"][3]) for g in others):
            continue
        q = np.asarray(f["quad"], float)
        w = 0.5 * (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3]))
        h = 0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1]))
        if h <= 0 or w / h > 0.25:
            continue
        f["_facing_label"], f["facing"], f["_filler"] = "side", "front", True
    return spec


def snap_edges(spec, img, max_px=2.5, min_share=0.3):
    """14.11 (מטבח שמעיה): a front edge that stops 1-2 px short of the real edge leaves a thin line of the old colour
    (the white edge band at the bottom of a door).  For every outer side of a front (a line no other element uses from
    the other side - not the gap between two fronts), the photo is sampled across the side: where the old face colour
    goes on for 1..max_px px past the line and then drops sharply, that is the real edge.  When enough samples agree
    (min_share), this front's side moves out to it (its own copy of the line, "<line>~<id>", so the neighbours stay).
    Returns a new spec (lines + sides; quads + plinth clamp for a loaded map); spec["_snap"] = {id/side: px}."""
    import copy
    lines = spec.get("lines") or {}
    fronts = [f for f in spec.get("fronts", []) if f.get("type", "front") == "front" and not f.get("virtual")]
    if not lines or not fronts or img is None:
        return spec
    L = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32)
    H, W = L.shape

    def val(pts):
        x = np.clip(pts[:, 0], 0, W - 1.001)
        y = np.clip(pts[:, 1], 0, H - 1.001)
        x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
        fx, fy = x - x0, y - y0
        return (L[y0, x0] * (1 - fx) * (1 - fy) + L[y0, x0 + 1] * fx * (1 - fy) +
                L[y0 + 1, x0] * (1 - fx) * fy + L[y0 + 1, x0 + 1] * fx * fy)

    def quad(f, ln):
        t, r, b, l = (ln[k] for k in f["sides"])
        return np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)])
    other = {k for g in spec.get("fronts", []) if g not in fronts for k in g.get("sides", [])}
    sides = []                                                   # (front, side index, a, b, outward normal)
    normals = {}
    for f in fronts:
        try:
            q = quad(f, lines)
        except Exception:
            continue
        c = q.mean(0)
        base = str(f.get("_group_label") or f.get("group") or "")[:1].upper() == "B"
        for si, (i, j) in enumerate(((0, 1), (1, 2), (2, 3), (3, 0))):
            if si == 0 and base:              # 15.11 (שמעיה): a base front's top meets the worktop's rounded,
                continue                      # shiny nosing - pushing it up paints the stone's edge
            a, b = q[i], q[j]
            v = b - a
            ln = float(np.linalg.norm(v))
            if ln < 12:
                continue
            n = np.array([-v[1], v[0]]) / ln
            if np.dot(c - a, n) > 0:
                n = -n
            sides.append((f, si, a, b, n))
            normals.setdefault(f["sides"][si], []).append(n)
    steps = np.arange(0.5, max_px + 1.01, 0.5)
    moves = []
    for f, si, a, b, n in sides:
        name = f["sides"][si]
        if name in other or name not in lines:
            continue
        if any(np.dot(n, m) < 0.5 for m in normals[name]):        # used from both sides: a gap between fronts
            continue
        ks = []
        for t in np.linspace(0.08, 0.92, 15):
            p = a + (b - a) * t
            face = float(np.median(val(np.array([p - n * d for d in (3, 4, 5, 6)]))))
            prof = val(np.array([p + n * d for d in steps]))
            thr = max(8.0, 0.06 * face)
            dev = np.abs(prof - face)
            out_ = float(dev[-2:].min())                          # past the real edge: clearly not the face
            k = 0.0
            if dev[0] <= thr and dev[1] <= thr and out_ > 3 * thr:
                cross = np.nonzero(dev >= 0.5 * out_)[0]          # the middle of the real edge
                if cross.size:
                    k = float(steps[cross[0]]) + 0.25              # (+0.5: a pixel's value sits at its centre)
            ks.append(min(k, max_px) if 1.25 <= k <= max_px + 0.76 else 0.0)
        ks = np.array(ks)
        if (ks >= 1.25).mean() >= min_share:
            moves.append((f["id"], si, float(min(np.median(ks[ks >= 1.25]), max_px)), n))
    if not moves:
        return spec
    out = copy.copy(spec)
    out["lines"] = dict(lines)
    out["fronts"] = [dict(f) for f in spec["fronts"]]
    byid = {f.get("id"): f for f in out["fronts"]}
    snap = {}
    for fid, si, k, n in moves:
        f = byid[fid]
        f["sides"] = list(f["sides"])
        name = f["sides"][si]
        new = "%s~%s" % (name, fid)
        out["lines"][new] = [list(np.asarray(pt, float) + n * k) for pt in lines[name]]
        f["sides"][si] = new
        snap["%s/%s" % (fid, "TRBL"[si])] = round(k, 2)
    out["_snap"] = snap
    if any("quad" in f for f in out["fronts"]):
        for f in out["fronts"]:
            if "quad" in f and f.get("sides"):
                f["quad"] = quad(f, out["lines"])
        _plinth_clamp(out)
    return out


DEBUG_SEAMS = False
SEAM_THIRDS = True      # מנוע 3 (סבב 5): a seam must sit on the gap in each third of its length
DEBUG_ROWS = False
STEP_SHARE = 0.0125      # מנוע 3 (סבב 5): align_rows joins units whose gaps differ by <= 1.25% of the unit height (~9 mm on 72 cm)
ROW_ALIGN = True        # מנוע 3 (סבב 5): horizontal lines of neighbouring units on one wall -> one line (geom.align_rows)


def _refine_pairs(spec, img, max_px=14.0, min_share=0.5, min_move=1.5, max_dE=12.0):
    """מנוע 1 (14.11, יובל: "אין שום סיבה שזה לא יהיה אוטומטי" - הפינה של שמעיה): the line between two fronts (a
    door and the panel next to it) was drawn a few px / a few degrees off the real gap, so one front ran into the other
    and both looked drawn by hand.  For every line that exactly two fronts use, one from each side (and nothing else),
    of the same material (Lab dE <= max_dE on both sides of it - between white and wood the edge is a colour step, not a
    dark gap), the photo is sampled across it at 21 points along the shared part; the dark valleys there are the
    candidates.  When the map's line already sits on a valley (min_share of the samples within 1 px) nothing moves.
    Otherwise straight lines are fitted through the valleys (angle included); of the ones most samples agree with, the
    closest to the map's line wins (a raised-panel groove next to the real gap is darker but further away).
    max_px scales with the photo (2000 px = 14).  Returns a new spec (quads + plinth clamp for a loaded map);
    spec["_seams"] = {line: [px moved at the two ends]}."""
    import copy
    lines = spec.get("lines") or {}
    allf = spec.get("fronts", [])
    fronts = [f for f in allf if f.get("type", "front") == "front" and not f.get("virtual") and f.get("sides")]
    if not lines or len(fronts) < 2 or img is None:
        return spec
    lab = cv2.cvtColor(img.astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)
    L = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32), (0, 0), 0.8)
    H, W = L.shape
    sc = max(H, W) / 2000.0
    max_px = max(4.0, max_px * sc)

    def val(pts, A=L):
        x = np.clip(pts[:, 0], 0, W - 1.001)
        y = np.clip(pts[:, 1], 0, H - 1.001)
        x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
        fx, fy = x - x0, y - y0
        if A.ndim == 3:
            fx, fy = fx[:, None], fy[:, None]
        return (A[y0, x0] * (1 - fx) * (1 - fy) + A[y0, x0 + 1] * fx * (1 - fy) +
                A[y0 + 1, x0] * (1 - fx) * fy + A[y0 + 1, x0 + 1] * fx * fy)

    def quad(f, ln):
        t, r, b, l = (ln[k] for k in f["sides"])
        return np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)])
    users = {}
    for g in allf + list(spec.get("occluders", []) or []):
        for k in (g.get("sides", []) if isinstance(g, dict) else []) or []:
            users.setdefault(k, []).append(g)
    fixed = set(spec.get("fixed_lines") or [])
    new_lines, moved = {}, {}
    NS = 21
    need = NS * min_share
    for name, us in users.items():
        if name in fixed or name not in lines or "~" in name or len(us) != 2 or not all(u in fronts for u in us):
            continue
        segs = []
        try:
            for f in us:
                q = quad(f, lines)
                si = f["sides"].index(name)
                i, j = ((0, 1), (1, 2), (2, 3), (3, 0))[si]
                segs.append((q[i], q[j], q.mean(0)))
        except Exception:
            continue
        a0, b0 = np.asarray(lines[name][0], float), np.asarray(lines[name][1], float)
        v = b0 - a0
        ln0 = float(np.linalg.norm(v))
        if ln0 < 1:
            continue
        u = v / ln0
        n = np.array([-u[1], u[0]])
        if np.dot(segs[0][2] - a0, n) * np.dot(segs[1][2] - a0, n) >= 0:   # both on one side: not a gap between them
            continue
        ts = [float(np.dot(p - a0, u)) for s in segs for p in s[:2]]
        lo, hi = max(min(ts[0:2]), min(ts[2:4])), min(max(ts[0:2]), max(ts[2:4]))   # the part both fronts share
        if hi - lo < 40 * max(sc, 0.5):
            continue
        tsamp = np.linspace(lo + 0.06 * (hi - lo), hi - 0.06 * (hi - lo), NS)
        pts = a0[None, :] + tsamp[:, None] * u[None, :]
        far = max_px + 6
        side = [np.median(val(np.vstack([pts + n * s * d for d in np.arange(far, far + 6)]), lab), 0) for s in (-1, 1)]
        if float(np.linalg.norm((side[0] - side[1]) * [1.0, 1.0, 1.0])) > max_dE:   # white next to wood: a colour step
            continue
        offs = np.arange(-max_px - 4, max_px + 4.01, 0.5)
        cands = []                                                  # per sample: the dark valleys (px from the line)
        for p in pts:
            prof = val(p[None, :] + offs[:, None] * n[None, :])
            c = []
            for i in range(8, len(offs) - 8):
                if prof[i] > prof[i - 1] or prof[i] > prof[i + 1] or prof[i] > prof[i - 2:i + 3].min():
                    continue
                flank = min(float(np.median(prof[max(0, i - 14):i - 4])), float(np.median(prof[i + 5:i + 15])))
                if flank - prof[i] < max(2.5, 0.03 * flank):
                    continue
                c0, c1, c2 = prof[i - 1], prof[i], prof[i + 1]      # sub-pixel valley
                den = c0 - 2 * c1 + c2
                sub = 0.5 * (c0 - c2) / den if den > 1e-6 else 0.0
                c.append(offs[i] + 0.5 * float(np.clip(sub, -1, 1)))
            cands.append(np.array(c))
        if DEBUG_SEAMS:
            print(name, [np.round(c, 1).tolist() for c in cands])

        def support(fit):
            near = []
            for k, c in enumerate(cands):
                if c.size:
                    e = np.abs(c - np.polyval(fit, tsamp[k]))
                    if e.min() <= 1.0:
                        near.append((tsamp[k], float(c[np.argmin(e)])))
            return near
        on = support(np.array([0.0, 0.0]))
        if len(on) >= need:                                         # the map's line is already on the gap ...
            if not SEAM_THIRDS:
                continue
            # מנוע 3 (סבב 5, 14.11): ... but along its whole length?  A line drawn with the wrong slope sits on the
            # gap at one end only (half the samples within 1 px) and was kept.  Each third must agree on its own.
            tt = np.array([p[0] for p in on])
            thirds = [(lo + (hi - lo) * k / 3.0, lo + (hi - lo) * (k + 1) / 3.0) for k in range(3)]
            per = [int(((tt >= a) & (tt <= b)).sum()) for a, b in thirds]
            nper = [int(((tsamp >= a) & (tsamp <= b)).sum()) for a, b in thirds]
            if all(p_ >= min_share * n_ for p_, n_ in zip(per, nper)):
                continue
        flat = [(tsamp[k], d) for k, c in enumerate(cands) for d in c]
        if len(flat) < need:
            continue
        hyps = []
        for x in range(len(flat)):
            for y in range(x + 1, len(flat)):
                (t1, d1), (t2, d2) = flat[x], flat[y]
                if t2 - t1 < 0.3 * (hi - lo):
                    continue
                fit = np.array([(d2 - d1) / (t2 - t1), 0.0]); fit[1] = d1 - fit[0] * t1
                sp_ = support(fit)
                if len(sp_) >= need:
                    hyps.append((len(sp_), fit, sp_))
        if not hyps:
            continue
        top = max(h[0] for h in hyps)
        best = None
        for cnt, fit, sp_ in hyps:
            if cnt < 0.8 * top:
                continue
            arr = np.array(sp_)
            ref = np.polyfit(arr[:, 0], arr[:, 1], 1)
            res = np.abs(arr[:, 1] - np.polyval(ref, arr[:, 0]))
            if float(np.median(res)) > 0.6:
                continue
            closeness = abs(np.polyval(ref, lo)) + abs(np.polyval(ref, hi))
            if best is None or closeness < best[0] - 0.5:
                best = (closeness, ref)
        if best is None:
            continue
        d_lo, d_hi = float(np.polyval(best[1], lo)), float(np.polyval(best[1], hi))
        if max(abs(d_lo), abs(d_hi)) < min_move or max(abs(d_lo), abs(d_hi)) > max_px:
            continue
        pa, pb = a0 + u * lo + n * d_lo, a0 + u * hi + n * d_hi
        new_lines[name] = [list(map(float, pa)), list(map(float, pb))]
        moved[name] = [round(d_lo, 1), round(d_hi, 1)]
    if not new_lines:
        return spec
    out = copy.copy(spec)
    out["lines"] = dict(lines, **new_lines)
    out["fronts"] = [dict(f) for f in allf]
    out["_seams"] = moved
    if any("quad" in f for f in out["fronts"]):
        for f in out["fronts"]:
            if "quad" in f and f.get("sides"):
                f["quad"] = quad(f, out["lines"])
        _plinth_clamp(out)
    return out


def engine_labels(f):
    """14.11: T → B and appliance → door for the engine (in place); the agent's labels stay in _group_label /
    _kind_label.  Used by load() and by magazine_live (which reads the map json itself)."""
    if str(f.get("group", ""))[:1].upper() == "T":
        f["_group_label"], f["group"] = f["group"], "B"
    if f.get("kind") == "appliance":
        f["_kind_label"], f["kind"] = "appliance", "door"
    return f


def _plinth_clamp(spec):
    """מנוע 1 (14.11, יובל: "גבול תחתון של חזיתות תחתונות = קו הצוקל", כללים §4.8): a base end panel that the map
    drew down to the floor while the door / drawer next to it stops at the plinth - the panel's bottom goes up to the
    door's bottom line (same perspective), so the plinth under it is not painted.  Only 6 px .. 25% of its height."""
    lines = spec.get("lines") or {}
    fr = [f for f in spec.get("fronts", []) if f.get("type", "front") == "front" and f.get("quad") is not None]
    for f in fr:
        if f.get("kind") != "panel" or not str(f.get("group") or "").upper().startswith("B"):
            continue
        q = np.asarray(f["quad"], float).copy()
        for si, (near_b, near_t, far_b, far_t) in ((3, (3, 0, 2, 1)), (1, (2, 1, 3, 0))):
            shared = f["sides"][si]
            nb = next((g for g in fr if g is not f and g.get("kind") in ("door", "drawer")
                       and str(g.get("group") or "")[:1] == str(f.get("group") or "")[:1]
                       and shared in (g["sides"][1], g["sides"][3])), None)
            if nb is None:
                continue
            try:
                y_door = np.asarray(intersect(lines[nb["sides"][2]], lines[shared]), float)
            except Exception:
                continue
            h_near = float(np.linalg.norm(q[near_b] - q[near_t]))
            d = float(np.linalg.norm(q[near_b] - y_door))
            if not (q[near_b][1] > y_door[1] and 6.0 <= d <= 0.25 * h_near):
                continue
            h_far = float(np.linalg.norm(q[far_b] - q[far_t]))
            u_far = (q[far_t] - q[far_b]) / max(1e-6, h_far)
            q[far_b] = q[far_b] + u_far * d * (h_far / max(1e-6, h_near))
            q[near_b] = y_door
            f["quad"] = q
            f["plinth_clamped"] = round(d, 1)
            break


def fill(shape, polys, s=4):
    m = np.zeros((shape[0] * s, shape[1] * s), np.uint8)
    for p in polys:
        cv2.fillPoly(m, [(np.asarray(p) * s).astype(np.int32)], 255, cv2.LINE_AA)
    return cv2.resize(m, (shape[1], shape[0]), interpolation=cv2.INTER_AREA)


def inset(quad, d):
    """Move every side of a convex quad inward by d px."""
    q = np.asarray(quad, float)
    c = q.mean(0)
    sides = []
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        v = b - a
        n = np.array([-v[1], v[0]]) / np.linalg.norm(v)
        if np.dot(c - a, n) < 0:
            n = -n
        sides.append((a + n * d, b + n * d))
    return np.array([intersect(sides[i - 1], sides[i]) for i in range(4)])


def handle_mask(img, quad, kind, exclude=None):
    """Handles/knobs: compact, elongated objects that differ strongly from the
    door around them (brighter OR darker), well inside the front."""
    if kind == "panel":
        return np.zeros(img.shape[:2], np.uint8)
    L = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[:, :, 0]
    inner = fill(img.shape, [inset(quad, 6)]) > 127
    bg = cv2.medianBlur(L, 41).astype(np.float32)
    dev = np.abs(L.astype(np.float32) - bg)
    if exclude is not None:                         # occluders (people, chairs) are not handles
        inner = inner & ~cv2.dilate(exclude.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    cand = (inner & (dev > 28)).astype(np.uint8)
    cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    n, cc, st, _ = cv2.connectedComponentsWithStats(cand)
    q = np.asarray(quad, float)
    door_w = 0.5 * (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3]))
    door_h = 0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1]))
    out = np.zeros(img.shape[:2], np.uint8)
    inner_u8 = inner.astype(np.uint8)
    border = (inner_u8 - cv2.erode(inner_u8, np.ones((7, 7), np.uint8))) > 0
    edge_pulls = []                                 # 14.11: profile pulls on the top / bottom edge (see below)
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a < 40:
            continue
        # rotated rectangle, so slanted bar handles (oblique views) still look elongated
        ys, xs = np.nonzero(cc[y:y + h, x:x + w] == i)
        (_, _), (rw, rh), _ = cv2.minAreaRect(np.stack([xs, ys], 1).astype(np.float32))
        w, h = max(rw, rh), min(rw, rh)            # w = length, h = thickness
        elong = w / max(1, h)
        # gloss reflections / scratches: irregular (don't fill their rectangle)
        # AND low contrast to the door. Arched handles are irregular but metal,
        # so they stay (high contrast).
        solid = a / max(1.0, rw * rh)
        contrast = np.abs(L[cc == i].astype(np.float32) - bg[cc == i]).mean()
        on_border = (border & (cc == i)).sum() / a
        if on_border > 0.15:                       # hugs the door edge: a shadow, not a handle ...
            # ... unless it is a small, compact, high-contrast knob placed close to the edge
            # (7.11.2026 operator 2: the knobs of IMG_1509 U5/U7 were painted over).  Mostly on the
            # border (> 65%) = a corner of the worktop or a highlight, not a knob.
            if not (a < 400 and elong < 2.5 and w < 25 and contrast >= 70 and on_border <= 0.65):
                # 15.11 (שמעיה s2 B5 - "בשייקר נשארה ידית"): an arched / bow pull standing beside the left or right edge
                # (the handle side of a door).  Not solid (a curve), so the rules below drop it.  Upright, a fifth to
                # two fifths of the door's height (a gap's shadow runs the whole height), metal contrast, not lying
                # along the edge.
                if (2.5 <= elong and 0.12 * door_h < w < 0.4 * door_h and h < 30 and contrast >= 50 and on_border <= 0.5
                        and solid < 0.75):                       # a curve; a straight thin line = an edge or gap
                    ys_, xs_ = np.nonzero(cc == i)
                    pts = np.stack([xs_, ys_], 1).astype(np.float32)
                    d = np.linalg.eigh(np.cov((pts - pts.mean(0)).T))[1][:, -1]
                    up = False
                    for e in (q[3] - q[0], q[2] - q[1]):
                        e = e / max(1e-6, np.linalg.norm(e))
                        up = up or abs(float(d @ e)) > 0.966              # within ~15 degrees of the side edges
                    if up:
                        out[cc == i] = 255
                        continue
                # מנוע 1 (14.11, ליד 6673-2 B7 – "שריד ידית אפור"): a profile pull mounted ON the top / bottom edge.
                # Half of it is outside the inset, so what is left hugs the border.  A shadow along the edge runs the
                # whole width; this bar is much shorter, thin, solid, very dark or bright, and parallel to that edge.
                # A worktop's shadow is soft (low solidity, soft inner edge); a gola / gap line comes with the real
                # handle found elsewhere on the front - so these are used only when the front has no other handle.
                if elong > 4 and 0.1 * door_w < w < 0.6 * door_w and h < 30 and contrast >= 60 and solid >= 0.8:
                    ys_, xs_ = np.nonzero(cc == i)
                    pts = np.stack([xs_, ys_], 1).astype(np.float32)
                    d = np.linalg.eigh(np.cov((pts - pts.mean(0)).T))[1][:, -1]
                    par = False
                    for e in (q[1] - q[0], q[2] - q[3]):
                        e = e / max(1e-6, np.linalg.norm(e))
                        par = par or abs(float(d @ e)) > 0.985          # within ~10 degrees
                    if par:
                        m_ = (cc == i)
                        ring = ((cv2.dilate(m_.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & ~m_ & inner
                                & ~(cv2.dilate(border.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0))
                        if ring.any():
                            g_ = np.hypot(cv2.Sobel(L.astype(np.float32), cv2.CV_32F, 1, 0),
                                          cv2.Sobel(L.astype(np.float32), cv2.CV_32F, 0, 1))
                            sharp = float(np.percentile(g_[ring], 75)) / max(1.0, contrast)
                        else:
                            sharp = 9.0                                  # too thin to have an inner ring
                        if sharp >= 1.0:
                            edge_pulls.append(cv2.dilate(m_.astype(np.uint8), np.ones((9, 3), np.uint8)) > 0)
                            continue
                # מנוע 1 (13.11, שמעיה s1 B5): a pull near the top corner merged with the worktop's shadow band
                # and the whole blob was dropped - the handle stayed in the render.  Cut the 12 px band along the
                # edge and judge what is left on its own.
                band = cv2.dilate(border.astype(np.uint8), np.ones((13, 13), np.uint8)) > 0
                rest = ((cc == i) & ~band).astype(np.uint8)
                m2, c2, s2, _ = cv2.connectedComponentsWithStats(rest)
                for j in range(1, m2):
                    a2 = s2[j][4]
                    if a2 < 40:
                        continue
                    ys2, xs2 = np.nonzero(c2 == j)
                    (_, _), (r1, r2), _ = cv2.minAreaRect(np.stack([xs2, ys2], 1).astype(np.float32))
                    w2, h2 = max(r1, r2), min(r1, r2)
                    sol2 = a2 / max(1.0, r1 * r2)
                    con2 = np.abs(L[c2 == j].astype(np.float32) - bg[c2 == j]).mean()
                    if (w2 / max(1, h2) > 2.0 and 25 < w2 < 0.6 * max(door_w, door_h) and h2 < 40 and sol2 >= 0.45
                            and con2 >= 40 and a2 < max(4000, 0.06 * door_w * door_h)):
                        # the piece must touch the band only at its end (a bar across from the edge), not along it
                        grow = cv2.dilate((c2 == j).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
                        short = w2 < 0.35 * max(door_w, door_h) and con2 >= 50     # a pull, not an edge's shadow line
                        if short or (grow & band & (cc == i)).sum() <= 0.5 * h2 * 3 + 6:
                            bx, by, bw, bh = s2[j][:4]
                            box = np.zeros_like(rest, dtype=bool)
                            box[max(0, by - 3):by + bh + 3, max(0, bx - 15):bx + bw + 15] = True
                            out[(c2 == j) | (box & (cc == i))] = 255
                continue
        if solid < 0.55 and contrast < 40:
            continue
        bar = (elong > 1.5 and 25 < w < 0.6 * max(door_w, door_h)
               and h < 55 and h < 0.4 * door_h and a < max(4000, 0.06 * door_w * door_h))
        knob = a < 400 and elong < 2.5 and max(w, h) < 25
        if bar or knob:
            out[cc == i] = 255
    if edge_pulls and not out.any():
        qm = fill(img.shape, [quad]) > 127
        for e in edge_pulls:
            out[e & qm] = 255
    if out.any():
        out = cv2.dilate(out, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    return out


GLASS_FRAMES = True       # 15.11 (יובל: "ארונות הקיר מימין למעלה לא נצבעו"): a glass door's frame is painted, the glass stays
GLASS_SOLID = True        # 15.11 (יובל 10:44): a glass door whose frame is not the kitchen's (aluminium flap) becomes a regular front in the chosen colour; "frame": false in the map keeps it as glass


def split_glass_frames(spec, img):
    """מנוע 1 (15.11, שמעיה s2 G1/G2 - ויטרינה עם מסגרת עץ): a glass door = a frame (painted in the chosen colour, like
    every existing front - יובל 14.11 10:20) around a pane (stays as photographed).  Inward from each side of a type
    "glass" front the photo is read at five places along the side: where the colour turns from the frame's to the
    pane's.  A straight line through those points (the map's quad may be skewed) is the pane's edge on that side.
    Split only when it is clearly a frame of the kitchen's own: all four edges found (6-25 % of the door), and the
    frame's colour is that of another front of the same group (wood vitrine in a wood unit) - an aluminium or a
    black-glass door stays as it is.  The map can force it: "frame": true / false on the glass front.
    The door becomes four strips (type front, _frame_of) and the pane (type glass, _pane)."""
    if not GLASS_FRAMES or img is None:
        return spec
    fronts = spec.get("fronts", []) or []
    gl = [f for f in fronts if f.get("type") == "glass" and f.get("sides") and not f.get("_pane")
          and f.get("frame") is not False]
    if not gl:
        return spec
    import copy
    lines = dict(spec.get("lines") or {})
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    H, W = img.shape[:2]

    def quad(f):
        t, r, b, l = (lines[k] for k in f["sides"])
        return np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)], np.float64)

    def P(q, u, v):
        return ((1 - u) * (1 - v)) * q[0] + (u * (1 - v)) * q[1] + (u * v) * q[2] + ((1 - u) * v) * q[3]

    def uv_of(side, s_, t):
        return (s_, t) if side == 0 else (1 - t, s_) if side == 1 else (s_, 1 - t) if side == 2 else (t, s_)

    def col(q, uv):
        pts = np.array([P(q, u, v) for u, v in uv])
        x = np.clip(np.round(pts[:, 0]).astype(int), 0, W - 1)
        y = np.clip(np.round(pts[:, 1]).astype(int), 0, H - 1)
        return lab[y, x]

    ts = np.linspace(0.005, 0.42, 84)
    SS = (0.2, 0.35, 0.5, 0.65, 0.8)

    def prof(q, side, s_):
        return np.array([np.median(col(q, [uv_of(side, s_ + ds, t) for ds in (-0.02, 0.0, 0.02)]), 0) for t in ts])

    # the colour of the other fronts of each group (inner 60 % of the quad) - what a frame "of the kitchen" looks like
    grp_cols = {}
    for g in fronts:
        if g.get("type", "front") != "front" or not g.get("sides"):
            continue
        try:
            qg = quad(g)
        except Exception:
            continue
        uv = [(u, v) for u in np.linspace(0.2, 0.8, 7) for v in np.linspace(0.2, 0.8, 7)]
        grp_cols.setdefault(str(g.get("group") or ""), []).append(np.median(col(qg, uv), 0))

    new_fronts, done, skipped = [], {}, {}
    gl_ids = {id(f) for f in gl}
    for f in fronts:
        if id(f) not in gl_ids:
            new_fronts.append(f)
            continue
        try:
            q = quad(f)
        except Exception:
            new_fronts.append(f)
            continue
        pr = {(sd, s_): prof(q, sd, s_) for sd in range(4) for s_ in SS}
        a0, a1 = int(np.searchsorted(ts, 0.03)), int(np.searchsorted(ts, 0.08))
        b0 = int(np.searchsorted(ts, 0.05))
        frame = np.median(np.concatenate([p[a0:a1] for p in pr.values()]), 0)
        edges, ok = {}, True
        for sd in range(4):
            pts = []
            for s_ in SS:
                p = pr[(sd, s_)]
                glass = np.median(p[40:], 0)
                if float(np.linalg.norm(glass - frame)) < 10:
                    continue
                is_g = np.linalg.norm(p - glass, axis=1) < np.linalg.norm(p - frame, axis=1)
                for i in range(b0, len(ts) - 8):            # 8 in a row (~3 %): a dark joint is not the pane
                    if is_g[i:i + 8].all():
                        if 0.06 <= ts[i] <= 0.25:
                            pts.append(P(q, *uv_of(sd, s_, float(ts[i]))))
                        break
            if len(pts) < 2:
                if DEBUG_SEAMS:
                    print("glass", f.get("id"), "side", sd, "points", len(pts))
                ok = False
                break
            pts = np.array(pts)
            # robust straight line through the points: drop the one furthest off, if it is off by > 4 px
            d_ = pts[-1] - pts[0]
            d_ = d_ / max(1e-6, np.linalg.norm(d_))
            nrm = np.array([-d_[1], d_[0]])
            off = (pts - pts.mean(0)) @ nrm
            if len(pts) > 3 and np.abs(off).max() > 4:
                pts = np.delete(pts, int(np.argmax(np.abs(off))), 0)
            c = pts.mean(0)
            v = np.linalg.svd(pts - c)[2][0]
            edges[sd] = [list(map(float, c - v * 1000)), list(map(float, c + v * 1000))]
        forced = f.get("frame") is True
        mine = min((float(np.linalg.norm(frame - c_)) for c_ in grp_cols.get(str(f.get("group") or ""), [])),
                   default=99.0)
        if not ok or (not forced and mine > 22):
            skipped[f["id"]] = "no clear frame" if not ok else f"frame colour not of the kitchen (dE {mine:.0f})"
            if GLASS_SOLID and not forced:              # 15.11 (יובל 10:36-10:44, מטבח-H): a glass door that is not a
                new_fronts.append(dict(f, type="front",  # vitrine of the kitchen's own (aluminium flap, black glass) =
                                       kind=f.get("kind") if f.get("kind") not in (None, "glass") else "door",
                                       _was_glass=True))  # a regular front in the chosen colour, like the wood corner
                done[f["id"]] = "solid"
            else:
                new_fronts.append(f)
            continue
        i = f["id"]
        nm = {k: f"{i}~g{k}" for k in "trbl"}
        for k, sd in zip("trbl", range(4)):
            lines[nm[k]] = edges[sd]
        T, R, B, L = f["sides"]
        base = {k: v for k, v in f.items() if k not in ("sides", "quad", "type", "id", "frame")}
        base.update(type="front", kind=f.get("kind") if f.get("kind") not in (None, "glass") else "door",
                    _frame_of=i, price=False)
        for suf, sides in (("ft", [T, R, nm["t"], L]), ("fb", [nm["b"], R, B, L]),
                           ("fl", [nm["t"], nm["l"], nm["b"], L]), ("fr", [nm["t"], R, nm["b"], nm["r"]])):
            new_fronts.append(dict(base, id=f"{i}_{suf}", sides=sides))
        new_fronts.append(dict(f, sides=[nm["t"], nm["r"], nm["b"], nm["l"]], _pane=True))
        done[i] = round(mine, 1)
    if not done:
        if skipped:
            spec = dict(spec, _glass_frames_skipped=skipped)
        return spec
    out = copy.copy(spec)
    out["lines"] = lines
    out["fronts"] = new_fronts
    out["_glass_frames"] = done
    if skipped:
        out["_glass_frames_skipped"] = skipped
    if any("quad" in f for f in fronts):
        for f in out["fronts"]:
            if f.get("sides") and ("quad" in f or f.get("_frame_of") or f.get("_pane")):
                try:
                    t, r, b, l = (lines[k] for k in f["sides"])
                    f["quad"] = np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)])
                except Exception:
                    pass
        _plinth_clamp(out)
    return out


def coverage_flags(img, spec, max_flags=3):
    """מנוע 1 (15.11, יובל: "צריך לשים לב שהוא לא מפספס דבר כזה"): places that look like a front the map missed.
    Next to every front (left / right, and above / below) a copy of its quad is laid; it is flagged when that place is
    not in the map (fronts, glass, appliances, occluders: < 15 %), has the front's colour (dE < 10), is an even panel,
    and carries a handle of its own (handle_mask) - the signature of a missed door or drawer, not of a wall.
    Returns [{"near": id, "where": "left|right|above|below", "quad": [[x, y] x4]}] - for the e-mail to Yuval only;
    the lead is never stopped."""
    H, W = img.shape[:2]
    fr = [f for f in spec.get("fronts", []) if f.get("quad") is not None]
    if not fr:
        return []
    cover = fill(img.shape, [np.asarray(f["quad"], np.float64) for f in fr]) > 127
    for p_ in spec.get("occluders") or []:
        try:
            cover |= fill(img.shape, [np.asarray(p_ if isinstance(p_, list) else p_.get("poly"), np.float64)]) > 127
        except Exception:
            pass
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    ext = {}                                                 # a group's vertical extent: below the base run = floor
    for f in fr:
        g = str(f.get("group") or "")
        ys = np.asarray(f["quad"], np.float64)[:, 1]
        e = ext.get(g, [1e9, -1e9])
        ext[g] = [min(e[0], ys.min()), max(e[1], ys.max())]
    out, seen = [], np.zeros((H, W), bool)
    for f in fr:
        if f.get("type", "front") != "front" or f.get("kind") == "panel" or f.get("virtual") or f.get("_frame_of"):
            continue
        q = np.asarray(f["quad"], np.float64)
        c = q.mean(0)
        inner = fill(img.shape, [c + (q - c) * 0.6]) > 127
        if inner.sum() < 200:
            continue
        col = np.median(lab[inner], 0)
        wv = 0.5 * ((q[1] - q[0]) + (q[2] - q[3]))
        hv = 0.5 * ((q[3] - q[0]) + (q[2] - q[1]))
        for where, d in (("right", wv), ("left", -wv), ("below", hv), ("above", -hv)):
            pq = q + d
            if pq[:, 0].min() < 0 or pq[:, 1].min() < 0 or pq[:, 0].max() >= W or pq[:, 1].max() >= H:
                continue
            e = ext.get(str(f.get("group") or ""))
            if e and (pq[:, 1].max() > e[1] + 6 or pq[:, 1].min() < e[0] - 6):
                continue
            m = fill(img.shape, [pq]) > 127
            a = int(m.sum())
            if a < 400 or (m & cover).sum() > 0.15 * a or (m & seen).sum() > 0.3 * a:
                continue
            pc = pq.mean(0)
            mi = fill(img.shape, [pc + (pq - pc) * 0.6]) > 127
            px = lab[mi]
            if px.size == 0 or float(np.linalg.norm(np.median(px, 0) - col)) >= 10 or float(px[:, 0].std()) > 12:
                continue
            if not handle_mask(img, pq, f.get("kind", "door")).any():
                continue
            out.append({"near": f.get("id"), "where": where, "quad": np.round(pq, 1).tolist()})
            seen |= m
            if len(out) >= max_flags:
                return out
    return out


APPLIANCE_PANELS = True  # 15.11 (יובל 21:07, ליד בדיקה): an integrated dishwasher / fridge panel = a front - painted in the
                         # chosen colour and style; the control strip above it (steel / black) stays as photographed


def split_appliance_panels(spec, img, max_dE=15.0, max_lstd=6.0, min_chroma=15.0):
    """15.11 (יובל: "פאנל של מדיח = חזית לכל דבר. מדיח אינטגרלי – מחליפים פאנל"): a type "appliance" that is not an
    oven / microwave / roller shutter and whose face is a cabinet panel becomes a front (type front, kind door).
    A panel = the middle of its face has the colour of the kitchen's fronts (dE <= max_dE to a front of its group,
    or of any group), or it is a plain even panel with a colour (L spread <= max_lstd, chroma >= min_chroma) - a
    steel / white / black appliance door stays as it is.  A control strip on top (rows that differ from the panel,
    3-35 % of the height) is cut off by a new line and stays an appliance (it keeps "ref" for the scale).
    The map can force it: "panel": true / false on the appliance.  The map's words stay in _was_appliance."""
    if not APPLIANCE_PANELS or img is None:
        return spec
    fronts = spec.get("fronts", []) or []

    def skip(f):
        u = str(f.get("id", "")).upper()
        return (f.get("type") != "appliance" or not f.get("sides") or len(f["sides"]) != 4
                or f.get("panel") is False or f.get("ref") == "oven" or u.startswith(("OV", "MW", "MC"))
                or (f.get("kind") == "panel" and f.get("panel") is not True     # kind panel = a roller shutter
                    and f.get("ref") != "dishwasher" and not u.startswith(("DW", "FR", "REF"))))
    cand = [f for f in fronts if not skip(f)]
    if not cand:
        return spec
    import copy
    lines = dict(spec.get("lines") or {})
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    H, W = img.shape[:2]

    def quad(f):
        t, r, b, l = (lines[k] for k in f["sides"])
        return np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)], np.float64)

    def P(q, u, v):
        return ((1 - u) * (1 - v)) * q[0] + (u * (1 - v)) * q[1] + (u * v) * q[2] + ((1 - u) * v) * q[3]

    def col(q, uv):
        pts = np.array([P(q, u, v) for u, v in uv])
        x = np.clip(np.round(pts[:, 0]).astype(int), 0, W - 1)
        y = np.clip(np.round(pts[:, 1]).astype(int), 0, H - 1)
        return lab[y, x]

    grp_cols = {}
    for g in fronts:
        if g.get("type", "front") != "front" or not g.get("sides"):
            continue
        try:
            qg = quad(g)
        except Exception:
            continue
        uv = [(u, v) for u in np.linspace(0.2, 0.8, 7) for v in np.linspace(0.2, 0.8, 7)]
        grp_cols.setdefault(str(g.get("group") or ""), []).append(np.median(col(qg, uv), 0))
    all_cols = [c for v in grp_cols.values() for c in v]
    us = np.linspace(0.15, 0.85, 15)
    done, skipped, new_fronts = {}, {}, []
    cid = {id(f) for f in cand}
    for f in fronts:
        if id(f) not in cid:
            new_fronts.append(f)
            continue
        try:
            q = quad(f)
        except Exception:
            new_fronts.append(f)
            continue
        ts = np.linspace(0.005, 0.995, 199)
        smp = [col(q, [(u, t) for u in us]) for t in ts]
        rows = np.array([np.median(s, 0) for s in smp])
        mid = (ts >= 0.45) & (ts <= 0.9)
        panel = np.median(rows[mid], 0)
        lstd = float(np.median([np.std(s[:, 0]) for s, m in zip(smp, mid) if m]))
        chroma = float(np.hypot(panel[1] - 128, panel[2] - 128))
        mine = min((float(np.linalg.norm(panel - c)) for c in grp_cols.get(str(f.get("group") or ""), [])),
                   default=99.0)
        mine = min([mine] + [float(np.linalg.norm(panel - c)) for c in all_cols])
        forced = f.get("panel") is True
        if not forced and re.search(r"free[- ]?standing|stand-?alone|stainless|steel|נירוסטה", " ".join(
                str(f.get(k, "")) for k in ("note", "notes", "label", "desc", "name"))):
            skipped[f["id"]] = "the map calls it a free-standing / steel appliance"
            new_fronts.append(f)
            continue
        # a free-standing appliance (white dishwasher between white cabinets) reaches lower than the cabinets next to
        # it - down to the floor; an integrated panel ends with the fronts at the plinth
        hgt = max(1.0, 0.5 * ((q[3][1] - q[0][1]) + (q[2][1] - q[1][1])))
        drop = []
        # 17.11: neighbours found by place, not by line name - the agent often draws the cabinet's edge and the
        # appliance's edge as two lines on the same x (C4 / DL), and the check never ran (no "quad" yet either):
        # a free-standing steel dishwasher was painted (יובל 17.11 12:08)
        wq = max(1.0, 0.5 * ((q[1][0] - q[0][0]) + (q[2][0] - q[3][0])))
        tol = max(12.0, 0.06 * wq)
        for k_mine, k_nb in ((3, 2), (2, 3)):            # my bottom-left vs their bottom-right, and the mirror
            k_top_mine, k_top_nb = (0, 1) if k_mine == 3 else (1, 0)
            best = None
            for g in fronts:
                if g is f or g.get("type", "front") != "front" or g.get("group") != f.get("group") \
                        or not g.get("sides") or len(g["sides"]) != 4:
                    continue
                try:
                    gq = np.asarray(g["quad"], float) if g.get("quad") is not None else quad(g)
                except Exception:
                    continue
                xe = 0.5 * (gq[k_nb][0] + gq[k_top_nb][0])
                xm = 0.5 * (q[k_mine][0] + q[k_top_mine][0])
                ov = min(q[k_mine][1], gq[k_nb][1]) - max(q[k_top_mine][1], gq[k_top_nb][1])
                if abs(xe - xm) <= tol and ov > 0.4 * hgt:
                    d_ = (q[k_mine][1] - gq[k_nb][1]) / hgt
                    best = d_ if best is None else min(best, d_)
            if best is not None:
                drop.append(best)
        if not forced and drop and max(drop) > 0.07:
            skipped[f["id"]] = f"free-standing (reaches {max(drop):.0%} below the fronts next to it)"
            new_fronts.append(f)
            continue
        if not (forced or mine <= max_dE or (lstd <= max_lstd and chroma >= min_chroma)):
            skipped[f["id"]] = f"not a panel (dE {mine:.0f}, L spread {lstd:.1f}, chroma {chroma:.0f})"
            new_fronts.append(f)
            continue
        dev = np.linalg.norm(rows - panel, axis=1)
        cut = 0.0
        far = dev > 40
        if far[0] or far[1]:                        # rows from the top that are not the panel (the control strip)
            i = 0
            while i < len(ts) and (far[i] or (i + 1 < len(ts) and far[i + 1])):
                i += 1
            if i < len(ts) and 0.03 <= ts[i] <= 0.35 and not far[i:i + 6].any():
                cut = float(ts[i])
        base = {k: v for k, v in f.items() if k not in ("sides", "quad", "type", "id", "ref", "ref_mm", "panel")}
        base.update(type="front", kind="door", _was_appliance=True, _kind_label="appliance")
        if cut:
            T, R, B, L = f["sides"]
            nm = f"{f['id']}~p"
            a, b = P(q, 0.0, cut), P(q, 1.0, cut)
            d_ = (b - a) / max(1e-6, np.linalg.norm(b - a))
            lines[nm] = [list(map(float, a - d_ * 40)), list(map(float, b + d_ * 40))]
            strip = {k: v for k, v in f.items() if k not in ("quad",)}
            strip.update(id=f"{f['id']}_strip", sides=[T, R, nm, L])
            new_fronts.append(dict(base, id=f["id"], sides=[nm, R, B, L], shadow_top=False))
            new_fronts.append(strip)
        else:
            new_fronts.append(dict(base, id=f["id"], sides=list(f["sides"])))
        done[f["id"]] = {"dE": round(mine, 1), "strip": round(cut, 3)}
    if not done:
        return dict(spec, _appliance_panels_skipped=skipped) if skipped else spec
    out = copy.copy(spec)
    out["lines"] = lines
    out["fronts"] = new_fronts
    out["_appliance_panels"] = done
    if skipped:
        out["_appliance_panels_skipped"] = skipped
    for f in out["fronts"]:
        if f.get("sides"):
            try:
                t, r, b, l = (lines[k] for k in f["sides"])
                f["quad"] = np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)])
            except Exception:
                pass
    _plinth_clamp(out)
    return out


def refine_seams(spec, img, max_px=14.0, min_share=0.5, min_move=1.5, max_dE=12.0):
    """מנוע 1 + מנוע 3 (סבב 5): the seams between two fronts onto the real gaps (_refine_pairs), then the horizontal
    lines of neighbouring units on one wall onto one line where the photo shows they are one (align_rows).
    15.11: first a glass door's frame becomes fronts (split_glass_frames)."""
    spec = split_appliance_panels(spec, img)
    spec = split_glass_frames(spec, img)
    if BOTTOM_SNAP:
        try:
            spec = low_bottoms(spec, img)
        except Exception as e:                                   # never lose a render for a line: as it was
            spec = dict(spec, _low_bottoms={"error": f"{type(e).__name__}: {e}"[:200]})
    out = _refine_pairs(spec, img, max_px, min_share, min_move, max_dE)
    if LINE_JUDGE:
        try:
            out = bottom_edges(out, img)
        except Exception as e:                                   # never lose a render for a line: as it was
            out = dict(out, _bottoms={"error": f"{type(e).__name__}: {e}"[:200]})
    if ROW_ALIGN:
        out = align_rows(out, img)
    if ROW_LINES:
        out = row_lines(out, img)
    if LINE_JUDGE:
        try:
            out = corner_lines(out, img)
        except Exception as e:                                   # never lose a render for a line: as it was
            out = dict(out, _cornerlines={"error": f"{type(e).__name__}: {e}"[:200]})
    return out


def _gswitch(name, default):
    """<agent>\\switches.json (as export_web._switch): a feature is turned on or off without touching the code"""
    import os
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "switches.json"), encoding="utf-8-sig") as fh:
            return bool(json.load(fh).get(name, default))
    except Exception:
        return default


LINE_JUDGE = _gswitch("LINE_JUDGE", False)   # 19.11: the drawer lines of two walls meet at the corner (corner_lines)
BOTTOM_SNAP = _gswitch("BOTTOM_SNAP", False)  # 20.11 (מנוע 5, יוסי 2168 תמונה 4): a bottom far below its neighbour's


def low_bottoms(spec, img, min_px=20.0, min_rel=0.05, band=0.35, min_area=150, max_dE=10.0):
    """20.11 (מנוע 5; ליד 2168 תמונה 4 - "הלבן גלש לרצפה בתחתית T4"): the map gave a tall door the frame's bottom
    (BOT) as its bottom line while the door next to it - same unit row, the shared seam between them - stops at the
    plinth line, 100+ px higher.  The strip of the quad under the neighbour's bottom line is floor, and was painted.
    For a front and a neighbour of its group that share a side line (by name): when the front's bottom meets the
    shared line more than max(min_px, min_rel x the neighbour's height) below the neighbour's bottom, the photo is
    read in that strip (the part of the front under the neighbour's bottom line, extended, within band x its width
    of the shared side): if its colour is not the front's (median dE > max_dE) the front gets the neighbour's bottom
    line.  A front whose face goes on under the line (a tall door beside a base unit) keeps its line.  Fronts only
    (not appliances); a change is listed in spec["_low_bottoms"]; no change = the same spec object back."""
    import copy
    lines = spec.get("lines") or {}
    fronts = spec.get("fronts") or []
    fr = [f for f in fronts if f.get("type", "front") == "front" and f.get("sides") and len(f["sides"]) == 4
          and all(k in lines for k in f["sides"])]
    if len(fr) < 2:
        return spec
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    H, W = img.shape[:2]

    def quad(sides):
        t, r, b, l = (lines[k] for k in sides)
        return np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)], np.float64)

    # only a bottom the map put on the photo's edge (it did not see the front's bottom) of a base / tall front - a
    # wall unit lower than its neighbour, a door with its own bottom line, are left as drawn (Elnatan's uppers)
    frame = set(spec.get("fixed_lines") or [])
    for k, ln in lines.items():
        try:
            if min(float(ln[0][1]), float(ln[1][1])) >= H - 4:
                frame.add(k)
        except Exception:
            pass
    done, new_sides = {}, {}
    for f in fr:
        T, R, B, L = f["sides"]
        if B not in frame or str(f.get("group") or "")[:1].upper() in ("U", "W"):
            continue
        try:
            q = quad(f["sides"])
        except Exception:
            continue
        for shared, side_ix in ((L, 3), (R, 1)):
            # the neighbours on that side (a stack of drawers too): only the LOWEST one counts - a drawer above it
            # ends higher by design; one of them on the front's own bottom line = nothing to fix
            nbs = []
            for g in fr:
                if g is f or str(g.get("group") or "") != str(f.get("group") or ""):
                    continue
                if shared != (g["sides"][1] if side_ix == 3 else g["sides"][3]):
                    continue
                try:
                    nbs.append((float(intersect(lines[shared], lines[g["sides"][2]])[1]), g))
                except Exception:
                    continue
            if not nbs or any(g["sides"][2] == B for _, g in nbs):
                continue
            for _, g in sorted(nbs, key=lambda t_: -t_[0])[:1]:
                gb = g["sides"][2]
                try:
                    yf = intersect(lines[shared], lines[B])
                    yg = intersect(lines[shared], lines[gb])
                    gt = intersect(lines[shared], lines[g["sides"][0]])
                except Exception:
                    continue
                hg = float(np.linalg.norm(yg - gt))
                drop = float(yf[1] - yg[1])
                if hg <= 0 or drop <= max(min_px, min_rel * hg):
                    continue
                # the new quad must stay a front: its new bottom well under its top on both sides
                try:
                    q2 = quad([T, R, gb, L])
                except Exception:
                    continue
                if min(q2[3][1] - q2[0][1], q2[2][1] - q2[1][1]) < 0.3 * max(1.0, min(q[3][1] - q[0][1], q[2][1] - q[1][1])):
                    continue
                # the strip: inside the front, under the neighbour's bottom line (extended), near the shared side
                yy, xx = np.mgrid[0:H, 0:W]
                poly = np.zeros((H, W), np.uint8)
                cv2.fillPoly(poly, [np.round(np.clip(q, -4 * max(H, W), 4 * max(H, W))).astype(np.int32)], 1)
                p0, p1 = np.asarray(lines[gb][0], float), np.asarray(lines[gb][1], float)
                d_ = p1 - p0
                nrm = np.array([-d_[1], d_[0]]) / max(1e-6, np.linalg.norm(d_))
                if nrm[1] < 0:
                    nrm = -nrm                                     # points down (into the floor)
                below = ((xx - p0[0]) * nrm[0] + (yy - p0[1]) * nrm[1]) > 3.0
                s0, s1 = np.asarray(lines[shared][0], float), np.asarray(lines[shared][1], float)
                ds = s1 - s0
                ns = np.array([-ds[1], ds[0]]) / max(1e-6, np.linalg.norm(ds))
                wf = max(1.0, 0.5 * ((q[1][0] - q[0][0]) + (q[2][0] - q[3][0])))
                dist = np.abs((xx - s0[0]) * ns[0] + (yy - s0[1]) * ns[1])
                near = (dist > 3.0) & (dist < band * wf)
                strip = (poly > 0) & below & near
                strip = cv2.erode(strip.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
                if int(strip.sum()) < min_area:
                    continue
                face = (poly > 0) & ~below & near
                face = cv2.erode(face.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
                if int(face.sum()) < min_area:
                    continue
                dE = float(np.linalg.norm(np.median(lab[strip], 0) - np.median(lab[face], 0)))
                if dE <= max_dE:
                    continue
                # ... and it must look like what is under the neighbour (floor / plinth): the same band, under the
                # neighbour's bottom line, outside both fronts - a cabinet that is really taller (a dark rail, a tall
                # door beside a shorter one) does not look like that
                try:
                    gq = quad(g["sides"])
                except Exception:
                    continue
                gpoly = np.zeros((H, W), np.uint8)
                cv2.fillPoly(gpoly, [np.round(np.clip(gq, -4 * max(H, W), 4 * max(H, W))).astype(np.int32)], 1)
                wg = max(1.0, 0.5 * ((gq[1][0] - gq[0][0]) + (gq[2][0] - gq[3][0])))
                under = below & (poly == 0) & (gpoly == 0) & (dist > 3.0) & (dist < band * wg) & \
                    (((xx - p0[0]) * nrm[0] + (yy - p0[1]) * nrm[1]) < 3.0 + 0.6 * max(1.0, drop))
                under = cv2.erode(under.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
                if int(under.sum()) < min_area:
                    continue
                dU = float(np.linalg.norm(np.median(lab[strip], 0) - np.median(lab[under], 0)))
                if dU > max_dE:
                    continue
                new_sides[f["id"]] = [T, R, gb, L]
                done[f["id"]] = {"from": B, "to": gb, "next_to": g.get("id"), "drop_px": round(drop, 1),
                                 "dE": round(dE, 1), "dE_under": round(dU, 1),
                                 "strip_px": int(strip.sum())}
                break
            if f["id"] in done:
                break
    if not done:
        return spec
    out = copy.copy(spec)
    out["fronts"] = []
    for f in fronts:
        if f.get("id") in new_sides:
            f = dict(f, sides=new_sides[f["id"]])
            try:
                f["quad"] = quad(f["sides"])
            except Exception:
                pass
        out["fronts"].append(f)
    out["_low_bottoms"] = done
    return out


def bottom_edges(spec, img, reach_px=16.0, min_move=3.0, min_share=0.6, max_mad=2.0, max_deg=1.5):
    """19.11 (יובל, המטבח הכחול: "גם שופט לקו התחתון" - the drawers under the oven looked taller than their neighbours
    and their bottom line was soft).  The bottom line of a base / tall door or drawer with no front under it must sit
    on the real bottom edge of the front in the photo.  Across the line, at many places along every front that stands
    on it, the photo is read from inside the front downwards: the real edge = where the colour leaves the face colour
    and does not come back (a bevel inside a door comes back - not an edge).  When most places agree (min_share,
    spread <= max_mad px), the line goes there - up to reach_px (scaled to a 2000 px photo), turning at most max_deg.
    A fixed line stays.  spec["_bottoms"] = {line: [px at its two ends]}."""
    import copy
    lines = spec.get("lines") or {}
    allf = spec.get("fronts", [])
    fr = [f for f in allf if f.get("type", "front") == "front" and not f.get("virtual") and f.get("sides")
          and len(f["sides"]) == 4 and all(s_ in lines for s_ in f["sides"]) and f.get("kind") in ("door", "drawer")
          and f.get("facing") != "side"
          and str(f.get("_group_label") or f.get("group") or "")[:1].upper() in ("B", "T")]
    if img is None or not fr:
        return spec
    k = max(max(img.shape[:2]) / 2000.0, 0.5)
    R = max(reach_px * k, 8.0)
    fixed = set(spec.get("fixed_lines") or [])
    tops = {f["sides"][0] for f in allf if f.get("sides") and len(f["sides"]) == 4}
    lab = cv2.cvtColor(cv2.GaussianBlur(img, (0, 0), 0.6), cv2.COLOR_BGR2LAB).astype(np.float32)
    lab[:, :, 0] *= 100.0 / 255.0
    lab[:, :, 1:] -= 128.0
    H, W = lab.shape[:2]
    by = {}
    for f in fr:
        m = f["sides"][2]
        if m in fixed or m in tops or "~" in m:
            continue
        by.setdefault(m, []).append(f)
    new, rep = {}, {}
    for m, fs in by.items():
        (x0, y0), (x1, y1) = lines[m]
        if abs(x1 - x0) < 1e-6 or abs(np.degrees(np.arctan2(y1 - y0, x1 - x0))) > 30:
            continue
        sl = (y1 - y0) / (x1 - x0)
        pts = []
        tried = 0
        for f in fs:
            try:
                t_, r_, b_, l_ = (lines[s_] for s_ in f["sides"])
                q = np.array([intersect(t_, l_), intersect(t_, r_), intersect(r_, b_), intersect(b_, l_)], np.float64)
            except Exception:
                continue
            hl, hr = q[3, 1] - q[0, 1], q[2, 1] - q[1, 1]
            if min(hl, hr) < 3 * R or q[2, 0] - q[3, 0] < 12:
                continue
            for t in np.linspace(0.1, 0.9, 16):
                xb = q[3, 0] + t * (q[2, 0] - q[3, 0])
                yb = q[3, 1] + t * (q[2, 1] - q[3, 1])
                xt = q[0, 0] + t * (q[1, 0] - q[0, 0])
                yt = q[0, 1] + t * (q[1, 1] - q[0, 1])
                hh = yb - yt
                tried += 1
                xi = int(round(xb))
                if not (1 <= xi < W - 1) or yb + R + 2 >= H or yb - R < 1:
                    continue
                # the face colour of this column: between 45% and 20% of the height above the bottom line
                ya, yz = int(round(yb - 0.45 * hh)), int(round(yb - max(0.2 * hh, R + 2)))
                if yz - ya < 4:
                    continue
                dxc = (xt - xb) / max(hh, 1e-6)                    # the column leans with the front's side
                ys = np.arange(ya, yz)
                face = lab[ys, np.clip(np.round(xb + (yb - ys) * dxc).astype(int), 0, W - 1)]
                fc = np.median(face, axis=0)
                nz = float(np.percentile(np.linalg.norm(face - fc, axis=1), 90))
                thr = max(7.0, 3.0 * nz)
                yy = np.arange(int(round(yb - R)), int(round(yb + R)) + 1)
                prof = np.linalg.norm(lab[yy, np.clip(np.round(xb + (yb - yy) * dxc).astype(int), 0, W - 1)] - fc, axis=1)
                off = prof > thr
                if off[0] or not off.any():                      # no face above, or the face goes on: nothing to read
                    continue
                i = int(np.argmax(off))
                rest = off[i:i + max(4, int(round(3 * k)))]
                if rest.mean() < 0.75:                           # the colour comes back: a bevel / a mark, not the edge
                    continue
                g_ = np.diff(prof[max(i - 3, 0):i + 3])            # the edge itself: the steepest step around there
                ie = max(i - 3, 0) + int(np.argmax(g_))
                pts.append((xb, float(yy[ie]) + 0.5, yb))
        if tried == 0 or len(pts) < max(6, min_share * tried):
            continue
        P = np.array(pts)
        d = P[:, 1] - P[:, 2]
        med = float(np.median(d))
        if float(np.median(np.abs(d - med))) > max_mad:
            continue
        okp = np.abs(d - med) <= max(2.0 * max_mad, 3.0)
        if np.ptp(P[okp, 0]) > 6 * R and okp.sum() >= 8:         # a long line: its slope from the photo too
            c1, c0 = np.polyfit(P[okp, 0], P[okp, 1], 1)
            if abs(np.degrees(np.arctan(c1)) - np.degrees(np.arctan(sl))) > max_deg:
                c1, c0 = sl, float(np.median(P[okp, 1] - sl * P[okp, 0]))
        else:
            c1, c0 = sl, float(np.median(P[okp, 1] - sl * P[okp, 0]))
        n0, n1 = c0 + c1 * x0, c0 + c1 * x1
        xs_ = np.array([P[:, 0].min(), P[:, 0].max()])
        mv = (c0 + c1 * xs_) - (y0 + sl * (xs_ - x0))            # the move where the fronts are
        if np.max(np.abs(mv)) < min_move or np.max(np.abs(mv)) > R:
            continue
        new[m] = [[float(x0), round(float(n0), 2)], [float(x1), round(float(n1), 2)]]
        rep[m] = [round(float(mv[0]), 1), round(float(mv[1]), 1)]
    if not new:
        return spec
    out = copy.copy(spec)
    out["lines"] = dict(lines, **new)
    out["fronts"] = [dict(f) for f in allf]
    out["_bottoms"] = rep
    if any("quad" in f for f in out["fronts"]):
        for f in out["fronts"]:
            if "quad" in f and f.get("sides") and all(s_ in out["lines"] for s_ in f["sides"]):
                t_, r_, b_, l_ = (out["lines"][kk] for kk in f["sides"])
                f["quad"] = np.array([intersect(t_, l_), intersect(t_, r_), intersect(r_, b_), intersect(b_, l_)])
        _plinth_clamp(out)
    return out


def _edge_strength(L, p0, p1, r=2.5, n=28):
    """how much of a line the photo shows along p0-p1 (the middle 70%): the mean |L above - L on| + |L below - L on|"""
    p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
    d = p1 - p0
    ln = float(np.hypot(*d))
    if ln < 4:
        return 0.0
    nrm = np.array([-d[1], d[0]]) / ln
    t = np.linspace(0.15, 0.85, n)[:, None]
    c = p0 + t * d
    H, W = L.shape[:2]

    def smp(pts):
        x = np.clip(np.round(pts[:, 0]).astype(int), 0, W - 1)
        y = np.clip(np.round(pts[:, 1]).astype(int), 0, H - 1)
        return L[y, x]
    on, up, dn = smp(c), smp(c - r * nrm), smp(c + r * nrm)
    return float(np.mean(np.abs(up - on) + np.abs(dn - on)))


def corner_lines(spec, img, near_px=14.0, step_px=18.0, big_share=0.0, lead_share=0.0, narrow=0.6, turn_deg=2.5,
                 keep=0.7, see_px=4.0, side_walls=False):
    """19.11 (יובל: "שופט של מגירות על קווים ישרים, שגם לפינה הוא יתייחס").  row_lines joins the lines of units that share
    a side on one wall.  Here: two STACKS (fronts one above the other between the same two sides) whose sides meet
    without being the same line - the corner of two walls, or two units with a seam the map drew twice.  In the real
    kitchen the top, every drawer gap and the bottom of the two stacks meet at the same height there.
    * the same number and kinds of fronts in both stacks (3 drawers | 3 drawers): the lines are matched by their order
      - a gap may be off by up to big_share of the smaller front (the mapper's error on a wall seen from the side);
      otherwise a line joins the nearest line of the other stack within step_px (scaled to a 2000 px photo).
    * a stack much narrower in the photo (a wall seen from the side, < narrow of the other) follows the wide one;
      two stacks of a similar width meet half way.  A line that other fronts use too (the long top of a run) or a
      fixed line does not move - the other one comes to it.
    * the narrow stack's inner lines are drawn through the meeting point towards the vanishing point of its own top
      and bottom (straight lines of one wall meet in one point); other lines turn about their far end.
    * a move larger than see_px needs the photo: the new line must show at least keep x the edge of the old one.
    spec["_cornerlines"] = [{"stacks", "line", "px", "edge"}]."""
    import copy
    lines = spec.get("lines") or {}
    allf = spec.get("fronts", [])
    fr = [f for f in allf if f.get("type", "front") == "front" and not f.get("virtual") and f.get("sides")
          and len(f["sides"]) == 4 and all(s in lines for s in f["sides"]) and f.get("kind") in ("door", "drawer")]
    if img is None or len(fr) < 2:
        return spec
    k = max(max(img.shape[:2]) / 2000.0, 0.5)
    step = step_px * k
    fixed = set(spec.get("fixed_lines") or [])
    used = {}
    for f in allf:
        for s_ in (f.get("sides") or []):
            used.setdefault(s_, set()).add(f.get("id"))

    def X(a, b, L_=None):
        return np.asarray(intersect((L_ or lines)[a], (L_ or lines)[b]), np.float64)

    def grp(f):
        return str(f.get("_group_label") or f.get("group") or "")[:1].upper()
    cols = {}
    for f in fr:
        cols.setdefault((f["sides"][3], f["sides"][1]), []).append(f)
    stacks = []
    for (l_, r_), fs in cols.items():
        try:
            fs.sort(key=lambda f: float(X(f["sides"][0], l_)[1]))
        except Exception:
            continue
        chain = [fs[0]]
        for f in fs[1:] + [None]:
            if f is not None and f["sides"][0] == chain[-1]["sides"][2]:
                chain.append(f)
                continue
            hl = [chain[0]["sides"][0]] + [c["sides"][2] for c in chain]
            try:
                pl = np.array([X(h, l_) for h in hl])
                pr = np.array([X(h, r_) for h in hl])
            except Exception:
                pl = None
            if pl is not None and np.all(np.diff(pl[:, 1]) > 1) and np.all(np.diff(pr[:, 1]) > 1):
                ang = float(np.median(np.degrees(np.arctan2(pr[:, 1] - pl[:, 1], pr[:, 0] - pl[:, 0]))))
                stacks.append(dict(l=l_, r=r_, fs=chain, hl=hl, pl=pl, pr=pr, ang=ang, g=grp(chain[0]),
                                   w=float(np.mean(pr[:, 0] - pl[:, 0])), ids={c.get("id") for c in chain},
                                   kinds=[c.get("kind") for c in chain]))
            chain = [f] if f is not None else []
    if len(stacks) < 2:
        return spec
    L = cv2.cvtColor(cv2.GaussianBlur(img, (0, 0), 0.8), cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32) * (100.0 / 255.0)
    new, rep = {}, []
    for A in stacks:
        for B in stacks:
            if A is B or A["r"] == B["l"] or A["g"] != B["g"] or A["w"] < 3 or B["w"] < 3:
                continue
            PA, PB = A["pr"], B["pl"]
            if abs(float(PA[:, 0].mean() - PB[:, 0].mean())) > near_px * k:
                continue
            ov = min(PA[-1, 1], PB[-1, 1]) - max(PA[0, 1], PB[0, 1])
            if ov < 0.6 * min(PA[-1, 1] - PA[0, 1], PB[-1, 1] - PB[0, 1]):
                continue
            corner = abs(A["ang"] - B["ang"]) > turn_deg
            nA, nB = len(A["hl"]), len(B["hl"])
            HA, HB = PA[-1, 1] - PA[0, 1], PB[-1, 1] - PB[0, 1]
            pairs = []
            wide = max(A["w"], B["w"])
            follow = None if min(A["w"], B["w"]) >= narrow * wide else ("A" if A["w"] < B["w"] else "B")
            if follow and corner and not side_walls:              # a wall seen from the side (a stack a few px
                continue                                         # wide): its lines cannot be read well enough
            if nA == nB and A["kinds"] == B["kinds"] and abs(HA - HB) <= 0.2 * max(HA, HB):
                for i in range(nA):
                    tol = step
                    if 0 < i < nA - 1:
                        hs = [PA[i + 1, 1] - PA[i, 1], PA[i, 1] - PA[i - 1, 1]]
                        ht = [PB[i + 1, 1] - PB[i, 1], PB[i, 1] - PB[i - 1, 1]]
                        if follow:                               # the narrow stack follows: the wide one's fronts
                            tol = max(step, lead_share * min(ht if follow == "A" else hs))   # give the measure
                        else:
                            tol = max(step, big_share * min(hs + ht))
                    if abs(PA[i, 1] - PB[i, 1]) <= tol:
                        pairs.append((i, i))
            else:
                took = set()
                for i in range(nA):
                    j = int(np.argmin(np.abs(PB[:, 1] - PA[i, 1])))
                    if abs(PB[j, 1] - PA[i, 1]) <= step and j not in took:
                        took.add(j)
                        pairs.append((i, j))
            todo = []
            for i, j in pairs:
                a, b = A["hl"][i], B["hl"][j]
                ya, yb = float(PA[i, 1]), float(PB[j, 1])
                if a == b or abs(ya - yb) < 0.75:
                    continue
                stay_a = a in fixed or bool(used.get(a, set()) - A["ids"]) or a in new
                stay_b = b in fixed or bool(used.get(b, set()) - B["ids"]) or b in new
                if stay_a and stay_b:
                    continue
                if stay_a or (follow == "B" and not stay_b):
                    yt = ya
                elif stay_b or follow == "A":
                    yt = yb
                else:
                    yt = 0.5 * (ya + yb)
                if not stay_a and abs(yt - ya) >= 0.5:
                    todo.append((A, "A", i, a, yt, PA[i], A["l"]))
                if not stay_b and abs(yt - yb) >= 0.5:
                    todo.append((B, "B", j, b, yt, PB[j], B["r"]))
            todo.sort(key=lambda t: 0 if t[2] in (0, len(t[0]["hl"]) - 1) else 1)      # top and bottom first
            for S, nm, i, m, yt, P, far in todo:
                (x0, y0), (x1, y1) = lines[m]
                inner = 0 < i < len(S["hl"]) - 1
                Lc = dict(lines, **new)
                d = None
                if inner and corner and follow == nm:               # towards the vanishing point of its own wall
                    try:
                        vp = X(S["hl"][0], S["hl"][-1], Lc)
                        if np.all(np.isfinite(vp)) and np.hypot(*(vp - P)) > 4 * S["w"]:
                            d = vp - np.array([P[0], yt])
                    except Exception:
                        d = None
                    if d is None:                                # parallel top and bottom: their direction
                        (tx0, ty0), (tx1, ty1) = Lc[S["hl"][0]]
                        d = np.array([tx1 - tx0, ty1 - ty0], np.float64)
                else:
                    try:
                        pv = X(m, far)
                    except Exception:
                        continue
                    d = np.array([P[0], yt]) - pv
                if abs(d[0]) < 1e-6:
                    continue
                sl = d[1] / d[0]
                n0, n1 = yt + sl * (x0 - P[0]), yt + sl * (x1 - P[0])
                cand = [[float(x0), round(float(n0), 2)], [float(x1), round(float(n1), 2)]]
                far_old, far_new = X(m, far), np.asarray(intersect(cand, lines[far]), np.float64)
                e_old = _edge_strength(L, far_old, P)
                e_new = _edge_strength(L, far_new, (P[0], yt))
                mv = max(abs(yt - P[1]), abs(far_new[1] - far_old[1]))
                if mv > see_px * k and e_new < keep * e_old:
                    rep.append({"line": m, "px": round(float(mv), 1), "edge": [round(e_old, 2), round(e_new, 2)],
                                "kept": True})
                    continue
                new[m] = cand
                rep.append({"stacks": [sorted(A["ids"], key=str)[0], sorted(B["ids"], key=str)[0]], "line": m,
                            "px": round(float(yt - P[1]), 1), "edge": [round(e_old, 2), round(e_new, 2)]})
    if not new:
        return dict(spec, _cornerlines=rep) if rep else spec
    out = copy.copy(spec)
    out["lines"] = dict(lines, **new)
    out["fronts"] = [dict(f) for f in allf]
    out["_cornerlines"] = rep
    if any("quad" in f for f in out["fronts"]):
        for f in out["fronts"]:
            if "quad" in f and f.get("sides") and all(s_ in out["lines"] for s_ in f["sides"]):
                t_, r_, b_, l_ = (out["lines"][kk] for kk in f["sides"])
                f["quad"] = np.array([intersect(t_, l_), intersect(t_, r_), intersect(r_, b_), intersect(b_, l_)])
        _plinth_clamp(out)
    return out


ROW_LINES = True        # 15.11 (יובל: "כלל ברזל"): tops, drawer gaps and bottoms of a run of units = one straight line


def row_lines(spec, img=None, step_px=18.0, max_deg=3.0):
    """15.11 (ליד 12:15, "כלל ברזל"): units standing side by side on one wall (same group, the right side of one =
    the left side of the next) have their top, every drawer gap and their bottom on ONE straight line in the real
    kitchen (a straight line stays straight in perspective).  align_rows moves them only where the photo's gap proves
    it; here the map's own lines are joined: lines that meet at a shared side within step_px (scaled to a 2000 px
    photo) and run the same way (max_deg) become one family, and every member is put on the family's least-squares
    line (fitted through the members' end points; members keep their own x range).  A step larger than step_px is a
    real step in the kitchen (different units) and stays.  Each line is re-drawn through its joints (left and right),
    so a run that bends a little with the lens stays continuous at every joint.  fixed_lines join only within 12 px; only doors and drawers (a filler or panel may really end lower).  spec["_rowlines"] = {line: [px moved at the two ends]}."""
    import copy
    lines = spec.get("lines") or {}
    allf = spec.get("fronts", [])
    fronts = [f for f in allf if f.get("type", "front") == "front" and not f.get("virtual") and f.get("sides")
              and len(f["sides"]) == 4 and all(s in lines for s in f["sides"]) and f.get("kind") in ("door", "drawer")]
    if not lines or len(fronts) < 2:
        return spec
    if img is not None:
        sc = max(img.shape[:2]) / 2000.0
    else:
        sc = max(max(abs(v) for p in ln for v in p) for ln in lines.values()) / 2000.0
    k = max(sc, 0.5)
    step = step_px * k
    fixed = set(spec.get("fixed_lines") or [])

    def yat(ln, x):
        (x0, y0), (x1, y1) = ln
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if abs(x1 - x0) > 1e-6 else None

    def horiz(nm):
        (x0, y0), (x1, y1) = lines[nm]
        return abs(x1 - x0) > 1e-6 and abs(np.degrees(np.arctan2(y1 - y0, x1 - x0))) < 30

    def ang(nm):
        (x0, y0), (x1, y1) = lines[nm]
        return np.degrees(np.arctan2(y1 - y0, x1 - x0))

    def grp(f):
        return str(f.get("_group_label") or f.get("group") or "")[:1].upper()
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    byright = {}
    for f in fronts:
        byright.setdefault(f["sides"][1], []).append(f)
    junc = {}                                                    # line -> {x of a joint: target y}
    pairs, steps = [], []
    for f in fronts:
        for g in byright.get(f["sides"][3], []):                 # g stands left of f, sharing f's left side
            if g is f or grp(g) != grp(f):
                continue
            vx = lines[f["sides"][3]]
            for si in (0, 2):
                a, b = g["sides"][si], f["sides"][si]
                if a == b or "~" in a or "~" in b or not horiz(a) or not horiz(b):
                    continue
                lim = step if (a not in fixed and b not in fixed) else min(step, 12.0 * k)   # a fixed line (the
                # mapper's outer edge, often the plinth edge) joins too - the 12:15 bottoms were all fixed
                try:
                    pa = np.asarray(intersect(lines[a], vx), float)
                    pb = np.asarray(intersect(lines[b], vx), float)
                except Exception:
                    continue
                if abs(ang(a) - ang(b)) > max_deg:
                    continue
                if abs(pa[1] - pb[1]) > lim:                     # a real step in the kitchen - stays; but a step only a
                    if abs(pa[1] - pb[1]) <= 2.5 * step:         # little larger than a join is worth a look (e-mail)
                        steps.append({"near": f"{g.get('id')}|{f.get('id')}", "lines": [a, b],
                                      "px": round(float(abs(pa[1] - pb[1])), 1)})
                    continue
                pairs.append((a, b, pa, pb))
    for a, b, pa, pb in pairs:                                   # the joint: both lines meet at the same point
        x = 0.5 * (pa[0] + pb[0])
        y = 0.5 * (pa[1] + pb[1])
        junc.setdefault(a, {})[round(x, 1)] = y
        junc.setdefault(b, {})[round(x, 1)] = y
    new_lines, moved = {}, {}
    if LINE_JUDGE:                                               # 19.11 (יובל: "שופט של מגירות על קווים ישרים")
        try:
            fam = _line_families(spec, lines, fronts, pairs, fixed, step, max_deg, grp, horiz, ang)
        except Exception:
            fam = {}
        for m, ln in fam.items():
            (x0, y0), (x1, y1) = lines[m]
            new_lines[m] = ln
            moved[m] = [round(float(ln[0][1] - y0), 1), round(float(ln[1][1] - y1), 1)]
    for m, js in junc.items():
        if m in new_lines:
            continue
        (x0, y0), (x1, y1) = lines[m]
        if x1 < x0:
            (x0, y0), (x1, y1) = (x1, y1), (x0, y0)
        xm = 0.5 * (x0 + x1)
        left = [(x, y) for x, y in js.items() if x <= xm]
        right = [(x, y) for x, y in js.items() if x > xm]
        pl = min(left, key=lambda p: p[0]) if left else (x0, y0)
        pr = max(right, key=lambda p: p[0]) if right else (x1, y1)
        if abs(pr[0] - pl[0]) < 1e-3:
            continue
        sl = (pr[1] - pl[1]) / (pr[0] - pl[0])
        n0, n1 = pl[1] + sl * (x0 - pl[0]), pl[1] + sl * (x1 - pl[0])
        if abs(np.degrees(np.arctan(sl)) - np.degrees(np.arctan2(y1 - y0, x1 - x0))) > max_deg or \
                max(abs(n0 - y0), abs(n1 - y1)) > step:
            continue
        if max(abs(n0 - y0), abs(n1 - y1)) < 0.25:
            continue
        new_lines[m] = [[float(x0), round(float(n0), 2)], [float(x1), round(float(n1), 2)]]
        moved[m] = [round(float(n0 - y0), 1), round(float(n1 - y1), 1)]
    if not new_lines:
        if steps:
            spec = dict(spec, _rowsteps=steps)
        return spec
    out = copy.copy(spec)
    out["lines"] = dict(lines, **new_lines)
    out["fronts"] = [dict(f) for f in allf]
    out["_rowlines"] = moved
    if steps:
        out["_rowsteps"] = steps
    if any("quad" in f for f in out["fronts"]):
        for f in out["fronts"]:
            if "quad" in f and f.get("sides"):
                t_, r_, b_, l_ = (out["lines"][kk] for kk in f["sides"])
                f["quad"] = np.array([intersect(t_, l_), intersect(t_, r_), intersect(r_, b_), intersect(b_, l_)])
        _plinth_clamp(out)
    return out


def _line_families(spec, lines, fronts, pairs, fixed, step, max_deg, grp, horiz, ang, fit_share=0.5):
    """19.11 (יובל, המטבח של שיר: "המגירות לא באותו קו"): row_lines joins the lines of two units where they meet, but
    every unit keeps its own slope - a run of five units gets a zigzag.  In the kitchen the drawer gap of a run is
    ONE straight line, and a straight line stays straight in the photo.  A family = lines joined at a shared side
    (pairs), and lines of the same wall on the two sides of ONE element between them (a dishwasher, a filler) whose
    continuations meet within step.  When one straight line (least squares through the ends of all the members,
    where their fronts stand) passes within fit_share x step of every end, all the members go onto it; a family that
    bends more (the lens), or would move a fixed line more than a little, keeps what row_lines does.  -> {line: new line}."""
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b, pa, pb in pairs:
        parent[find(a)] = find(b)
    span = {}                                                    # line -> [x min, x max] where its fronts stand
    for f in fronts:
        for si in (0, 2):
            m = f["sides"][si]
            try:
                xs = [float(intersect(lines[m], lines[f["sides"][j]])[0]) for j in (3, 1)]
            except Exception:
                continue
            s_ = span.setdefault(m, [min(xs), max(xs)])
            s_[0], s_[1] = min(s_[0], *xs), max(s_[1], *xs)

    def yat(m, x):
        (x0, y0), (x1, y1) = lines[m]
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    els = [e for e in spec.get("fronts", []) if e.get("sides") and len(e["sides"]) == 4 and not e.get("virtual")]
    byleft = {}
    for e in els:
        byleft.setdefault(e["sides"][3], []).append(e)
    byl_f = {}
    for f in fronts:
        byl_f.setdefault(f["sides"][3], []).append(f)
    for g in fronts:                                             # g | one element | f
        for e in byleft.get(g["sides"][1], []):
            if e is g or e.get("sides")[1] == g["sides"][1]:
                continue
            for f in byl_f.get(e["sides"][1], []):
                if f is g or grp(f) != grp(g):
                    continue
                for si in (0, 2):
                    a, b = g["sides"][si], f["sides"][si]
                    if a == b or "~" in a or "~" in b or a not in span or b not in span:
                        continue
                    if not horiz(a) or not horiz(b) or abs(ang(a) - ang(b)) > max_deg:
                        continue
                    xa, xb = span[a][1], span[b][0]
                    if xb <= xa or abs(yat(a, xb) - yat(b, xb)) > step or abs(yat(a, xa) - yat(b, xa)) > step:
                        continue
                    parent[find(a)] = find(b)
    fams = {}
    for m in list(parent):
        fams.setdefault(find(m), []).append(m)
    out = {}
    for ms in fams.values():
        ms = [m for m in ms if m in span and horiz(m)]
        if len(ms) < 2:
            continue
        P = np.array([(x, yat(m, x)) for m in ms for x in span[m]], np.float64)
        if np.ptp(P[:, 0]) < 8 * step:
            continue
        c1, c0 = np.polyfit(P[:, 0], P[:, 1], 1)
        if np.max(np.abs(c0 + c1 * P[:, 0] - P[:, 1])) > fit_share * step:
            continue
        if any(abs(np.degrees(np.arctan(c1)) - ang(m)) > max_deg for m in ms):
            continue
        if any(max(abs(c0 + c1 * x - yat(m, x)) for x in span[m]) > min(fit_share * step, 6.0 * step / 18.0 * 2) for m in ms if m in fixed):
            continue                                             # a fixed line (the mapper's sure edge) hardly moves
        for m in ms:
            (x0, y0), (x1, y1) = lines[m]
            n0, n1 = c0 + c1 * x0, c0 + c1 * x1
            if max(abs(n0 - y0), abs(n1 - y1)) < 0.25:
                continue
            out[m] = [[float(x0), round(float(n0), 2)], [float(x1), round(float(n1), 2)]]
    return out


def _uniform_filter1d(p, size):
    """numpy = scipy.ndimage.uniform_filter1d(p, size) (mode "reflect") - no scipy on Yuval's machine (14.11 22:58)"""
    p = np.asarray(p, np.float64)
    l = size // 2
    q = np.pad(p, (l, size - 1 - l), mode="symmetric")
    c = np.concatenate([[0.0], np.cumsum(q)])
    return (c[size:] - c[:-size]) / size


def align_rows(spec, img, link_px=12.0, win_px=8.0, tol_px=1.5, max_move=7.0, min_move=0.75, max_deg=2.5):
    """מנוע 3 (סבב 5, 14.11 - יובל: "שהקווים יהיו זהים", מטבח-H): units of drawers standing side by side on one wall
    (same group; the right side of one = the left side of the next) have their tops, drawer gaps and bottoms on one
    line in the real kitchen - but the map's lines are drawn per unit by hand and miss each other by 2-4 px, so one
    unit looks lower than the next.  Lines are linked across a shared side when they meet within link_px (scaled) and
    run the same way (max_deg).  For every family the photo is sampled along each member (the dark gap: valley of L
    within +-win_px of the map line); when every member's gap lies within tol_px of one common straight line, all
    members move onto it (a seam: onto the gap; an outer edge: the family's own median offset from the gap, so the
    mapper's convention for tops / bottoms stays).  A real step in the photo (> tol_px) is left as it is - the
    photo is the truth.  Conservative: fixed_lines are not touched (a family with one is skipped), a member with too
    few samples or a move > max_move skips the family.  spec["_rows"] = {line: [px moved at the two ends]}."""
    import copy
    lines = spec.get("lines") or {}
    allf = spec.get("fronts", [])
    fronts = [f for f in allf if f.get("type", "front") == "front" and not f.get("virtual") and f.get("sides")
              and len(f["sides"]) == 4]
    if not lines or len(fronts) < 2 or img is None:
        return spec
    L = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32)
    H, W = L.shape
    sc = max(H, W) / 2000.0
    k = max(sc, 0.5)
    link, win, mmax = link_px * k, max(4.0, win_px * k), max(3.0, max_move * k)
    tol = tol_px * max(sc, 1.0)
    fixed = set(spec.get("fixed_lines") or [])

    def quad(f, ln):
        t, r, b, l = (ln[kk] for kk in f["sides"])
        return np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)])

    def ang(nm):
        (x0, y0), (x1, y1) = lines[nm]
        return np.degrees(np.arctan2(y1 - y0, x1 - x0))

    def yat(nm, x):
        (x0, y0), (x1, y1) = lines[nm]
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if abs(x1 - x0) > 1e-6 else None

    Q = {}
    for f in fronts:
        try:
            q = quad(f, lines)
        except Exception:
            continue
        top, bot = q[1] - q[0], q[2] - q[3]
        if abs(np.degrees(np.arctan2(top[1], top[0]))) > 30 or abs(np.degrees(np.arctan2(bot[1], bot[0]))) > 30 \
                or top[0] <= 0:
            continue                                                 # only upright fronts, top / bottom horizontal
        Q[f["id"]] = (f, q)
    colh = {}                                                        # column (same left + right sides) -> height px
    for fid, (f, q) in Q.items():
        key = (f["sides"][3], f["sides"][1])
        lo_, hi_ = colh.get(key, (1e9, -1e9))
        colh[key] = (min(lo_, float(q[:, 1].min())), max(hi_, float(q[:, 1].max())))
    line_col = {}                                                    # line -> height of its unit (column)
    for fid, (f, q) in Q.items():
        lo_, hi_ = colh[(f["sides"][3], f["sides"][1])]
        for si in (0, 2):
            line_col[f["sides"][si]] = max(line_col.get(f["sides"][si], 0.0), hi_ - lo_)
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    users = {}                                                       # line -> [(front, side 0 = top / 2 = bottom)]
    for fid, (f, q) in Q.items():
        for si in (0, 2):
            users.setdefault(f["sides"][si], []).append((fid, si))
    byright = {}
    for fid, (f, q) in Q.items():
        byright.setdefault(f["sides"][1], []).append(fid)
    for fid, (f, q) in Q.items():
        for gid in byright.get(f["sides"][3], []):                   # g stands left of f, sharing f's left side
            g, qg = Q[gid]
            if str(g.get("group", "")) != str(f.get("group", "")):
                continue
            xj = 0.5 * (q[0][0] + q[3][0])                            # the shared side
            for si in (0, 2):
                a, b = g["sides"][si], f["sides"][si]
                if a == b or "~" in a or "~" in b or a not in lines or b not in lines:
                    continue
                ya, yb = yat(a, xj), yat(b, xj)
                if ya is None or yb is None or abs(ya - yb) > link or abs(ang(a) - ang(b)) > max_deg:
                    continue
                parent[find(a)] = find(b)
    fams = {}
    for nm in list(parent):
        fams.setdefault(find(nm), []).append(nm)
    rows, new_lines = {}, {}
    for members in fams.values():
        if len(members) < 2 or any(m in fixed for m in members):
            continue
        samples, per, ok = [], {}, True
        for nm in members:
            xs = []
            for fid, si in users.get(nm, []):
                q = Q[fid][1]
                a, b = (q[0], q[1]) if si == 0 else (q[3], q[2])
                xs.append((min(a[0], b[0]), max(a[0], b[0])))
            if not xs:
                ok = False
                break
            x0, x1 = min(x for x, _ in xs), max(x for _, x in xs)
            step = max(3, int(round(6 * k)))
            cand = np.arange(x0 + 0.08 * (x1 - x0), x1 - 0.08 * (x1 - x0), step)
            pts = []
            for x in cand:
                if not any(a <= x <= b for a, b in xs):
                    continue
                xi = int(round(x))
                if xi < 3 or xi > W - 4:
                    continue
                yc = yat(nm, x)
                ys = np.arange(int(yc - win - 8), int(yc + win + 9))
                if ys[0] < 0 or ys[-1] >= H:
                    continue
                p = L[ys, xi - 2:xi + 3].mean(1)
                d = _uniform_filter1d(p, max(7, int(round(11 * k)) | 1)) - p
                i0, i1 = 8, len(ys) - 8
                j = i0 + int(np.argmax(d[i0:i1]))
                if d[j] < 4.0:
                    continue
                c0, c1, c2 = p[j - 1], p[j], p[j + 1]
                den = c0 - 2 * c1 + c2
                sub = 0.5 * (c0 - c2) / den if den > 1e-6 else 0.0
                pts.append((float(x), float(ys[j] + np.clip(sub, -1, 1)), nm))
            if len(pts) < max(6, 0.4 * len(cand)):
                ok = False
                break
            per[nm] = pts
            samples += pts
        if not ok:
            continue
        own_fit, xr = {}, {}
        for nm, pts in per.items():                                  # each unit: its own straight gap in the photo
            a = np.array([(x, y) for x, y, _ in pts])
            fit = np.polyfit(a[:, 0], a[:, 1], 1)
            for _ in range(3):
                r = np.abs(a[:, 1] - np.polyval(fit, a[:, 0]))
                keep = r < max(1.0, 2.5 * float(np.median(r)))
                if keep.sum() < 5:
                    break
                fit = np.polyfit(a[keep, 0], a[keep, 1], 1)
            own_fit[nm] = fit
            xr[nm] = (float(a[:, 0].min()), float(a[:, 0].max()))
        order = sorted(per, key=lambda nm: xr[nm][0])
        junc = {}                                                    # (left, right) -> (x of the shared side, joint fit)

        def _thirds(nm, fit):
            a = np.array([(x, y) for x, y, _ in per[nm]])
            r = a[:, 1] - np.polyval(fit, a[:, 0])
            e = np.linspace(xr[nm][0], xr[nm][1] + 1e-3, 4)
            return [float(np.median(r[(a[:, 0] >= e[k3]) & (a[:, 0] < e[k3 + 1])])) if ((a[:, 0] >= e[k3]) & (a[:, 0] < e[k3 + 1])).sum() >= 2 else 0.0 for k3 in range(3)]

        def thirds_ok(nm, fit):
            a = np.array([(x, y) for x, y, _ in per[nm]])
            r = a[:, 1] - np.polyval(fit, a[:, 0])
            e = np.linspace(xr[nm][0], xr[nm][1] + 1e-3, 4)
            for k3 in range(3):
                sel = (a[:, 0] >= e[k3]) & (a[:, 0] < e[k3 + 1])
                if sel.sum() >= 2 and abs(float(np.median(r[sel]))) > tol:
                    return False
            return True
        for i in range(len(order) - 1):
            l_, r_ = order[i], order[i + 1]
            if xr[r_][0] - xr[l_][1] > 0.35 * (xr[l_][1] - xr[l_][0] + xr[r_][1] - xr[r_][0]):
                continue                                             # not side by side after all
            a = np.array([(x, y) for nm in (l_, r_) for x, y, _ in per[nm]])
            fit = np.polyfit(a[:, 0], a[:, 1], 1)
            for _ in range(3):
                r = np.abs(a[:, 1] - np.polyval(fit, a[:, 0]))
                keep = r < max(1.0, 2.5 * float(np.median(r)))
                if keep.sum() < 6:
                    break
                fit = np.polyfit(a[keep, 0], a[keep, 1], 1)
            # one straight gap in the photo along both units - every third of each within tol (a lens-curved wall or
            # a real step fails here and keeps its own lines: the photo is the truth)
            if DEBUG_ROWS:
                print("ROWS", l_, r_, [round(v, 2) for v in _thirds(l_, fit) + _thirds(r_, fit)])
            tl, tr = _thirds(l_, fit)[2], _thirds(r_, fit)[0]           # the two thirds that meet at the shared side
            bent = tl * tr > 0 and min(abs(tl), abs(tr)) > 0.5 * tol    # both off the line the same way: a curved
            # the step between the two units' own gaps where they meet: up to STEP_SHARE of the unit's height
            # (~8 mm on a 72 cm base unit) the new fronts are made to one line (יובל: "שהקווים יהיו זהים");
            # more than that is a real difference in the kitchen and stays.
            xj_ = 0.5 * (xr[l_][1] + xr[r_][0])
            stp = abs(float(np.polyval(own_fit[l_], xj_) - np.polyval(own_fit[r_], xj_)))
            stol = max(tol, STEP_SHARE * min(line_col.get(l_, 0.0), line_col.get(r_, 0.0)))
            if DEBUG_ROWS:
                print("JOIN", l_, r_, "step %.2f / %.2f" % (stp, stol), "bent", bent)
            if stp <= stol and thirds_ok(l_, fit) and thirds_ok(r_, fit) and not bent:  # (wide-angle) curve: not one line
                junc[(l_, r_)] = (0.5 * (xr[l_][1] + xr[r_][0]), fit)
        if not junc:
            continue
        two_sided = all(len(users.get(nm, [])) >= 2 and len({si for _, si in users[nm]}) == 2 for nm in members)
        own = [float(np.median([yat(nm, x) - y for x, y, _ in per[nm]])) for nm in members]
        if not two_sided and max(own) - min(own) > tol:               # an outer edge: the members follow different
            continue                                                 # features (counter lip / gap) - not one line
        off = 0.0 if two_sided else float(np.clip(np.median(own), -2.0, 2.0))
        # anything to fix?  A step between the map's lines where two units meet, or a line off its own gap.
        # Lines that already meet and sit on their gaps stay exactly as they are (min change, no re-fit).
        need_fix = False
        for (l_, r_), (xj, _) in junc.items():
            if abs(yat(l_, xj) - yat(r_, xj)) > 1.0:
                need_fix = True
        for nm in members:
            a = np.array([(x, y) for x, y, _ in per[nm]])
            r = np.array([yat(nm, x) for x in a[:, 0]]) - off - a[:, 1]
            e = np.linspace(xr[nm][0], xr[nm][1] + 1e-3, 4)
            for k3 in range(3):
                sel = (a[:, 0] >= e[k3]) & (a[:, 0] < e[k3 + 1])
                if sel.sum() >= 2 and abs(float(np.median(r[sel]))) > 1.0:
                    need_fix = True
        if not need_fix:
            continue
        cand_lines, moves, worse = {}, {}, False
        for i, nm in enumerate(order):
            xa_, xb_ = xr[nm]
            L_ = junc.get((order[i - 1], nm)) if i > 0 else None
            R_ = junc.get((nm, order[i + 1])) if i < len(order) - 1 else None
            if not L_ and not R_:                                     # not joined to a neighbour: stays as it is
                continue
            # each unit keeps its own gap; where two units meet, both go to the middle of their two gaps there
            pa = (xa_, float(np.polyval(own_fit[nm], xa_)))
            pb = (xb_, float(np.polyval(own_fit[nm], xb_)))
            if L_:
                xj = L_[0]
                pa = (xj, 0.5 * float(np.polyval(own_fit[nm], xj) + np.polyval(own_fit[order[i - 1]], xj)))
            if R_:
                xj = R_[0]
                pb = (xj, 0.5 * float(np.polyval(own_fit[nm], xj) + np.polyval(own_fit[order[i + 1]], xj)))
            sl = (pb[1] - pa[1]) / (pb[0] - pa[0]) if abs(pb[0] - pa[0]) > 1 else float(own_fit[nm][0])

            def ynew(x):
                return pa[1] + sl * (x - pa[0]) + off
            (x0, y0), (x1, y1) = lines[nm]
            n0, n1 = ynew(x0), ynew(x1)
            moves[nm] = [round(n0 - y0, 1), round(n1 - y1, 1)]
            cand_lines[nm] = [[float(x0), n0], [float(x1), n1]]
            gx = np.array([x for x, _, _ in per[nm]]); gy = np.array([y for _, y, _ in per[nm]])
            e_old = float(np.median(np.abs(np.array([yat(nm, x) for x in gx]) - off - gy)))
            e_new = float(np.median(np.abs(ynew(gx) - off - gy)))
            if e_new > max(e_old + 0.25, 0.8 * tol):                 # never clearly further from the photo's gap than "one line" allows
                worse = True
        if worse:
            continue
        if not moves:
            continue
        mv = max(max(abs(a), abs(b)) for a, b in moves.values())
        if mv > mmax or mv < min_move:
            continue
        new_lines.update(cand_lines)
        rows.update(moves)
    if not new_lines:
        return spec
    out = copy.copy(spec)
    out["lines"] = dict(lines, **new_lines)
    out["fronts"] = [dict(f) for f in allf]
    out["_rows"] = rows
    if any("quad" in f for f in out["fronts"]):
        for f in out["fronts"]:
            if "quad" in f and f.get("sides"):
                f["quad"] = quad(f, out["lines"])
        _plinth_clamp(out)
    return out
