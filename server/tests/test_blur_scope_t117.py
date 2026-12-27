"""T-117 (owner D-270, CTO answers 2026-12-26): what the model's copy (and the sim's stored copy) blurs. All $0,
synthetic images only (the T-039 synthetic kitchen; faces / people / frames come from fake detectors where needed).

- no busy-patch step: a busy clutter strip on the worktop band stays exactly as it was; detect() finds no patch;
- a face is ALWAYS blurred, whatever its size (no refusal, no cap), even when faces alone pass CAP_TOTAL_FRAC; its blur
  is the face box and a small margin (r3);
- the caps act on picture / paper boxes only, against their own area: a box over CAP_ONE_FRAC is left out, boxes past
  CAP_TOTAL_FRAC are left out smallest-first-kept; faces never count toward them (r3); the report counts what was left out;
- the sim's stored copy uses the same blur: a framed picture is blurred there, a found person's body is not.
"""
import os
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import privacy_blur as PB  # noqa: E402
from cloud import sim as SIM  # noqa: E402
from tests.test_auto_map_live_t039 import photo_on_wall  # noqa: E402
from tests.test_face_only_blur_t072 import skin_texture  # noqa: E402

PIC = (slice(215, 275), slice(1470, 1550))        # inside the framed picture of photo_on_wall()
STRIP = (slice(620, 680), slice(300, 700))        # the busy clutter strip of busy_scene()


def busy_scene(seed=3):
    img = photo_on_wall()
    rng = np.random.default_rng(seed)
    img[STRIP] = rng.integers(0, 256, size=(60, 400, 3), dtype=np.uint8)
    return img


def detail(a):
    return float(cv2.Laplacian(cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_RGB2GRAY), cv2.CV_64F).var())


def fakes(img, faces=(), people=(), rects=None):
    padded = [PB.pad_box(b, img.shape[1], img.shape[0], PB.FACE_PAD_FRAC) for b in faces]
    ctx = [mock.patch.object(PB, "find_faces_yunet", return_value=padded),
           mock.patch.object(PB, "find_people_yolox", return_value=list(people))]
    if rects is not None:
        ctx.append(mock.patch.object(PB, "find_rects", return_value=list(rects)))
    return ctx


def run(img, **kw):
    ctx = fakes(img, **kw)
    for c in ctx:
        c.start()
    try:
        return PB.blur_for_provider(img)
    finally:
        for c in ctx:
            c.stop()


class TestNoBusyPatches(unittest.TestCase):
    def test_busy_strip_stays_and_no_patch_is_found(self):
        img = busy_scene()
        found = PB.detect(img)
        self.assertEqual(found["patch"], [])
        self.assertFalse(found["patch_mask"].any())
        out, rep = PB.blur_for_provider(img)
        self.assertEqual(rep.patches, 0)
        self.assertTrue(np.array_equal(out[STRIP], img[STRIP]))            # the clutter on the worktop is untouched
        self.assertLess(out[PIC].std(), 0.4 * img[PIC].std())               # the framed picture is still blurred

    def test_the_busy_patch_step_is_gone(self):
        for name in ("find_patches", "blur_mask", "mask_alpha", "patch_feather_px"):
            self.assertFalse(hasattr(PB, name), name)


class TestFacesAlways(unittest.TestCase):
    def test_a_huge_face_is_blurred_not_refused(self):
        img = photo_on_wall()
        face = (500, 150, 520, 640)                                         # ~ 15 % of the photo before padding
        rng = np.random.default_rng(4)
        img[150:790, 500:1020] = skin_texture(rng, 640, 520)                # T-140 C: a skin-coloured (real-looking) face
        out, rep = run(img, faces=[face], rects=[])
        self.assertLess(detail(out[150:790, 500:1020]), 0.05 * detail(img[150:790, 500:1020]))
        self.assertGreater(rep.blurred_ppm, PB.CAP_TOTAL_FRAC * 1e6)        # faces alone past the total: still blurred

    def test_large_faces_do_not_use_up_the_picture_budget(self):
        # r3 (CTO): faces are outside the 4 % / 8 % caps; a framed picture is still blurred within its own cap
        img = photo_on_wall()
        faces = [(100, 150, 400, 480), (560, 150, 400, 480)]                # ~ 2 × 9 % of the photo
        rng = np.random.default_rng(6)
        for x, y, w, h in faces:                                            # T-140 C: skin-coloured, like real faces
            img[y:y + h, x:x + w] = skin_texture(rng, h, w)
        out, rep = run(img, faces=faces, rects=[(1450, 200, 120, 90)])
        self.assertGreater(rep.blurred_ppm, PB.CAP_TOTAL_FRAC * 1e6)        # faces alone past 8 % …
        self.assertEqual((rep.rects, rep.dropped), (1, 0))                 # … and the picture is still taken
        self.assertLess(out[PIC].std(), 0.4 * img[PIC].std())


class TestFaceBlurSize(unittest.TestCase):
    def test_face_blur_is_the_face_box_and_a_small_margin(self):
        # r3 (CTO): a false face (a clock, a tile) costs little. The raw detector box stays wholly at full blur; the
        # fully blurred area is at most 1.9 x the raw box (was ~2.9 x with PAD_FRAC and the 1.15 grow).
        W, H = 1800, 1200
        for raw in [(900, 600, 40, 50), (300, 200, 120, 150), (1500, 900, 18, 22)]:
            found = {"face": [PB.pad_box(raw, W, H, PB.FACE_PAD_FRAC)], "person": []}
            A = PB.soft_alpha((H, W), PB.soft_ellipses(found, W, H))
            x, y, w, h = raw
            self.assertTrue((A[y:y + h, x:x + w] >= 1.0).all(), raw)
            self.assertLessEqual(int((A >= 1.0).sum()), 1.9 * w * h, raw)


class TestBoxCaps(unittest.TestCase):
    def test_one_box_over_the_cap_is_left_out(self):
        img = photo_on_wall()
        W, H = img.shape[1], img.shape[0]
        big = (100, 100, 600, 400)                                          # 11 % of the photo
        self.assertGreater(big[2] * big[3], PB.CAP_ONE_FRAC * W * H)
        out, rep = run(img, rects=[big, (1450, 200, 120, 90)])
        self.assertEqual((rep.rects, rep.dropped), (1, 1))
        self.assertTrue(np.array_equal(out[150:450, 150:650], img[150:450, 150:650]))
        self.assertLess(out[PIC].std(), 0.4 * img[PIC].std())

    def test_boxes_past_the_total_are_left_out_smallest_kept(self):
        img = photo_on_wall()
        W, H = img.shape[1], img.shape[0]
        side = int((0.035 * W * H) ** 0.5)                                  # 3.5 % each (padded: a little more)
        boxes = [(50 + i * (side + 60), 650, side, side) for i in range(3)] + [(1450, 200, 120, 90)]
        out, rep = run(img, rects=boxes)
        self.assertLessEqual(rep.blurred_ppm, PB.CAP_TOTAL_FRAC * 1e6)
        self.assertGreaterEqual(rep.dropped, 1)
        self.assertEqual(rep.rects + rep.dropped, len(boxes))
        self.assertLess(out[PIC].std(), 0.4 * img[PIC].std())               # the small picture is kept first

    def test_report_is_ints_only(self):
        _, rep = run(photo_on_wall(), rects=[(100, 100, 600, 400)])
        self.assertIsInstance(rep.blurred_ppm, int)
        self.assertIsInstance(rep.dropped, int)
        self.assertIn("dropped=1", rep.as_log())


class TestSimStoredCopy(unittest.TestCase):
    def test_stored_copy_blurs_the_picture_not_the_body(self):
        img = photo_on_wall()
        rng = np.random.default_rng(6)
        img[300:860, 900:1060] = rng.integers(0, 256, size=(560, 160, 3), dtype=np.uint8)
        ctx = fakes(img, people=[(900, 300, 160, 560)])
        for c in ctx:
            c.start()
        try:
            out = cv2.cvtColor(SIM.blur_people(cv2.cvtColor(img, cv2.COLOR_RGB2BGR)), cv2.COLOR_BGR2RGB)
        finally:
            for c in ctx:
                c.stop()
        self.assertLess(out[PIC].std(), 0.4 * img[PIC].std())               # framed picture blurred in storage too
        head, legs = (slice(305, 380), slice(905, 1055)), (slice(720, 855), slice(905, 1055))
        self.assertLess(detail(out[head]), 0.05 * detail(img[head]))        # head (no face found) blurred
        self.assertGreater(detail(out[legs]), 0.5 * detail(img[legs]))      # the body is not (D-234 / D-270)


if __name__ == "__main__":
    unittest.main()
