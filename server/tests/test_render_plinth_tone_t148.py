"""T-148 (owner's high-angle demo photo, PL4 at work px (1546, 1467): the plinth rendered near-white, 194-207, where
the photo plinth is dark, 27-68, and lighter than door B11 above it, 173-178). Synthetic kitchen only, $0, except the
last class: it reads the owner's git-ignored photo and is skipped where it is absent (CI); the photo is never in git.

Three causes, fixed in our copy of Yuval's engine (vendor/yuval/agent, SOURCES.md):
1. The plinth's light is its own photo luminance, and its top line sits a few px up into the door above. T-092 drops
   the bright rows along the "top line" from the light sample, but picked as top line the side with the smallest y
   sum: on the photo's steep PL2-PL4 run (35 deg) that is the short left end, so the door's lit edge stayed in and lit
   the plinth's top rows up to the run's cap (`render.RULER_PLINTH_TOP_SIDE`: the side that faces up).
2. Backstop: no plinth pixel above PLINTH_BODY_BRIGHT x its own body light nearby (`render.RULER_PLINTH_BODY_CAP`).
3. The never-lighter cap (T-113 b) is the fronts' light level in the engine. The looks after it (export_web) repaint
   the fronts (catalogue colour x 0.86 x the room's broad light, then the gap / seam steps) and leave the plinth as the
   engine drew it, so the fronts came out 10-30 levels darker than the cap the plinth was held to
   (`export_web.RULER_PLINTH_FACE_CAP`: after the last look step, no plinth column lighter than the face right above).
"""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import providers  # noqa: E402
from cloud.providers import YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402
from tests.test_render_t084 import PLINTH, plinth_case  # noqa: E402

providers._yuval_engine()                      # vendor/yuval/agent on sys.path
import export_web  # noqa: E402
import render  # noqa: E402

PAINT = "#C8C6C2"                              # the T-142 / T-147 probe colour (a light grey: the worst case)
WY = np.array([0.0722, 0.7152, 0.2126], np.float32)


def _L(bgr):
    px = np.asarray(bgr, np.float32).reshape(-1, 1, 3) / 255.0
    return cv2.cvtColor(px, cv2.COLOR_BGR2LAB).reshape(-1, 3)[:, 0]


def _lin(bgr):
    c = np.asarray(bgr, np.float32) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def bright_top_case():
    """The T-084 kitchen (dark wood plinth K1 under B1-B4, y 532-575) with the map's plinth top 10 px above the photo's:
    rows 532-541 are the doors' lit bottom edge (as on the owner's photo, where the run-on plinth's top line sits
    3-6 px up into B11). Rows 537-541 lie more than T-092's 4 px below the top line."""
    img, m = plinth_case()
    x0, y0, x1, y1 = PLINTH
    img[y0:y0 + 10, x0:x1] = (200, 205, 208)
    img[y0 + 10:y0 + 11, x0:x1] = (110, 115, 118)            # the half-lit row under the edge
    return img, m


class _Render(unittest.TestCase):
    make = staticmethod(plinth_case)

    @classmethod
    def setUpClass(cls):
        cls.img, cls.map = cls.make()
        cls.out, cls.mask, cls.info = YuvalRenderEngine(timeout_s=600).render(cls.img, cls.map, PAINT)
        x0, y0, x1, y1 = PLINTH
        cls.cols = [c for c in range(x0 + 10, 490) if abs(c - 300) > 12]       # under B1 and B2/B3, away from the seam
        cls.face = np.array([np.median(_L(cls.out[515:528, c])) for c in cls.cols])      # the doors' bottom rows
        cls.pl_max = np.array([_L(cls.out[y0 + 1:y1 - 1, c]).max() for c in cls.cols])   # every plinth row
        cls.pl_med = np.array([np.median(_L(cls.out[y0 + 1:y1 - 1, c])) for c in cls.cols])


class TestBrightTopRows(_Render):
    make = staticmethod(bright_top_case)

    def test_1_plinth_never_lighter_than_the_face_above(self):
        d = self.pl_max - self.face
        self.assertLessEqual(float(d.max()), 1.0, (float(d.max()), self.cols[int(d.argmax())]))

    def test_2_never_far_lighter_than_its_own_body(self):
        # from the plinth's 2nd row: its 1st row (y 533, 3 px under the doors' bottom edge) is lifted by the joint's edge
        # steps on any plinth (1.22 x the body on the plain T-084 plinth; 1.69 here); test_1 holds it to the face
        x0, y0, x1, y1 = PLINTH
        band = self.out[y0 + 2:y1 - 1, x0 + 10:490]
        Y = (_lin(band) * WY[None, None, :]).sum(-1)
        body = np.median(Y, 0)
        r = Y.max(0) / np.maximum(body, 1e-6)
        self.assertLessEqual(float(r.max()), render.PLINTH_BODY_BRIGHT * 1.05, float(r.max()))

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)


class TestCorrectPlinth(_Render):
    """The plain T-084 kitchen: a dark kick in shade. It stays in shade, darker than the face (the existing T-088 /
    T-113 tests hold its exact levels)."""
    def test_plinth_darker_than_the_face(self):
        self.assertLess(float(np.median(self.pl_med - self.face)), -3.0)

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)


class TestBodyCapUnit(unittest.TestCase):
    """render._plinth_body_cap on its own: a correct plinth is returned exactly as it is."""
    def _plinth(self):
        core = np.zeros((20, 200), bool)
        core[3:17, 5:195] = True
        return core

    def test_even_plinth_with_a_light_ramp_along_it_unchanged(self):
        core = self._plinth()
        E = np.tile(np.linspace(0.2, 0.8, 200, dtype=np.float32), (20, 1))   # 4x along the run: the room's light
        out, n = render._plinth_body_cap(E, core)
        self.assertEqual(n, 0)
        np.testing.assert_array_equal(out, E)

    def test_soft_vertical_shading_unchanged(self):
        core = self._plinth()
        E = np.tile(np.linspace(0.3, 0.45, 20, dtype=np.float32)[:, None], (1, 200))  # 1.5x top to bottom
        out, n = render._plinth_body_cap(E, core)
        self.assertEqual(n, 0)
        np.testing.assert_array_equal(out, E)

    def test_lit_rows_held_to_the_body(self):
        core = self._plinth()
        E = np.full((20, 200), 0.3, np.float32)
        E[3:6, 50:120] = 1.0                                   # the door's lit edge inside the plinth top
        out, n = render._plinth_body_cap(E, core)
        self.assertGreater(n, 0)
        self.assertAlmostEqual(float(out[core].max()), render.PLINTH_BODY_BRIGHT * 0.3, places=5)
        np.testing.assert_array_equal(out[~core], E[~core])

    def test_top_side_of_a_steep_plinth_is_its_long_top(self):
        q = np.array([[1294.6, 1282.8], [1601.3, 1502.3], [1601.3, 1512.4], [1292.8, 1294.5]])   # PL4, 35 deg
        self.assertEqual(render._top_side(q), 0)
        self.assertEqual(render._top_side(q[::-1].copy()), 2)                                   # either winding
        flat = np.array([[0, 0], [100, 2], [100, 12], [0, 10]], float)
        k_old = min(range(4), key=lambda i: flat[i][1] + flat[(i + 1) % 4][1])
        self.assertEqual(render._top_side(flat), k_old)                                         # level: as T-092

    def test_constants(self):
        self.assertTrue(render.RULER_PLINTH_BODY_CAP)
        self.assertTrue(render.RULER_PLINTH_TOP_SIDE)
        self.assertEqual(render.PLINTH_TOP_BAND, 4.0)                          # T-092's band itself unchanged
        self.assertEqual(render.PLINTH_BODY_BRIGHT, render.PLINTH_TOP_BRIGHT)   # T-092's "much brighter"
        self.assertEqual(render.PLINTH_BODY_COLS, render.BAY_CAP_COLS)


class TestFaceCapUnit(unittest.TestCase):
    """export_web._plinth_face_cap on its own (linear BGR arrays)."""
    def _case(self, face=0.40, plinth=0.15):
        H, W = 120, 300
        out = np.full((H, W, 3), 0.5, np.float32)
        w = np.zeros((H, W), np.float32)
        w[10:80, 20:280] = 1.0                                 # the front's face
        out[10:80, 20:280] = face
        out[80:96, 20:281] = plinth                            # the plinth (fillPoly takes its last row and column)
        quad = [[20, 80], [280, 80], [280, 95], [20, 95]]
        spec = {"fronts": [{"id": "K", "type": "plinth", "quad": quad}]}
        return out, w, spec

    def test_darker_plinth_unchanged(self):
        out, w, spec = self._case()
        got, n = export_web._plinth_face_cap(out.copy(), w, spec)
        self.assertEqual(n, 0)
        np.testing.assert_array_equal(got, out)

    def test_lighter_plinth_held_to_the_face(self):
        out, w, spec = self._case()
        out[80:85, 100:160] = 0.7                              # lighter than the face
        got, n = export_web._plinth_face_cap(out.copy(), w, spec)
        self.assertGreater(n, 0)
        Y = got @ WY
        self.assertLessEqual(float(Y[80:96, 20:281].max()), 0.40 + 1e-5)
        np.testing.assert_array_equal(got[81:95, 20:100], out[81:95, 20:100])

    def test_a_dark_joint_above_leaves_no_dark_stripe(self):
        out, w, spec = self._case(plinth=0.35)
        out[10:80, 148:152] = 0.05                             # the joint between two doors
        w[10:80, 148:152] = 0.0
        got, n = export_web._plinth_face_cap(out.copy(), w, spec)
        self.assertEqual(n, 0)
        np.testing.assert_array_equal(got, out)

    def test_one_run_blends_no_step(self):
        """r2 (owner's eye, own_hob_std PL3): a run under a light door and a shaded side panel, in two pieces, with a
        bay (no face above) at its left end: never above the face right above, the bay held too, and no step: from
        column to column the cap moves by at most the ramp (face gap / BAY_CAP_COLS)."""
        out, w, spec = self._case(plinth=0.5)
        out[10:80, 150:280] = 0.2                              # the shaded side panel
        w[10:80, 20:60] = 0.0                                  # an open bay: no face above x 20-59
        out[10:80, 20:60] = 0.5
        spec["fronts"] = [{"id": "K1", "type": "plinth", "run": "K", "quad": [[20, 80], [150, 80], [150, 95], [20, 95]]},
                          {"id": "K2", "type": "plinth", "run": "K", "quad": [[150, 80], [280, 80], [280, 95], [150, 95]]}]
        got, n = export_web._plinth_face_cap(out.copy(), w, spec)
        self.assertGreater(n, 0)
        Y = (got @ WY)[80:96, 20:281]
        col = np.median(Y, 0)
        self.assertLessEqual(float(Y[:, 130:260].max()), 0.2 + 1e-5)           # under the panel: its level
        self.assertLessEqual(float(Y[:, 40:130].max()), 0.40 + 1e-5)            # under the door: no lighter than it
        self.assertLessEqual(float(Y[:, :40].max()), 0.40 + 1e-5)               # the bay: held to the run's faces
        Lc = 116.0 * np.cbrt(col) - 16.0                       # the ramp runs in L*: even to the eye
        ramp = ((116.0 * np.cbrt(0.40) - 16.0) - (116.0 * np.cbrt(0.2) - 16.0)) / render.BAY_CAP_COLS
        # no step (to x 279: the fixture's x 280 is the plinth's last column, with no face above it)
        self.assertLessEqual(float(np.abs(np.diff(Lc[:-1])).max()), ramp + 1e-3)
        self.assertAlmostEqual(float(col[0]), 0.40, places=4)                  # far from the panel: the door's level

    def test_touching_plinths_blend_like_one_run(self):
        """r2: two plinths of different runs that touch read as one kick (own_hob_std PL3 meets the PL2 run's end):
        they blend across the join too."""
        out, w, spec = self._case(plinth=0.5)
        out[10:80, 150:280] = 0.2
        spec["fronts"] = [{"id": "K1", "type": "plinth", "quad": [[20, 80], [149, 80], [149, 95], [20, 95]]},
                          {"id": "K2", "type": "plinth", "quad": [[150, 80], [280, 80], [280, 95], [150, 95]]}]
        got, _ = export_web._plinth_face_cap(out.copy(), w, spec)
        col = np.median((got @ WY)[82:94, 20:281], 0)
        self.assertLess(float(col[125]), 0.40 - 0.05)          # K1 ramps down towards the panel, no step at x 150

    def test_separate_plinths_keep_their_own_level(self):
        out, w, spec = self._case(plinth=0.5)
        out[10:80, 150:280] = 0.2
        spec["fronts"] = [{"id": "K1", "type": "plinth", "quad": [[20, 80], [120, 80], [120, 95], [20, 95]]},
                          {"id": "K2", "type": "plinth", "quad": [[160, 80], [280, 80], [280, 95], [160, 95]]}]
        got, _ = export_web._plinth_face_cap(out.copy(), w, spec)
        Y = got @ WY
        self.assertAlmostEqual(float(np.median(Y[82:94, 30:110])), 0.40, places=4)   # not touching: own level
        self.assertAlmostEqual(float(np.median(Y[82:94, 170:270])), 0.20, places=4)

    def test_keep_plinth_untouched(self):
        out, w, spec = self._case()
        out[80:85, 100:160] = 0.7
        spec["fronts"][0]["plinth"] = "keep"
        got, n = export_web._plinth_face_cap(out.copy(), w, spec)
        self.assertEqual(n, 0)

    def test_light_material_plinth_under_dark_fronts_untouched(self):
        """Vera on fdfbed6: a white / silver / black plinth keeps its own tone, only the front-colour plinth is held."""
        for mat in ("white", "silver", "black", "keep"):
            out, w, spec = self._case(face=0.05, plinth=0.8)  # dark fronts, light plinth
            spec["fronts"][0]["plinth"] = mat
            got, n = export_web._plinth_face_cap(out.copy(), w, spec)
            self.assertEqual(n, 0, mat)
            np.testing.assert_array_equal(got, out)
        for mat in ("front", "auto", None):                    # the default: held to the face
            out, w, spec = self._case(face=0.05, plinth=0.8)
            if mat is not None:
                spec["fronts"][0]["plinth"] = mat
            got, n = export_web._plinth_face_cap(out.copy(), w, spec)
            self.assertGreater(n, 0, mat)

    def test_switch_on(self):
        self.assertTrue(export_web.RULER_PLINTH_FACE_CAP)


OWN = os.environ.get("RULER_OWN_DATA", r"C:\DIR\AIDIR\ruler-app\data\own-kitchen")
PHOTO = os.path.join(OWN, "demo-tests", "2026-12-27_high-angle", "photo_chat-copy.jpg")
MAP = os.path.join(OWN, "bench_d42", "t142", "hiangle_t143c_map.json")


@unittest.skipUnless(os.path.isfile(PHOTO) and os.path.isfile(MAP), "owner's high-angle photo not here (git-ignored)")
class TestOwnHighAngle(unittest.TestCase):
    """The owner's high-angle photo: PL4 at (1546, 1467) and along x 1546-1580 no lighter than B11's face right above,
    and not far lighter than PL4's own body beside it."""
    @classmethod
    def setUpClass(cls):
        import json
        cls.img = cv2.imread(PHOTO)
        with open(MAP, encoding="utf-8") as fh:
            cls.map = json.load(fh)
        cls.out, cls.mask, cls.info = YuvalRenderEngine(timeout_s=900).render(cls.img, cls.map, PAINT)

    def test_spot_not_lighter_than_b11(self):
        face = float(np.median(_L(self.out[1440:1456, 1538:1556])))     # B11's bottom rows above the spot
        spot = float(_L(self.out[1467, 1546])[0])
        self.assertLessEqual(spot, face + 1.0, (spot, face))

    def test_spot_not_far_lighter_than_pl4_body(self):
        from engine.quads import quads
        m = np.zeros(self.img.shape[:2], np.uint8)
        cv2.fillPoly(m, [np.round(quads(self.map)["PL4"]).astype(np.int32)], 1)
        m = cv2.erode(m, np.ones((3, 3), np.uint8)).astype(bool)
        m[:, :1460] = False
        m[:, 1526:] = False                                    # PL4 left of B11, where the photo plinth is dark too
        body = float(np.median((_lin(self.out[m]) * WY).sum(-1)))
        spot = float((_lin(self.out[1467, 1546]) * WY).sum())
        self.assertLessEqual(spot, render.PLINTH_BODY_BRIGHT * 1.05 * max(body, 1e-6) + 0.02, (spot, body))

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)


if __name__ == "__main__":
    unittest.main()
