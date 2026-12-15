"""
Compare an agent map with a reference map (same image, same pixel size).

    python evaluate.py AGENT_MAP.json REFERENCE_MAP.json

Per reference front: best-matching agent front (polygon IoU) and corner error.
An image PASSES (no manual fix needed) when
  - every painted reference front is found with IoU >= 0.90,
  - the worst corner error over all fronts is <= 8 px (median <= 3 px),
  - the agent painted nothing extra (no unmatched front larger than 1500 px^2).
Hidden corners (inside an occluder of the reference) are not counted.

MINOR FIX (operator fixes it in about a minute): every painted reference front is found
(IoU >= 0.80), nothing extra is painted, and at most 2 fronts have a corner off by more than 8 px.
"""
import json
import sys

import cv2
import numpy as np

try:                                       # package import (cloud/ai_provider, T-011)
    from .tools import quads
except ImportError:                        # plain-name import (renderer puts agent/ on sys.path, T-010)
    from tools import quads

IOU_MIN, MAX_CORNER, MED_CORNER, EXTRA_AREA = 0.90, 8.0, 3.0, 1500


def painted(spec):
    Q = quads(spec)
    return {f["id"]: Q[f["id"]] for f in spec["fronts"] if f.get("type", "front") == "front"}


def iou(a, b, s=2):
    """Pixel IoU of two quads (rasterised at s x). cv2.intersectConvexConvex is
    unreliable when the polygons share (nearly) coincident edges."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    pts = np.vstack([a, b])
    x0, y0 = np.floor(pts.min(0)) - 2
    x1, y1 = np.ceil(pts.max(0)) + 2
    W, H = int((x1 - x0) * s) + 1, int((y1 - y0) * s) + 1
    if W * H > 4e7:
        return 0.0
    ma = np.zeros((H, W), np.uint8); mb = np.zeros((H, W), np.uint8)
    cv2.fillPoly(ma, [((a - [x0, y0]) * s).round().astype(np.int32)], 1)
    cv2.fillPoly(mb, [((b - [x0, y0]) * s).round().astype(np.int32)], 1)
    inter = np.logical_and(ma, mb).sum(); un = np.logical_or(ma, mb).sum()
    return float(inter) / un if un else 0.0


def corner_err(a, b):
    """Mean of matched corner distances (order-free: best cyclic alignment)."""
    best = None
    for s in range(4):
        d = np.linalg.norm(np.roll(a, s, 0) - b, axis=1)
        if best is None or d.mean() < best.mean():
            best = d
    return best


def evaluate(agent, ref):
    A, R = painted(agent), painted(ref)
    occ = ref.get("occluders", [])
    def hidden(p):
        return any(cv2.pointPolygonTest(np.asarray(o, np.float32), (float(p[0]), float(p[1])), False) >= 0 for o in occ)
    used, rows, corners = set(), [], []
    for rid, rq in R.items():
        best, bid = 0.0, None
        for aid, aq in A.items():
            if aid in used:
                continue
            v = iou(rq, aq)
            if v > best:
                best, bid = v, aid
        if bid is not None and best > 0.3:
            used.add(bid)
            d = corner_err(A[bid], rq)
            vis = [d[i] for i in range(4) if not hidden(rq[i])]
            corners += vis
            rows.append({"ref": rid, "agent": bid, "iou": round(best, 3),
                         "corner_px": round(max(vis), 1) if vis else None})
        else:
            rows.append({"ref": rid, "agent": None, "iou": round(best, 3), "corner_px": None})
    extra = [aid for aid in A if aid not in used and cv2.contourArea(A[aid].astype(np.float32)) > EXTRA_AREA]
    missed = [r["ref"] for r in rows if r["agent"] is None or r["iou"] < IOU_MIN]
    corners = np.array(corners) if corners else np.array([np.inf])
    ok = (not missed) and (not extra) and corners.max() <= MAX_CORNER and np.median(corners) <= MED_CORNER
    off = [r for r in rows if r["agent"] is None or r["iou"] < 0.80]
    bad_fronts = [r for r in rows if r["agent"] and (r["iou"] < IOU_MIN or (r["corner_px"] or 0) > MAX_CORNER)]
    minor = bool(ok or ((not off) and (not extra) and len(bad_fronts) <= 2))
    return {"pass": bool(ok), "pass_or_minor_fix": minor, "fronts_to_fix": [r["ref"] for r in bad_fronts], "ref_fronts": len(R), "agent_fronts": len(A),
            "found": sum(1 for r in rows if r["agent"] and r["iou"] >= IOU_MIN),
            "mean_iou": round(float(np.mean([r["iou"] for r in rows])), 3),
            "median_corner_px": round(float(np.median(corners)), 2),
            "max_corner_px": round(float(corners.max()), 1),
            "missed_or_poor": missed, "extra": extra, "per_front": rows}


if __name__ == "__main__":
    agent, ref = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
    r = evaluate(agent, ref)
    print(json.dumps({k: v for k, v in r.items() if k != "per_front"}, ensure_ascii=False, indent=1))
