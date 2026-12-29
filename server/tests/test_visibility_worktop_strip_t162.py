"""T-162 (D-313, owner 2026-12-29): the on-screen visibility check leaves out the worktop strip.

On each front the T-144 worktop band step trims, the band's own pixels are taken out of that front's mask before Ruler's
rule runs (cloud/visibility_report.py, app side). The copied rule (engine/visibility_qa.py) and its numbers are unchanged.

- (a) the trimmed fronts pass: synthetic T-144 kitchen (B1 / B2 failed at 90 % coverage before T-162) and the owner's
  high-angle render (B10 97.99 %, B11 97.43 % / 1.37 pt before; skipped where the git-ignored photo is absent, as the
  T-144 / T-148 tests; the photo is never in git);
- (b) an UNTRIMMED front with the same gap (same pixels, same size and place as the band) still fails;
- (c) a gap outside the strip on a trimmed front still fails;
- a front that is not trimmed is measured exactly as before; the band's pixels on a trimmed front never count;
- the numbers equal Ruler's (98 %, 1.0 pt, 2.0 pt, 4 pt2, 100 pt), read from Ruler's own file where it is on this PC.

Synthetic arrays and the fake renderer, $0. Run from server/:
    .venv/Scripts/python -m unittest tests.test_visibility_worktop_strip_t162 -v
"""
import ast
import copy
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cloud.visibility_report as vr  # noqa: E402
import engine.visibility_qa as vq  # noqa: E402
from cloud.providers import FakeRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from tests.test_worktop_band_t144 import kitchen, kitchen_map  # noqa: E402

RULER_QA = Path(r"C:\DIR\AIDIR\Ruler\engine\qa.py")
COLOR = "#3B536B"


def _old(img, m, out, mask):
    """The T-159 measurement (no strip left out)."""
    with mock.patch.object(vr, "worktop_strip", lambda i, d: (None, set())):
        return vr.measure(img, m, out, mask)


def _row(rows, fid):
    return next(r for r in rows if r["id"] == fid)


class _Kitchen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img, cls.m = kitchen(), kitchen_map()
        cls.out, cls.mask, cls.info = FakeRenderEngine().render(cls.img, cls.m, COLOR)
        assert_no_bleed(cls.img, cls.out, cls.mask)
        cls.trimmed = sorted(t["id"] for t in cls.info["worktop_band"]["trimmed"])
        fr, _, doc = vr.qa_fronts(cls.img, cls.m)
        cls.keep, _ = vr.worktop_strip(cls.img, doc)
        cls.fm = dict(fr)


class TestTrimmedFrontsPass(_Kitchen):
    def test_a_trimmed_fronts_failed_before_and_pass_now(self):
        self.assertEqual(self.trimmed, ["B1", "B2"])
        old, _ = _old(self.img, self.m, self.out, self.mask)
        rows, s = vr.measure(self.img, self.m, self.out, self.mask)
        for fid in self.trimmed:
            with self.subTest(fid):
                self.assertFalse(_row(old, fid)["pass"])                 # T-159: the strip counted as unpainted
                self.assertTrue(_row(rows, fid)["pass"], _row(rows, fid)["reasons"])
                self.assertGreater(s["worktop_strip_px"][fid], 0)
        self.assertEqual(sorted(s["worktop_strip_px"]), self.trimmed)    # only the trimmed fronts

    def test_only_the_band_is_left_out(self):
        seen = {}

        def spy(orig, out, pm, fronts, occ, handles, cfg=None):
            seen.update(fronts)
            return vq.visibility_qa(orig, out, pm, fronts, occ, handles, cfg)
        with mock.patch.object(vr, "visibility_qa", spy):
            vr.measure(self.img, self.m, self.out, self.mask)
        for fid, m in self.fm.items():
            with self.subTest(fid):
                if fid in self.trimmed:
                    self.assertEqual(int((seen[fid] & self.keep).sum()), 0)                  # no band pixel counts
                    self.assertTrue(np.array_equal(seen[fid], m & ~self.keep))               # nothing else removed
                else:
                    self.assertTrue(np.array_equal(seen[fid], m))


class TestStillFails(_Kitchen):
    def test_b_untrimmed_front_with_the_same_gap_fails(self):
        """B1 without its group is not trimmed (T-144: grouped base fronts only); same render pixels, same gap."""
        m2 = copy.deepcopy(self.m)
        next(f for f in m2["fronts"] if f["id"] == "B1").pop("group")
        fr2, _, doc2 = vr.qa_fronts(self.img, m2)
        _, ids2 = vr.worktop_strip(self.img, doc2)
        self.assertNotIn("B1", ids2)
        self.assertTrue(np.array_equal(dict(fr2)["B1"], self.fm["B1"]))        # same front
        gap = self.fm["B1"] & self.keep
        self.assertGreater(int(gap.sum()), 1000)
        self.assertFalse(self.mask[gap].any())                                 # the same unpainted strip
        rows, s = vr.measure(self.img, m2, self.out, self.mask)
        r = _row(rows, "B1")
        self.assertFalse(r["pass"])
        self.assertTrue(any("coverage" in x for x in r["reasons"]), r["reasons"])
        self.assertNotIn("B1", s["worktop_strip_px"])

    def test_c_gap_outside_the_strip_on_a_trimmed_front_fails(self):
        out, mask = self.out.copy(), self.mask.copy()
        hole = np.zeros_like(mask)
        hole[760:775, 400:415] = True                     # 15 x 15 pt in B1's face, far below the band (y 640-662)
        self.assertFalse((hole & self.keep).any())
        self.assertTrue((hole <= self.fm["B1"]).all())
        out[hole], mask[hole] = self.img[hole], False
        rows, _ = vr.measure(self.img, self.m, out, mask)
        r = _row(rows, "B1")
        self.assertFalse(r["pass"])
        self.assertGreaterEqual(r["holes_visible"], 1, r)
        self.assertTrue(_row(rows, "B2")["pass"])

    def test_c_wide_rim_outside_the_strip_on_a_trimmed_front_fails(self):
        out, mask = self.out.copy(), self.mask.copy()
        rim = np.zeros_like(mask)
        rim[700:870, 200:206] = True                      # 6 pt unpainted along B1's left edge, below the band
        self.assertFalse((rim & self.keep).any())
        rim &= self.fm["B1"]
        out[rim], mask[rim] = self.img[rim], False
        rows, _ = vr.measure(self.img, self.m, out, mask)
        self.assertFalse(_row(rows, "B1")["pass"], _row(rows, "B1"))


class TestOthersUnchanged(_Kitchen):
    def test_untrimmed_fronts_measured_exactly_as_before(self):
        old, so = _old(self.img, self.m, self.out, self.mask)
        rows, s = vr.measure(self.img, self.m, self.out, self.mask)
        for r0 in old:
            if r0["id"] in self.trimmed:
                continue
            with self.subTest(r0["id"]):
                self.assertEqual(_row(rows, r0["id"]), r0)
        self.assertEqual(so["worktop_strip_px"], {})

    def test_band_pixels_never_count(self):
        """Painting the band back, or leaving it photo, gives the trimmed fronts the same coverage and pass."""
        band = self.keep & (self.fm["B1"] | self.fm["B2"])
        out, mask = self.out.copy(), self.mask.copy()
        out[band], mask[band] = (59, 83, 107), True
        a, _ = vr.measure(self.img, self.m, self.out, self.mask)
        b, _ = vr.measure(self.img, self.m, out, mask)
        for fid in self.trimmed:
            with self.subTest(fid):
                ra, rb = _row(a, fid), _row(b, fid)
                self.assertEqual((ra["pass"], ra["coverage_pct"], ra["holes_visible"]),
                                 (rb["pass"], rb["coverage_pct"], rb["holes_visible"]))

    def test_no_band_no_change(self):
        """A map where nothing is trimmed: the fronts handed to the rule are the very same objects."""
        fr = [("X", np.ones((4, 4), bool))]
        self.assertIs(vr.leave_out_strip(fr, None, {"X"})[0], fr)
        self.assertIs(vr.leave_out_strip(fr, np.ones((4, 4), bool), set())[0], fr)

    def test_band_step_error_leaves_the_measurement_as_before(self):
        with mock.patch("engine.worktop_band.worktop_band", side_effect=ValueError("x")):
            self.assertEqual(vr.worktop_strip(self.img, self.m), (None, set()))

    def test_log_line_names_the_strip(self):
        with self.assertLogs("ruler.engine.visibility", "INFO") as cm:
            vr.log_report("j1", self.img, self.m, self.out, self.mask)
        line = "\n".join(cm.output)
        self.assertIn("worktop strip left out B1:", line)
        json.dumps(vr.measure(self.img, self.m, self.out, self.mask)[1])


class TestNumbersUnchanged(unittest.TestCase):
    WANT = {"view_long_pt": 1366, "rim_pt_max": 1.0, "rim_pt_max_lowcontrast": 2.0, "low_contrast_dE": 10.0,
            "hole_min_area_pt2": 4.0, "hole_visible_dE": 10.0, "large_front_pt": 100.0, "large_coverage_pct": 98.0,
            "rim_percentile": 95, "rim_door_only": True}

    def test_defaults_are_the_approved_numbers(self):
        self.assertEqual(vq.VISIBILITY_DEFAULTS, self.WANT)
        self.assertIs(vr.VISIBILITY_DEFAULTS, vq.VISIBILITY_DEFAULTS)

    @unittest.skipUnless(RULER_QA.is_file(), "Ruler repo not on this PC")
    def test_defaults_equal_rulers_file(self):
        tree = ast.parse(RULER_QA.read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.Assign) and
                    getattr(n.targets[0], "id", None) == "VISIBILITY_DEFAULTS")
        self.assertEqual(ast.literal_eval(node.value), vq.VISIBILITY_DEFAULTS)

    def test_measure_passes_no_override(self):
        seen = {}

        def spy(*a, **k):
            seen["cfg"] = a[6] if len(a) > 6 else k.get("cfg")
            return [], {"fronts": 0, "pass": 0, "fail": 0, "max_rim_pt": 0.0}
        img, m = kitchen(), kitchen_map()
        out, mask, _ = FakeRenderEngine().render(img, m, COLOR)
        with mock.patch.object(vr, "visibility_qa", spy):
            vr.measure(img, m, out, mask)
        self.assertIsNone(seen["cfg"])


OWN = os.environ.get("RULER_OWN_DATA", r"C:\DIR\AIDIR\ruler-app\data\own-kitchen")
PHOTO = os.path.join(OWN, "demo-tests", "2026-12-27_high-angle", "photo_chat-copy.jpg")
MAP = os.path.join(OWN, "bench_d42", "t142", "hiangle_t143c_map.json")


@unittest.skipUnless(os.path.isfile(PHOTO) and os.path.isfile(MAP), "owner's high-angle photo not here (git-ignored)")
class TestOwnHighAngle(unittest.TestCase):
    """(a) The T-159 step-1 render (test_render_plinth_tone_t148, probe colour #C8C6C2): B10 / B11 failed only on the
    worktop strip; with the strip left out every front passes. One real (local, $0) engine render."""
    @classmethod
    def setUpClass(cls):
        import cv2
        from cloud.providers import YuvalRenderEngine
        cls.img = cv2.imread(PHOTO)
        with open(MAP, encoding="utf-8") as fh:
            cls.map = json.load(fh)
        cls.out, cls.mask, cls.info = YuvalRenderEngine(timeout_s=900).render(cls.img, cls.map, "#C8C6C2")

    def test_b10_b11_failed_before_and_pass_now(self):
        old, _ = _old(self.img, self.map, self.out, self.mask)
        rows, s = vr.measure(self.img, self.map, self.out, self.mask)
        for fid in ("B10", "B11"):
            with self.subTest(fid):
                self.assertFalse(_row(old, fid)["pass"])
                self.assertTrue(_row(rows, fid)["pass"], _row(rows, fid))
                self.assertIn(fid, s["worktop_strip_px"])
        self.assertEqual(s["fail"], 0, [(r["id"], r["reasons"]) for r in rows if not r["pass"]])
        trimmed = {t["id"] for t in self.info["worktop_band"]["trimmed"]}
        self.assertEqual(set(s["worktop_strip_px"]), trimmed)
        for r0 in old:
            if r0["id"] not in trimmed:
                self.assertEqual(_row(rows, r0["id"]), r0)


if __name__ == "__main__":
    unittest.main()
