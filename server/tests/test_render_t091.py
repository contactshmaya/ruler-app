"""T-091: the grain is stable per element (RULER-APP in our copy of Yuval's renderer, `render.RULER_GRAIN_PER_ELEMENT`).
Yuval's renderer seeded the grain from the photo + the WHOLE map (then + the element's index), so adding a plinth or
moving one door re-rolled the grain on every other front (web010: p95 4 levels on all fronts, mean ~0). Now each
element's grain comes from the photo + its own id + its own geometry. Synthetic kitchen only, $0.
"""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_cloud_api import synthetic_kitchen  # noqa: E402
from tests.test_yuval_render import H, W, inner, synthetic_map  # noqa: E402

COLOR = "#3B536B"
PLINTH = (100, 532, 700, 575)                                   # under B1-B3 (base run bottom y 530)


def with_plinth(m):
    m = copy.deepcopy(m)
    x0, y0, x1, y1 = PLINTH
    m["lines"].update({"KT": [[0, y0], [W, y0]], "KB": [[0, y1], [W, y1]],
                       "KL": [[x0, 0], [x0, H]], "KR": [[x1, 0], [x1, H]]})
    m["fronts"].append({"id": "K1", "type": "plinth", "kind": "plinth", "sides": ["KT", "KR", "KB", "KL"]})
    return m


def door_moved(m):
    """U3's right side 6 px further right (the line it shares with the glass U4 is copied for U3 only)."""
    m = copy.deepcopy(m)
    (ax, ay), (bx, by) = m["lines"]["V3"]
    m["lines"]["V3b"] = [[ax + 6, ay], [bx + 6, by]]
    u3 = next(f for f in m["fronts"] if f["id"] == "U3")
    u3["sides"] = [u3["sides"][0], "V3b", u3["sides"][2], u3["sides"][3]]
    return m


class TestGrainStablePerElement(unittest.TestCase):
    @staticmethod
    def noisy():
        img = synthetic_kitchen(W, H).astype(np.float32)          # with the photo noise a phone photo has: the
        img += np.random.default_rng(0).normal(0, 3.0, img.shape)  # grain is drawn from it (flat = no grain)
        return np.clip(img, 0, 255).astype(np.uint8)

    @classmethod
    def setUpClass(cls):
        cls.img = cls.noisy()
        cls.base = synthetic_map()
        eng = YuvalRenderEngine()
        cls.out0, cls.mask0, _ = eng.render(cls.img, cls.base, COLOR)
        cls.out_pl, cls.mask_pl, _ = eng.render(cls.img, with_plinth(cls.base), COLOR)
        cls.out_mv, cls.mask_mv, _ = eng.render(cls.img, door_moved(cls.base), COLOR)
        cls.q = quads(cls.base)

    def test_zero_bleed(self):
        for out, mask in ((self.out0, self.mask0), (self.out_pl, self.mask_pl), (self.out_mv, self.mask_mv)):
            assert_no_bleed(self.img, out, mask)

    def _same(self, out, ids):
        for fid in ids:
            m = inner(self.q[fid], self.img.shape)
            changed = int(np.any(out[m] != self.out0[m], axis=1).sum())
            self.assertEqual(changed, 0, f"{fid}: {changed} px changed")

    def test_adding_a_plinth_leaves_every_front(self):
        self.assertTrue(np.any(self.out_pl != self.out0))                 # the plinth itself is painted
        self._same(self.out_pl, ("U1", "U2", "U3", "B1", "B2", "B3"))



# ---- the parts themselves (in process, Yuval's modules from vendor/yuval/agent) ----------------------------------------
def _spec(m):
    """the map as the renderer reads it: the engine allow-list, then Yuval's own loader (quads from the lines)"""
    import json
    import tempfile
    from cloud.providers import YUVAL_AGENT, engine_map
    if YUVAL_AGENT not in sys.path:
        sys.path.insert(0, YUVAL_AGENT)
    from geom import load
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "map.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(engine_map(m), fh)
        return load(p)


class TestGrainSeedPerElement(unittest.TestCase):
    """render._prepared: each front's grain field (`noise`) is the same with or without another part in the map."""
    def test_front_grain_unchanged_by_a_plinth_or_a_moved_door(self):
        from cloud.providers import YUVAL_AGENT
        if YUVAL_AGENT not in sys.path:
            sys.path.insert(0, YUVAL_AGENT)
        import render as R
        img = TestGrainStablePerElement.noisy()
        base = synthetic_map()

        def noise(m):
            R._CACHE.clear()
            prep = R._prepared(img, _spec(m), "slab")
            return {r["f"]["id"]: r["noise"] for r in prep["base"]["recs"]} if "base" in prep else \
                {r["f"]["id"]: r["noise"] for r in prep["recs"]}
        n0, n_pl, n_mv = noise(base), noise(with_plinth(base)), noise(door_moved(base))
        for fid in ("U1", "U2", "B1", "B2", "B3"):
            self.assertTrue(np.array_equal(n0[fid], n_pl[fid]), f"{fid} grain re-rolled by a plinth")
            self.assertTrue(np.array_equal(n0[fid], n_mv[fid]), f"{fid} grain re-rolled by moving U3")
        self.assertFalse(np.array_equal(n0["U3"], n_mv["U3"]))           # the moved door's own grain may change


class TestPhotoBaseLeavesExtras(unittest.TestCase):
    """photo_base._photo: a plinth painted right under a base run is not given to the nearest front."""
    def test_plinth_pixels_are_no_front(self):
        from cloud.providers import YUVAL_AGENT
        if YUVAL_AGENT not in sys.path:
            sys.path.insert(0, YUVAL_AGENT)
        import photo_base as PB
        img = TestGrainStablePerElement.noisy()
        spec = _spec(with_plinth(synthetic_map()))
        eng = img.copy()
        for f in spec["fronts"]:
            if f.get("type") in (None, "front", "plinth") and f.get("quote", True) is not False:
                m = np.zeros(img.shape[:2], np.uint8)
                import cv2
                cv2.fillPoly(m, [np.round(np.asarray(f["quad"])).astype(np.int32)], 1)
                eng[m > 0] = (90, 70, 50)
        PB._CACHE.clear()
        S = PB._photo(img, eng, spec, img.shape[1], None, set(), "clean", dict(PB.V3), PB.R10)
        x0, y0, x1, y1 = PLINTH
        band = np.zeros(img.shape[:2], bool)
        band[y0:y0 + 4, x0 + 3:x1 - 3] = True                     # its top rows, within 6 kp px of the base run
        self.assertEqual(int((S["lbl"][band] > 0).sum()), 0)


if __name__ == "__main__":
    unittest.main()
