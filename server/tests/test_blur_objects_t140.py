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


if __name__ == "__main__":
    unittest.main()
