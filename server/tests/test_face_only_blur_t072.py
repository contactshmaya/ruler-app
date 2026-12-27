"""T-072 (owner decision D-234): faces only, not whole people. All $0, synthetic images only (no photo of a person in
the repo: the detections come from fake detectors, the pixels are random 'faces' on the synthetic kitchen).

A test here FAILS if any face is left unblurred:
- every detected face box (raw detector box, before any padding) lies wholly in the fully blurred area (weight 1.0),
  for small, large, edge-clipped and many faces at once;
- the pixels of every such face are unreadable in the copy that is sent (detail measured before / after);
- every head of a detected person (standing, upper body, sitting, an arm out, cut by the photo's top or side,
  crouching / lying = wider than tall) lies wholly in the fully blurred area.
r2 (CTO + owner's eye): a person with a face found inside gets the face blur only, without one the head blur; a found
frame blurs the whole picture inside it softly.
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
from scripts import blur_recall  # noqa: E402
from tests.test_auto_map_live_t039 import photo_on_wall  # noqa: E402

W, H = 1800, 1200


def skin_texture(rng, h: int, w: int) -> np.ndarray:
    """A busy, skin-coloured patch (h × w × 3, RGB uint8): random grey levels mapped onto a skin tone ramp, so every
    pixel passes the T-140 C face colour check (skin colour and saturation) the way a real face does. The ramp keeps
    the three channels close (R > G > B by a little), so the patch is as busy as the old grey noise patch.
    Every level: Cr 136-143, Cb 113-125, saturation 46-255."""
    g = rng.integers(0, 256, size=(h, w, 1)).astype(np.float64)
    return np.clip(np.round(np.concatenate([16 + 0.94 * g, 0.9 * g, 0.82 * g], axis=2)), 0, 255).astype(np.uint8)


def scene(faces=(), bodies=(), seed=11):
    """The synthetic kitchen with a random (busy) patch in every body box and a busy skin-coloured one in every face
    box (T-140 C: production runs the face colour check, so the fake faces look like real ones). RGB."""
    img = photo_on_wall()
    rng = np.random.default_rng(seed)
    for x, y, w, h in bodies:
        img[y:y + h, x:x + w] = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
    for x, y, w, h in faces:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(img.shape[1], x + w), min(img.shape[0], y + h)
        img[y0:y1, x0:x1] = skin_texture(rng, y1 - y0, x1 - x0)
    return img


def run(img, faces=(), people=(), patches=False):
    """blur_for_provider with fake detectors: `faces` are RAW YuNet boxes (padded as find_faces_yunet does). The
    rectangle and busy-patch steps are off, so only the face / head path is measured (they could blur a random
    'face' on their own and hide a miss)."""
    padded = [PB.pad_box(b, img.shape[1], img.shape[0], PB.FACE_PAD_FRAC) for b in faces]
    ctx = [mock.patch.object(PB, "find_faces_yunet", return_value=padded),
           mock.patch.object(PB, "find_people_yolox", return_value=list(people)),
           mock.patch.object(PB, "find_rects", return_value=[])]
    # T-117: the busy-patch step is gone, so the old switch for it (`patches`) has nothing left to turn off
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

    def test_head_blur_is_round_above_the_box_top(self):
        # owner's eye (T-072 r2 polish): no flat "D" top. The full blur and its fade reach above the person box's top
        # (only the photo's own top edge can cut them), and the full blur over the head never shrinks
        for name, (body, head) in HEADS.items():
            with self.subTest(name):
                pb = PB.pad_box(body, W, H)
                e = PB.head_region(pb)
                full_top, fade_top = e[1] - e[3], e[1] - e[3] - PB.feather_px(e)
                if pb[1] > 0:
                    self.assertLess(full_top, pb[1], name)                    # full blur above the box top
                    self.assertLess(fade_top, full_top, name)                 # soft fade further above
                img = np.random.default_rng(3).integers(0, 256, size=(H, W, 3), dtype=np.uint8)   # busy everywhere
                found, out, _ = run(img, people=[body])
                x, y, w, h = head
                self.assertTrue(full_weight(img, found)[y:y + h, x:x + w].all(), name)        # head fully covered
                above = int(max(0, np.floor(full_top) + 2)), pb[1]
                if above[1] - above[0] >= 2:
                    cx = int(e[0])
                    col = (slice(above[0], above[1]), slice(cx - 2, cx + 3))
                    self.assertFalse(np.array_equal(out[col], img[col]), name)          # blurred above the box top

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


class TestFaceOrHead(unittest.TestCase):
    """T-072 r2 (CTO): person + face found inside → the face blur only; person + no face → the head blur."""

    def test_person_with_a_face_gets_the_face_blur_only(self):
        body, head = HEADS["standing"]
        face = (870, 215, 60, 75)                                          # inside the body box, at the head
        img = scene(faces=[face], bodies=[body])
        found, out, rep = run(img, faces=[face], people=[body])
        self.assertEqual((rep.people, rep.faces), (1, 1))
        [e] = PB.soft_ellipses(found, W, H)                                # one ellipse: the face's
        self.assertEqual(e, PB.face_blur_ellipse(found["face"][0], W, H))   # T-117 r3: the face's own (tighter) fit
        full = full_weight(img, found)
        x, y, w, h = face
        self.assertTrue(full[y:y + h, x:x + w].all())
        side = (slice(330, 400), slice(800, 830))                          # inside the head disc, outside the face
        self.assertTrue(np.array_equal(out[side], img[side]))

    def test_person_without_a_face_gets_the_head_blur(self):
        body, head = HEADS["standing"]
        img = scene(bodies=[body])
        found, out, _ = run(img, people=[body])
        [e] = PB.soft_ellipses(found, W, H)
        self.assertEqual(e, PB.head_region(PB.pad_box(body, W, H)))
        x, y, w, h = head
        self.assertTrue(full_weight(img, found)[y:y + h, x:x + w].all())

    def test_a_face_outside_the_person_box_keeps_the_head_blur(self):
        body, head = HEADS["standing"]
        face = (1300, 300, 50, 60)                                         # someone else's face
        img = scene(faces=[face], bodies=[body])
        found, _out, _ = run(img, faces=[face], people=[body])
        self.assertEqual(len(PB.soft_ellipses(found, W, H)), 2)
        x, y, w, h = head
        self.assertTrue(full_weight(img, found)[y:y + h, x:x + w].all())

    # T-072 r3 (Vera F1): only HIS face, at his head, stands in for his head blur. Each of these fails on 078ebca.
    def test_another_face_low_in_his_box_keeps_his_head_blur(self):
        """His own face is not found; another face is in his box (a child held at the chest, a print near the hip):
        his head stays fully blurred and unreadable."""
        body, head = HEADS["standing"]
        for name, other in [("chest", (870, 450, 60, 75)), ("hip", (870, 650, 60, 75))]:
            with self.subTest(name):
                img = scene(faces=[other], bodies=[body], seed=21)
                found, out, _ = run(img, faces=[other], people=[body])
                ells = PB.soft_ellipses(found, W, H)
                self.assertIn(PB.head_region(PB.pad_box(body, W, H)), ells)
                x, y, w, h = head
                self.assertTrue(full_weight(img, found)[y:y + h, x:x + w].all())
                self.assertLess(detail(out[y:y + h, x:x + w]), 0.05 * detail(img[y:y + h, x:x + w]))
                ox, oy, ow, oh = other                                     # the other face is blurred as well
                self.assertTrue(full_weight(img, found)[oy:oy + oh, ox:ox + ow].all())

    def test_a_face_at_his_head_of_the_wrong_size_keeps_his_head_blur(self):
        """A face centred at his head but far too small to be his (a print on a cap, a false hit): head blur stays."""
        body, head = HEADS["standing"]
        tiny = (895, 240, 10, 12)
        img = scene(faces=[tiny], bodies=[body])
        found, _out, _ = run(img, faces=[tiny], people=[body])
        self.assertIn(PB.head_region(PB.pad_box(body, W, H)), PB.soft_ellipses(found, W, H))
        x, y, w, h = head
        self.assertTrue(full_weight(img, found)[y:y + h, x:x + w].all())

    def test_his_face_found_plus_a_child_face_lower_gives_two_face_ovals_only(self):
        """His face at his head + a child's face at his chest: both face ovals, no head disc (D-234 faces only)."""
        body, _head = HEADS["standing"]
        his, child = (870, 215, 60, 75), (880, 480, 50, 62)
        img = scene(faces=[his, child], bodies=[body])
        found, out, rep = run(img, faces=[his, child], people=[body])
        ells = PB.soft_ellipses(found, W, H)
        self.assertEqual(len(ells), 2)
        self.assertNotIn(PB.head_region(PB.pad_box(body, W, H)), ells)
        full = full_weight(img, found)
        for x, y, w, h in (his, child):
            self.assertTrue(full[y:y + h, x:x + w].all())
        side = (slice(330, 400), slice(800, 830))                          # inside the head disc, outside the face
        self.assertTrue(np.array_equal(out[side], img[side]))

    def test_two_people_overlapping_one_face_found(self):
        """A in front with his face found; B behind, taller box over A's head, his face not found. A's face lies in
        B's box (and B's head square) but fits A's head better: A gets the face oval, B keeps his head blur."""
        body_a, face_a = (800, 300, 200, 650), (865, 300, 70, 95)
        body_b, head_b = (850, 150, 220, 800), (925, 150, 70, 95)
        img = scene(faces=[face_a, head_b], bodies=[body_b, body_a], seed=5)
        found, out, _ = run(img, faces=[face_a], people=[body_a, body_b])
        ells = PB.soft_ellipses(found, W, H)
        self.assertEqual(len(ells), 2)
        self.assertIn(PB.head_region(PB.pad_box(body_b, W, H)), ells)
        self.assertNotIn(PB.head_region(PB.pad_box(body_a, W, H)), ells)
        full = full_weight(img, found)
        for x, y, w, h in (face_a, head_b):
            self.assertTrue(full[y:y + h, x:x + w].all())
        x, y, w, h = head_b
        self.assertLess(detail(out[y:y + h, x:x + w]), 0.05 * detail(img[y:y + h, x:x + w]))

    def test_one_face_stands_in_for_one_person_only(self):
        """Two near person boxes (both heads where the face is), one face found: only one head disc is dropped."""
        body_1, body_2 = (800, 200, 200, 750), (830, 210, 200, 740)
        face = (880, 220, 60, 75)
        img = scene(faces=[face], bodies=[body_1])
        found, _out, _ = run(img, faces=[face], people=[body_1, body_2])
        people = PB.merge_duplicates([PB.pad_box(b, W, H) for b in found["person"]], thr=0.9)
        self.assertEqual(len(people), 2)
        heads = [e for e in PB.soft_ellipses(found, W, H) if e in [PB.head_region(b) for b in people]]
        self.assertEqual(len(heads), len(people) - 1)

    # T-072 r4 (Vera F2): a face cancels his head blur only when it mostly sits in his head square. Fail on 44b42eb.
    def check_head_kept(self, other, seed):
        body, head = HEADS["standing"]
        img = scene(faces=[other, head], bodies=[body], seed=seed)          # his head is busy, his face not found
        found, out, _ = run(img, faces=[other], people=[body])
        self.assertIn(PB.head_region(PB.pad_box(body, W, H)), PB.soft_ellipses(found, W, H))
        full = full_weight(img, found)
        x, y, w, h = head
        self.assertTrue(full[y:y + h, x:x + w].all())
        self.assertLess(detail(out[y:y + h, x:x + w]), 0.05 * detail(img[y:y + h, x:x + w]))
        ox, oy, ow, oh = other                                             # the other face keeps its own oval
        self.assertTrue(full[oy:oy + oh, ox:ox + ow].all())

    def test_a_face_beside_his_head_keeps_his_head_blur(self):
        """Vera F2: a second (undetected) person's face at his head height, beside his head; his own face not found."""
        self.check_head_kept((990, 230, 60, 75), seed=31)

    def test_a_face_partly_over_his_head_edge_keeps_his_head_blur(self):
        """A face over the edge of his head square (most of it inside, its centre outside the inner part)."""
        self.check_head_kept((960, 230, 60, 75), seed=32)


def framed_scene(seed=4):
    """A busy picture in a thick wooden frame on the plain wall."""
    img = photo_on_wall()
    rng = np.random.default_rng(seed)
    x, y, w, h, t = FRAME
    wood = np.clip(rng.normal(0, 1, (h, w)).cumsum(axis=1) * 3 + 120, 40, 200)
    img[y:y + h, x:x + w] = np.stack([wood, wood * 0.7, wood * 0.45], 2).astype(np.uint8)
    pic = rng.integers(60, 235, size=((h - 2 * t) // 4, (w - 2 * t) // 4, 3), dtype=np.uint8)   # busy, as web148's
    img[y + t:y + h - t, x + t:x + w - t] = cv2.resize(pic, (w - 2 * t, h - 2 * t), interpolation=cv2.INTER_NEAREST)
    return img


FRAME = (1450, 700, 240, 200, 22)       # x, y, w, h, frame width


class TestFramedPicture(unittest.TestCase):
    """T-072 r2 (owner's eye): a found frame blurs the WHOLE picture inside it, softly."""

    def test_the_frame_is_found_and_the_whole_picture_blurred(self):
        img = framed_scene()
        x, y, w, h, t = FRAME
        rects = PB.find_rects(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY))
        self.assertTrue(any(b[0] <= x + t and b[1] <= y + t and b[0] + b[2] >= x + w - t and b[1] + b[3] >= y + h - t
                            for b in rects), rects)                       # one box holds the whole picture
        out, rep = PB.blur_for_provider(img)                              # T-117: no busy-patch step to switch off
        self.assertGreaterEqual(rep.rects, 1)
        pic = (slice(y + t, y + h - t), slice(x + t, x + w - t))
        self.assertLess(detail(out[pic]), 0.05 * detail(img[pic]))
        fronts = (slice(160, 600), slice(210, 1390))
        self.assertTrue(np.array_equal(out[fronts], img[fronts]))         # fronts untouched

    def test_a_plain_front_in_a_textured_surround_is_not_taken(self):
        # a plain panel framed by wood grain (a cabinet door in a textured carcass) is not a picture
        img = framed_scene()
        x, y, w, h, t = FRAME
        img[y + t:y + h - t, x + t:x + w - t] = (225, 222, 215)
        rects = PB.find_rects(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY))
        self.assertFalse(any(b[0] < x + w and b[1] < y + h and b[0] + b[2] > x and b[1] + b[3] > y for b in rects), rects)

    def test_rectangle_blur_is_soft_full_inside(self):
        rng = np.random.default_rng(2)
        img = rng.integers(0, 256, size=(300, 400, 3), dtype=np.uint8)
        out = img.copy()
        b = (100, 80, 120, 90)
        self.assertEqual(PB.blur_soft_boxes(out, [b]), 1)
        x0, y0, x1, y1 = PB.box_bounds(b, 400, 300)
        a = PB.box_alpha(b, x0, y0, x1 - x0, y1 - y0)
        self.assertTrue((a[b[1] - y0:b[1] - y0 + b[3], b[0] - x0:b[0] - x0 + b[2]] == 1.0).all())   # whole box full
        self.assertGreater(int(((a > 0.05) & (a < 0.95)).sum()), 0)                                # soft fade outside
        self.assertLess(detail(out[80:170, 100:220]), 0.05 * detail(img[80:170, 100:220]))
        mask = np.ones(img.shape[:2], bool)
        mask[y0:y1, x0:x1] = False
        self.assertTrue(np.array_equal(out[mask], img[mask]))


class TestRecallFaceHead(unittest.TestCase):
    """T-072 r2: blur_recall keeps the old person-box score and adds a face/head score of what is blurred now."""

    def found(self, faces=(), people=(), rects=()):
        return {"face": list(faces), "person": list(people), "rect": list(rects), "patch": [],
                "patch_mask": np.zeros((H, W), bool)}

    def test_face_found_covered_face_missed_not(self):
        human = [{"category": "face", "box": [900, 600, 40, 50]}, {"category": "face", "box": [100, 100, 40, 50]}]
        f = self.found(faces=[PB.pad_box((900, 600, 40, 50), W, H, PB.FACE_PAD_FRAC)])
        self.assertEqual(blur_recall.face_head_score([W, H], human, f), (1, 2))

    def test_person_old_score_kept_face_head_score_by_head(self):
        body = (800, 200, 200, 750)
        human = [{"category": "person", "box": list(body)}]
        f = self.found(people=[body])
        self.assertEqual(blur_recall.score_photo([W, H], human, f)["covered"], {"person": [1, 1]})   # unchanged rule
        self.assertEqual(blur_recall.face_head_score([W, H], human, f), (1, 1))                     # head blurred
        legs_only = self.found(people=[(800, 700, 200, 250)])          # a detector box on the legs only
        self.assertEqual(blur_recall.face_head_score([W, H], human, legs_only), (0, 1))
        # the old rule still counts it (IoU 0.33 ≥ COVER_IOU): exactly the overstatement the new score shows
        self.assertEqual(blur_recall.score_photo([W, H], human, legs_only)["covered"], {"person": [1, 1]})

    def test_face_in_a_found_frame_covered_other_categories_ignored(self):
        human = [{"category": "face", "box": [1500, 720, 20, 24]}, {"category": "papers", "box": [10, 10, 50, 50]},
                 {"category": "person", "box": [300, 300, 100, 300], "not_identifying": True}]
        f = self.found(rects=[(1450, 700, 240, 200)])
        self.assertEqual(blur_recall.face_head_score([W, H], human, f), (2, 2))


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
