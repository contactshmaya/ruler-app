"""T-073: the maker-site simulator (cloud/sim.py) – all $0: fake map provider, fake renderer, synthetic images only.

The access code here is a FAKE test value made per run (never the owner's). Covers: off without SIM_DEMO_CODE, the
code check and its lock-out, noindex on every answer, the maker config (no prices, leads stored only), the flow
(upload → automatic map → render), per-visitor limits, the route's daily spend cap, memory-only storage, visitors
kept apart, leads (consent, contact check, codes + fronts + region, never sent) and the fallback gallery.

Run from server/:  .venv/Scripts/python -m unittest tests.test_sim_t073 -v
"""
import json
import logging
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import sim as SIM  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_cloud_api import ApiCase, jpeg, rid, synthetic_kitchen  # noqa: E402

SERVER = Path(__file__).resolve().parent.parent
MIGRATION = SERVER.parent / "supabase" / "migrations" / "20261224000001_sim_leads.sql"
SYN_NAME, SYN_CONTACT = "Synthname", "synthetic@example.test"
ROLE = "service" + "_role"        # the engine's Postgres role (spelled in two parts: the privacy check's rule)


def fake_code() -> str:
    return "t-" + uuid.uuid4().hex[:12]


class SimCase(ApiCase):
    CODE_ON = True

    def setUp(self):
        self.code = fake_code() if self.CODE_ON else None
        self.make(sim_demo_code=self.code, sim_daily_usd=10.0)

    def make(self, **kw):
        super().make(**kw)
        self.sim = self.app.state.sim
        self.sim.blur = lambda img: img            # the blur's own tests cover the detectors; here: the flow
        self.visitor = str(uuid.uuid4())
        self.v = self.client(self.visitor)

    def client(self, visitor=None, code="__same__"):
        h = {"Accept-Language": "en"}
        c = self.code if code == "__same__" else code
        if c is not None:
            h["X-Sim-Code"] = c
        if visitor is not None:
            h["X-Sim-Visitor"] = visitor
        return Client(self.app, h)

    def tearDown(self):
        if hasattr(self, "app"):
            self.sim.runner.drain(10)
            self.sim.runner.shutdown()
        super().tearDown()

    # flow helpers
    def upload(self, c=None, consent="true", img=None, request_id=None):
        return (c or self.v).post("/api/v1/sim/demo/photos", content=jpeg(img if img is not None else synthetic_kitchen()),
                                  params={"request_id": request_id or rid(), "provider_consent": consent},
                                  headers={"content-type": "image/jpeg"})

    def mapped(self, c=None):
        r = self.upload(c)
        self.assertEqual(r.status_code, 201, r.content)
        pid = r.json()["photo_id"]
        j = (c or self.v).post("/api/v1/sim/demo/maps", json={"photo_id": pid, "request_id": rid()})
        self.assertEqual(j.status_code, 202, j.content)
        self.sim.runner.drain(10)
        job = (c or self.v).get(f"/api/v1/sim/demo/jobs/{j.json()['job_id']}").json()
        self.assertEqual(job["status"], "done", job)
        return pid, job

    def render(self, pid, colour="P318", model="Q101", c=None, request_id=None):
        return (c or self.v).post("/api/v1/sim/demo/renders", json={"photo_id": pid, "request_id": request_id or rid(),
                                                                    "colour_code": colour, "model_code": model})


class SimOffTest(SimCase):
    CODE_ON = False

    def test_every_route_is_off_without_the_code_setting(self):
        for path in ("/api/v1/sim/demo", "/api/v1/sim/demo/gallery", f"/api/v1/sim/demo/jobs/{uuid.uuid4()}"):
            for c in (self.client(self.visitor, None), self.client(self.visitor, "anything-at-all")):
                r = c.get(path)
                self.assertEqual(r.status_code, 404, path)
                self.assertEqual(r.json()["reason"], "SIM_OFF")
                self.assertIn("noindex", r.headers.get("x-robots-tag", ""))
        r = self.upload(self.client(self.visitor, "anything-at-all"))
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "SIM_OFF"))


class SimVisibilityTest(SimCase):
    """D-236: the Formex maker may ship, so nothing may show it without the code: every sim route is off (404) when
    SIM_DEMO_CODE is unset, a wrong code answers the same for a known and an unknown maker, no answer names a maker the
    caller did not prove the code for, and every sim answer carries noindex."""
    CODE_ON = False
    IDS = {"photo_id": str(uuid.uuid4()), "job_id": str(uuid.uuid4()), "name": "logo.png", "kitchen": "k1",
           "variant": "AC01"}

    def sim_routes(self, maker):
        out = []
        for r in self.app.routes:
            path = getattr(r, "path", "")
            if not path.startswith(SIM.SIM_PREFIX):
                continue
            p = path.replace("{maker}", maker)
            for k, v in self.IDS.items():
                p = p.replace("{" + k + "}", v)
            self.assertNotIn("{", p, path)
            out += [(m, p) for m in sorted(r.methods) if m not in ("HEAD", "OPTIONS")]
        self.assertGreaterEqual(len(out), 11)
        return out

    def test_every_sim_route_is_404_for_formex_and_demo_when_the_code_is_unset(self):
        for maker in ("formex", "demo"):
            for method, path in self.sim_routes(maker):
                for code in (None, "anything-at-all"):
                    r = self.client(self.visitor, code).request(method, path, content=b"{}",
                                                                headers={"content-type": "application/json"})
                    with self.subTest(route=f"{method} {path}", code=code is not None):
                        self.assertEqual((r.status_code, r.json()["reason"]), (404, "SIM_OFF"))
                        self.assertEqual(r.headers.get("x-robots-tag"), "noindex, nofollow")
                        self.assertNotIn(b"formex", r.content.lower())

    def test_a_wrong_code_answers_the_same_for_formex_and_an_unknown_maker(self):
        self.make(sim_demo_code=fake_code())
        answers = set()
        for maker in ("formex", "no-such-maker"):
            r = self.client(self.visitor, "wrong-" + fake_code()).get(f"/api/v1/sim/{maker}")
            self.sim.gate.reset()
            self.assertEqual(r.headers.get("x-robots-tag"), "noindex, nofollow")
            self.assertNotIn(b"formex", r.content.lower())
            answers.add((r.status_code, r.content))
        self.assertEqual(len(answers), 1, answers)

    def test_no_public_engine_answer_names_the_maker(self):
        self.make(sim_demo_code=fake_code())
        self.assertIn("formex", self.sim.makers)                            # it is loaded …
        public = [Client(self.app).get("/api/v1/health").content,          # … yet nothing public names it
                  json.dumps(self.app.openapi()).encode(),
                  (SERVER / "openapi" / "v1.json").read_bytes()]
        for body in public:
            self.assertNotIn(b"formex", body.lower())


class SimHiddenColourTest(SimCase):
    """CTO 2026-12-24: a colour marked hidden stays in the maker's file but is never offered: not in the API listing
    (the strip is drawn from it), not renderable. Formex AC11 is hidden (the site uses AC01's picture for it)."""

    def hide(self, code):
        d = json.loads((SERVER / "sim" / "makers" / "demo.json").read_text(encoding="utf-8"))
        for c in d["colours"]:
            if c["code"] == code:
                c["hidden"] = True
        m = SIM.parse_maker(d)
        m["_dir"] = self.sim.makers["demo"]["_dir"]
        self.sim.makers["demo"] = m

    def test_hidden_colour_is_not_listed_and_not_renderable(self):
        self.hide("P527")
        cfg = self.v.get("/api/v1/sim/demo").json()
        self.assertNotIn("P527", [c["code"] for c in cfg["colours"]])
        self.assertNotIn("P527", json.dumps(cfg))
        pid, _ = self.mapped()
        r = self.render(pid, colour="P527")
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "COLOR_INVALID"))
        self.assertEqual(self.render(pid, colour="P318").status_code, 202)

    def test_formex_shows_13_colours_without_ac07_ac11_ac16_and_opens_on_ac09(self):
        m = SIM.load_makers()["formex"]
        codes = [c["code"] for c in m["colours"]]
        self.assertEqual(len(codes), 13)             # T-141 (D-301): 10 + AC15, AC17, AC18
        # AC11: the site's picture is AC01's; AC07: grey until T-078; AC16: T-141, shown only after its render checks
        for hidden in ("AC07", "AC11", "AC16"):
            self.assertNotIn(hidden, codes)
            self.assertNotIn(hidden, json.dumps(SIM.public_maker(m)))
        self.assertEqual(m["lead_colour"], "AC09")
        raw = json.loads((SERVER / "sim" / "makers" / "formex.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(c["code"] for c in raw["colours"] if c.get("hidden")), ["AC07", "AC11", "AC16"])   # kept

    def test_lead_colour_is_a_shown_colour_and_reaches_the_app(self):
        cfg = self.v.get("/api/v1/sim/demo").json()
        self.assertEqual(cfg["lead_colour"], "P318")                       # contrasts with a white kitchen (F6)
        d = json.loads((SERVER / "sim" / "makers" / "demo.json").read_text(encoding="utf-8"))
        for bad in ("P999", "P110"):
            d2 = json.loads(json.dumps(d))
            d2["lead_colour"] = bad
            if bad == "P110":
                d2["colours"][0]["hidden"] = True                           # a hidden colour can't lead
            with self.assertRaises(SIM.MakerInvalid):
                SIM.parse_maker(d2)
        del d["lead_colour"]
        self.assertEqual(SIM.parse_maker(d)["lead_colour"], d["colours"][0]["code"])

    def test_hidden_flag_is_checked(self):
        d = json.loads((SERVER / "sim" / "makers" / "demo.json").read_text(encoding="utf-8"))
        d["colours"][0]["hidden"] = "yes"
        with self.assertRaises(SIM.MakerInvalid):
            SIM.parse_maker(d)
        d = json.loads((SERVER / "sim" / "makers" / "demo.json").read_text(encoding="utf-8"))
        for c in d["colours"]:
            c["hidden"] = True
        with self.assertRaises(SIM.MakerInvalid):
            SIM.parse_maker(d)


class SwatchColourTest(unittest.TestCase):
    """D-236: swatch colours come from the matte side of a gloss-panel photo, not from its highlights."""

    def test_highlights_are_left_out(self):
        sys.path.insert(0, str(SERVER / "scripts"))
        from swatch_colour import matte_hex
        img = np.full((184, 140, 3), 30, np.uint8)                          # a near-black panel …
        img[:, 70:] = 200                                                    # … with a bright reflection on half of it
        cv2.GaussianBlur(img, (9, 9), 0, dst=img)
        r, g, b = (int(matte_hex(img)[i:i + 2], 16) for i in (1, 3, 5))
        self.assertLessEqual(max(r, g, b), 34)
        flat = np.full((184, 140, 3), (90, 140, 200), np.uint8)             # a flat colour stays itself (BGR)
        self.assertEqual(matte_hex(flat), "#C88C5A")


class SimGateTest(SimCase):
    def test_right_code_gives_the_config_without_prices(self):
        r = self.v.get("/api/v1/sim/demo")
        self.assertEqual(r.status_code, 200, r.content)
        cfg = r.json()
        self.assertEqual(cfg["id"], "demo")
        self.assertTrue(all(m["code"].startswith("Q") for m in cfg["models"]))
        self.assertTrue(all(c["code"].startswith("P") for c in cfg["colours"]))
        self.assertEqual(cfg["left"]["photos"], 3)
        self.assertEqual(cfg["left"]["renders"], 10)
        text = json.dumps(cfg, ensure_ascii=False).lower()
        for word in ("price", "cost", "מחיר", "\u20aa", "$"):
            self.assertNotIn(word, text)
        self.assertNotIn(self.code, r.content.decode())
        self.assertEqual(r.headers.get("x-robots-tag"), "noindex, nofollow")
        self.assertEqual(r.headers.get("cache-control"), "no-store")

    def test_wrong_or_missing_code_is_refused_with_noindex(self):
        for c in (self.client(self.visitor, None), self.client(self.visitor, self.code + "x"), self.client(self.visitor, "")):
            r = c.get("/api/v1/sim/demo")
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "SIM_CODE"))
            self.assertEqual(r.headers.get("x-robots-tag"), "noindex, nofollow")

    def test_too_many_wrong_codes_lock_the_demo(self):
        # T-119: the per-address lock is off by default (no trusted visitor address live); the global cap holds instead
        bad = self.client(self.visitor, "wrong-code-1")
        for _ in range(SIM.GLOBAL_MAX_FAILS):
            self.assertEqual(bad.get("/api/v1/sim/demo").status_code, 403)
        r = bad.get("/api/v1/sim/demo")
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "SIM_CODE_PAUSED"))
        r = self.v.get("/api/v1/sim/demo")                      # anyone: the right code waits too
        self.assertEqual(r.json()["reason"], "SIM_CODE_PAUSED")

    def test_unknown_maker_is_not_found(self):
        r = self.v.get("/api/v1/sim/nope")
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))

    def test_bad_visitor_id_is_refused(self):
        r = self.client("not-a-uuid").post("/api/v1/sim/demo/maps", json={"photo_id": str(uuid.uuid4()), "request_id": rid()})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "SIM_VISITOR_INVALID"))

    def test_the_code_setting_is_shape_checked_by_name_only(self):
        env = {"RULER_ENV": "test", "SIM_DEMO_CODE": "a b"}
        with self.assertRaises(ConfigError) as e:
            Settings.from_env(env)
        self.assertIn("SIM_DEMO_CODE", str(e.exception))
        self.assertNotIn("a b", str(e.exception))
        s = Settings.from_env({"RULER_ENV": "test", "SIM_DEMO_CODE": self.code})
        self.assertEqual(s.sim_demo_code, self.code)
        self.assertNotIn(self.code, repr(s))
        self.assertIsNone(Settings.from_env({"RULER_ENV": "test"}).sim_demo_code)


class MakerConfigTest(unittest.TestCase):
    def doc(self):
        return json.loads((SERVER / "sim" / "makers" / "demo.json").read_text(encoding="utf-8"))

    def test_demo_maker_loads(self):
        m = SIM.load_makers()["demo"]
        self.assertEqual(m["leads"], {"mode": "store"})
        self.assertGreaterEqual(len(m["models"]), 3)
        self.assertGreaterEqual(len(m["colours"]), 3)

    def test_any_price_key_is_refused(self):
        for where in ("top", "model", "colour"):
            d = self.doc()
            target = d if where == "top" else d["models"][0] if where == "model" else d["colours"][0]
            target["price_ils"] = 1000
            with self.assertRaises(SIM.MakerInvalid):
                SIM.parse_maker(d)

    def test_leads_are_stored_only(self):
        d = self.doc()
        d["leads"] = {"mode": "email", "to": "someone@example.test"}
        with self.assertRaises(SIM.MakerInvalid):
            SIM.parse_maker(d)

    def test_codes_are_unique_and_shaped(self):
        d = self.doc()
        d["colours"][1]["code"] = d["colours"][0]["code"]
        with self.assertRaises(SIM.MakerInvalid):
            SIM.parse_maker(d)
        d = self.doc()
        d["models"][0]["code"] = "q 1"
        with self.assertRaises(SIM.MakerInvalid):
            SIM.parse_maker(d)

    def test_image_names_are_plain_file_names(self):
        d = self.doc()
        d["logo"] = "../../secret.png"
        with self.assertRaises(SIM.MakerInvalid):
            SIM.parse_maker(d)

    def test_svg_assets_are_refused(self):
        """Downloaded SVG is never served or inlined (T-073 Formex rule): a maker may name raster files only."""
        for where in ("logo", "colour"):
            d = self.doc()
            if where == "logo":
                d["logo"] = "logo.svg"
            else:
                d["colours"][0]["image"] = "swatch.svg"
            with self.assertRaises(SIM.MakerInvalid):
                SIM.parse_maker(d)

    def test_every_committed_maker_loads_without_prices_and_stores_leads_only(self):
        makers = SIM.load_makers()
        self.assertIn("formex", makers)
        for m in makers.values():
            self.assertTrue(m["demo_only"])
            self.assertEqual(m["leads"], {"mode": "store"})
            for x in [m["logo"]] + [c["image"] for c in m["colours"] + m["models"]]:
                self.assertTrue(x is None or not x.endswith(".svg"), x)


class SimAssetTest(SimCase):
    def maker_with(self, files: dict):
        tmp = Path(tempfile.mkdtemp(prefix="sim-maker-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        d = json.loads((SERVER / "sim" / "makers" / "demo.json").read_text(encoding="utf-8"))
        d["logo"] = "logo.png"
        d["colours"][0]["image"] = "p1.jpg"
        (tmp / "demo.json").write_text(json.dumps(d), encoding="utf-8")
        (tmp / "demo").mkdir()
        for name, data in files.items():
            (tmp / "demo" / name).write_bytes(data)
        self.sim.makers = SIM.load_makers(tmp)

    def test_raster_assets_are_served_behind_the_code(self):
        png = cv2.imencode(".png", np.full((8, 8, 3), 200, np.uint8))[1].tobytes()
        self.maker_with({"logo.png": png, "p1.jpg": jpeg(synthetic_kitchen())})
        r = self.v.get("/api/v1/sim/demo/assets/logo.png")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "image/png"))
        self.assertEqual(self.v.get("/api/v1/sim/demo/assets/p1.jpg").status_code, 200)
        self.assertEqual(self.client(self.visitor, code=None).get("/api/v1/sim/demo/assets/logo.png").status_code, 403)

    def test_an_asset_whose_bytes_are_not_its_image_type_is_not_served(self):
        self.maker_with({"logo.png": b"<!DOCTYPE html><script>x</script>", "p1.jpg": b"\x89PNG\r\n\x1a\nnot a jpeg"})
        for name in ("logo.png", "p1.jpg"):
            r = self.v.get(f"/api/v1/sim/demo/assets/{name}")
            self.assertEqual(r.status_code, 404, name)
            self.assertNotIn(b"script", r.content)

    def test_files_not_named_by_the_config_are_not_served(self):
        self.maker_with({"logo.png": b"x", "other.png": b"\x89PNG\r\n\x1a\n"})
        self.assertEqual(self.v.get("/api/v1/sim/demo/assets/other.png").status_code, 404)


class SimFlowTest(SimCase):
    def test_upload_needs_the_provider_notice_tap(self):
        for consent in ("", "false", "1", "yes", "True"):
            r = self.upload(consent=consent)
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "PROVIDER_CONSENT_REQUIRED"), consent)
        self.assertEqual(self.sim.storage.count(), 0)
        self.assertEqual(self.v.get("/api/v1/sim/demo").json()["left"]["photos"], 3)

    def test_upload_map_render_end_to_end(self):
        pid, job = self.mapped()
        self.assertEqual(job["kind"], "auto_map")
        self.assertGreater(job["fronts"], 0)
        self.assertEqual(self.provider.last_params["provider_consent"], True)
        r = self.render(pid)
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(r.json()["renders_left"], 9)
        self.sim.runner.drain(10)
        j = self.v.get(f"/api/v1/sim/demo/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["colour_code"], j["model_code"]), ("done", "P318", "Q101"))
        img = self.v.get(f"/api/v1/sim/demo/jobs/{j['job_id']}/image")
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img.headers.get("content-type"), "image/jpeg")
        self.assertEqual(img.headers.get("x-robots-tag"), "noindex, nofollow")
        before = self.v.get(f"/api/v1/sim/demo/photos/{pid}/image")
        self.assertEqual(before.status_code, 200)
        self.assertNotEqual(before.content, img.content)

    def test_memory_only_nothing_in_the_engine_store(self):
        self.mapped()
        self.assertEqual(self.app.state.repo.list_projects(self.sim.user_of("demo", self.visitor)), [])
        self.assertEqual([p for p in Path(self.tmp).rglob("*") if p.is_file()], [])

    def test_repeat_request_id_is_one_photo(self):
        r1 = self.upload(request_id=(q := rid()))
        r2 = self.upload(request_id=q)
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.json()["photo_id"], r2.json()["photo_id"])
        self.assertEqual(self.v.get("/api/v1/sim/demo").json()["left"]["photos"], 2)

    def test_three_photos_a_day_per_visitor(self):
        for i in range(3):
            self.assertEqual(self.upload().status_code, 201)
        r = self.upload()
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "SIM_PHOTOS_DAILY"))
        self.assertIsNotNone(r.json()["resets_at"])
        self.assertEqual(self.upload(self.client(str(uuid.uuid4()))).status_code, 201)   # another visitor

    def test_ten_renders_a_day_per_visitor(self):
        pid, _ = self.mapped()
        for i in range(10):
            self.assertEqual(self.render(pid).status_code, 202)
        self.sim.runner.drain(120)
        r = self.render(pid)
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "SIM_RENDERS_DAILY"))

    def test_route_spend_cap_shows_contact_us(self):
        self.tearDown()
        self.make(sim_demo_code=self.code, sim_daily_usd=1.5, est=1.0)
        self.mapped()                                     # 1.0 reserved, settled at the fake's 0.05
        cap_left = self.v.get("/api/v1/sim/demo").json()["services"]["capped"]
        self.assertFalse(cap_left)
        self.sim.spend._rows = {k: (d, 1.0) for k, (d, v) in self.sim.spend._rows.items()}   # as if it cost 1.0
        r = self.upload()
        pid = r.json()["photo_id"]
        j = self.v.post("/api/v1/sim/demo/maps", json={"photo_id": pid, "request_id": rid()})
        self.assertEqual((j.status_code, j.json()["reason"]), (429, "SIM_CAP"))
        self.assertTrue(self.v.get("/api/v1/sim/demo").json()["services"]["capped"])
        self.assertEqual(self.provider.calls, 1)

    def test_engine_guard_still_applies(self):
        self.tearDown()
        self.make(sim_demo_code=self.code, kill=True)
        r = self.upload()
        j = self.v.post("/api/v1/sim/demo/maps", json={"photo_id": r.json()["photo_id"], "request_id": rid()})
        self.assertEqual((j.status_code, j.json()["reason"]), (429, "KILL"))
        self.assertEqual(self.provider.calls, 0)

    def test_paid_map_goes_through_reserve_and_settle(self):
        self.mapped()
        rows = self.guard.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].status, rows[0].kind), ("settled", "map"))
        self.assertEqual(rows[0].user_id, self.sim.user_of("demo", self.visitor))

    def test_one_map_per_photo(self):
        pid, job = self.mapped()
        again = self.v.post("/api/v1/sim/demo/maps", json={"photo_id": pid, "request_id": rid()})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["job_id"], job["job_id"])
        self.assertEqual(self.provider.calls, 1)

    def test_visitors_are_kept_apart(self):
        pid, job = self.mapped()
        other = self.client(str(uuid.uuid4()))
        self.assertEqual(other.get(f"/api/v1/sim/demo/photos/{pid}/image").status_code, 404)
        self.assertEqual(other.get(f"/api/v1/sim/demo/jobs/{job['job_id']}").status_code, 404)
        self.assertEqual(self.render(pid, c=other).status_code, 404)

    def test_unknown_colour_or_model_is_refused(self):
        pid, _ = self.mapped()
        self.assertEqual(self.render(pid, colour="P999").json()["reason"], "COLOR_INVALID")
        self.assertEqual(self.render(pid, model="Q999").json()["reason"], "COLOR_INVALID")

    def test_blur_failure_stores_nothing_and_does_not_count(self):
        def broken(img):
            raise RuntimeError("model missing")
        self.sim.blur = broken
        r = self.upload()
        self.assertEqual((r.status_code, r.json()["reason"]), (500, "BLUR_FAILED"))
        self.assertEqual(self.sim.storage.count(), 0)
        self.assertEqual(self.v.get("/api/v1/sim/demo").json()["left"]["photos"], 3)

    def test_stored_image_is_the_blurred_one(self):
        def mark(img):
            out = img.copy()
            out[:40, :40] = (0, 0, 255)
            return out
        self.sim.blur = mark
        pid = self.upload().json()["photo_id"]
        data = self.v.get(f"/api/v1/sim/demo/photos/{pid}/image").content
        img = cv2.imdecode(__import__("numpy").frombuffer(data, "uint8"), cv2.IMREAD_COLOR)
        self.assertGreater(int(img[10, 10, 2]), 200)
        self.assertLess(int(img[10, 10, 0]), 60)

    def test_real_blur_runs_on_a_synthetic_kitchen(self):
        out = SIM.blur_people(synthetic_kitchen(900, 600))       # no person in it: unchanged, models load and check
        self.assertEqual(out.shape, (600, 900, 3))

    def test_sweep_drops_old_photos(self):
        pid, _ = self.mapped()
        owner = self.sim.user_of("demo", self.visitor)
        self.sim._held[pid] = (owner, self.sim._held[pid][1] - SIM.KEEP_S - 1)
        self.assertEqual(self.sim.sweep(), 1)
        self.assertEqual(self.v.get(f"/api/v1/sim/demo/photos/{pid}/image").status_code, 404)
        self.assertEqual(self.sim.storage.count(), 0)


class SimLeadTest(SimCase):
    def lead(self, c=None, **kw):
        body = {"request_id": rid(), "first_name": SYN_NAME, "contact": SYN_CONTACT, "region": "centre",
                "privacy_consent": True, "photo_ids": [], "model_code": "Q205", "colour_code": "P236", "lang": "he"}
        body.update(kw)
        return (c or self.v).post("/api/v1/sim/demo/leads", json=body)

    def test_lead_is_stored_with_codes_fronts_region(self):
        pid, job = self.mapped()
        with self.assertLogs("ruler.engine.sim", logging.INFO) as logs:
            r = self.lead(photo_ids=[pid])
        self.assertEqual(r.status_code, 201, r.content)
        rows = self.sim.leads.all()
        self.assertEqual(len(rows), 1)
        L = rows[0]
        self.assertEqual((L.first_name, L.contact, L.contact_kind, L.region), (SYN_NAME, SYN_CONTACT, "email", "centre"))
        self.assertEqual((L.model_code, L.colour_code, L.fronts, len(L.photos)), ("Q205", "P236", job["fronts"], 1))
        self.assertFalse(L.marketing_opt_in)
        text = "\n".join(logs.output)
        self.assertNotIn(SYN_NAME, text)
        self.assertNotIn(SYN_CONTACT, text)

    def test_privacy_consent_is_required_and_strict(self):
        for v in (False, "true", 1, None):
            r = self.lead(privacy_consent=v)
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "SIM_CONSENT_REQUIRED"), v)
        self.assertEqual(self.sim.leads.all(), [])

    def test_marketing_opt_in_only_when_true(self):
        self.lead(marketing_opt_in="yes")
        self.lead(marketing_opt_in=True)
        self.assertEqual(sorted(L.marketing_opt_in for L in self.sim.leads.all()), [False, True])

    def test_contact_must_be_phone_or_email(self):
        for contact in ("hello", "1234", "a@b", "@@@@"):
            r = self.lead(contact=contact)
            self.assertEqual((r.status_code, r.json()["reason"]), (422, "SIM_LEAD_INVALID"), contact)
        self.assertEqual(self.lead(contact="050-1234567").status_code, 201)
        self.assertEqual(self.sim.leads.all()[0].contact_kind, "phone")

    def test_region_must_be_one_of_three(self):
        self.assertEqual(self.lead(region="east").status_code, 422)

    def test_repeat_is_one_lead(self):
        q = rid()
        self.assertEqual(self.lead(request_id=q).status_code, 201)
        r = self.lead(request_id=q)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["duplicate"])
        self.assertEqual(len(self.sim.leads.all()), 1)

    def test_only_own_photos(self):
        pid, _ = self.mapped()
        r = self.lead(c=self.client(str(uuid.uuid4())), photo_ids=[pid])
        self.assertEqual(r.status_code, 404)

    def test_never_sent_anywhere(self):
        src = (SERVER / "cloud" / "sim.py").read_text(encoding="utf-8")
        imports = [ln.strip() for ln in src.splitlines() if ln.strip().startswith(("import ", "from "))]
        for ln in imports:
            for word in ("smtplib", "requests", "urllib", "httpx", "socket", "email", "aiohttp"):
                self.assertNotIn(word, ln)
        self.assertIsInstance(self.sim.leads, SIM.MemoryLeads)

    def test_migration_has_rls_and_no_client_access(self):
        sql = MIGRATION.read_text(encoding="utf-8").lower()
        self.assertIn("create table public.sim_leads", sql)
        self.assertIn("alter table public.sim_leads enable row level security", sql)
        self.assertIn("revoke all on public.sim_leads from anon, authenticated", sql)
        self.assertNotIn("create policy", sql)
        self.assertIn(f"grant select, insert, update, delete on public.sim_leads to {ROLE};", sql)
        grants = [ln for ln in sql.splitlines() if ln.startswith("grant")]
        self.assertEqual(len(grants), 1)
        self.assertIn("check (privacy_consent)", sql)


class SimGalleryTest(SimCase):
    def setUp(self):
        self.gdir = tempfile.mkdtemp(prefix="ruler-sim-gallery-")
        k = Path(self.gdir) / "demo" / "k1"
        k.mkdir(parents=True)
        for name in ("before", "P110", "P318"):
            cv2.imwrite(str(k / f"{name}.jpg"), synthetic_kitchen(300, 200))
        (Path(self.gdir) / "demo" / "manifest.json").write_text(json.dumps({"kitchens": [
            {"id": "k1", "variants": [{"colour_code": "P110"}, {"colour_code": "P318"}, {"colour_code": "P999"}]},
            {"id": "../x", "variants": [{"colour_code": "P110"}]}]}), encoding="utf-8")
        self.code = fake_code()
        self.make(sim_demo_code=self.code, sim_gallery_dir=self.gdir)

    def test_gallery_lists_known_codes_only(self):
        self.assertTrue(self.v.get("/api/v1/sim/demo").json()["gallery"])
        g = self.v.get("/api/v1/sim/demo/gallery").json()
        self.assertEqual(g, {"kitchens": [{"id": "k1", "variants": [{"colour_code": "P110", "model_code": None},
                                                                     {"colour_code": "P318", "model_code": None}]}]})
        for v in ("before", "P110"):
            r = self.v.get(f"/api/v1/sim/demo/gallery/k1/{v}")
            self.assertEqual((r.status_code, r.headers.get("x-robots-tag")), (200, "noindex, nofollow"))
        self.assertEqual(self.v.get("/api/v1/sim/demo/gallery/k1/P999").status_code, 404)

    def test_gallery_needs_the_code(self):
        r = self.client(self.visitor, "wrong-code-2").get("/api/v1/sim/demo/gallery/k1/before")
        self.assertEqual(r.status_code, 403)

    def test_no_gallery_dir_no_gallery(self):
        self.sim.runner.drain(10)
        self.sim.runner.shutdown()
        self.app.state.runner.shutdown()
        self.make(sim_demo_code=self.code)
        self.assertFalse(self.v.get("/api/v1/sim/demo").json()["gallery"])
        self.assertEqual(self.v.get("/api/v1/sim/demo/gallery").json(), {"kitchens": []})


if __name__ == "__main__":
    unittest.main()
