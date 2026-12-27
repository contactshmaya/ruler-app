"""T-144 (the D-288 twin): a front is never painted over the worktop above it - the worktop wins.

On the owner's high-angle photo (T-139 point 4) the automatic map put the top line of the right run's top fronts on the
worktop's upper front edge, so the render painted the worktop's lip as part of the doors. The render keeps the photo in
that band (cloud/providers.keep_worktop, engine/worktop_band.py); the map and the quote are not changed; the job lists
every trimmed front with its trimmed height and carries a flag where the guard refused.

Synthetic kitchens only (drawn rectangles), $0. A second test runs on the owner's photo from the git-ignored data folder
and is skipped where it is absent (CI); the photo is never in git.
Before T-144 the fake renderer painted the whole lip (TestLipKept fails: the band is in the paint mask)."""
import copy
import json
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import providers  # noqa: E402
from cloud.providers import FakeRenderEngine, paints  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402

W, H = 1366, 900                       # a 1366-wide photo: view px = photo px
WALL, TOP, LIP, LINE, FACE = (175, 185, 190), (130, 150, 200), (115, 135, 185), (60, 65, 80), (225, 228, 230)
EDGE_Y, FACE_Y, BOTTOM_Y = 640, 662, 880        # worktop's upper front edge, face top, fronts' bottom


def kitchen(lip_px=22, seed=3):
    """Worktop top surface (y 560-640), its lip (640 .. face_y - 2), a dark line under the lip, white faces below; a
    wall unit (x 200-600, y 100-400) with a worktop-coloured strip over its top line."""
    rng = np.random.default_rng(seed)
    img = np.full((H, W, 3), WALL, np.uint8)
    fy = EDGE_Y + lip_px
    img[560:EDGE_Y] = TOP
    img[EDGE_Y:fy - 2] = LIP
    img[fy - 2:fy] = LINE
    img[fy:BOTTOM_Y, 150:1360] = FACE
    img[100:125, 200:600] = TOP                       # the wall unit's "lip": must never be cut (group U)
    img[125:400, 200:600] = FACE
    return np.clip(img.astype(int) + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)


def L(a, b):
    return [[float(a[0]), float(a[1])], [float(b[0]), float(b[1])]]


def kitchen_map(top_y=EDGE_Y):
    lines = {"TT": L((0, top_y), (W, top_y)), "BB": L((0, BOTTOM_Y), (W, BOTTOM_Y)),
             "V0": L((200, 0), (200, H)), "V1": L((601.5, 0), (601.5, H)), "V2": L((1100, 0), (1100, H)),
             "V3": L((1150, 0), (1150, H)), "V4": L((1250, 0), (1250, H)), "V5": L((1260, 0), (1260, H)),
             "V6": L((1350, 0), (1350, H)), "TT2": L((0, top_y), (W, top_y)), "T5": L((0, 560), (W, 560)),
             "TT3": L((0, top_y), (W, top_y)),
             "UT": L((0, 100), (W, 100)), "UB": L((0, 400), (W, 400))}
    fronts = [{"id": "B1", "kind": "door", "group": "B", "sides": ["TT", "V1", "BB", "V0"]},
              {"id": "B2", "kind": "door", "group": "B", "sides": ["TT", "V2", "BB", "V1"]},
              {"id": "N1", "kind": "door", "sides": ["TT3", "V4", "BB", "V3"]},                   # no group: untouched
              {"id": "B4", "kind": "door", "group": "B", "sides": ["TT2", "V6", "BB", "V5"]},     # line shared with B5
              {"id": "B5", "kind": "drawer", "group": "B", "sides": ["T5", "V6", "TT2", "V5"]},
              {"id": "U1", "kind": "door", "group": "U", "sides": ["UT", "V1", "UB", "V0"]}]
    return {"lines": lines, "fronts": fronts}


def box(x0, y0, x1, y1):
    b = np.zeros((H, W), bool)
    b[y0:y1, x0:x1] = True
    return b


def render_without_step(img, m):
    with mock.patch.object(providers, "keep_worktop", lambda i, o, k, d: (o, k, 0, {"trimmed": [], "refused": []})):
        return FakeRenderEngine().render(img, m, "#3B536B")


class TestLipKept(unittest.TestCase):
    """The lip of a top-row base front is the photo; the face under it is painted; nothing else changes."""
    @classmethod
    def setUpClass(cls):
        cls.img, cls.m = kitchen(), kitchen_map()
        cls.out, cls.mask, cls.info = FakeRenderEngine().render(cls.img, cls.m, "#3B536B")
        cls.out0, cls.mask0, _ = render_without_step(cls.img, cls.m)

    def test_lip_band_is_the_photo(self):
        lip = box(210, EDGE_Y + 1, 1090, FACE_Y - 1)
        self.assertEqual(int((self.mask & lip).sum()), 0, "worktop lip pixels still painted")
        self.assertTrue(np.array_equal(self.out[lip], self.img[lip]))
        self.assertTrue(self.mask0[lip].all())                         # without the step it was painted

    def test_face_still_painted(self):
        face = box(210, FACE_Y + 3, 1090, BOTTOM_Y - 5)
        self.assertTrue(self.mask[face].all())

    def test_cut_downward_only_inside_the_front(self):
        removed = self.mask0 & ~self.mask
        allowed = box(200, EDGE_Y - 3, 1101, FACE_Y + 2)              # top line (and its 3 px edge band) .. face top
        self.assertEqual(int((removed & ~allowed).sum()), 0)
        self.assertTrue((~self.mask | self.mask0).all())              # never adds paint
        same = ~removed
        self.assertTrue(np.array_equal(self.out[same], self.out0[same]))

    def test_bleed_still_zero(self):
        assert_no_bleed(self.img, self.out, self.mask)

    def test_report_lists_trimmed_fronts_with_height(self):
        wt = self.info["worktop_band"]
        ids = sorted(t["id"] for t in wt["trimmed"])
        self.assertEqual(ids, ["B1", "B2"])
        for t in wt["trimmed"]:
            self.assertAlmostEqual(t["trimmed_height_px"], FACE_Y - EDGE_Y, delta=2.0)
            self.assertGreater(t["cut_px"], 0)
        self.assertEqual(wt["refused"], [])
        self.assertEqual(self.info["worktop_px"], int((self.mask0 & ~self.mask).sum()))
        json.dumps(wt)                                                 # goes into the job result as is

    def test_never_wall_units_ungrouped_or_shared_lines(self):
        for fid, (x0, x1) in {"U1": (205, 595), "N1": (1155, 1245), "B4": (1265, 1345)}.items():
            with self.subTest(fid):
                y0, y1 = (100, 130) if fid == "U1" else (EDGE_Y - 3, FACE_Y + 3)
                b = box(x0, y0, x1, y1)
                self.assertTrue(np.array_equal(self.mask[b], self.mask0[b]))

    def test_map_not_changed(self):
        m = kitchen_map()
        before = copy.deepcopy(m)
        FakeRenderEngine().render(self.img, m, "#3B536B")
        self.assertEqual(m, before)


class TestGuard(unittest.TestCase):
    def test_top_line_on_the_face_changes_nothing(self):
        img, m = kitchen(), kitchen_map(top_y=FACE_Y)
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        out0, mask0, _ = render_without_step(img, m)
        self.assertTrue(np.array_equal(mask, mask0) and np.array_equal(out, out0))
        self.assertEqual(info["worktop_band"], {"trimmed": [], "refused": []})

    def test_band_over_the_bound_is_refused_and_flagged(self):
        img, m = kitchen(lip_px=50), kitchen_map()                     # 50 view px > MAX_VIEW_PX (25)
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        out0, mask0, _ = render_without_step(img, m)
        self.assertTrue(np.array_equal(mask, mask0) and np.array_equal(out, out0))   # nothing changes
        wt = info["worktop_band"]
        self.assertEqual(wt["trimmed"], [])
        self.assertEqual(sorted(r["id"] for r in wt["refused"]), ["B1", "B2"])
        self.assertTrue(all(r["why"] == "band_too_high" for r in wt["refused"]))

    def test_bounds_are_the_documented_ones(self):
        from engine import worktop_band as wb
        self.assertEqual((wb.MAX_VIEW_PX, wb.MAX_H_SHARE, wb.MIN_AGREE, wb.MAX_RMS_VIEW, wb.MAX_OCC),
                         (25.0, 0.15, 0.6, 2.0, 0.25))
        self.assertEqual((wb.MIN_VIEW_PX, wb.SAFE_VIEW_PX), (4.0, 1.5))   # dead band; the cut stops short of the face

    def test_fronts_without_group_never_trimmed(self):
        """Hand / owner-verified maps carry no groups: none of their fronts is ever trimmed, whatever the line looks
        like (here every base front sits on a clean 22 px lip that a group-B front would lose)."""
        img, m = kitchen(), kitchen_map()
        for f in m["fronts"]:
            f.pop("group", None)
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        out0, mask0, _ = render_without_step(img, m)
        self.assertTrue(np.array_equal(mask, mask0) and np.array_equal(out, out0))
        self.assertEqual(info["worktop_band"], {"trimmed": [], "refused": []})
        self.assertEqual(info["worktop_px"], 0)


class TestNeverShowsOldFace(unittest.TestCase):
    """Owner's eye (T-144, 075318 C3a): where the face starts higher than the fitted line (here: x 210-350, 10 px
    higher at the front's left end), the straight cut would uncover old face - those pixel columns are painted back
    from the face down."""
    def test_face_columns_painted_back(self):
        img, m = kitchen(), kitchen_map()
        img[FACE_Y - 12:FACE_Y, 205:262] = LINE                        # the lip's dark line, 10 px higher here
        img[FACE_Y - 10:FACE_Y, 205:262] = FACE
        out0, mask0, _ = render_without_step(img, m)
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        self.assertTrue(mask[box(206, FACE_Y - 9, 261, FACE_Y)].all(), "old face uncovered")
        self.assertTrue(np.array_equal(out[box(206, FACE_Y - 9, 261, FACE_Y)], out0[box(206, FACE_Y - 9, 261, FACE_Y)]))
        lip = box(206, EDGE_Y + 1, 261, FACE_Y - 13)
        self.assertEqual(int((mask & lip).sum()), 0)                   # the lip above it is still the photo
        self.assertEqual(int((mask & box(400, EDGE_Y + 1, 1090, FACE_Y - 1)).sum()), 0)
        assert_no_bleed(img, out, mask)
        self.assertIn("B1", [t["id"] for t in info["worktop_band"]["trimmed"]])


class TestJobResult(unittest.TestCase):
    """The render job records the trimmed fronts with their height, and a flag where the guard refused."""
    def test_job_result_carries_report_and_flag(self):
        from tests.test_cloud_api import ApiCase, rid
        rep = {"trimmed": [{"id": "B1", "trimmed_height_px": 21.0, "trimmed_height_median_px": 20.0,
                            "trimmed_height_view_px": 21.0, "method": "colour", "agree": 1.0, "rms_px": 0.4,
                            "cut_px": 9000}],
               "refused": [{"id": "B2", "why": "band_too_high", "band_px_max": 55.0}]}

        class Case(ApiCase):
            def runTest(self):
                self.make()
                ph, _ = self.mapped_photo()
                with mock.patch.object(providers, "keep_worktop", lambda i, o, k, d: (o, k, 0, rep)):
                    r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                                 "color": "#3b536b"})
                    self.assertEqual(r.status_code, 202, r.content)
                    self.drain()
                j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
                self.assertEqual(j["status"], "done", j)
                self.assertEqual(j["result"]["worktop_band"]["trimmed"], rep["trimmed"])
                self.assertEqual(j["result"]["worktop_band"]["refused"], [{"id": "B2", "why": "band_too_high"}])
                self.assertEqual(j["result"]["flags"], ["worktop_band_refused"])

        res = unittest.TextTestRunner(stream=open(os.devnull, "w")).run(Case())
        self.assertTrue(res.wasSuccessful(), [str(e[1]) for e in res.failures + res.errors])


OWN = r"C:\DIR\AIDIR\ruler-app\data\own-kitchen"
PHOTO = os.path.join(OWN, "demo-tests", "2026-12-27_high-angle", "photo_chat-copy.jpg")
MAP = os.path.join(OWN, "bench_d42", "t139", "hiangle_map.json")


@unittest.skipUnless(os.path.isfile(PHOTO) and os.path.isfile(MAP), "owner's high-angle photo not here (git-ignored)")
class TestOwnHighAngle(unittest.TestCase):
    """The owner's high-angle photo with the T-139 map: the right run's top fronts B7 / B10 / B11 lose their lip band
    (measured lip + its dark line 10-22 px, T-144 card); the left run's B1 / B3 (top line on the face) do not change."""
    def test_right_run_trimmed(self):
        import cv2
        from engine.worktop_band import worktop_band
        img = cv2.imread(PHOTO)
        with open(MAP, encoding="utf-8") as fh:
            m = json.load(fh)
        keep, rep = worktop_band(img, m, paints)
        got = {t["id"]: t for t in rep["trimmed"]}
        for fid in ("B7", "B10", "B11"):
            with self.subTest(fid):
                self.assertIn(fid, got)
                self.assertGreaterEqual(got[fid]["trimmed_height_px"], 8.0)
                self.assertLessEqual(got[fid]["trimmed_height_view_px"], 25.0)
        self.assertNotIn("B1", got)
        self.assertNotIn("B3", got)
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        assert_no_bleed(img, out, mask)
        self.assertGreater(info["worktop_px"], 0)


if __name__ == "__main__":
    unittest.main()
