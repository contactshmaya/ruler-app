"""T-074: one pixel frame for Yuval's mapping agent, also for photos the API would shrink. Pure numpy / OpenCV.

Port of Ruler `engine/agent_image.py` (branch t068-resize-audit @ 05ea4b1, T-068 audit), logic unchanged.
The agent (our copy in vendor/yuval/agent) sends the photo as its first image through tools.img_block, which shrinks it to
tools.fit_size (28-px patches: <= 2576 px a side and <= 4784 patches) - but its prompt states the photo's own W x H and
its tools (view grid labels, segments, profile, check_map) answer in the photo's own pixels. A photo over the budget
(e.g. a near-square 2016 x 2016 app work image: 72 x 72 = 5184 patches; any work image with a long side of 2016 px
and a short side over ~1848 px) is therefore shown smaller than the frame the model is told to work in. A 4:3 work
image (2016 x 1512 = 3888 patches) fits and is passed unchanged.

Fix (his files untouched): when fit_size would shrink the photo, cloud/ai_provider.py shrinks it first (INTER_AREA, as his
img_block does), runs the agent on that image - every image and every tool then share one frame - and maps the map's
coordinates back to photo pixels with cv2.resize's own pixel-centre rule, x = (x' + 0.5) / sx - 0.5, per axis.
Unknown numeric map fields stop the run (ValueError) instead of being left in the wrong frame.
"""
import cv2
import numpy as np

# map fields that hold image coordinates, and the numeric fields that are not coordinates
_NON_COORD_CONFIG = {"reflectance", "light", "camera", "shared"}
_NON_COORD_FRONT = {"ref_mm"}


def fit_for_api(img, fit_size):
    """-> (image to send, (sx, sy) or None). fit_size: the agent's tools.fit_size(w, h) -> (W, H)."""
    h, w = img.shape[:2]
    W, H = fit_size(w, h)
    if (W, H) == (w, h):
        return img, None
    return cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA), (W / float(w), H / float(h))


def _back(pts, f):
    a = np.asarray(pts, float)
    if a.ndim != 2 or a.shape[1] != 2:
        raise ValueError(f"expected a list of [x, y] points, got shape {a.shape}")
    sx, sy = f
    return np.c_[(a[:, 0] + 0.5) / sx - 0.5, (a[:, 1] + 0.5) / sy - 0.5].round(2).tolist()


def _box_back(b, f):
    x0, y0, x1, y1 = [float(v) for v in b]
    (x0, y0), (x1, y1) = _back([[x0, y0], [x1, y1]], f)
    return [x0, y0, x1, y1]


def _has_number(o):
    if isinstance(o, bool):
        return False
    if isinstance(o, (int, float)):
        return True
    if isinstance(o, dict):
        return any(_has_number(v) for v in o.values())
    if isinstance(o, (list, tuple)):
        return any(_has_number(v) for v in o)
    return False


def scale_map_back(spec, f):
    """A copy of the agent's map with every image coordinate mapped from the sent frame back to photo pixels."""
    if spec is None or f is None:
        return spec
    out = {}
    for k, v in spec.items():
        if k == "lines":
            out[k] = {n: _back(p, f) for n, p in v.items()}
        elif k == "occluders":
            out[k] = [_back(p, f) for p in v]
        elif k == "surfaces":
            out[k] = []
            for s in v:
                s = dict(s)
                if "poly" in s:
                    s["poly"] = _back(s["poly"], f)
                if _has_number({kk: vv for kk, vv in s.items() if kk != "poly"}):
                    raise ValueError(f"surface field with numbers not known to be coordinates or not: {sorted(s)}")
                out[k].append(s)
        elif k == "fronts":
            out[k] = []
            for fr in v:
                fr = dict(fr)
                if "leaf" in fr:
                    fr["leaf"] = _back(fr["leaf"], f)
                rest = {kk: vv for kk, vv in fr.items() if kk not in ("leaf",) and kk not in _NON_COORD_FRONT}
                if _has_number(rest):
                    raise ValueError(f"front {fr.get('id')!r}: numeric field not known as coordinate or not")
                out[k].append(fr)
        elif k == "config":
            c = dict(v)
            lb = c.get("light_box")
            if lb:                                            # None / [] = no light box: nothing to map, keep as is
                c["light_box"] = ([_box_back(b, f) for b in lb] if isinstance(lb[0], (list, tuple))
                                  else _box_back(lb, f))
            rest = {kk: vv for kk, vv in c.items() if kk != "light_box" and kk not in _NON_COORD_CONFIG}
            if _has_number(rest):
                raise ValueError(f"config field with numbers not known as coordinate or not: {sorted(rest)}")
            out[k] = c
        elif _has_number(v):
            raise ValueError(f"map field {k!r} holds numbers not known as coordinates or not")
        else:
            out[k] = v
    return out
