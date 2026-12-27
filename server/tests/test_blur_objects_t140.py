"""T-140 (owner D-299): the provider blur stops blurring objects. All $0, synthetic images only (no photo of a person
in the repo: the figures are drawn shapes; a found person comes from a fake YOLOX where the real model can't be shown
one).

A. The HOG people detector is gone (bench, 26 photos: 0 real people, 5 objects – its head disc landed on a coffee
   machine top). YOLOX stays for whole bodies:
   - a drawn "appliance with a round kettle on top" that OpenCV's HOG people detector (the removed step, same
     settings) reports as a person: today's blur finds no person there and leaves the kettle disc as it was;
   - a person seen from behind (no face for YuNet, a body box from YOLOX) still gets the head blur, the rest of the body
     stays;
   - fail-closed is unchanged (tests/test_person_blur_t039c.py: a missing / changed person model sends nothing).

C. The face colour check on YuNet faces (owner D-304: ON by default, FACE_COLOUR_CHECK switches it off). Faces are fake
   YuNet boxes over drawn patches (the real YuNet can't be shown a person here):
   - switch off: the faces are exactly what YuNet gave (the check never runs), as before T-140 C;
   - switch on: line-drawn and cartoon-coloured faces are dropped; real skin-coloured faces (light and dark) are kept;
     a grey face inside a found frame or a found person is kept unchecked;
   - the two KNOWN RISKS, stated as they are (the test asserts today's real outcome, so a change shows up):
     (1) a black-and-white photo of a person whose frame the rectangle step misses LOSES its blur with the check on;
     (2) a dim, colour-poor real face (like bench photo l1234: skin share 0.35, saturation 30) whose body YOLOX misses
         LOSES its blur with the check on; the same face is kept when YOLOX finds the body.
     A sepia photo and a dim but warm-lit face keep their blur.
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

# the removed HOG step's settings at 465f2a2 (kept here only to show the test image is a HOG-only false hit)
OLD_HOG_SIDE, OLD_HOG_STEP, OLD_HOG_MIN = 800, 1.05, 0.5


def old_hog_people(rgb) -> list:
    """What the removed step found (same detector, pyramid, stride and weight cut as privacy_blur at 465f2a2)."""
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    s = min(1.0, OLD_HOG_SIDE / max(gray.shape[:2]))
    small = cv2.resize(gray, (int(gray.shape[1] * s), int(gray.shape[0] * s)), interpolation=cv2.INTER_AREA)
    rects, weights = hog.detectMultiScale(small, winStride=(8, 8), padding=(8, 8), scale=OLD_HOG_STEP)
    return [tuple(int(round(v / s)) for v in r) for r, wt in zip(rects, np.ravel(weights) if len(rects) else [])
            if float(wt) >= OLD_HOG_MIN]


def detail(a) -> float:
    """Fine detail (variance of the Laplacian of the grey image): near 0 once a region is blurred."""
    return float(cv2.Laplacian(cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_RGB2GRAY), cv2.CV_64F).var())


KETTLE = (936, 218, 16)        # centre x, centre y, radius of the drawn kettle disc on the appliance


def appliance_scene():
    """The synthetic kitchen with a tall dark machine (a central cup recess in its lower half) on a light panel and a
    round kettle on top: a head-sized disc over a body-like block, the shape the HOG detector took for a person."""
    img = photo_on_wall()
    x0, y0, w, h = 900, 200, 72, 240
    cv2.rectangle(img, (x0 - 20, y0 - 20), (x0 + w + 20, y0 + h + 40), (230, 230, 230), -1)
    cx, cy, r = KETTLE
    cv2.circle(img, (cx, cy), r, (30, 30, 30), -1)
    cv2.rectangle(img, (x0, y0 + 37), (x0 + w, y0 + 132), (30, 30, 30), -1)
    cv2.rectangle(img, (x0 + 9, y0 + 132), (x0 + w // 2 - 5, y0 + h), (30, 30, 30), -1)
    cv2.rectangle(img, (x0 + w // 2 + 5, y0 + 132), (x0 + w - 9, y0 + h), (30, 30, 30), -1)
    return img


class TestHogGone(unittest.TestCase):
    def test_no_hog_step_left(self):
        for name in ("find_people", "_HOG", "HOG_WORK_SIDE", "HOG_SCALE_STEP", "HOG_MIN_WEIGHT"):
            self.assertFalse(hasattr(PB, name), name)

    def test_appliance_with_a_kettle_is_not_blurred_as_a_head(self):
        img = appliance_scene()
        hog = old_hog_people(img)
        cx, cy, r = KETTLE
        self.assertTrue(any(b[0] <= cx <= b[0] + b[2] and b[1] <= cy - r and b[1] + b[3] > cy for b in hog),
                        f"the removed HOG step must report this machine as a person (else the test shows nothing): {hog}")
        # real YuNet + real YOLOX; the rectangle step is not under test here (it may take the machine's outline)
        with mock.patch.object(PB, "find_rects", return_value=[]):
            found = PB.detect(img)
            out, rep = PB.blur_for_provider(img)
        self.assertEqual((found["person"], found["face"], rep.people, rep.blurred), ([], [], 0, 0))
        disc = (slice(cy - 2 * r, cy + 2 * r), slice(cx - 2 * r, cx + 2 * r))   # the kettle and the panel around it
        self.assertTrue(np.array_equal(out[disc], img[disc]))                   # no head disc on the appliance
        self.assertTrue(np.array_equal(out, img))


def back_view_figure(img, x, y, w, h):
    """A person seen from behind, drawn: dark hair disc (no eyes, nose or mouth), shoulders, a shirt and trousers."""
    rng = np.random.default_rng(11)
    hr = w // 4
    cv2.rectangle(img, (x, y + 2 * hr), (x + w, y + h // 2), (70, 90, 160), -1)                    # shirt
    cv2.rectangle(img, (x + w // 6, y + h // 2), (x + 5 * w // 6, y + h), (40, 40, 60), -1)         # trousers
    head = img[y:y + 2 * hr, x + w // 2 - hr:x + w // 2 + hr]
    hair = np.clip(rng.normal(45, 18, head.shape), 0, 255).astype(np.uint8)                          # textured hair
    m = np.zeros(head.shape[:2], np.uint8)
    cv2.circle(m, (hr, hr), hr, 1, -1)
    head[m > 0] = hair[m > 0]
    return img


class TestPersonFromBehind(unittest.TestCase):
    def test_body_only_person_still_gets_the_head_blur(self):
        img = photo_on_wall()
        x, y, w, h = 600, 300, 160, 520
        back_view_figure(img, x, y, w, h)
        body = (x - 5, y - 5, w + 10, h + 10)                              # what YOLOX gives for a whole body
        with mock.patch.object(PB, "find_people_yolox", return_value=[body]), \
                mock.patch.object(PB, "find_rects", return_value=[]):
            found = PB.detect(img)                                          # real YuNet: no face on a back view
            out, rep = PB.blur_for_provider(img)
        self.assertEqual(found["face"], [])
        self.assertEqual(rep.people, 1)
        hr = w // 4
        head = (slice(y + 4, y + 2 * hr - 4), slice(x + w // 2 - hr + 4, x + w // 2 + hr - 4))
        self.assertLess(detail(out[head]), 0.01 * detail(img[head]))        # the back of the head is unreadable
        legs = (slice(y + h - 120, y + h - 10), slice(x + w // 6 + 4, x + 5 * w // 6 - 4))
        self.assertTrue(np.array_equal(out[legs], img[legs]))               # D-234: not the whole body


# ---------------------------------------------------------------- C: face colour check
def patch(img, box, rgb, noise, seed=0, grey=False):
    """Fill a raw face box with a colour plus noise (a face-like texture of that colour); grey=True: the same value in
    all three channels (a black-and-white photo)."""
    x, y, w, h = box
    rng = np.random.default_rng(seed)
    px = np.clip(rng.normal(rgb, noise, (h, w, 3)), 0, 255)
    if grey:
        px = np.repeat(px.mean(axis=2, keepdims=True), 3, axis=2)
    img[y:y + h, x:x + w] = px.astype(np.uint8)
    return img


def line_drawing(img, box):
    """A chef figure's face drawn on a white tile: black outline, eyes and a smile."""
    x, y, w, h = box
    img[y:y + h, x:x + w] = 245
    cv2.ellipse(img, (x + w // 2, y + h // 2), (w // 2 - 3, h // 2 - 3), 0, 0, 360, (20, 20, 20), 3)
    for ex in (x + w // 3, x + 2 * w // 3):
        cv2.circle(img, (ex, y + h // 3), 4, (20, 20, 20), -1)
    cv2.ellipse(img, (x + w // 2, y + 2 * h // 3), (w // 5, h // 10), 0, 0, 180, (20, 20, 20), 3)
    return img


REAL_LIGHT = (300, 420, 80, 100)        # raw YuNet boxes on photo_on_wall (fronts / wall, away from its frame)
REAL_DARK = (500, 420, 80, 100)
ART_LINES = (700, 420, 80, 100)
ART_BLUE = (900, 420, 80, 100)


def colour_scene():
    img = photo_on_wall()
    patch(img, REAL_LIGHT, (205, 150, 125), 10, 1)
    patch(img, REAL_DARK, (110, 70, 50), 8, 2)
    line_drawing(img, ART_LINES)
    patch(img, ART_BLUE, (80, 120, 220), 5, 3)
    return img


def run_c(img, raw_faces, people=(), rects=(), switch=True):
    """detect + blur with fake YuNet (raw boxes padded as find_faces_yunet does), YOLOX and rectangle steps."""
    W, H = img.shape[1], img.shape[0]
    padded = [PB.pad_box(b, W, H, PB.FACE_PAD_FRAC) for b in raw_faces]
    with mock.patch.object(PB, "find_faces_yunet", return_value=padded), \
            mock.patch.object(PB, "find_people_yolox", return_value=list(people)), \
            mock.patch.object(PB, "find_rects", return_value=list(rects)), \
            mock.patch.object(PB, "FACE_COLOUR_CHECK", switch):
        found = PB.detect(img)
        out, rep = PB.blur_for_provider(img)
    return padded, found, out, rep


def kept(found, padded, raw):
    return padded[raw] in found["face"]


class TestColourCheckSwitch(unittest.TestCase):
    def test_on_by_default_owner_d304(self):
        self.assertIs(PB.FACE_COLOUR_CHECK, True)

    def test_off_is_the_blur_as_before(self):
        img = colour_scene()
        raws = [REAL_LIGHT, REAL_DARK, ART_LINES, ART_BLUE]
        with mock.patch.object(PB, "face_is_art", side_effect=AssertionError("the check ran with the switch off")):
            padded, found, out, rep = run_c(img, raws, switch=False)
        self.assertEqual(found["face"], PB.merge_duplicates(padded))        # every YuNet face, as YuNet gave it
        self.assertEqual((rep.faces, rep.art_faces, found["art_faces"]), (4, 0, 0))
        for raw in raws:                                                    # all four blurred, drawn ones included
            x, y, w, h = raw
            reg = (slice(y + 10, y + h - 10), slice(x + 10, x + w - 10))
            self.assertLess(detail(out[reg]), 0.05 * max(detail(img[reg]), 1e-6) + 1.0, raw)


class TestColourCheckOn(unittest.TestCase):
    def test_drawn_faces_dropped_real_faces_kept(self):
        img = colour_scene()
        raws = [REAL_LIGHT, REAL_DARK, ART_LINES, ART_BLUE]
        padded, found, out, rep = run_c(img, raws)
        p = dict(zip(raws, padded))
        self.assertEqual(found["face"], PB.merge_duplicates([p[REAL_LIGHT], p[REAL_DARK]]))
        self.assertEqual((rep.faces, rep.art_faces), (2, 2))
        self.assertIn("art_faces=2", rep.as_log())
        for raw in (ART_LINES, ART_BLUE):                                   # the drawings stay as they are
            x, y, w, h = raw
            self.assertTrue(np.array_equal(out[y:y + h, x:x + w], img[y:y + h, x:x + w]), raw)
        for raw in (REAL_LIGHT, REAL_DARK):                                 # real faces blurred
            x, y, w, h = raw
            reg = (slice(y + 10, y + h - 10), slice(x + 10, x + w - 10))
            self.assertLess(detail(out[reg]), 0.05 * detail(img[reg]), raw)

    def test_grey_face_in_a_found_frame_or_person_is_kept(self):
        img = photo_on_wall()
        a, b = (300, 420, 80, 100), (700, 420, 80, 100)
        patch(img, a, (128, 128, 128), 20, 4, grey=True)
        patch(img, b, (128, 128, 128), 20, 5, grey=True)
        frame = (280, 400, 120, 140)                                        # the rectangle step found its frame
        person = (660, 400, 160, 480)                                       # YOLOX found the body
        padded, found, out, rep = run_c(img, [a, b], people=[person], rects=[frame])
        self.assertEqual(sorted(found["face"]), sorted(padded))
        self.assertEqual(rep.art_faces, 0)

    def test_sepia_photo_and_dim_warm_face_keep_their_blur(self):
        img = photo_on_wall()
        sepia, warm = (300, 420, 80, 100), (700, 420, 80, 100)
        patch(img, sepia, (150, 125, 100), 10, 6)
        patch(img, warm, (70, 48, 38), 4, 7)
        padded, found, out, rep = run_c(img, [sepia, warm])
        self.assertEqual(sorted(found["face"]), sorted(padded))


class TestColourCheckKnownRisks(unittest.TestCase):
    """KNOWN RISK, owner informed (T-140 proposal, D-304). These tests assert what the check really does, so the risk is
    visible in the test list; if the check is improved to keep these faces, flip the assertions."""

    def test_risk1_black_and_white_photo_without_a_found_frame_loses_its_blur(self):
        img = photo_on_wall()
        bw = (300, 420, 80, 100)
        patch(img, bw, (128, 128, 128), 20, 8, grey=True)                              # a b/w photo of a person (grey face)
        self.assertLess(PB.face_colour(img, bw)[1], PB.FACE_SAT_MIN)        # no colour at all
        padded, found, out, rep = run_c(img, [bw])                          # no frame found, no YOLOX person
        self.assertEqual((found["face"], rep.art_faces), ([], 1))           # RISK: dropped, NOT blurred
        x, y, w, h = bw
        self.assertTrue(np.array_equal(out[y:y + h, x:x + w], img[y:y + h, x:x + w]))
        padded, found, out, rep = run_c(img, [bw], switch=False)            # switch off: blurred as before
        self.assertEqual(found["face"], padded)

    def test_risk2_dim_colour_poor_face_that_yolox_misses_loses_its_blur(self):
        img = photo_on_wall()
        dim = (300, 420, 80, 100)
        patch(img, dim, (52, 47, 44), 3, 9)                                 # dim, grey-lit real face (like l1234)
        skin, sat = PB.face_colour(img, dim)
        self.assertLess(skin, PB.FACE_SKIN_MIN)
        padded, found, out, rep = run_c(img, [dim])                         # YOLOX misses the body
        self.assertEqual((found["face"], rep.art_faces), ([], 1))           # RISK: dropped, NOT blurred
        x, y, w, h = dim
        self.assertTrue(np.array_equal(out[y:y + h, x:x + w], img[y:y + h, x:x + w]))
        body = (250, 380, 180, 560)                                         # YOLOX finds the body: face kept
        padded, found, out, rep = run_c(img, [dim], people=[body])
        self.assertEqual((found["face"], rep.art_faces), (padded, 0))


if __name__ == "__main__":
    unittest.main()
