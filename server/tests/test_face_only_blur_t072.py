"""T-072 (owner decision D-234): faces only, not whole people. All $0, synthetic images only (no photo of a person in
the repo: the detections come from fake detectors, the pixels are random 'faces' on the synthetic kitchen).

A test here FAILS if any face is left unblurred:
- every detected face box (raw detector box, before any padding) lies wholly in the fully blurred area (weight 1.0),
  for small, large, edge-clipped and many faces at once;
- the pixels of every such face are unreadable in the copy that is sent (detail measured before / after);
- every head of a detected person (standing, upper body, sitting, an arm out, cut by the photo's top or side,
  crouching / lying = wider than tall) lies wholly in the fully blurred area.
And: the rest of a person's body stays sharp (D-234), the blur has a soft edge (no hard square), `detect()` still
returns the whole person boxes (checks that use person detection keep it), nothing else in the image changes.
"""
import os
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import privacy_blur as PB  # noqa: E402
from tests.test_auto_map_live_t039 import photo_on_wall  # noqa: E402

W, H = 1800, 1200


def no_patches(gray):
    return np.zeros(gray.shape[:2], bool)


def scene(faces=(), bodies=(), seed=11):
    """The synthetic kitchen with a random (busy) patch in every face / body box. RGB."""
    img = photo_on_wall()
    rng = np.random.default_rng(seed)
    for x, y, w, h in list(bodies) + list(faces):
        img[y:y + h, x:x + w] = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
    return img


def run(img, faces=(), people=(), patches=False):
    """blur_for_provider with fake detectors: `faces` are RAW YuNet boxes (padded as find_faces_yunet does). The
    rectangle and busy-patch steps are off, so only the face / head path is measured (they could blur a random
    'face' on their own and hide a miss)."""
    padded = [PB.pad_box(b, img.shape[1], img.shape[0], PB.FACE_PAD_FRAC) for b in faces]
    ctx = [mock.patch.object(PB, "find_faces_yunet", return_value=padded),
           mock.patch.object(PB, "find_people_yolox", return_value=list(people)),
           mock.patch.object(PB, "find_people", return_value=[]),
           mock.patch.object(PB, "find_rects", return_value=[])]
    if not patches:
        ctx.append(mock.patch.object(PB, "find_patches", side_effect=no_patches))
    for c in ctx:
        c.start()
    try:
        found = PB.detect(img)
        out, rep = PB.blur_for_provider(img)
    finally:
        for c in reversed(ctx):
            c.stop()
    return found, out, rep


def full_weight(img, found):
    return PB.soft_alpha(img.shape, PB.soft_ellipses(found, img.shape[1], img.shape[0])) >= 1.0


def detail(a: np.ndarray) -> float:
    return float(cv2.Laplacian(cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_RGB2GRAY), cv2.CV_64F).var())


FACES = [(1490, 710, 80, 100),          # a normal face
         (1700, 900, 10, 12),           # a tiny face (YuNet finds from about 10 px)
         (0, 400, 30, 40),              # cut by the left edge
         (1770, 1150, 30, 50),          # cut by the right and bottom edges
         (60, 20, 300, 360),            # a close-up face
         (1300, 650, 14, 22)]           # a narrow (side-on) face


class TestNoFaceLeftUnblurred(unittest.TestCase):
    def test_every_raw_face_box_is_fully_blurred(self):
        img = scene(faces=FACES)
        found, out, _ = run(img, faces=FACES)
        full = full_weight(img, found)
        for x, y, w, h in FACES:
            x1, y1 = min(W, x + w), min(H, y + h)
            self.assertTrue(full[y:y1, x:x1].all(), f"face {(x, y, w, h)}: {float(full[y:y1, x:x1].mean()):.3f}")
            if (x1 - x) * (y1 - y) >= 400:                                  # enough pixels to measure detail
                self.assertLess(detail(out[y:y1, x:x1]), 0.05 * detail(img[y:y1, x:x1]), (x, y, w, h))
            self.assertFalse(np.array_equal(out[y:y1, x:x1], img[y:y1, x:x1]), (x, y, w, h))

    def test_inside_the_ellipse_the_copy_is_the_irreversible_blur(self):
        face = (900, 650, 60, 80)
        img = scene(faces=[face])
        found, out, _ = run(img, faces=[face])
        [e] = PB.soft_ellipses(found, W, H)
        x0, y0, x1, y1 = PB.ellipse_bounds(e, W, H)
        tile = img[y0:y1, x0:x1].copy()
        PB.blur_region(tile, (0, 0, x1 - x0, y1 - y0))
        a = PB.ellipse_alpha(e, x0, y0, x1 - x0, y1 - y0)
        self.assertTrue(np.array_equal(out[y0:y1, x0:x1][a >= 1.0], tile[a >= 1.0]))

    def test_a_missed_face_is_caught_by_this_check(self):
        # The check itself: if the soft blur did not run, the face keeps its detail and the measure says so.
        face = (900, 650, 60, 80)
        img = scene(faces=[face])
        with mock.patch.object(PB, "blur_soft", return_value=0):
            _found, out, _ = run(img, faces=[face])
        x, y, w, h = face
        self.assertTrue(np.array_equal(out[y:y + h, x:x + w], img[y:y + h, x:x + w]))
        self.assertGreater(detail(out[y:y + h, x:x + w]), 0.05 * detail(img[y:y + h, x:x + w]))


HEADS = {   # person box → the head inside it (both image pixels, before padding)
    "standing": ((800, 200, 200, 750), (865, 200, 70, 95)),
    "upper body": ((400, 500, 300, 600), (500, 500, 100, 130)),
    "sitting": ((1100, 450, 260, 520), (1185, 450, 90, 110)),
    "arm out": ((200, 300, 400, 700), (250, 300, 90, 100)),       # head over the shoulders, the box grown by an arm
    "cut at top": ((1400, 0, 220, 500), (1465, 0, 90, 60)),       # only the chin and the mouth are in the photo
    "cut at side": ((0, 300, 150, 700), (0, 300, 75, 100)),       # half the head out of the photo
    "crouching": ((300, 800, 420, 300), (330, 820, 100, 110)),    # wider than tall: head at one end
    "lying": ((900, 1000, 700, 180), (1480, 1020, 110, 110)),     # wider than tall: head at the other end
}


class TestPeopleHeads(unittest.TestCase):
    def test_every_head_is_fully_blurred(self):
        for name, (body, head) in HEADS.items():
            with self.subTest(name):
                img = scene(bodies=[body])
                found, out, rep = run(img, people=[body])
                self.assertEqual(rep.people, 1)
                full = full_weight(img, found)
                x, y, w, h = head
                self.assertTrue(full[y:y + h, x:x + w].all(), f"{name}: {float(full[y:y + h, x:x + w].mean()):.3f}")
                self.assertLess(detail(out[y:y + h, x:x + w]), 0.05 * detail(img[y:y + h, x:x + w]), name)

    def test_the_body_below_the_head_stays_sharp(self):
        body = HEADS["standing"][0]
        img = scene(bodies=[body])
        _found, out, _ = run(img, people=[body])
        x, y, w, h = body
        legs = (slice(y + h // 2, y + h), slice(x, x + w))
        self.assertTrue(np.array_equal(out[legs], img[legs]))
        self.assertLess(float((out != img).any(axis=2)[y:y + h, x:x + w].mean()), 0.4)   # not the whole person

    def test_detect_still_returns_whole_person_boxes(self):
        body = HEADS["standing"][0]
        found, _out, _ = run(scene(bodies=[body]), people=[body])
        self.assertIn(body, found["person"])


class TestShape(unittest.TestCase):
    def test_soft_edge_and_no_square(self):
        face = (900, 600, 100, 120)
        img = scene(faces=[face])
        found, out, _ = run(img, faces=[face])
        [e] = PB.soft_ellipses(found, W, H)
        x0, y0, x1, y1 = PB.ellipse_bounds(e, W, H)
        a = PB.ellipse_alpha(e, x0, y0, x1 - x0, y1 - y0)
        self.assertGreater(int(((a > 0.05) & (a < 0.95)).sum()), 0)        # a soft band exists
        self.assertEqual(float(a[0, 0]), 0.0)                              # the bounding square's corners are not blurred
        self.assertTrue(np.array_equal(out[y0, x0], img[y0, x0]))
        self.assertTrue(np.array_equal(out[y1 - 1, x1 - 1], img[y1 - 1, x1 - 1]))
        _f, base, _ = run(img)                                             # the same image, no face found
        changed = (out != base).any(axis=2)
        self.assertLess(float(changed[y0:y1, x0:x1].mean()), 0.85)         # an ellipse, not the square
        outside = np.ones(changed.shape, bool)
        outside[y0:y1, x0:x1] = False
        self.assertFalse(changed[outside].any())                           # nothing outside is touched

    def test_alpha_weights_are_exactly_one_inside(self):
        e = (50.0, 40.0, 20.0, 12.0)
        a = PB.ellipse_alpha(e, 0, 0, 100, 80)
        ys, xs = np.mgrid[0:80, 0:100]
        inside = ((xs + 0.5 - 50) / 20) ** 2 + ((ys + 0.5 - 40) / 12) ** 2 <= 1.0
        self.assertTrue((a[inside] == 1.0).all())
        self.assertTrue(((a >= 0) & (a <= 1)).all())


if __name__ == "__main__":
    unittest.main()
