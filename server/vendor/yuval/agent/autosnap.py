"""
Automatic snapping of a rough front map (no human tuning).

Input : rough lines (each two endpoints), e.g. returned by one AI call.
Output: each line moved to the nearest strong, CONTINUOUS edge evidence:
        a dark gap, a bright hairline, or a light/dark step.
'Continuous' = the evidence must hold along most of the line (30th
percentile of per-station scores), so a handle edge that covers only part
of a drawer cannot capture the line.
"""
import cv2
import numpy as np

R = 15          # px searched on each side of the rough line, at each end
STATIONS = 48


def _sample(L, xs, ys):
    return cv2.remap(L, xs.astype(np.float32), ys.astype(np.float32), cv2.INTER_LINEAR)


def evidence(L, p, q, kind="any", ignore=None):
    """Per-station edge evidence for the line p-q (array of STATIONS scores)."""
    t = np.linspace(0.06, 0.94, STATIONS)
    d = q - p
    n = np.array([-d[1], d[0]]) / (np.linalg.norm(d) + 1e-9)
    base = p[None, :] + d[None, :] * t[:, None]
    offs = np.array([-3, -2, 0, 2, 3], np.float32)
    P = base[:, None, :] + offs[None, :, None] * n[None, None, :]
    v = _sample(L, P[..., 0], P[..., 1])            # STATIONS x 5
    side = (v[:, 0] + v[:, 4]) / 2
    gap = side - v[:, 2]                            # dark line
    hair = v[:, 2] - side                           # bright hairline
    step = np.abs(v[:, 3] - v[:, 1])                # light/dark boundary
    if kind == "gap":
        e = np.maximum(gap, hair)
    elif kind == "edge":
        e = step
    else:
        e = np.maximum.reduce([gap, hair, 0.8 * step])
    if ignore is not None:                          # stations on a handle don't vote
        hit = _sample(ignore, base[:, 0], base[:, 1]).ravel() > 0.5
        e = np.where(hit, np.nan, e.ravel())
    return e


def snap_line(L, p, q, r=R, lam=0.04, kind="any", ignore=None):
    p, q = np.asarray(p, float), np.asarray(q, float)
    d = q - p
    n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
    best, bo = -1e9, (0, 0)
    # coarse: both ends move independently (shift + rotation)
    for o1 in range(-r, r + 1):
        for o2 in range(-r, r + 1):
            if abs(o1 - o2) > 6:                     # max ~2-3 deg rotation
                continue
            e = evidence(L, p + n * o1, q + n * o2, kind, ignore)
            s = np.nanpercentile(e, 30) - lam * (abs(o1) + abs(o2))
            if s > best:
                best, bo = s, (o1, o2)
    # fine: quarter-pixel around the best
    o1c, o2c = bo
    for o1 in np.arange(o1c - 1, o1c + 1.01, 0.25):
        for o2 in np.arange(o2c - 1, o2c + 1.01, 0.25):
            e = evidence(L, p + n * o1, q + n * o2, kind, ignore)
            s = np.nanpercentile(e, 30) - lam * (abs(o1) + abs(o2))
            if s > best:
                best, bo = s, (o1, o2)
    return p + n * bo[0], q + n * bo[1], float(best)


def line_dist(a, b, span):
    """Max perpendicular distance between two lines, measured at the span ends."""
    a1, a2 = np.asarray(a[0], float), np.asarray(a[1], float)
    b1, b2 = np.asarray(b[0], float), np.asarray(b[1], float)
    d = b2 - b1
    n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
    da = a2 - a1
    out = []
    for s in span:
        s = np.asarray(s, float)
        # point on line a nearest to s, distance to line b
        t = np.dot(s - a1, da) / np.dot(da, da)
        pa = a1 + da * t
        out.append(abs(np.dot(pa - b1, n)))
    return max(out)
