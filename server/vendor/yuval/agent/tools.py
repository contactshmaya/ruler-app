"""
Local tools the mapping agent can call. Everything here runs on the user's
machine; only images/text go to the Claude API.

Coordinates are always pixels of the WORK image (long side <= 2016 px), which
is sent to Claude unresized, so what Claude reads off a grid is what we use.
"""
import base64
import json
import math

import cv2
import numpy as np

from engine.quads import intersect          # same maths as his geom.intersect (T-011, server/engine/SOURCES.md)
try:                                         # package import (cloud/ai_provider, T-011)
    from .autosnap import snap_line
except ImportError:                          # plain-name import (renderer puts agent/ on sys.path, T-010)
    from autosnap import snap_line

# Opus 5.5 is on the high-resolution vision tier (docs: vision-coordinates)
MAX_EDGE, MAX_TOKENS = 2576, 4784


# ---------------------------------------------------------------- images
def imread(path):
    """cv2.imread that works with non-ASCII (e.g. Hebrew) Windows paths."""
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def imwrite(path, img, params=None):
    """cv2.imwrite that works with non-ASCII (e.g. Hebrew) Windows paths."""
    ext = "." + path.rsplit(".", 1)[-1]
    ok, buf = cv2.imencode(ext, img, params or [])
    if ok:
        buf.tofile(path)
    return ok


def fit_size(w, h, max_edge=MAX_EDGE, max_tokens=MAX_TOKENS):
    """Largest aspect-preserving size the API will NOT resize further."""
    def fits(a, b):
        return (math.ceil(a / 28) * 28 <= max_edge and math.ceil(b / 28) * 28 <= max_edge
                and math.ceil(a / 28) * math.ceil(b / 28) <= max_tokens)
    if fits(w, h):
        return w, h
    s = 1.0
    while not fits(int(w * s), int(h * s)):
        s *= 0.97
    return max(1, int(w * s)), max(1, int(h * s))


def img_block(img, quality=85):
    h, w = img.shape[:2]
    W, H = fit_size(w, h)
    if (W, H) != (w, h):
        img = cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(buf).decode()}}


def _label(img, txt, x, y, fs, col):
    (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fs, 1)
    cv2.rectangle(img, (x - 1, y), (x + tw + 2, y + th + 4), (255, 255, 255), -1)
    cv2.putText(img, txt, (x, y + th + 1), cv2.FONT_HERSHEY_SIMPLEX, fs, col, 1, cv2.LINE_AA)


def draw_grid(img, x0, y0, step, scale):
    """Grid labelled in WORK-image coordinates (x0,y0 = crop origin)."""
    h, w = img.shape[:2]
    fs = 0.5 if img.shape[1] < 1200 else 0.7
    gx = math.ceil(x0 / step) * step
    while (gx - x0) * scale < w:
        X = int(round((gx - x0) * scale))
        cv2.line(img, (X, 0), (X, h), (0, 0, 255), 1)
        _label(img, str(gx), X + 2, 2, fs, (0, 0, 200))
        gx += step
    gy = math.ceil(y0 / step) * step
    while (gy - y0) * scale < h:
        Y = int(round((gy - y0) * scale))
        cv2.line(img, (0, Y), (w, Y), (255, 0, 0), 1)
        _label(img, str(gy), 2, Y + 2, fs, (200, 0, 0))
        gy += step
    return img


# ---------------------------------------------------------------- map
def quads(spec):
    lines = spec["lines"]
    out = {}
    for f in spec["fronts"]:
        t, r, b, l = (lines[k] for k in f["sides"])
        out[f["id"]] = np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)])
    return out


def validate(spec, shape):
    """Structural checks. Returns (errors, warnings)."""
    H, W = shape[:2]
    errs, warns = [], []
    if not isinstance(spec, dict) or "lines" not in spec or "fronts" not in spec:
        return ["map must be an object with 'lines' and 'fronts'"], []
    for k, v in spec["lines"].items():
        try:
            a = np.asarray(v, float)
            assert a.shape == (2, 2) and np.linalg.norm(a[1] - a[0]) > 3
        except Exception:
            errs.append(f"line {k}: must be [[x1,y1],[x2,y2]] with distinct points")
    ids = set()
    for f in spec["fronts"]:
        fid = f.get("id", "?")
        if fid in ids:
            errs.append(f"duplicate front id {fid}")
        ids.add(fid)
        if len(f.get("sides", [])) != 4:
            errs.append(f"front {fid}: sides must be [top,right,bottom,left]")
            continue
        miss = [s for s in f["sides"] if s not in spec["lines"]]
        if miss:
            errs.append(f"front {fid}: unknown lines {miss}")
        if f.get("type", "front") not in ("front", "appliance", "glass", "strip", "plinth"):
            errs.append(f"front {fid}: type must be front|appliance|glass|strip|plinth")
        if f.get("type", "front") in ("strip", "plinth"):          # שלב 1-2: kind is free ("frame", "gola", ...)
            if f.get("type") == "plinth" and f.get("plinth", "auto") not in ("keep", "auto", "white", "black", "silver"):
                errs.append(f"plinth {fid}: plinth must be keep|auto|white|black|silver")
        elif f.get("kind", "door") not in ("door", "drawer", "panel", "glass", "appliance", "shelf"):
            errs.append(f"front {fid}: kind must be door|drawer|panel|appliance|shelf")
        if f.get("type", "front") in ("front", "glass", "appliance"):   # 14.11 (מנהל 8 / מוצר 1): always labelled
            if "kind" not in f:
                errs.append(f"front {fid}: kind is required (door|drawer|panel|appliance)")
            if str(f.get("group", "")) not in ("U", "B", "T"):
                errs.append(f"front {fid}: group is required: U (wall) | B (base) | T (tall)")
        if f.get("facing", "front") not in ("front", "side"):
            errs.append(f"front {fid}: facing must be front|side")
        if f.get("state", "closed") not in ("closed", "ajar", "open", "missing"):      # 18.11: doors are drawn closed
            errs.append(f"front {fid}: state must be closed|ajar|open|missing")
        if f.get("state") in ("ajar", "open"):
            lf = f.get("leaf")
            ok = isinstance(lf, list) and len(lf) >= 3 and all(isinstance(p_, (list, tuple)) and len(p_) == 2 for p_ in lf)
            if not ok:
                errs.append(f"front {fid}: state {f['state']} needs \"leaf\": [[x, y], ...] - the door as photographed "
                            f"(the four lines are its CLOSED place)")
    for s_ in spec.get("surfaces", []) or []:                   # שלב 1-2: free polygons (strips, plinths, kept handles)
        sid = s_.get("id", "?")
        if sid in ids:
            errs.append(f"duplicate id {sid} (surfaces)")
        ids.add(sid)
        if s_.get("type", "strip") not in ("strip", "plinth"):
            errs.append(f"surface {sid}: type must be strip|plinth")
        try:
            a = np.asarray(s_.get("poly"), float)
            assert a.ndim == 2 and a.shape[1] == 2 and len(a) >= 3
        except Exception:
            errs.append(f"surface {sid}: poly must be [[x,y],...] with at least 3 points")
    if errs:
        return errs, warns
    if not any(f.get("ref") in ("dishwasher", "oven") or f.get("ref_mm") or
               (f.get("type") == "appliance" and str(f.get("id", "")).upper().startswith(("DW", "OV")))
               for f in spec["fronts"]):
        warns.append("no scale reference: map the dishwasher or the built-in oven as type 'appliance' with "
                     "\"ref\": \"dishwasher\" / \"oven\" (needed for the price)")
    try:
        Q = quads(spec)
    except np.linalg.LinAlgError:
        return ["two sides of a front are parallel (no intersection) - check 'sides' order [top,right,bottom,left]"], warns
    areas = {}
    for fid, q in Q.items():
        if not cv2.isContourConvex(q.astype(np.float32).reshape(-1, 1, 2)):
            errs.append(f"front {fid}: quad is not convex - sides order must be [top,right,bottom,left]")
        a = cv2.contourArea(q.astype(np.float32))
        areas[fid] = a
        if a < 300:
            warns.append(f"front {fid}: very small ({a:.0f} px^2)")
        if (q[:, 0] < -5).any() or (q[:, 1] < -5).any() or (q[:, 0] > W + 5).any() or (q[:, 1] > H + 5).any():
            warns.append(f"front {fid}: corner outside the image")
    # overlaps between painted fronts
    fr = [f for f in spec["fronts"] if f.get("type", "front") == "front"]
    for i in range(len(fr)):
        for j in range(i + 1, len(fr)):
            a, b = Q[fr[i]["id"]], Q[fr[j]["id"]]
            try:
                from .evaluate import iou as _iou
            except ImportError:                  # plain-name import (renderer)
                from evaluate import iou as _iou
            ia, ib = areas[fr[i]["id"]], areas[fr[j]["id"]]
            v = _iou(a, b)
            inter = v * (ia + ib) / (1 + v)
            if inter > 0.05 * min(areas[fr[i]["id"]], areas[fr[j]["id"]]):
                warns.append(f"fronts {fr[i]['id']} and {fr[j]['id']} overlap ({inter:.0f} px^2)")
    return errs, warns


def snap(spec, img, radius=6):
    """Move every non-fixed line to the nearest continuous edge evidence."""
    H, W = img.shape[:2]
    L = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32)
    fixed = set(spec.get("fixed_lines", []))
    kinds = spec.get("line_kinds", {})
    report = []
    for k, (p, q) in list(spec["lines"].items()):
        p, q = np.asarray(p, float), np.asarray(q, float)
        on_border = all(min(x, y, W - 1 - x, H - 1 - y) < 2 for x, y in (p, q))
        if k in fixed or on_border:
            continue
        a, b, sc = snap_line(L, p, q, r=radius, kind=kinds.get(k, "any"), lam=0.1)
        moved = max(np.linalg.norm(a - p), np.linalg.norm(b - q))
        spec["lines"][k] = [[round(float(a[0]), 1), round(float(a[1]), 1)],
                            [round(float(b[0]), 1), round(float(b[1]), 1)]]
        report.append((k, moved, sc))
    return report


def overlay(img, spec, crop=None):
    v = img.copy()
    Q = quads(spec)
    col = {"front": (0, 230, 0), "appliance": (255, 0, 255), "glass": (255, 160, 0), "strip": (255, 255, 0),
           "plinth": (0, 0, 255)}
    S = 4
    for f in spec["fronts"]:
        q = Q[f["id"]]
        cv2.polylines(v, [(q * S).astype(np.int32)], True, col.get(f.get("type", "front"), (0, 230, 0)),
                      1, cv2.LINE_AA, shift=2)
        c = q.mean(0).astype(int)
        cv2.putText(v, f["id"], (int(c[0]) - 10, int(c[1]) + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(v, f["id"], (int(c[0]) - 10, int(c[1]) + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (255, 255, 255), 1, cv2.LINE_AA)
    for s_ in spec.get("surfaces", []) or []:                   # שלב 1-2: strips (cyan), plinths (red)
        c_ = (0, 0, 255) if s_.get("type") == "plinth" else (255, 255, 0)
        cv2.polylines(v, [(np.asarray(s_["poly"], float) * S).astype(np.int32)], True, c_, 1, cv2.LINE_AA, shift=2)
    for o in spec.get("occluders", []):
        cv2.polylines(v, [np.asarray(o, np.int32)], True, (0, 255, 255), 2)
    return v


# ---------------------------------------------------------------- tool impl
class Workspace:
    def __init__(self, img):
        self.img = img
        self.H, self.W = img.shape[:2]
        self.map = None
        self.verified = set()          # front ids inspected zoomed with show_map since the last check_map
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        segs = cv2.createLineSegmentDetector().detect(g)[0]
        self.segs = segs.reshape(-1, 4) if segs is not None else np.zeros((0, 4))

    def _box(self, a):
        x0 = int(max(0, min(self.W - 1, a.get("x0", 0))))
        y0 = int(max(0, min(self.H - 1, a.get("y0", 0))))
        x1 = int(max(x0 + 8, min(self.W, a.get("x1", self.W))))
        y1 = int(max(y0 + 8, min(self.H, a.get("y1", self.H))))
        return x0, y0, x1, y1

    def view(self, a):
        x0, y0, x1, y1 = self._box(a)
        crop = self.img[y0:y1, x0:x1].copy()
        W, H = fit_size(*_zoom_size(x1 - x0, y1 - y0))
        scale = W / (x1 - x0)
        crop = cv2.resize(crop, (W, H), interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
        if a.get("show_map") and self.map and scale >= 1.3:
            for fid, q in quads(self.map).items():
                c = q.mean(0)
                if x0 <= c[0] <= x1 and y0 <= c[1] <= y1:
                    self.verified.add(fid)
        if a.get("show_map") and self.map:
            Q = quads(self.map)
            for f in self.map["fronts"]:
                q = (Q[f["id"]] - [x0, y0]) * scale
                col = {"front": (0, 230, 0), "appliance": (255, 0, 255), "glass": (255, 160, 0), "strip": (255, 255, 0),
                       "plinth": (0, 0, 255)}.get(f.get("type", "front"))
                cv2.polylines(crop, [(q * 4).astype(np.int32)], True, col, 1, cv2.LINE_AA, shift=2)
                c = q.mean(0)
                if 0 <= c[0] < W and 0 <= c[1] < H:
                    _label(crop, f["id"], int(c[0]) - 10, int(c[1]) - 8, 0.6, (0, 0, 200))
            for o in self.map.get("occluders", []):
                cv2.polylines(crop, [((np.asarray(o) - [x0, y0]) * scale).astype(np.int32)], True, (0, 255, 255), 1)
            for s_ in self.map.get("surfaces", []) or []:           # שלב 1-2: strips cyan, plinths red
                cv2.polylines(crop, [((np.asarray(s_["poly"], float) - [x0, y0]) * scale).astype(np.int32)], True,
                              (0, 0, 255) if s_.get("type") == "plinth" else (255, 255, 0), 1)
        step = a.get("grid", None) or _nice_step((x1 - x0) / 12)
        if step > 0:
            draw_grid(crop, x0, y0, step, scale)
        return [{"type": "text", "text": f"Region x {x0}-{x1}, y {y0}-{y1} of the {self.W}x{self.H} image, "
                                         f"shown {scale:.2f}x. Grid labels are image coordinates (step {step}px)."},
                img_block(crop)]

    def segments(self, a):
        x0, y0, x1, y1 = self._box(a)
        mn = a.get("min_length", 40)
        ori = a.get("orientation", "any")
        out = []
        for (p, q, r, s) in self.segs:
            ln = math.hypot(r - p, s - q)
            if ln < mn:
                continue
            if not (x0 <= min(p, r) and max(p, r) <= x1 and y0 <= min(q, s) and max(q, s) <= y1):
                continue
            horiz = abs(r - p) >= abs(s - q)
            if (ori == "horizontal" and not horiz) or (ori == "vertical" and horiz):
                continue
            if (horiz and p > r) or (not horiz and q > s):
                p, q, r, s = r, s, p, q
            out.append((round(float(p)), round(float(q)), round(float(r)), round(float(s)), round(ln)))
        out.sort(key=lambda t: -t[4])
        out = out[:a.get("max_results", 80)]
        txt = "x1,y1,x2,y2,length\n" + "\n".join(",".join(map(str, t)) for t in out)
        return [{"type": "text", "text": f"{len(out)} segments (longest first):\n{txt}"}]

    def profile(self, a):
        x0, y0, x1, y1 = self._box(a)
        L = cv2.cvtColor(self.img[y0:y1, x0:x1], cv2.COLOR_BGR2LAB)[:, :, 0].astype(float)
        if a.get("axis", "vertical") == "vertical":     # walk down: one value per row
            p = np.median(L, 1); start = y0; lab = "y"
        else:
            p = np.median(L, 0); start = x0; lab = "x"
        txt = " ".join(f"{start + i}:{int(v)}" for i, v in enumerate(p))
        return [{"type": "text", "text": f"median brightness (0-255) per {lab}: {txt}"}]

    def unverified(self):
        if not self.map:
            return []
        Q = quads(self.map)
        out = []
        for f in self.map["fronts"]:
            if f.get("type", "front") == "front" and f["id"] not in self.verified:
                q = Q[f["id"]]
                out.append((f["id"], [int(q[:, 0].min()) - 30, int(q[:, 1].min()) - 30,
                                      int(q[:, 0].max()) + 30, int(q[:, 1].max()) + 30]))
        return out

    def _apply_patch(self, patch):
        if self.map is None:
            return None, "No checked map yet - send the full map (map=...) the first time."
        return _patch_map(self.map, patch)

    def check_map(self, a):
        spec = a.get("map")
        if isinstance(spec, str):
            try:
                spec = json.loads(spec)
            except Exception as e:
                return [{"type": "text", "text": f"map is not valid JSON: {e}"}], True
        if spec is None and a.get("patch") is not None:      # 16.11: only what changed, on the last checked map
            spec, err = self._apply_patch(a.get("patch"))
            if err:
                return [{"type": "text", "text": err}], True
        errs, warns = validate(spec, self.img.shape)
        if errs:
            return [{"type": "text", "text": "ERRORS (fix and call check_map again):\n- " + "\n- ".join(errs)}], True
        notes = []
        if a.get("snap", True):
            rep = snap(spec, self.img, radius=int(a.get("snap_radius", 6)))
            big = [f"{k} moved {m:.1f}px" for k, m, s in rep if m > 4]
            weak = [f"{k} (score {s:.0f})" for k, m, s in rep if s < 8]
            if big:
                notes.append("lines moved a lot by snapping (check them): " + ", ".join(big))
            if weak:
                notes.append("lines with weak edge evidence (maybe not on a real gap): " + ", ".join(weak))
        errs, warns = validate(spec, self.img.shape)
        if errs:                                             # (a patch can break what was valid)
            return [{"type": "text", "text": "ERRORS (fix and call check_map again):\n- " + "\n- ".join(errs)}], True
        self.map = spec
        self.verified = set()
        n = sum(1 for f in spec["fronts"] if f.get("type", "front") == "front")
        txt = (f"OK. {n} painted fronts. Snapped map stored. Before finish, inspect every front zoomed in "
               f"with view(show_map=true) (crop small enough to be shown at >= 1.3x).")
        if warns:
            txt += "\nWARNINGS:\n- " + "\n- ".join(warns)
        if notes:
            txt += "\nSNAP:\n- " + "\n- ".join(notes)
        txt += "\nSnapped lines:\n" + json.dumps(spec["lines"])
        txt += "\nAny fix from now on: call check_map with `patch` (only what changed) - never send the full map again."
        return [{"type": "text", "text": txt}, img_block(overlay(self.img, spec))], False


def _patch_map(base, patch):
    """16.11 (קיצור המיפוי): base = the last checked map; patch = {"lines": {name: [[x,y],[x,y]], ...} (new or
    moved), "remove_lines": [...], "fronts": [full front objects - a known id replaces that front, a new id is
    added], "remove": [front ids], and any other top-level key (occluders, surfaces, config, fixed_lines, ...)
    replaced whole}.  Returns (map, error)."""
    import copy
    if isinstance(patch, str):
        try:
            patch = json.loads(patch)
        except Exception as e:
            return None, f"patch is not valid JSON: {e}"
    if not isinstance(patch, dict):
        return None, "patch must be an object"
    spec = copy.deepcopy(base)
    spec.setdefault("lines", {}).update(patch.get("lines") or {})
    for k in patch.get("remove_lines") or []:
        spec["lines"].pop(k, None)
    rm = set(patch.get("remove") or [])
    fronts = [f for f in spec.get("fronts", []) if f.get("id") not in rm]
    idx = {f.get("id"): i for i, f in enumerate(fronts)}
    for f in patch.get("fronts") or []:
        f = {k: v for k, v in f.items() if k != "quad"}
        if f.get("id") in idx:
            fronts[idx[f["id"]]] = f
        else:
            idx[f.get("id")] = len(fronts)
            fronts.append(f)
    spec["fronts"] = [{k: v for k, v in f.items() if k != "quad"} for f in fronts]
    for k, v in patch.items():
        if k not in ("lines", "remove_lines", "fronts", "remove"):
            spec[k] = v
    return spec, None


def _nice_step(x):
    for s in (5, 10, 20, 25, 50, 100, 200):
        if s >= x:
            return s
    return 200


def _zoom_size(w, h):
    """Upscale small crops (up to 4x) so details are visible, keep aspect."""
    s = min(4.0, 2016 / max(w, h))
    return max(1, int(w * s)), max(1, int(h * s))
