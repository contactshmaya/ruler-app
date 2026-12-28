"""Exterior-bleed guard (app-CLAUDE §0): the server refuses any render that changes a pixel outside its paint mask.

Copied from Ruler/engine/qa.py (T2; see SOURCES.md): `BleedError`, `assert_no_bleed`, `exterior_bleed_pct` only.
"""
import numpy as np

__version__ = "T2"


class BleedError(AssertionError):
    pass


def assert_no_bleed(orig, out, mask):
    """Hard guard: no pixel outside the paint mask may change. Returns the measured exterior bleed (% of the pixels
    outside the mask that changed), from the same single pass (T-157 r2); it is 0.0 whenever it returns."""
    if orig.shape != out.shape or mask.shape != orig.shape[:2]:
        raise BleedError("shape mismatch")
    outside = ~mask
    changed = (orig != out).reshape(mask.shape + (-1,)).any(axis=-1)   # per pixel: any value differs (any ndim)
    bad = int(np.count_nonzero(changed & outside))
    pct = 100.0 * bad / int(outside.sum()) if bad else 0.0
    if bad:                                  # any changed value of any pixel outside the mask: refused, no tolerance
        raise BleedError(f"exterior pixels changed: {pct:.4f} %")
    return pct


def exterior_bleed_pct(orig, out, region):
    """% of pixels outside `region` that differ between orig and out."""
    outside = ~region
    n = int(outside.sum())
    if n == 0:
        return 0.0
    changed = np.any(orig != out, axis=-1) if orig.ndim == 3 else orig != out
    return 100.0 * float((changed & outside).sum()) / n
