"""scripts/bench_upload.py with a fake storage and a fake Storage API ($0, no network; T-026).

Only blurred, reviewed, metadata-free copies go up; review not passed / copy changed / production or unknown URL are
refused; the key is never printed; the manifest holds no URLs; a re-run uploads nothing twice; nothing is overwritten.
"""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)
_spec = importlib.util.spec_from_file_location("bench_upload", os.path.join(SERVER, "scripts", "bench_upload.py"))
bench_upload = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench_upload)

KEY = "sb_secret_TEST_ONLY_never_print_me"
ENV = {"RULER_ENV": "development", "SUPABASE_URL": "https://dqhsshhhtbmypxzusvuy.supabase.co",
       "SUPABASE_SECRET_KEY": KEY}


def clean_jpeg(seed: int) -> bytes:
    rgb = np.random.default_rng(seed).integers(0, 255, (60, 80, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "JPEG", quality=90)
    return buf.getvalue()


class FakeStorage:
    def __init__(self):
        self.objects, self.puts, self.gets = {}, 0, 0

    def put_new(self, bucket, key, data):
        self.puts += 1
        if (bucket, key) in self.objects:
            raise bench_upload.Conflict(key)
        self.objects[(bucket, key)] = data

    def get(self, bucket, key):
        self.gets += 1
        return self.objects.get((bucket, key))


class UploadCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench_upload_test_"))
        self.review = self.tmp / "review"
        (self.review / "blurred").mkdir(parents=True)
        report = {"photos": {}}
        photos = {}
        for i, n in enumerate(("a.jpg", "b.jpg", "c.jpg")):
            data = clean_jpeg(i)
            (self.review / "blurred" / n).write_bytes(data)
            report["photos"][n] = {"blurred_file": f"blurred/{n}", "blurred_sha256": hashlib.sha256(data).hexdigest()}
            photos[n] = {"size": [80, 60], "boxes": []}
        photos["b.jpg"]["score_note"] = "fronts behind people: don't score"
        self.set_review({"status": "pending", "by": None, "date": None}, photos)
        # the blur run stores the digest while the review is still pending; passing it later keeps the digest
        report["boxes_sha256"] = bench_upload.boxes_digest(json.loads((self.review / "boxes.json").read_text("utf-8")))
        (self.review / "blur_report.json").write_text(json.dumps(report), encoding="utf-8")
        self.set_review({"status": "passed", "by": "Vera + owner-eye", "date": "2026-12-20"})
        self.manifest = self.tmp / "data" / "bench_upload_manifest.json"
        self.lines = []
        self.fake = FakeStorage()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def set_review(self, review, photos=None):
        p = self.review / "boxes.json"
        doc = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"photos": photos}
        doc["review"] = review
        p.write_text(json.dumps(doc), encoding="utf-8")

    def main(self, *extra, env=ENV):
        return bench_upload.main(["--review-dir", str(self.review), "--manifest", str(self.manifest), *extra],
                                 env, storage=self.fake, out=self.lines.append)

    def text(self):
        return "\n".join(self.lines)

    # -- happy path + idempotency
    def test_uploads_all_then_nothing_twice(self):
        self.assertEqual(self.main(), 0)
        self.assertEqual(len(self.fake.objects), 3)
        self.assertEqual(set(k for _, k in self.fake.objects), {"yuval-bench/a.jpg", "yuval-bench/b.jpg",
                                                                "yuval-bench/c.jpg"})
        self.assertTrue(all(b == "bench" for b, _ in self.fake.objects))
        m = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.assertEqual(len(m["entries"]), 3)
        for e in m["entries"]:
            self.assertEqual(set(e), {"file", "sha256", "bucket_path", "date"} | ({"note"} if e["file"] == "b.jpg"
                                                                                  else set()))
            self.assertEqual(e["sha256"], hashlib.sha256(self.fake.objects[("bench", e["bucket_path"][6:])]).hexdigest())
        raw = self.manifest.read_text(encoding="utf-8")
        self.assertNotIn("http", raw)
        self.assertNotIn("supabase.co", raw)
        self.assertNotIn("token", raw)
        puts = self.fake.puts
        self.assertEqual(self.main(), 0)
        self.assertEqual(self.fake.puts, puts)                       # re-run: no upload at all
        self.assertIn("3 skipped", self.lines[-1])
        self.assertEqual(json.loads(self.manifest.read_text(encoding="utf-8")), m)

    def test_key_never_printed(self):
        self.main()
        self.set_review({"status": "pending", "by": None, "date": None})
        self.main()
        self.main(env={**ENV, "SUPABASE_URL": "https://tndwcjvgmrhxysfatpii.supabase.co"})
        self.assertNotIn(KEY, self.text())
        self.assertNotIn(KEY, self.manifest.read_text(encoding="utf-8"))

    def test_dry_run_changes_nothing(self):
        self.assertEqual(self.main("--dry-run"), 0)
        self.assertEqual(self.fake.puts, 0)
        self.assertFalse(self.manifest.exists())
        self.assertIn("3 would upload", self.lines[-1])

    # -- refusals before any network contact
    def test_refuses_review_not_passed(self):
        for rv in ({"status": "pending", "by": None, "date": None},
                   {"status": "failed", "by": "Vera", "date": "2026-12-20"},
                   {"status": "passed", "by": "", "date": "2026-12-20"},
                   {"status": "passed", "by": "Vera", "date": None}):
            self.set_review(rv)
            self.assertEqual(self.main(), 2)
            self.assertEqual(self.fake.puts, 0)
        self.assertIn("not passed", self.text())
        self.assertFalse(self.manifest.exists())

    def test_manifest_carries_scoring_note(self):
        self.assertEqual(self.main(), 0)
        notes = {e["file"]: e.get("note") for e in json.loads(self.manifest.read_text(encoding="utf-8"))["entries"]}
        self.assertEqual(notes, {"a.jpg": None, "b.jpg": "fronts behind people: don't score", "c.jpg": None})

    def test_refuses_boxes_changed_after_blur(self):
        p = self.review / "boxes.json"
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["photos"]["a.jpg"]["boxes"] = [{"id": "a-1", "category": "person", "box": [0, 0, 5, 5]}]
        p.write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.fake.puts, 0)
        self.assertIn("boxes_sha256", self.text())
        self.assertFalse(self.manifest.exists())

    def test_refuses_report_without_boxes_digest(self):
        rp = self.review / "blur_report.json"
        r = json.loads(rp.read_text(encoding="utf-8"))
        del r["boxes_sha256"]
        rp.write_text(json.dumps(r), encoding="utf-8")
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.fake.puts, 0)

    def test_digest_same_as_blur_tool_and_ignores_review(self):
        spec = importlib.util.spec_from_file_location("bench_blur_d", os.path.join(SERVER, "scripts", "bench_blur.py"))
        bb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bb)
        doc = json.loads((self.review / "boxes.json").read_text(encoding="utf-8"))
        self.assertEqual(bb.boxes_digest(doc), bench_upload.boxes_digest(doc))
        other = {**doc, "review": {"status": "pending", "by": None, "date": None}}
        self.assertEqual(bench_upload.boxes_digest(other), bench_upload.boxes_digest(doc))
        other["photos"] = {**doc["photos"], "a.jpg": {"size": [80, 61], "boxes": []}}
        self.assertNotEqual(bench_upload.boxes_digest(other), bench_upload.boxes_digest(doc))

    def test_refuses_copy_changed_after_review(self):
        (self.review / "blurred" / "b.jpg").write_bytes(clean_jpeg(99))
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.fake.puts, 0)
        self.assertIn("changed after the review", self.text())

    def test_refuses_copy_with_metadata(self):
        buf = io.BytesIO()
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (32.0, 5.0, 0.0)}
        Image.fromarray(np.zeros((10, 10, 3), np.uint8)).save(buf, "JPEG", exif=exif.tobytes())
        data = buf.getvalue()
        (self.review / "blurred" / "a.jpg").write_bytes(data)
        rp = self.review / "blur_report.json"
        r = json.loads(rp.read_text(encoding="utf-8"))
        r["photos"]["a.jpg"]["blurred_sha256"] = hashlib.sha256(data).hexdigest()
        rp.write_text(json.dumps(r), encoding="utf-8")
        self.assertEqual(self.main(), 2)
        self.assertIn("metadata", self.text())
        self.assertEqual(self.fake.puts, 0)

    def test_refuses_file_outside_blurred_folder(self):
        rp = self.review / "blur_report.json"
        r = json.loads(rp.read_text(encoding="utf-8"))
        r["photos"]["a.jpg"]["blurred_file"] = "../original/a.jpg"
        rp.write_text(json.dumps(r), encoding="utf-8")
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.fake.puts, 0)

    def test_refuses_production_and_other_urls(self):
        for env in ({**ENV, "SUPABASE_URL": "https://tndwcjvgmrhxysfatpii.supabase.co"},
                    {**ENV, "SUPABASE_URL": "https://dqhsshhhtbmypxzusvuy.supabase.co.evil.test"},
                    {**ENV, "SUPABASE_URL": "https://someotherproject.supabase.co"},
                    {**ENV, "SUPABASE_URL": ""},
                    {**ENV, "RULER_ENV": "production"},
                    {k: v for k, v in ENV.items() if k != "RULER_ENV"},
                    {k: v for k, v in ENV.items() if k != "SUPABASE_SECRET_KEY"}):
            self.assertEqual(self.main(env=env), 2)
        self.assertEqual(self.fake.puts, 0)
        self.assertIn("production project", self.text())
        self.assertIn("SUPABASE_SECRET_KEY is not set", self.text())

    # -- never overwrite
    def test_existing_same_object_recorded_different_object_kept(self):
        a = (self.review / "blurred" / "a.jpg").read_bytes()
        self.fake.objects[("bench", "yuval-bench/a.jpg")] = a                 # same bytes already up
        self.fake.objects[("bench", "yuval-bench/b.jpg")] = b"other bytes"   # someone else's object
        self.assertEqual(self.main(), 1)
        self.assertEqual(self.fake.objects[("bench", "yuval-bench/b.jpg")], b"other bytes")
        files = {e["file"] for e in json.loads(self.manifest.read_text(encoding="utf-8"))["entries"]}
        self.assertEqual(files, {"a.jpg", "c.jpg"})
        self.assertIn("1 already in the bucket", self.text())
        self.assertIn("failed: b.jpg", self.text())

    def test_new_copy_of_listed_photo_not_replaced(self):
        self.assertEqual(self.main(), 0)
        data = clean_jpeg(42)
        (self.review / "blurred" / "c.jpg").write_bytes(data)
        rp = self.review / "blur_report.json"
        r = json.loads(rp.read_text(encoding="utf-8"))
        r["photos"]["c.jpg"]["blurred_sha256"] = hashlib.sha256(data).hexdigest()
        rp.write_text(json.dumps(r), encoding="utf-8")
        puts = self.fake.puts
        self.assertEqual(self.main(), 1)
        self.assertEqual(self.fake.puts, puts)
        self.assertNotEqual(self.fake.objects[("bench", "yuval-bench/c.jpg")], data)

    def test_damaged_manifest_untouched(self):
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps({"bucket": "photos", "entries": []}), encoding="utf-8")
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.fake.puts, 0)


class StorageApiCase(unittest.TestCase):
    """SupabaseBenchStorage against a fake Storage API: x-upsert false, 409 → Conflict, key only in headers."""

    def test_requests(self):
        seen = []

        def handler(req: httpx.Request):
            seen.append(req)
            if req.method == "POST":
                return httpx.Response(409 if "exists" in req.url.path else 200, json={})
            return httpx.Response(200, content=b"jpegbytes") if "exists" in req.url.path else \
                httpx.Response(400, json={"error": "not_found"})

        s = bench_upload.SupabaseBenchStorage(ENV["SUPABASE_URL"], KEY, transport=httpx.MockTransport(handler))
        s.put_new("bench", "yuval-bench/a.jpg", b"x")
        with self.assertRaises(bench_upload.Conflict):
            s.put_new("bench", "yuval-bench/exists.jpg", b"x")
        self.assertEqual(s.get("bench", "yuval-bench/exists.jpg"), b"jpegbytes")
        self.assertIsNone(s.get("bench", "yuval-bench/none.jpg"))
        s.close()
        post = seen[0]
        self.assertEqual(post.url.path, "/storage/v1/object/bench/yuval-bench/a.jpg")
        self.assertEqual(post.headers["x-upsert"], "false")
        self.assertEqual(post.headers["content-type"], "image/jpeg")
        self.assertTrue(all(KEY not in str(r.url) for r in seen))
        self.assertTrue(all("sign" not in r.url.path for r in seen))          # no signed / public URLs made


if __name__ == "__main__":
    unittest.main()
