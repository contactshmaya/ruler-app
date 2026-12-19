"""scripts/bench_blur.py on SYNTHETIC images only (T-026, D-184): irreversible blur inside the boxes, nothing outside,
no EXIF / GPS in the copies, originals untouched, refusals, review sheet + REVIEW.md."""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)
_spec = importlib.util.spec_from_file_location("bench_blur", os.path.join(SERVER, "scripts", "bench_blur.py"))
bench_blur = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench_blur)


def synthetic(w=320, h=240, seed=0) -> np.ndarray:
    """Checkerboard + noise: lots of fine detail, so a weak blur would be visible in the numbers."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    board = (((xx // 4) + (yy // 4)) % 2 * 200).astype(np.uint8)
    img = np.stack([board, 255 - board, board // 2], axis=-1)
    return np.clip(img.astype(int) + rng.integers(-20, 20, img.shape), 0, 255).astype(np.uint8)


def jpeg_with_gps(rgb: np.ndarray) -> bytes:
    im = Image.fromarray(rgb)
    exif = Image.Exif()
    exif[0x010F] = "SyntheticCam"                      # Make
    exif[0x8825] = {1: "N", 2: (32.0, 5.0, 0.0), 3: "E", 4: (34.0, 46.0, 0.0)}   # GPS IFD
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95, exif=exif.tobytes())
    return buf.getvalue()


def lap_energy(a: np.ndarray) -> float:
    g = a.astype(float).mean(axis=-1)
    return float(np.abs(g[1:-1, 1:-1] * 4 - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]).mean())


def box_doc(entries: dict, status="pending") -> dict:
    return {"version": 1, "review": {"status": status, "by": None, "date": None}, "photos": entries}


class BlurPixels(unittest.TestCase):
    def test_inside_destroyed_outside_identical(self):
        img = synthetic()
        box = [40, 30, 120, 90]
        out = bench_blur.blur_image(img, [{"id": "a", "category": "person", "box": box}])
        x, y, w, h = box
        mask = np.zeros(img.shape[:2], bool)
        mask[y:y + h, x:x + w] = True
        self.assertTrue(np.array_equal(out[~mask], img[~mask]))          # nothing outside the box changes
        self.assertLess(lap_energy(out[y:y + h, x:x + w]), lap_energy(img[y:y + h, x:x + w]) * 0.03)
        # irreversible: the box holds far fewer distinct colours than it had (detail averaged away)
        self.assertLess(len(np.unique(out[y:y + h, x:x + w].reshape(-1, 3), axis=0)),
                        len(np.unique(img[y:y + h, x:x + w].reshape(-1, 3), axis=0)) / 4)
        self.assertTrue(np.array_equal(img, synthetic()))                  # input array not touched

    def test_small_box_still_blurred(self):
        img = synthetic()
        out = bench_blur.blur_image(img, [{"id": "a", "category": "screen", "box": [10, 10, 14, 9]}])
        self.assertLess(lap_energy(out[10:19, 10:24]), lap_energy(img[10:19, 10:24]) * 0.2)

    def test_clean_jpeg_has_no_metadata(self):
        self.assertTrue(bench_blur.has_metadata(jpeg_with_gps(synthetic())))
        clean = bench_blur.encode_clean_jpeg(synthetic())
        self.assertFalse(bench_blur.has_metadata(clean))
        self.assertEqual(Image.open(io.BytesIO(clean)).format, "JPEG")


class BoxFile(unittest.TestCase):
    def ok_entry(self, **kw):
        e = {"size": [320, 240], "boxes": [{"id": "p-1", "category": "papers", "box": [0, 0, 10, 10]}]}
        e.update(kw)
        return e

    def test_valid(self):
        bench_blur.validate_boxes(box_doc({"p.jpg": self.ok_entry()}))

    def test_refusals(self):
        bad = [
            {"p.jpg": self.ok_entry(boxes=[{"id": "x", "category": "pets", "box": [0, 0, 5, 5]}])},
            {"p.jpg": self.ok_entry(boxes=[{"id": "x", "category": "person", "box": [300, 0, 30, 5]}])},
            {"p.jpg": self.ok_entry(boxes=[{"id": "x", "category": "person", "box": [0, 0, 0, 5]}])},
            {"p.jpg": self.ok_entry(boxes=[{"id": "x", "category": "person", "box": [0, 0, 5, 5]},
                                           {"id": "x", "category": "photo", "box": [6, 6, 5, 5]}])},
            {"../p.jpg": self.ok_entry()},
            {"p.png": self.ok_entry()},
        ]
        for photos in bad:
            with self.assertRaises(bench_blur.Refused):
                bench_blur.validate_boxes(box_doc(photos))
        with self.assertRaises(bench_blur.Refused):
            bench_blur.validate_boxes(box_doc({"p.jpg": self.ok_entry()}, status="ok"))


class FullRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench_blur_test_"))
        self.images = self.tmp / "images"
        self.images.mkdir()
        self.photos = {"a.jpg": synthetic(320, 240, 1), "b.jpg": synthetic(200, 300, 2)}
        for n, rgb in self.photos.items():
            (self.images / n).write_bytes(jpeg_with_gps(rgb))
        self.boxes = self.tmp / "boxes.json"
        self.boxes.write_text(json.dumps(box_doc({
            "a.jpg": {"size": [320, 240], "boxes": [{"id": "a-1", "category": "person", "box": [20, 20, 100, 80]},
                                                     {"id": "a-2", "category": "photo", "box": [200, 100, 60, 60]}],
                      "unsure": "a-2"},
            "b.jpg": {"size": [200, 300], "boxes": []}})), encoding="utf-8")
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def hashes(self):
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.images.iterdir()}

    def test_run_writes_copies_sheets_review_and_keeps_originals(self):
        before = self.hashes()
        mtimes = {p.name: p.stat().st_mtime_ns for p in self.images.iterdir()}
        out = self.tmp / "out"
        self.assertEqual(bench_blur.run(self.images, self.boxes, out, out_fn=self.lines.append), 0)
        self.assertEqual(self.hashes(), before)
        self.assertEqual({p.name: p.stat().st_mtime_ns for p in self.images.iterdir()}, mtimes)
        self.assertEqual(sorted(p.name for p in self.images.iterdir()), ["a.jpg", "b.jpg"])   # nothing added
        report = json.loads((out / "blur_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["originals_unchanged"], 2)
        copied = json.loads((out / "boxes.json").read_text(encoding="utf-8"))           # box file copied along
        self.assertEqual(copied, json.loads(self.boxes.read_text(encoding="utf-8")))
        self.assertEqual(report["boxes_sha256"], bench_blur.boxes_digest(copied))
        for n in ("a.jpg", "b.jpg"):
            data = (out / "blurred" / n).read_bytes()
            self.assertFalse(bench_blur.has_metadata(data))
            self.assertEqual(hashlib.sha256(data).hexdigest(), report["photos"][n]["blurred_sha256"])
            self.assertTrue((out / "sheets" / f"{Path(n).stem}_sheet.jpg").is_file())
        a = np.asarray(Image.open(out / "blurred" / "a.jpg").convert("RGB"))
        orig = bench_blur.read_rgb(self.images / "a.jpg")             # what the tool decoded (JPEG q95)
        self.assertLess(lap_energy(a[20:100, 20:120]), lap_energy(orig[20:100, 20:120]) * 0.05)
        # away from the boxes the copy equals a plain clean re-encode of the original (JPEG blocks not touching a box)
        plain = np.asarray(Image.open(io.BytesIO(bench_blur.encode_clean_jpeg(orig))).convert("RGB"))
        self.assertTrue(np.array_equal(a[160:240, 0:176], plain[160:240, 0:176]))
        md = (out / "REVIEW.md").read_text(encoding="utf-8")
        for s in ("a-1", "a-2", "OK / missed / too much", "Unsure: a-2", "2/2"):
            self.assertIn(s, md)
        self.assertIn("2 photos, 2 boxes", self.lines[-1])

    def test_previous_review_carried_and_changes_marked(self):
        first = self.tmp / "r1"
        self.assertEqual(bench_blur.run(self.images, self.boxes, first, out_fn=self.lines.append), 0)
        md = (first / "REVIEW.md").read_text(encoding="utf-8")
        md = md.replace("| a-1 | person | [20, 20, 100, 80] | ", "| a-1 | person | [20, 20, 100, 80] | ")
        md = md.replace("Originals unchanged", "**Vera:** all fine\n\nOriginals unchanged", 1)
        rows = md.splitlines()
        for i, line in enumerate(rows):
            if line.startswith("| a-1 |") or line.startswith("| a-2 |"):
                rows[i] = line[:-3] + " OK (Vera) |"
            if line.startswith("| (missed?)"):
                rows[i] = "| (missed?) | | | | none missed (Vera) |"
            if line.startswith("| – |"):
                rows[i] = "| – | – | – | no personal data seen | OK (Vera) |"
        (first / "REVIEW.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
        before_r1 = {p.name: p.read_bytes() for p in first.rglob("*") if p.is_file()}
        doc = json.loads(self.boxes.read_text(encoding="utf-8"))
        doc["photos"]["a.jpg"]["boxes"][0]["box"] = [30, 20, 90, 80]                  # a-1 changed
        doc["photos"]["b.jpg"]["boxes"] = [{"id": "b-1", "category": "screen", "box": [5, 5, 20, 10]}]   # new
        doc["photos"]["a.jpg"]["score_note"] = "fronts behind people: don't score"
        boxes2 = self.tmp / "boxes_r2.json"
        boxes2.write_text(json.dumps(doc), encoding="utf-8")
        second = self.tmp / "r2"
        self.assertEqual(bench_blur.run(self.images, boxes2, second, out_fn=self.lines.append, previous=first,
                                        rnd="r2"), 0)
        md2 = (second / "REVIEW.md").read_text(encoding="utf-8")
        self.assertIn("**Vera:** all fine", md2)
        self.assertIn("| a-1 | person | [30, 20, 90, 80] |  | r2: changed (was [20, 20, 100, 80]) – to check; "
                      "earlier: OK (Vera) |", md2)
        self.assertIn("| a-2 | photo | [200, 100, 60, 60] |  | OK (Vera) |", md2)
        self.assertIn("| b-1 | screen | [5, 5, 20, 10] |  | r2: new box – to check |", md2)
        self.assertIn("| (missed?) | | | | none missed (Vera) |", md2)
        self.assertIn("Scoring note: fronts behind people: don't score", md2)
        self.assertEqual({p.name: p.read_bytes() for p in first.rglob("*") if p.is_file()}, before_r1)  # r1 untouched
        self.assertEqual(bench_blur.run(self.images, boxes2, first, out_fn=self.lines.append, previous=first), 2)

    def test_refuses_existing_folder_with_content(self):
        out = self.tmp / "old_run"
        out.mkdir()
        (out / "something.txt").write_text("x")
        self.assertEqual(bench_blur.run(self.images, self.boxes, out, out_fn=self.lines.append), 2)
        self.assertIn("older run", self.lines[-1])

    def test_refuses_photo_folder_as_output(self):
        before = self.hashes()
        for out in (self.images, self.images / "sub"):
            self.assertEqual(bench_blur.run(self.images, self.boxes, out, out_fn=self.lines.append), 2)
        self.assertEqual(self.hashes(), before)
        self.assertFalse((self.images / "sub").exists())

    def test_refuses_mismatch_between_boxes_and_folder(self):
        (self.images / "c.jpg").write_bytes(jpeg_with_gps(synthetic(50, 50)))
        self.assertEqual(bench_blur.run(self.images, self.boxes, self.tmp / "o", out_fn=self.lines.append), 2)
        self.assertIn("differ", self.lines[-1])

    def test_refuses_wrong_size(self):
        doc = json.loads(self.boxes.read_text(encoding="utf-8"))
        doc["photos"]["b.jpg"]["size"] = [300, 200]
        self.boxes.write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(bench_blur.run(self.images, self.boxes, self.tmp / "o", out_fn=self.lines.append), 2)

    @unittest.skipIf(shutil.which("git") is None, "git not installed")
    def test_refuses_output_tracked_by_git(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.assertEqual(bench_blur.run(self.images, self.boxes, repo / "review", out_fn=self.lines.append), 2)
        self.assertIn("git-ignored", self.lines[-1])
        (repo / ".gitignore").write_text("output/\n")
        self.assertEqual(bench_blur.run(self.images, self.boxes, repo / "output" / "review",
                                        out_fn=self.lines.append), 0)

    def test_suggest_runs_locally(self):
        s = bench_blur.suggest_people(self.photos["a.jpg"])
        self.assertIsInstance(s, list)


if __name__ == "__main__":
    unittest.main()
