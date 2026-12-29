"""T-159 step 1 (rulebook mismatch a1): the on-screen visibility rule measured on the app's renders - REPORT ONLY.

`engine/visibility_qa.visibility_qa` is Ruler's rule, copied unchanged (thresholds included). This module only builds
its inputs from what the app's render path already has, and is NOT called by the job runner: the only refusal stays
engine/qa.assert_no_bleed. Whether a failing render is refused is the owner's call (T-159 step 2).

Inputs, as Ruler's own callers pass them (Ruler tests/run_regression.py: visibility_qa(img, out, mask, fronts, occ,
handles)):
- orig / out: the photo and the final render array (the one assert_no_bleed checks), same size.
- paint_mask: the render's returned mask (YuvalRenderEngine.render: the engine's paint mask after the D-47, D-115,
  occluder, hidden, seam-gap and worktop cuts) - the pixels the render painted.
- fronts: (id, mask) of every front the render paints, from the same map the render used: `clip_plinths` (T-147) on
  the map, then `engine_map`, then the vendor's own `geom.load` quads (the quads YuvalRenderEngine._areas paints;
  type "front" only, as there - side panels are fronts there; plinths, strips and undersides are not fronts). Mask =
  every pixel the quad touches (same raster as _areas).
- occ: what stands in front of a front and is never painted - the standing occluders the render keeps
  (`standing_occluders`) and the hidden part of a front behind another (`hidden_mask`, I8).
- handles: none. The app's engine removes and redraws the handles, so their pixels are painted too (the same choice as
  the visibility check in Ruler/output/yuval_08/2026-12-02/agent/visqa.py for this engine).
"""
import json
import os
import tempfile

import numpy as np

from engine.visibility_qa import VISIBILITY_DEFAULTS, visibility_qa
from .providers import (_raster, _yuval_engine, clip_plinths, engine_map, hidden_mask, standing_occluders)


def qa_fronts(image_bgr, map_doc):
    """[(front id, bool mask)] of the fronts the render paints, and their quads (photo pixels)."""
    shape = image_bgr.shape
    doc, _ = clip_plinths(image_bgr, map_doc)
    _yuval_engine()
    from geom import load                              # noqa: E402 - our copy (vendor/yuval/agent)
    with tempfile.TemporaryDirectory(prefix="visqa_", ignore_cleanup_errors=True) as tmp:
        mp = os.path.join(tmp, "map_final.json")
        with open(mp, "w", encoding="utf-8") as fh:
            json.dump(engine_map(doc), fh)
        spec = load(mp)
    fronts, quads = [], []
    for f in spec["fronts"]:
        if f.get("type", "front") != "front" or f.get("quad") is None:
            continue
        q = np.asarray(f["quad"], float)
        m = _raster(shape, [q], 4).reshape(shape[0], 4, shape[1], 4).any(axis=(1, 3))
        quads.append(q)
        if m.any():
            fronts.append((str(f.get("id")), m))
    return fronts, quads, doc


def qa_occluders(shape, map_doc, quads):
    occ = np.zeros(shape[:2], bool)
    st = standing_occluders(shape, map_doc.get("occluders"), quads)
    if st is not None:
        occ |= st
    hid = hidden_mask(map_doc, shape)
    if hid is not None:
        occ |= hid
    return occ


def measure(image_bgr, map_doc, out, mask, cfg=None):
    """(rows, summary) of Ruler's visibility rule on one app render. Report only: never raises on a failing front."""
    fronts, quads, doc = qa_fronts(image_bgr, map_doc)
    occ = qa_occluders(image_bgr.shape, doc, quads)
    handles = np.zeros(image_bgr.shape[:2], bool)
    return visibility_qa(image_bgr, out, mask.astype(bool), fronts, occ, handles, cfg)


__all__ = ["VISIBILITY_DEFAULTS", "measure", "qa_fronts", "qa_occluders"]
