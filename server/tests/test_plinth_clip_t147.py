"""T-147 (the D-288 mirror): a front never paints over a measured plinth.

On the owner's high-angle photo the automatic map ran door B11 down to the photo border, so its paint covered the
run-on plinth (T-143) at about (1546, 1467). Where the photo shows the front ending on a plinth's top line, the render
copy of the map takes that line as the front's bottom (cloud/providers.clip_plinths, engine/plinth_clip.py); its top
and sides never move, the saved map and the quote are not changed, and where nothing is measured nothing is clipped.

Synthetic kitchens only (drawn rectangles), $0. A second test runs on the owner's photo from the git-ignored data folder
and is skipped where it is absent (CI); the photo is never in git.
Before T-147 the fake renderer painted B1 down to the border (TestClipB11Like fails: the plinth band is in the mask)."""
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
from engine.quads import quads  # noqa: E402

W, H = 1366, 900                       # a 1366-wide photo: view px = photo px
WALL, FACE, PLINTH, FLOOR = (175, 185, 190), (225, 228, 230), (70, 72, 78), (120, 135, 160)
TOP_Y, PL_Y, FL_Y = 300, 800, 850      # fronts' top, plinth top (the doors' real bottom), floor


def kitchen(face_to_border=False, seed=5):
    """Two white doors (x 300-700, 700-1100) over a dark plinth (y 800-850) on the floor. face_to_border: the photo
    shows the left door's face going on down to the photo border (no plinth under it)."""
    rng = np.random.default_rng(seed)
    img = np.full((H, W, 3), WALL, np.uint8)
    img[TOP_Y:PL_Y, 300:1100] = FACE
    img[PL_Y - 2:PL_Y, 300:1100] = (90, 92, 98)          # the thin shadow gap under the doors
    img[PL_Y:FL_Y, 300:1100] = PLINTH
    img[FL_Y:, :] = FLOOR
    if face_to_border:
        img[PL_Y - 2:, 300:700] = FACE
    return np.clip(img.astype(int) + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)


def L(a, b):
    return [[float(a[0]), float(a[1])], [float(b[0]), float(b[1])]]


def kitchen_map(plinth=True):
    """B1 drawn down to the photo border (B_BORDER, a fixed line, as the agent's B11); B2 ends on the plinth's top."""
    lines = {"T": L((0, TOP_Y), (W, TOP_Y)), "B_BORDER": L((0, H - 1), (W, H - 1)), "DB": L((0, PL_Y), (W, PL_Y)),
             "V0": L((300, 0), (300, H)), "V1": L((700, 0), (700, H)), "V2": L((1100, 0), (1100, H)),
             "PL_t": L((0, PL_Y), (W, PL_Y)), "PL_b": L((0, FL_Y), (W, FL_Y))}
    fronts = [{"id": "B1", "kind": "door", "group": "B", "sides": ["T", "V1", "B_BORDER", "V0"]},
              {"id": "B2", "kind": "door", "group": "B", "sides": ["T", "V2", "DB", "V1"]}]
    if plinth:
        fronts.append({"id": "PL1", "type": "plinth", "kind": "plinth", "plinth": "auto", "group": "B",
                       "sides": ["PL_t", "V2", "PL_b", "V0"]})
    return {"lines": lines, "fronts": fronts, "fixed_lines": ["B_BORDER"]}


def box(x0, y0, x1, y1):
    b = np.zeros((H, W), bool)
    b[y0:y1, x0:x1] = True
    return b


def render_without_step(img, m):
    with mock.patch.object(providers, "clip_plinths", lambda i, d: (d, {"clipped": [], "refused": []})):
        return FakeRenderEngine().render(img, m, "#3B536B")


class TestClipB11Like(unittest.TestCase):
    """B1 runs to the photo border over a measured plinth: its paint stops at the plinth's top line."""
    @classmethod
    def setUpClass(cls):
        cls.img, cls.m = kitchen(), kitchen_map()
        cls.saved = copy.deepcopy(cls.m)
        cls.out, cls.mask, cls.info = FakeRenderEngine().render(cls.img, cls.m, "#3B536B")
        cls.out0, cls.mask0, _ = render_without_step(cls.img, cls.m)

    def test_plinth_band_not_painted(self):
        self.assertGreater(int((self.mask0 & box(310, PL_Y + 2, 690, H)).sum()), 0)      # before: painted down
        self.assertEqual(int((self.mask & box(300, PL_Y + 2, 700, H)).sum()), 0)
        self.assertTrue(self.mask[box(310, TOP_Y + 3, 690, PL_Y - 2)].all())             # the face still painted
        assert_no_bleed(self.img, self.out, self.mask)

    def test_report(self):
        got = self.info["plinth_clip"]
        self.assertEqual([c["id"] for c in got["clipped"]], ["B1"])
        c = got["clipped"][0]
        self.assertEqual((c["plinth"], c["was"]), ("PL1", "B_BORDER"))
        self.assertAlmostEqual(c["depth_px"], H - 1 - PL_Y, delta=1.0)
        self.assertGreaterEqual(c["agree"], 0.6)
        self.assertEqual(got["refused"], [])
        json.dumps(got)

    def test_b2_on_the_line_unchanged(self):
        self.assertTrue(np.array_equal(self.mask[box(700, 0, 1100, H)], self.mask0[box(700, 0, 1100, H)]))

    def test_top_and_sides_never_move_saved_map_unchanged(self):
        from engine.plinth_clip import plinth_clip
        new, rep = plinth_clip(self.img, self.m, paints)
        self.assertEqual(self.m, self.saved)                                            # the quote's map
        q0, q1 = quads(self.m)["B1"], quads(new)["B1"]
        np.testing.assert_allclose(q1[:2], q0[:2])                                       # top corners
        g = next(f for f in new["fronts"] if f["id"] == "B1")
        self.assertEqual((g["sides"][0], g["sides"][1], g["sides"][3]), ("T", "V1", "V0"))
        self.assertEqual(new["lines"][g["sides"][2]], self.m["lines"]["PL_t"])
        np.testing.assert_allclose(q1[2:, 1], [PL_Y, PL_Y])                              # bottom on the plinth top


class TestNoPlinth(unittest.TestCase):
    """No plinth in the map: nothing is clipped, the render is exactly as before."""
    def test_no_plinth_no_change(self):
        from engine.plinth_clip import plinth_clip
        img, m = kitchen(), kitchen_map(plinth=False)
        new, rep = plinth_clip(img, m, paints)
        self.assertIs(new, m)
        self.assertEqual(rep, {"clipped": [], "refused": []})
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        out0, mask0, _ = render_without_step(img, m)
        self.assertTrue(np.array_equal(mask, mask0) and np.array_equal(out, out0))
        self.assertGreater(int((mask & box(310, PL_Y + 2, 690, H)).sum()), 0)


class TestNotMeasured(unittest.TestCase):
    """The photo shows the face going on under the plinth's line: not measured, nothing clipped, a refusal reported."""
    def test_face_under_the_line_refused(self):
        img, m = kitchen(face_to_border=True), kitchen_map()
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        out0, mask0, _ = render_without_step(img, m)
        self.assertTrue(np.array_equal(mask, mask0) and np.array_equal(out, out0))
        self.assertEqual(info["plinth_clip"]["clipped"], [])
        self.assertEqual([r["id"] for r in info["plinth_clip"]["refused"]], ["B1"])

    def test_front_without_group_never_clipped(self):
        img, m = kitchen(), kitchen_map()
        for f in m["fronts"]:
            f.pop("group", None)
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        out0, mask0, _ = render_without_step(img, m)
        self.assertTrue(np.array_equal(mask, mask0))
        self.assertEqual(info["plinth_clip"], {"clipped": [], "refused": []})

    def test_wider_than_its_plinth_refused(self):
        """A plinth under only part of the front: the cut would reach beside it, so nothing is clipped."""
        img, m = kitchen(), kitchen_map()
        m["lines"]["V9"] = L((500, 0), (500, H))
        next(f for f in m["fronts"] if f["id"] == "PL1")["sides"][3] = "V9"
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        self.assertEqual(info["plinth_clip"]["clipped"], [])
        self.assertIn("beside the plinth", info["plinth_clip"]["refused"][0]["why"])

    def test_bounds_are_the_documented_ones(self):
        from engine import plinth_clip as pc
        self.assertEqual((pc.MIN_VIEW_PX, pc.TOL_VIEW_PX, pc.MAX_RMS_VIEW, pc.MIN_AGREE, pc.MAX_OCC, pc.MIN_CONTRAST,
                          pc.MAX_H_SHARE, pc.MIN_LEN_VIEW_PX), (4.0, 3.0, 2.0, 0.6, 0.25, 6.0, 0.25, 12.0))


class TestJobResult(unittest.TestCase):
    """The render job records the clipped fronts, and a flag where the guard refused."""
    def test_job_result_carries_report_and_flag(self):
        from tests.test_cloud_api import ApiCase, rid
        rep = {"clipped": [{"id": "B1", "plinth": "PL1", "depth_px": 99.0, "line": "t147_B1_b", "was": "B_BORDER"}],
               "refused": [{"id": "B2", "why": "not straight", "rms_px": 3.1}]}

        class Case(ApiCase):
            def runTest(self):
                self.make()
                ph, _ = self.mapped_photo()
                with mock.patch.object(providers, "clip_plinths", lambda i, d: (d, rep)):
                    r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                                 "color": "#3b536b"})
                    self.assertEqual(r.status_code, 202, r.content)
                    self.drain()
                j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
                self.assertEqual(j["status"], "done", j)
                self.assertEqual(j["result"]["plinth_clip"]["clipped"], rep["clipped"])
                self.assertEqual(j["result"]["plinth_clip"]["refused"], [{"id": "B2", "why": "not straight"}])
                self.assertIn("plinth_clip_refused", j["result"]["flags"])

        res = unittest.TextTestRunner(stream=open(os.devnull, "w")).run(Case())
        self.assertTrue(res.wasSuccessful(), [str(e[1]) for e in res.failures + res.errors])


OWN = r"C:\DIR\AIDIR\ruler-app\data\own-kitchen"
PHOTO = os.path.join(OWN, "demo-tests", "2026-12-27_high-angle", "photo_chat-copy.jpg")
MAP = os.path.join(OWN, "bench_d42", "t142", "hiangle_t143c_map.json")


@unittest.skipUnless(os.path.isfile(PHOTO) and os.path.isfile(MAP), "owner's high-angle photo not here (git-ignored)")
class TestOwnHighAngle(unittest.TestCase):
    """The owner's high-angle photo with the T-142/T-143 map: B11 (drawn to the photo border) stops on PL4's top line,
    so the spot (1546, 1467) is no longer B11's paint; B10 (bottom on that line already) does not change."""
    def test_b11_clipped(self):
        import cv2
        from engine.plinth_clip import plinth_clip
        img = cv2.imread(PHOTO)
        with open(MAP, encoding="utf-8") as fh:
            m = json.load(fh)
        new, rep = plinth_clip(img, m, paints)
        got = {c["id"]: c for c in rep["clipped"]}
        self.assertEqual(list(got), ["B11"])
        self.assertEqual(got["B11"]["plinth"], "PL4")
        self.assertGreater(got["B11"]["depth_px"], 30.0)
        out, mask, info = FakeRenderEngine().render(img, m, "#3B536B")
        assert_no_bleed(img, out, mask)
        q = quads(new)["B11"]
        import cv2 as _cv
        self.assertLess(_cv.pointPolygonTest(np.float32(q).reshape(-1, 1, 2), (1546.0, 1467.0), False), 0)
        np.testing.assert_allclose(q[:2], quads(m)["B11"][:2])


if __name__ == "__main__":
    unittest.main()
