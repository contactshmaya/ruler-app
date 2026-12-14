"""Exterior-bleed guard (app-CLAUDE §0): the server refuses any render that changes a pixel outside its paint mask.

Copied from Ruler/engine/qa.py (T2; see SOURCES.md): `BleedError`, `assert_no_bleed`, `exterior_bleed_pct` only.
"""
import numpy as np

__version__ = "T2"


class BleedError(AssertionError):
    pass


def assert_no_bleed(orig, out, mask):
    """Hard guard: no pixel outside the paint mask may change."""
    if orig.shape != out.shape or mask.shape != orig.shape[:2]:
        raise BleedError("shape mismatch")
    if not np.array_equal(orig[~mask], out[~mask]):
        raise BleedError(f"exterior pixels changed: {exterior_bleed_pct(orig, out, mask):.4f} %")


def exterior_bleed_pct(orig, out, region):
    """% of pixels outside `region` that differ between orig and out."""
    outside = ~region
    n = int(outside.sum())
    if n == 0:
        return 0.0
    changed = np.any(orig != out, axis=-1) if orig.ndim == 3 else orig != out
    return 100.0 * float((changed & outside).sum()) / n
