"""T-039c: the YOLOX-S person detector in the provider blur, and the D-215 "not identifying" bench rule. All $0,
synthetic images only (no photo of a person in the repo: positive cases use a fake detector, the real model runs on
blank / noise images only).

Checks: the committed model matches the pinned SHA-256 and SOURCES.md; a changed or missing model fails closed
(PersonModelError → the provider raises BlurFailed, no client made, $0); the verified net is built once; the decoding
keeps the person class only, at YOLOX_SCORE, after NMS, in image pixels; found people are counted and their heads
blurred (T-072, D-234: not the whole body; tests/test_face_only_blur_t072.py has the coverage checks); the real
model finds no person on a blank and a noise 2016 px image within the time limit; blur_recall counts a box marked
not_identifying as covered and lists it.
"""
import hashlib
import json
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
from scripts import blur_recall  # noqa: E402
from tests import test_ai_provider as T  # noqa: E402 – helpers only
from tests.test_auto_map_live_t039 import CONSENT, capturing, photo_on_wall  # noqa: E402

SMOKE_MAX_MS = 4000            # real YOLOX on one 2016 × 1512 image (one 640 px pass; measured in the card)


class TestModelFile(unittest.TestCase):
    def test_committed_model_matches_the_pinned_hash_and_sources(self):
        data = PB.YOLOX_PATH.read_bytes()
        self.assertEqual(len(data), 35858002)
        self.assertEqual(hashlib.sha256(data).hexdigest(), PB.YOLOX_SHA256)
        sources = (PB.YOLOX_PATH.parent / "SOURCES.md").read_text(encoding="utf-8")
        self.assertIn(PB.YOLOX_SHA256, sources)
        self.assertIn(PB.YOLOX_PATH.name, sources)

    def test_dockerfile_checks_the_same_hash(self):
        docker = (PB.YOLOX_PATH.parent.parent / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn(f"{PB.YOLOX_SHA256}  models/{PB.YOLOX_PATH.name}", docker)

    def test_verified_net_is_built_once(self):
        with mock.patch.object(PB, "_YOLOX", None):
            a = PB.load_yolox()
            self.assertIs(PB.load_yolox(), a)


class TestFailClosed(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ruler-yolox-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.rgb = photo_on_wall()
        self.bgr = cv2.cvtColor(self.rgb, cv2.COLOR_RGB2BGR)

    def changed_model(self) -> Path:
        data = bytearray(PB.YOLOX_PATH.read_bytes())
        data[len(data) // 2] ^= 0x01                                       # one bit: still a loadable-looking file
        p = self.dir / PB.YOLOX_PATH.name
        p.write_bytes(bytes(data))
        return p

    def assert_nothing_sent(self, model_path):
        fc, seen = capturing(T.good_script(self.bgr))
        made = []
        p = AgentMapProvider(env=T.ENV, client_factory=lambda key: made.append(1) or fc, sleep=lambda s: None)
        with mock.patch.object(PB, "_YOLOX", None), mock.patch.object(PB, "YOLOX_PATH", model_path):
            with self.assertRaises(BlurFailed) as cm:
                p.auto_map(self.bgr, CONSENT)
            self.assertIsNone(PB._YOLOX)                                    # a bad file is never cached
        self.assertEqual((cm.exception.cost_usd, fc.calls, len(seen)), (0.0, 0, 0))
        self.assertEqual(made, [])                                          # not even a client was made
        self.assertIn("PersonModelError", str(cm.exception))

    def test_hash_mismatch_sends_nothing_and_costs_nothing(self):
        bad = self.changed_model()
        with self.assertRaises(PB.PersonModelError):
            PB.load_yolox(bad)
        self.assert_nothing_sent(bad)

    def test_missing_model_sends_nothing_and_costs_nothing(self):
        self.assert_nothing_sent(self.dir / "no_such_model.onnx")

    def test_unloadable_model_with_matching_hash_fails_closed(self):
        junk = self.dir / "junk.onnx"
        junk.write_bytes(b"not an onnx file")
        with self.assertRaises(PB.PersonModelError):
            PB.load_yolox(junk, sha256=hashlib.sha256(b"not an onnx file").hexdigest())

    def test_blur_itself_raises_without_the_model(self):
        with mock.patch.object(PB, "_YOLOX", None), mock.patch.object(PB, "YOLOX_PATH", self.changed_model()):
            with self.assertRaises(PB.PersonModelError):
                PB.blur_for_provider(self.rgb)


class _FakeNet:
    """Stands in for the cv2.dnn net: returns the given raw rows (8400 × 85, YOLOX layout)."""

    def __init__(self, rows):
        self.rows, self.inputs = rows, []

    def setInput(self, blob):
        self.inputs.append(blob.shape)

    def getUnconnectedOutLayersNames(self):
        return ("output",)

    def forward(self, names):
        return [self.rows[None]]


def _row(out, i, cx, cy, w, h, obj, cls_scores):
    """Write a raw YOLOX row so that it decodes to centre (cx, cy), size (w, h) in 640 px input pixels."""
    grid, strides = PB._yolox_grid()
    s = strides[i, 0]
    out[i, 0], out[i, 1] = cx / s - grid[i, 0], cy / s - grid[i, 1]
    out[i, 2], out[i, 3] = np.log(w / s), np.log(h / s)
    out[i, 4] = obj
    for c, v in cls_scores.items():
        out[i, 5 + c] = v


class TestDecode(unittest.TestCase):
    def test_person_only_threshold_nms_and_scaled_back(self):
        out = np.zeros((8400, 85), np.float32)
        _row(out, 100, 200, 300, 100, 200, 0.95, {0: 0.95})                # a person (0.90)
        _row(out, 101, 204, 302, 100, 200, 0.90, {0: 0.90})                # the same person again (NMS drops it)
        _row(out, 200, 500, 100, 60, 60, 0.99, {56: 0.99})                 # a chair: other class, ignored
        _row(out, 300, 450, 400, 50, 120, 0.50, {0: 0.50})                 # person 0.25 < 0.3: ignored
        _row(out, 400, 100, 500, 40, 80, 0.60, {0: 0.60})                  # person 0.36 ≥ 0.3: kept
        img = np.zeros((1512, 2016, 3), np.uint8)
        net = _FakeNet(out)
        boxes = PB.yolox_boxes(net, img)
        self.assertEqual(net.inputs, [(1, 3, 640, 640)])
        r = 640 / 2016
        self.assertEqual(len(boxes), 2)
        def near(want):                                                    # ±1 px: float32 exp / log round trip
            return any(max(abs(a - b) for a, b in zip(want, got)) <= 1 for got in boxes)
        self.assertTrue(near(PB.clip_box(((200 - 50) / r, (300 - 100) / r, 100 / r, 200 / r), 2016, 1512)), boxes)
        self.assertTrue(near(PB.clip_box(((100 - 20) / r, (500 - 40) / r, 40 / r, 80 / r), 2016, 1512)), boxes)

    def test_nothing_above_threshold(self):
        self.assertEqual(PB.yolox_boxes(_FakeNet(np.zeros((8400, 85), np.float32)), np.zeros((300, 400, 3), np.uint8)), [])


class TestMerge(unittest.TestCase):
    def test_found_people_are_blurred(self):
        img = photo_on_wall()
        rng = np.random.default_rng(5)
        img[300:700, 1450:1650] = rng.integers(0, 256, size=(400, 200, 3), dtype=np.uint8)   # a busy 'body' area
        body = (1460, 310, 180, 380)
        # T-072 (D-234): a person's HEAD is blurred, not the whole body. The busy-patch step is off here so that
        # only the person path is measured (it would blur this noise 'body' on its own).
        with mock.patch.object(PB, "find_people_yolox", return_value=[body]), \
                mock.patch.object(PB, "find_people", return_value=[]), \
                mock.patch.object(PB, "find_patches", side_effect=lambda g: np.zeros(g.shape[:2], bool)):
            out, rep = PB.blur_for_provider(img)
        self.assertGreaterEqual(rep.people, 1)
        head = (slice(310, 390), slice(1510, 1590))                         # top of the body box, 80 × 80 px
        self.assertLess(out[head].std(), 0.25 * img[head].std())            # the head is unreadable
        legs = (slice(560, 680), slice(1470, 1630))
        self.assertTrue(np.array_equal(out[legs], img[legs]))               # D-234: the rest of the body stays
        fronts = (slice(160, 600), slice(210, 1390))
        self.assertTrue(np.array_equal(out[fronts], img[fronts]))           # fronts untouched

    def test_yolox_and_hog_boxes_both_kept(self):
        with mock.patch.object(PB, "find_people_yolox", return_value=[(10, 10, 100, 200)]), \
                mock.patch.object(PB, "find_people", return_value=[(20, 20, 100, 200)]):
            found = PB.detect(np.zeros((600, 800, 3), np.uint8))
        self.assertEqual(found["person"], [(10, 10, 100, 200), (20, 20, 100, 200)])


class TestRealModel(unittest.TestCase):
    def test_blank_and_noise_2016_images_no_person_in_time(self):
        PB.load_yolox()                                                     # the one-off load is not timed
        for img in (np.full((1512, 2016, 3), 200, np.uint8),
                    np.random.default_rng(0).integers(0, 256, (1512, 2016, 3), np.uint8)):
            t0 = time.perf_counter()
            people = PB.find_people_yolox(img)
            ms = 1000 * (time.perf_counter() - t0)
            print(f"[T-039c smoke] YOLOX {ms:.0f} ms", file=sys.stderr)
            self.assertEqual(people, [])
            self.assertLess(ms, SMOKE_MAX_MS)


class TestRecallNotIdentifying(unittest.TestCase):
    def test_score_photo_counts_not_identifying_as_covered(self):
        found = {"person": [], "face": [], "rect": [], "patch": [], "patch_mask": np.zeros((1000, 1000), bool)}
        human = [{"category": "person", "box": [900, 700, 41, 230], "not_identifying": True},
                 {"category": "person", "box": [100, 100, 100, 200]},
                 {"category": "person", "box": [400, 100, 100, 200], "not_identifying": False}]
        r = blur_recall.score_photo([1000, 1000], human, found)
        self.assertEqual(r["covered"], {"person": [1, 3]})
        self.assertEqual(r["not_identifying"], 1)

    def test_run_lists_not_identifying(self):
        d = Path(tempfile.mkdtemp(prefix="ruler-recall-d215-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        from PIL import Image
        Image.fromarray(np.full((600, 800, 3), 180, np.uint8)).save(d / "a.jpg", "JPEG", quality=95)
        boxes = {"photos": {"a.jpg": {"size": [800, 600], "boxes": [
            {"id": "a1", "category": "person", "box": [770, 300, 30, 200], "not_identifying": True},
            {"id": "a2", "category": "papers", "box": [100, 100, 50, 50]}]}}}
        (d / "boxes.json").write_text(json.dumps(boxes), encoding="utf-8")
        out = []
        self.assertEqual(blur_recall.run(d, d / "boxes.json", out_fn=out.append), 0)
        text = "\n".join(out)
        self.assertIn("person | 1/1", text)
        self.assertIn("all | 1/2", text)
        self.assertIn("not identifying: 1", text)
        self.assertIn("a.jpg: covered papers 0/1 person 1/1; detector boxes 0 (false 0); not identifying 1", text)


if __name__ == "__main__":
    unittest.main()
