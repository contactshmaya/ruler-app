"""T-039 (D-209): automatic mapping live – the blur before the provider and the per-photo consent. All $0, synthetic
images only (drawn here or the synthetic kitchen), a scripted fake Anthropic client (as test_ai_provider.py).

Checks: the blur blurs given boxes and keeps the size; a photo-like rectangle on a plain wall is found, large uniform
fronts are not; the report holds counts and time only; the provider receives only the blurred copy; a blur error
sends nothing and costs $0 (BLUR_FAILED); auto-map without the consent → 403 with nothing reserved; the consent is
stored in jobs.params; the runner and the provider check it again; the recall script on synthetic data.
API tests run twice: in memory and through the Supabase adapters (tests/fake_supabase.py).
"""
import base64
import dataclasses
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from datetime import timedelta, timezone
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import privacy_blur as PB  # noqa: E402
from cloud.ai_provider import AgentMapProvider  # noqa: E402
from cloud.config import Settings  # noqa: E402
from cloud.providers import BlurFailed, ConsentMissing, make_map_provider  # noqa: E402
from cloud.repo import Job  # noqa: E402
from scripts import blur_recall  # noqa: E402
from tests import test_ai_provider as T  # noqa: E402 – helpers only
from tests.test_cloud_api import ApiCase, synthetic_kitchen  # noqa: E402

CONSENT = {"provider_consent": True, "consent_version": "2026-12-22"}


def photo_on_wall(w=1800, h=1200, at=(1450, 200), size=(120, 90), seed=7):
    """The synthetic kitchen (large uniform fronts) with a small framed 'photo' on the plain wall: a dark frame, a
    light mat and a busy random picture inside. RGB."""
    img = cv2.cvtColor(synthetic_kitchen(w, h), cv2.COLOR_BGR2RGB)
    x, y = at
    fw, fh = size
    cv2.rectangle(img, (x, y), (x + fw, y + fh), (40, 30, 20), thickness=6)
    rng = np.random.default_rng(seed)
    pic = rng.integers(0, 256, size=(fh - 24, fw - 24, 3), dtype=np.uint8)
    pic = cv2.resize(cv2.resize(pic, ((fw - 24) // 4, (fh - 24) // 4), interpolation=cv2.INTER_NEAREST),
                     (fw - 24, fh - 24), interpolation=cv2.INTER_NEAREST)       # blocky: like a printed picture
    img[y + 12:y + fh - 12, x + 12:x + fw - 12] = pic
    return img


def inside(b, x, y):
    return b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3]


# ---------------------------------------------------------------- the blur itself
class TestBlur(unittest.TestCase):
    def test_given_boxes_are_blurred_the_rest_and_the_size_unchanged(self):
        rng = np.random.default_rng(1)
        img = rng.integers(0, 256, size=(300, 400, 3), dtype=np.uint8)
        out = PB.blur_boxes(img, [(50, 60, 120, 100)])
        self.assertEqual(out.shape, img.shape)
        self.assertFalse(np.array_equal(out[60:160, 50:170], img[60:160, 50:170]))
        self.assertLess(out[70:150, 60:160].std(), 0.25 * img[70:150, 60:160].std())    # detail gone
        mask = np.ones(img.shape[:2], bool)
        mask[60:160, 50:170] = False
        self.assertTrue(np.array_equal(out[mask], img[mask]))                          # nothing else touched

    def test_input_never_changed(self):
        img = photo_on_wall()
        before = img.copy()
        out, _ = PB.blur_for_provider(img)
        self.assertTrue(np.array_equal(img, before))
        self.assertEqual(out.shape, img.shape)
        self.assertEqual(out.dtype, img.dtype)

    def test_photo_like_rectangle_found_uniform_fronts_not(self):
        img = photo_on_wall()
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        rects = PB.find_rects(gray)
        self.assertTrue(any(inside(b, 1510, 245) for b in rects), rects)             # the framed picture
        for b in rects:                                                                # no box on a front
            self.assertLess(b[2] * b[3], PB.RECT_MAX_AREA_FRAC * img.shape[0] * img.shape[1] / 0.9)
            self.assertFalse(inside(b, 350, 330) or inside(b, 950, 330) or inside(b, 400, 870))
        out, rep = PB.blur_for_provider(img)
        self.assertGreaterEqual(rep.rects, 1)
        pic = (slice(215, 275), slice(1470, 1550))
        self.assertLess(out[pic].std(), 0.4 * img[pic].std())                         # the picture is unreadable
        fronts = (slice(160, 600), slice(210, 1390))                                   # top row of fronts
        self.assertTrue(np.array_equal(out[fronts], img[fronts]))                     # fronts untouched

    def test_synthetic_kitchen_untouched(self):
        img = cv2.cvtColor(synthetic_kitchen(), cv2.COLOR_BGR2RGB)
        out, rep = PB.blur_for_provider(img)
        self.assertTrue(np.array_equal(out, img))
        self.assertEqual((rep.people, rep.faces, rep.rects, rep.patches, rep.blurred), (0, 0, 0, 0, 0))

    def test_report_is_counts_and_time_only(self):
        _, rep = PB.blur_for_provider(photo_on_wall())
        for f in dataclasses.fields(rep):
            self.assertIn(type(getattr(rep, f.name)), (int, bool), f.name)
        self.assertNotIn("[", rep.as_log())

    def test_faces_always_checked(self):
        # T-039b: YuNet always runs (the Haar cascades only add to it when the wheel ships them); without the verified
        # model the blur raises (tests/test_face_blur_t039b.py), so a report always says faces were checked.
        _, rep = PB.blur_for_provider(photo_on_wall())
        self.assertTrue(rep.faces_checked)

    def test_bad_input_raises(self):
        for bad in (None, np.zeros((10, 10), np.uint8), np.zeros((10, 10, 3), np.float32)):
            with self.assertRaises(ValueError):
                PB.blur_for_provider(bad)


# ---------------------------------------------------------------- the provider sends only the blurred copy
def sent_images(fc_kwargs):
    """Decoded images of every image block the fake client was sent (BGR)."""
    out = []
    for kw in fc_kwargs:
        for m in kw.get("messages") or []:
            content = m.get("content")
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "image":
                    data = base64.b64decode(b["source"]["data"])
                    out.append(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR))
    return out


def capturing(script):
    """test_ai_provider's FakeClient, also keeping every request's arguments."""
    fc = T.FakeClient(script)
    seen = []
    stream = fc.messages.stream

    class _M:
        def stream(self, **kw):
            seen.append(kw)
            return stream(**kw)

    fc.messages = _M()
    return fc, seen


class TestProviderBlur(unittest.TestCase):
    def setUp(self):
        self.rgb = photo_on_wall()
        self.bgr = cv2.cvtColor(self.rgb, cv2.COLOR_RGB2BGR)

    def provider(self, script, **kw):
        fc, seen = capturing(script)
        made = []
        p = AgentMapProvider(env=T.ENV, client_factory=lambda key: made.append(1) or fc, sleep=lambda s: None, **kw)
        return p, fc, seen, made

    def test_the_provider_receives_the_blurred_copy(self):
        p, fc, seen, _ = self.provider(T.good_script(self.bgr))
        p.auto_map(self.bgr, CONSENT)
        imgs = sent_images(seen)
        self.assertGreaterEqual(len(imgs), 1)
        first = imgs[0]
        expect_rgb, _ = PB.blur_for_provider(self.rgb)
        expect = cv2.cvtColor(expect_rgb, cv2.COLOR_RGB2BGR)
        if first.shape != expect.shape:                     # the agent may scale the photo down to the API's size
            expect = cv2.resize(expect, (first.shape[1], first.shape[0]), interpolation=cv2.INTER_AREA)
            orig = cv2.resize(self.bgr, (first.shape[1], first.shape[0]), interpolation=cv2.INTER_AREA)
        else:
            orig = self.bgr
        sy, sx = first.shape[0] / self.bgr.shape[0], first.shape[1] / self.bgr.shape[1]
        pic = (slice(int(215 * sy), int(275 * sy)), slice(int(1470 * sx), int(1550 * sx)))
        d_blur = np.abs(first.astype(int) - expect.astype(int))[pic].mean()
        d_orig = np.abs(first.astype(int) - orig.astype(int))[pic].mean()
        self.assertLess(d_blur, 6.0)                         # JPEG noise only: it is the blurred copy …
        self.assertGreater(d_orig, 4 * d_blur + 10)          # … and clearly not the original picture
        self.assertLess(first[pic].std(), 0.5 * orig[pic].std())

    def test_blur_failure_sends_nothing_and_costs_nothing(self):
        p, fc, seen, made = self.provider(T.good_script(self.bgr))
        with mock.patch("cloud.privacy_blur.blur_for_provider", side_effect=RuntimeError("boom")):
            with self.assertRaises(BlurFailed) as cm:
                p.auto_map(self.bgr, CONSENT)
        self.assertEqual((cm.exception.cost_usd, fc.calls, len(seen)), (0.0, 0, 0))
        self.assertEqual(made, [])                           # not even a client was made

    def test_blur_changing_the_size_sends_nothing(self):
        p, fc, seen, _ = self.provider(T.good_script(self.bgr))
        small = (np.zeros((10, 10, 3), np.uint8), PB.BlurReport(0, 0, 0, 0, 0, 1, False))
        with mock.patch("cloud.privacy_blur.blur_for_provider", return_value=small):
            with self.assertRaises(BlurFailed):
                p.auto_map(self.bgr, CONSENT)
        self.assertEqual((fc.calls, len(seen)), (0, 0))

    def test_provider_rechecks_consent(self):
        for params in (None, {}, {"provider_consent": False}, {"provider_consent": "yes"}, {"est_usd": 1.0}):
            p, fc, seen, made = self.provider(T.good_script(self.bgr))
            with self.assertRaises(ConsentMissing) as cm:
                p.auto_map(self.bgr, params)
            self.assertEqual((cm.exception.cost_usd, fc.calls, made), (0.0, 0, []), params)

    def test_blur_log_has_counts_only(self):
        p, _fc, _seen, _ = self.provider(T.good_script(self.bgr))
        with self.assertLogs("ruler.engine.ai", level="INFO") as logs:
            p.auto_map(self.bgr, CONSENT)
        blur = [r for r in logs.output if "blur" in r]
        self.assertEqual(len(blur), 1)
        self.assertRegex(blur[0], r"people=\d+ faces=\d+ rects=\d+ patches=\d+ blurred=\d+ faces_checked=[01] ms=\d+")


# ---------------------------------------------------------------- the API and the job runner
class TestConsentApi(ApiCase):
    def agent(self, script=None, est=1.0):
        fc, seen = capturing(script if script is not None else T.good_script(synthetic_kitchen()))
        p = make_map_provider("agent", Settings(auto_map_est_usd=est))
        p.env, p.client_factory, p.sleep = T.ENV, (lambda k: fc), (lambda s: None)
        self.make(provider=p, est=est)
        return fc, seen

    def test_without_consent_403_nothing_reserved_or_sent(self):
        self.make()
        ph = self.photo()["photo_id"]
        for extra in ({}, {"provider_consent": False}, {"provider_consent": None}, {"consent_version": "2026-12-22"}):
            body = {"photo_id": ph, "request_id": str(uuid.uuid4()), **extra}
            r = self.a.post("/api/v1/jobs/auto-map", json=body)
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "PROVIDER_CONSENT_REQUIRED"), extra)
            self.assertIn("Send for mapping", r.json()["message"])
        r = self.auto_map(ph, consent=False)
        self.assertEqual((r.status_code, r.json()["reason"]), (403, "PROVIDER_CONSENT_REQUIRED"))
        self.drain()
        self.assertEqual(self.guard.rows(), [])                 # nothing reserved
        self.assertEqual(self.provider.calls, 0)                # nothing sent
        self.assertEqual(self.app.state.repo.auto_map_jobs(self.A, ph), [])
        self.assertEqual(self.a.get("/api/v1/me").json()["limits"]["maps_left_today"], 5)

    def test_consent_is_strict_json_true(self):
        """T-039 QA (Vera): only the JSON value true is consent; "yes", 1, "true", 1.0, [true], {} → 403, nothing
        reserved or sent; JSON true with the same photo is accepted."""
        self.make()
        ph = self.photo()["photo_id"]
        for bad in ("yes", 1, "true", "True", 1.0, [True], {"v": True}, "1"):
            r = self.a.post("/api/v1/jobs/auto-map", json={"photo_id": ph, "request_id": str(uuid.uuid4()),
                                                           "provider_consent": bad, "consent_version": "2026-12-22"})
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "PROVIDER_CONSENT_REQUIRED"), bad)
        self.drain()
        self.assertEqual((self.guard.rows(), self.provider.calls), ([], 0))
        self.assertEqual(self.app.state.repo.auto_map_jobs(self.A, ph), [])
        r = self.auto_map(ph)
        self.assertEqual(r.status_code, 202, r.content)

    def test_hebrew_reason_text(self):
        self.make()
        ph = self.photo()["photo_id"]
        r = self.a.post("/api/v1/jobs/auto-map", json={"photo_id": ph, "request_id": str(uuid.uuid4())},
                        headers={"Accept-Language": "he"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("שלחו למיפוי", r.json()["message"])

    def test_consent_stored_in_job_params_and_passed_to_the_provider(self):
        self.make()
        ph = self.photo()["photo_id"]
        r = self.auto_map(ph)
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        job = self.app.state.repo.get_job(self.A, r.json()["job_id"])
        self.assertIs(job.params["provider_consent"], True)
        self.assertEqual(job.params["consent_version"], "2026-12-22")
        self.assertEqual(self.provider.last_params["provider_consent"], True)
        self.assertEqual(self.provider.last_params["consent_version"], "2026-12-22")
        self.assertEqual(job.status, "done")

    def test_runner_refuses_a_job_without_consent_at_0(self):
        """Defence in depth: a job row without the consent (an older job, a bug) never reaches the provider."""
        self.make()
        ph = self.photo()["photo_id"]
        r = self.auto_map(ph)
        self.drain()
        good = self.app.state.repo.get_job(self.A, r.json()["job_id"])
        res = self.guard.reserve(user_id=self.A, job_id="j-noconsent", request_id=str(uuid.uuid4()),
                                 service="fake", kind="map", est_usd=1.0, user_tz=timezone(timedelta(hours=2)), now=self.clock())
        job = Job(str(uuid.uuid4()), self.A, "auto_map", str(uuid.uuid4()), ph, ph + "|x",
                  {"est_usd": 1.0}, ledger_id=res.ledger_id, created_at=self.clock())
        job, _ = self.app.state.repo.add_job_or_existing(job)
        calls = self.provider.calls
        self.app.state.runner.submit(job)
        self.drain()
        j = self.app.state.repo.get_job(self.A, job.id)
        self.assertEqual((j.status, j.error["reason"]), ("failed", "PROVIDER_CONSENT_REQUIRED"))
        self.assertEqual(self.provider.calls, calls)
        row = [x for x in self.guard.rows() if x.id == res.ledger_id][0]
        self.assertEqual((row.status, row.actual_usd), ("failed", 0.0))
        self.assertEqual(good.status, "done")

    def test_agent_job_blur_failure_is_blur_failed_at_0(self):
        fc, seen = self.agent()
        ph = self.photo()["photo_id"]
        with mock.patch("cloud.privacy_blur.blur_for_provider", side_effect=MemoryError()):
            r = self.auto_map(ph)
            self.assertEqual(r.status_code, 202, r.content)
            self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "BLUR_FAILED"))
        self.assertEqual((fc.calls, len(seen)), (0, 0))
        [row] = self.guard.rows()
        self.assertEqual((row.status, row.actual_usd), ("failed", 0.0))

    # T-059: this is the one API test whose job does the real work on a full-size photo: the real blur (YOLOX +
    # YuNet + HOG, 1.4-2.9 s on this PC) and the vendored agent's check_map on the scripted map (2.0-2.9 s). Measured
    # 2026-12-24 (8-core dev PC): the job alone 4.3-7.9 s wall, under 4 parallel copies 6.2-13.9 s wall, while its own
    # thread's CPU stays 3.7-6.1 s. The 10 s drain() is a wall-clock hang guard shared by every API test (their jobs
    # take milliseconds), not a speed check, so on a shared CPU this test errored (Vera: 9.9 s with e2e running). It
    # waits up to 20 s (owner decision D-233: 20 s, not 60 s; ~1.4x the slowest measured), far below the job's own
    # MAP_TIMEOUT_S (300 s), which is unchanged. Every assertion is unchanged.
    BLUR_JOB_WAIT_S = 20

    def test_agent_job_done_with_blur(self):
        fc, seen = self.agent()
        ph = self.photo(img=cv2.cvtColor(photo_on_wall(), cv2.COLOR_RGB2BGR))["photo_id"]
        r = self.auto_map(ph)
        self.app.state.runner.drain(self.BLUR_JOB_WAIT_S)
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(j["status"], "done", j)
        self.assertGreaterEqual(len(sent_images(seen)), 1)
        # the stored photo is the unblurred work image (blur is only on the copy that is sent)
        stored = self.a.get(f"/api/v1/photos/{ph}/image")
        self.assertEqual(stored.status_code, 200)
        got = cv2.imdecode(np.frombuffer(stored.content, np.uint8), cv2.IMREAD_COLOR)
        pic = (slice(215, 275), slice(1470, 1550))
        self.assertGreater(got[pic].std(), 40.0)


class SupabaseConsentApi(TestConsentApi):
    SUPABASE = True


# ---------------------------------------------------------------- the recall script (synthetic data only)
class TestRecallScript(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ruler-recall-test-"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, rgb):
        from PIL import Image
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, "JPEG", quality=95)
        (self.dir / name).write_bytes(buf.getvalue())

    def test_counts_on_synthetic_photos(self):
        self.write("a.jpg", photo_on_wall())
        self.write("b.jpg", cv2.cvtColor(synthetic_kitchen(), cv2.COLOR_BGR2RGB))
        boxes = {"review": {"status": "passed"}, "photos": {
            "a.jpg": {"size": [1800, 1200], "boxes": [{"id": "a1", "category": "photo", "box": [1450, 200, 120, 90]},
                                                      {"id": "a2", "category": "person", "box": [20, 20, 60, 120]}]},
            "b.jpg": {"size": [1800, 1200], "boxes": []}}}
        (self.dir / "boxes.json").write_text(json.dumps(boxes), encoding="utf-8")
        out = []
        self.assertEqual(blur_recall.run(self.dir, self.dir / "boxes.json", out_fn=out.append), 0)
        text = "\n".join(out)
        self.assertIn("photo | 1/1", text)
        self.assertIn("person | 0/1", text)
        self.assertIn("all | 1/2", text)
        self.assertIn("a.jpg: covered", text)
        self.assertNotIn("1450", text)                       # numbers and names only: never boxes or pixels

    def test_score_photo_rules(self):
        found = {"rect": [(100, 100, 50, 50)], "person": [], "face": [], "patch": [(500, 500, 10, 10)],
                 "patch_mask": np.zeros((1000, 1000), bool)}
        found["patch_mask"][300:400, 300:400] = True
        human = [{"category": "photo", "box": [100, 100, 50, 50]},          # IoU ≥ 0.3
                 {"category": "papers", "box": [300, 300, 100, 140]},       # ≥ 50 % blurred by the patch mask
                 {"category": "screen", "box": [800, 800, 40, 40]}]         # missed
        r = blur_recall.score_photo([1000, 1000], human, found)
        self.assertEqual(r["covered"], {"photo": [1, 1], "papers": [1, 1], "screen": [0, 1]})
        self.assertEqual(r["false"]["patch"], 1)
        self.assertEqual(r["false"]["rect"], 0)

    def test_refuses_a_missing_photo(self):
        (self.dir / "boxes.json").write_text(json.dumps({"photos": {"x.jpg": {"size": [10, 10], "boxes": []}}}),
                                             encoding="utf-8")
        out = []
        self.assertEqual(blur_recall.run(self.dir, self.dir / "boxes.json", out_fn=out.append), 2)
        self.assertIn("no photo x.jpg", out[0])


if __name__ == "__main__":
    unittest.main()
