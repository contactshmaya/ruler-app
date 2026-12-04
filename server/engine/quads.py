__version__ = "T7"
"""Front corners from the map's lines (corner = intersection of two neighbouring side lines).

Same maths as Yuval's baseline `geom.intersect` + `tools.quads` (see SOURCES.md), re-written here so the app does
not import his harness. The web editor's `core/geom.ts` uses the same rule; a test checks both agree.
"""
import numpy as np


def intersect(l1, l2):
    (a1, a2), (b1, b2) = np.array(l1, float), np.array(l2, float)
    da, db = a2 - a1, b2 - b1
    t = np.linalg.solve(np.array([da, -db]).T, b1 - a1)
    return a1 + da * t[0]


def quads(spec):
    """front id -> 4x2 array [top-left, top-right, bottom-right, bottom-left]; sides = [top, right, bottom, left]."""
    lines = spec["lines"]
    out = {}
    for f in spec["fronts"]:
        t, r, b, l = (lines[k] for k in f["sides"])
        out[f["id"]] = np.array([intersect(t, l), intersect(t, r), intersect(r, b), intersect(b, l)])
    return out
