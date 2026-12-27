"""T-039b: the YuNet face detector in the provider blur. All $0, synthetic images only (no photo of a person in the
repo: the positive cases use a fake detector, the real model runs on blank / noise images only).

Checks: the committed model matches the pinned SHA-256 and SOURCES.md; a changed or missing model file fails closed
(FaceModelError → the provider raises BlurFailed, no client made, $0); the verified detector is built once; the pass
boxes are scaled back to image pixels, merged and padded; found faces are blurred and counted; the real model finds
nothing on a blank 2016 px image within the time limit.
"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import privacy_blur as PB  # noqa: E402
from cloud.ai_provider import AgentMapProvider  # noqa: E402
from cloud.providers import BlurFailed  # noqa: E402
from tests import test_ai_provider as T  # noqa: E402 – helpers only
from tests.test_auto_map_live_t039 import CONSENT, capturing, photo_on_wall  # noqa: E402

SMOKE_MAX_MS = 4000            # real YuNet on one blank 2016 × 1512 image (measured 0.6–1.3 s on the dev PC)


class TestModelFile(unittest.TestCase):
    def test_committed_model_matches_the_pinned_hash_and_sources(self):
        import hashlib
        data = PB.YUNET_PATH.read_bytes()
        self.assertEqual(len(data), 232589)
        self.assertEqual(hashlib.sha256(data).hexdigest(), PB.YUNET_SHA256)
        sources = (PB.YUNET_PATH.parent / "SOURCES.md").read_text(encoding="utf-8")
        self.assertIn(PB.YUNET_SHA256, sources)
        self.assertIn(PB.YUNET_PATH.name, sources)

    def test_verified_detector_is_built_once(self):
        with mock.patch.object(PB, "_YUNET", None):
            a = PB.load_yunet()
            self.assertIs(PB.load_yunet(), a)


class TestFailClosed(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ruler-yunet-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.rgb = photo_on_wall()
        self.bgr = cv2.cvtColor(self.rgb, cv2.COLOR_RGB2BGR)

    def changed_model(self) -> Path:
        data = bytearray(PB.YUNET_PATH.read_bytes())
        data[len(data) // 2] ^= 0x01                                       # one bit: still a loadable-looking file
        p = self.dir / PB.YUNET_PATH.name
        p.write_bytes(bytes(data))
        return p

    def provider(self):
        fc, seen = capturing(T.good_script(self.bgr))
        made = []
        p = AgentMapProvider(env=T.ENV, client_factory=lambda key: made.append(1) or fc, sleep=lambda s: None)
        return p, fc, seen, made

    def assert_nothing_sent(self, model_path):
        p, fc, seen, made = self.provider()
        with mock.patch.object(PB, "_YUNET", None), mock.patch.object(PB, "YUNET_PATH", model_path):
            with self.assertRaises(BlurFailed) as cm:
                p.auto_map(self.bgr, CONSENT)
            self.assertIsNone(PB._YUNET)                                    # a bad file is never cached
        self.assertEqual((cm.exception.cost_usd, fc.calls, len(seen)), (0.0, 0, 0))
        self.assertEqual(made, [])                                          # not even a client was made
        self.assertIn("FaceModelError", str(cm.exception))

    def test_hash_mismatch_sends_nothing_and_costs_nothing(self):
        bad = self.changed_model()
        with self.assertRaises(PB.FaceModelError):
            PB.load_yunet(bad)
        self.assert_nothing_sent(bad)

    def test_missing_model_sends_nothing_and_costs_nothing(self):
        self.assert_nothing_sent(self.dir / "no_such_model.onnx")

    def test_blur_itself_raises_without_the_model(self):
        with mock.patch.object(PB, "_YUNET", None), mock.patch.object(PB, "YUNET_PATH", self.changed_model()):
            with self.assertRaises(PB.FaceModelError):
                PB.blur_for_provider(self.rgb)

    def test_right_bytes_under_any_name_load(self):
        p = self.dir / "renamed.onnx"
        shutil.copyfile(PB.YUNET_PATH, p)
        self.assertIsNotNone(PB.load_yunet(p))


class _FakeDet:
    """Stands in for cv2.FaceDetectorYN: one face per pass, given in that pass's input pixels."""

    def __init__(self, faces_by_size):
        self.faces_by_size, self.sizes, self.size = faces_by_size, [], None

    def setInputSize(self, size):
        self.size = tuple(size)
        self.sizes.append(self.size)

    def detect(self, img):
        assert (img.shape[1], img.shape[0]) == self.size
        rows = self.faces_by_size.get(self.size)
        if not rows:
            return 0, None
        return len(rows), np.array([list(r) + [0.0] * 10 + [0.95] for r in rows], np.float32)


class TestMerge(unittest.TestCase):
    def test_passes_are_scaled_back_and_merged(self):
        img = np.zeros((1512, 2016, 3), np.uint8)
        det = _FakeDet({(2016, 1512): [(100, 100, 20, 24)],                # a small face, found at full size
                        (640, 480): [(32, 32, 6, 8), (300, 200, 100, 120)]})  # the same small face + a close face
        boxes = PB.yunet_boxes(det, img)
        self.assertEqual(det.sizes, [(2016, 1512), (640, 480)])
        s = 2016 / 640
        self.assertIn((100, 100, 20, 24), boxes)
        self.assertIn(tuple(int(round(v * s)) for v in (300, 200, 100, 120)), boxes)
        self.assertEqual(len(boxes), 2)                                     # 32,32,6,8 → 101,101,19,25: IoU 0.84, once

    def test_small_image_runs_one_pass(self):
        det = _FakeDet({})
        self.assertEqual(PB.yunet_boxes(det, np.zeros((480, 640, 3), np.uint8)), [])
        self.assertEqual(det.sizes, [(640, 480)])

    def test_face_boxes_are_padded_and_clipped(self):
        with mock.patch.object(PB, "load_yunet", return_value=_FakeDet({(400, 300): [(0, 100, 40, 40), (200, 100, 40, 40)]})):
            boxes = PB.find_faces_yunet(np.zeros((300, 400, 3), np.uint8))
        self.assertIn((0, 90, 50, 60), boxes)                               # clipped at the left edge
        self.assertIn((190, 90, 60, 60), boxes)                             # 40 + 2 × 25 %

    def test_found_faces_are_blurred(self):
        img = photo_on_wall()
        rng = np.random.default_rng(3)
        img[700:820, 1480:1580] = rng.integers(0, 256, size=(120, 100, 3), dtype=np.uint8)   # a busy 'face' area
        face = (1490, 710, 80, 100)
        # T-140 C: a noise patch has no skin colour; this test measures how a FOUND face is blurred (check off here)
        with mock.patch.object(PB, "find_faces_yunet", return_value=[PB.pad_box(face, 1800, 1200, PB.FACE_PAD_FRAC)]), \
                mock.patch.object(PB, "FACE_COLOUR_CHECK", False):
            out, rep = PB.blur_for_provider(img)
        self.assertGreaterEqual(rep.faces, 1)
        self.assertTrue(rep.faces_checked)
        roi = (slice(710, 810), slice(1490, 1570))
        self.assertLess(out[roi].std(), 0.25 * img[roi].std())              # the face is unreadable
        fronts = (slice(160, 600), slice(210, 1390))
        self.assertTrue(np.array_equal(out[fronts], img[fronts]))           # fronts untouched

    def test_faces_merge_with_haar_boxes(self):
        y = [(10, 10, 50, 50)]
        with mock.patch.object(PB, "find_faces_yunet", return_value=y), \
                mock.patch.object(PB, "FACE_COLOUR_CHECK", False), \
                mock.patch.object(PB, "find_faces", return_value=([(12, 12, 50, 50), (300, 300, 40, 40)], True)):
            found = PB.detect(np.zeros((600, 800, 3), np.uint8))
        self.assertEqual(len(found["face"]), 2)                             # the same face once, the other kept


class TestRealModel(unittest.TestCase):
    def test_blank_2016_image_no_faces_in_time(self):
        PB.load_yunet()                                                     # the one-off load is not timed
        for img in (np.full((1512, 2016, 3), 200, np.uint8),
                    np.random.default_rng(0).integers(0, 256, (1512, 2016, 3), np.uint8)):
            t0 = time.perf_counter()
            faces = PB.find_faces_yunet(img)
            ms = 1000 * (time.perf_counter() - t0)
            self.assertEqual(faces, [])
            self.assertLess(ms, SMOKE_MAX_MS)


if __name__ == "__main__":
    unittest.main()
