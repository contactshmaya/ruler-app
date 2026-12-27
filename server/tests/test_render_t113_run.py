"""T-113 follow-up (owner's verdict on the real render, points 6 and 1): (6) an old board joint across the plinth - a
thin dark line in the photo - must not come out as a dark stripe in the new colour (`render.RULER_PLINTH_JOINT_FILL`);
(1) the pieces of one plinth run (Ruler T9p r4 splits a plinth where the fronts' bottoms step; the pieces keep one
"run" id) are lit as one plinth, so they do not differ (`render.RULER_PLINTH_RUN_LIGHT`; own_075318: the piece under W1
rendered L 79 against 66). Separate plinths keep their own light. Synthetic kitchen only, $0.
Tests 1 and 2 fail on 5f78d31 (T-113 b): joint dip 10 L, run step 4.9 L."""
import copy
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YUVAL_AGENT, YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from tests.test_render_t084 import PLINTH, plinth_case  # noqa: E402

if YUVAL_AGENT not in sys.path:
    sys.path.insert(0, YUVAL_AGENT)
import render as R  # noqa: E402

GRAPHITE = "#5C5F66"
X0, Y0, X1, Y1 = PLINTH


def _L(bgr):
    px = np.asarray(bgr, np.float32).reshape(-1, 1, 3) / 255.0
    return cv2.cvtColor(px, cv2.COLOR_BGR2LAB).reshape(-1, 3)[:, 0]


def _split(m, run_b="K1"):
    """K1 split at x 501 (under B4's side) into K1 + K2; run_b: K2's run id."""
    s = copy.deepcopy(m)
    s["lines"]["KM"] = [[501, 0], [501, 900]]
    k = next(f for f in s["fronts"] if f["id"] == "K1")
    k["sides"], k["run"] = ["KT", "KM", "KB", "KL"], "K1"
    s["fronts"].append({"id": "K2", "type": "plinth", "kind": "plinth", "run": run_b,
                        "sides": ["KT", "KR", "KB", "KM"]})
    return s


def _halves(out):
    band = out[Y0 + 6:Y1 - 6]
    return float(np.median(_L(band[:, 420:495]))), float(np.median(_L(band[:, 510:600])))


class TestJointNotAStripe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img, cls.map = plinth_case()
        cls.img[Y0:Y1, 398:401] = (8, 12, 16)                       # an old board joint, 3 px, near black
        cls.out, cls.mask, _ = YuvalRenderEngine().render(cls.img, cls.map, GRAPHITE)

    def test_1_joint_takes_the_light_beside_it(self):
        band = self.out[Y0 + 6:Y1 - 6]
        col = np.array([np.median(_L(band[:, x])) for x in range(370, 430)])
        side = float(np.median(np.r_[col[:15], col[-15:]]))
        self.assertLess(side - float(col.min()), 2.0, (side, col.min()))

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)


class TestRunLitAsOne(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        img, m = plinth_case()
        img[Y0:Y1, X0:X1] = (22, 36, 50)                            # a darker kick: its shade is not at the clip
        cls.img = img
        eng = YuvalRenderEngine()
        cls.one = _halves(eng.render(img, m, GRAPHITE)[0])
        cls.out, cls.mask, _ = eng.render(img, _split(m), GRAPHITE)
        cls.runh = _halves(cls.out)
        cls.sep = _halves(eng.render(img, _split(m, run_b="K2"), GRAPHITE)[0])

    def test_2_pieces_of_one_run_do_not_differ(self):
        self.assertLess(abs(self.runh[0] - self.runh[1]), 1.0, self.runh)
        self.assertLess(max(abs(a - b) for a, b in zip(self.runh, self.one)), 1.0, (self.runh, self.one))

    def test_separate_plinths_keep_their_own_light(self):
        self.assertGreater(abs(self.sep[0] - self.sep[1]), 2.0, self.sep)     # unchanged behaviour (T-113 b)

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)


class TestBayColumnsUnderTheRun(unittest.TestCase):
    """T-113 follow-up r7 (owner's eye on the synced render, own_075318: the plinth through the open shelf bay came out
    92 vs 70 beside the drawer-run plinth and lighter than the fronts above): in a run, the columns with no front
    directly above (an open bay: the photo's kick there is lit more) take the run's light under its fronts as their
    cap (`render.RULER_PLINTH_BAY_CAP`). Here B2 / B3 are gone (an open bay x 301-501) and the photo's kick in the bay is
    lighter. Fails on 4c21e56: bay L 38.4 vs 24.0 beside it."""

    @classmethod
    def setUpClass(cls):
        img, m = plinth_case()
        img[Y0:Y1, X0:X1] = (22, 36, 50)
        img[Y0:Y1, 301:501] = (60, 95, 130)                         # the kick in the open bay: more light
        m["fronts"] = [f for f in m["fronts"] if f["id"] not in ("B2", "B3")]
        cls.img, cls.map = img, _split(m)                           # K1 | K2 at x 501, one run
        cls.out, cls.mask, _ = YuvalRenderEngine().render(cls.img, cls.map, GRAPHITE)

    def test_3_bay_not_lighter_than_the_run_beside_it(self):
        band = self.out[Y0 + 6:Y1 - 6]
        bay = float(np.median(_L(band[:, 320:480])))
        beside = max(float(np.median(_L(band[:, 120:280]))), float(np.median(_L(band[:, 520:680]))))
        self.assertLessEqual(bay, beside + 1.0, (bay, beside))

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)


class TestBayMeetsItsNeighbours(unittest.TestCase):
    """T-113 follow-up r7b (own_075318 PL1, and own_hob_low after r7): the plinth carried through the open bay is its
    own plinth (own run, own divisor - a shared run made two separate boards keep their photo difference: own_hob_low
    PL1 44 vs PL2 62). Its bay columns (no front above) are capped at a level ramped between the plinth light on the
    covered columns at each side - its own under the door, the next plinth's beyond the joint - so it meets both
    without a step. K1 x 100-501 (B1 above x 100-301, open bay x 301-501), K2 x 501-700 its own run. Fails on edd8384:
    the bay is K1's alone, uncapped."""

    @classmethod
    def setUpClass(cls):
        img, m = plinth_case()
        img[Y0:Y1, X0:X1] = (22, 36, 50)
        img[Y0:Y1, 301:501] = (60, 95, 130)                         # the kick in the open bay: more light
        m["fronts"] = [f for f in m["fronts"] if f["id"] not in ("B2", "B3")]
        cls.img, cls.map = img, _split(m, run_b="K2")               # K1 | K2 at x 501, separate runs
        cls.out, cls.mask, _ = YuvalRenderEngine().render(cls.img, cls.map, GRAPHITE)
        band = cls.out[Y0 + 6:Y1 - 6]
        cls.col = np.array([float(np.median(_L(band[:, x]))) for x in range(cls.out.shape[1])])

    def test_4_bay_not_lighter_than_beside(self):
        c = self.col
        bay = float(np.median(c[320:480]))
        beside = max(float(np.median(c[120:280])), float(np.median(c[520:680])))
        self.assertLessEqual(bay, beside + 1.0, (bay, beside))

    def test_5_no_step_at_the_joint_or_the_bay_edge(self):
        c = self.col
        self.assertLess(abs(float(np.median(c[488:498])) - float(np.median(c[504:514]))), 2.0)   # joint K1 | K2
        self.assertLess(abs(float(np.median(c[288:298])) - float(np.median(c[304:314]))), 2.0)   # door | bay

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)


class TestEngineMapKeepsRun(unittest.TestCase):
    def test_run_on_plinths_only(self):
        from cloud.providers import engine_map
        _, m = plinth_case()
        s = _split(m)
        next(f for f in s["fronts"] if f["id"] == "B1")["run"] = "X"
        fr = {f["id"]: f for f in engine_map(s)["fronts"]}
        self.assertEqual((fr["K1"].get("run"), fr["K2"].get("run")), ("K1", "K1"))
        self.assertNotIn("run", fr["B1"])


class TestSwitches(unittest.TestCase):
    def test_on(self):
        self.assertTrue(R.RULER_PLINTH_JOINT_FILL)
        self.assertTrue(R.RULER_PLINTH_RUN_LIGHT)
        self.assertTrue(R.RULER_PLINTH_NEVER_LIGHTER)
        self.assertTrue(R.RULER_PLINTH_BAY_CAP)


if __name__ == "__main__":
    unittest.main()
