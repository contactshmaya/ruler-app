"""T-031: one carpenter's day through the engine API, end to end ($0: fake login, fake map provider counted as the
"recorded" paid call, fake renderer, synthetic kitchen only), with the pilot's settings: invite only (T-030) and the
D-196 defaults (5 maps a day per user, raw photo upload only with the flag). Runs in memory and through the Supabase
adapters against tests/fake_supabase.py (the production wiring: env caps + billing.limits, access.invites, Auth admin).

Steps (card scope): 1 login → job list, 2 new job → photo → map (+ a hand map), 3 move a line, save, reload keeps it,
4 render, 5 PDF export, 6 delete account → everything gone, login refused, 7 NOT_INVITED / UPLOAD_NOT_ALLOWED,
8 daily limit 5: the 6th map refused with USER_DAILY and the reset time (and it really resets then).
The web side of the same day runs in web/smoke/carpenter.smoke.ts (npm run smoke) against the local engine.
"""
import copy
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests.test_cloud_api as base  # noqa: E402
import tests.test_invites_account_delete as inv  # noqa: E402
from cloud.api import create_app  # noqa: E402
from cloud.config import Settings  # noqa: E402
from cloud.providers import FakeRenderEngine  # noqa: E402
from cloud.spend import InMemorySpendGuard, Limits  # noqa: E402
from tests.asgi_client import Client  # noqa: E402

CARPENTER, NO_UPLOAD, STRANGER = inv.A, inv.C, inv.B      # invited + photo flag; invited, no flag; not invited
UTC = timezone.utc
START = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)        # 12:00 in Israel (+02:00)
MIDNIGHT = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)     # the carpenter's next midnight (+02:00)


class CarpenterCase(inv.InviteCase):
    """The pilot's engine: Settings defaults for the caps (D-196: 5 maps a day), invite only, fake providers."""
    SUPABASE = False

    def make(self, **kw):
        self.tmp = tempfile.mkdtemp(prefix="ruler-cloud-test-")
        self.clock = base.Clock(START)
        self.provider, self.renderer = base.CountingProvider(), FakeRenderEngine()
        common = dict(app_tz="+02:00", default_user_tz="+02:00", local_storage_dir=self.tmp, auto_map_est_usd=1.0,
                      job_retries=2, **{"cap_user_daily_maps": 5, **kw})   # the limit flow below needs a per-user cap (D-213 default: none)
        if self.SUPABASE:
            from cloud.supabase import SupabaseClient, SupabaseRepo, SupabaseSpendGuard, SupabaseStorage
            from tests.fake_supabase import FakeSupabase
            # billing.limits as migration 20261220000001 leaves it (per_user_daily_maps 5); the env caps on top
            self.guard = InMemorySpendGuard(Limits(False, 5, 15.0, 200.0), timezone(timedelta(hours=2)))
            self.fake = FakeSupabase(self.guard, self.clock)
            self.fake.auth_users = dict(inv.EMAIL)
            self.fake.invites = {inv.EMAIL[CARPENTER], inv.EMAIL[NO_UPLOAD]}
            self.fake.raw_upload = {inv.EMAIL[CARPENTER]}
            client = SupabaseClient("https://fake.supabase.test", self.fake.key, transport=self.fake.transport())
            s = Settings(invites="supabase", supabase_url="https://fake.supabase.test",
                         supabase_secret_key=self.fake.key, **common)
            env = Limits(s.kill_switch, s.cap_user_daily_maps, s.cap_daily_usd, s.cap_monthly_usd)
            from cloud.accounts import SupabaseAccounts
            adapters = {"repo": SupabaseRepo(client), "storage": SupabaseStorage(client),
                        "spend": SupabaseSpendGuard(client, env), "accounts": SupabaseAccounts(client)}
        else:
            s = Settings(invites="list", invite_allowlist=(CARPENTER, NO_UPLOAD), raw_upload_allowlist=(CARPENTER,),
                         **common)
            adapters = {}                       # spend guard, repo, storage, accounts: built by create_app from s
        self.settings = s
        self.app = create_app(s, map_provider=self.provider, render_engine=self.renderer, clock=self.clock,
                              sleep=lambda x: None, **adapters)
        if not self.SUPABASE:
            self.guard = self.app.state.spend
        self.accounts = self.app.state.accounts
        self.a = Client(self.app, {"Authorization": f"Bearer fake:{CARPENTER}", "Accept-Language": "he"})
        self.b = Client(self.app, {"Authorization": f"Bearer fake:{STRANGER}", "Accept-Language": "he"})
        self.c = Client(self.app, {"Authorization": f"Bearer fake:{NO_UPLOAD}", "Accept-Language": "en"})

    # -- carpenter steps, as the app sends them
    def new_job_with_photo(self, title):
        r = self.a.post("/api/v1/projects", json={"title": title, "training_consent": False})
        self.assertEqual(r.status_code, 201, r.content)
        pid = r.json()["project_id"]
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=base.jpeg(base.synthetic_kitchen()),
                        params={"request_id": base.rid()}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201, r.content)
        return pid, r.json()["photo_id"]

    def map_photo(self, photo_id):
        r = self.a.post("/api/v1/jobs/auto-map", json={"photo_id": photo_id, "request_id": base.rid(),
                                                       "provider_consent": True, "consent_version": "2026-12-22"})
        if r.status_code == 202:
            self.drain()
        return r

    def ledger(self):
        return list(self.guard._rows.values())


class TestCarpenterDay(CarpenterCase):
    def test_settings_are_the_pilot_defaults(self):
        self.make()
        self.assertEqual(self.settings.cap_user_daily_maps, 5)                  # set by this test case (above)
        d = Settings()                                                          # D-213 production defaults
        self.assertEqual((d.cap_daily_usd, d.cap_monthly_usd, d.cap_user_daily_maps), (30.0, 300.0, 1000))
        self.assertEqual(self.settings.invites, "supabase" if self.SUPABASE else "list")

    def test_carpenter_day(self):
        self.make()
        # 1. login → the account and an empty job list
        me = self.a.get("/api/v1/me")
        self.assertEqual(me.status_code, 200, me.content)
        lim = me.json()["limits"]
        self.assertEqual((lim["maps_left_today"], lim["maps_per_day"]), (5, 5))
        self.assertEqual(datetime.fromisoformat(lim["maps_reset_at"]), MIDNIGHT)
        self.assertEqual(self.a.get("/api/v1/projects").json(), [])

        # 2. new job → a synthetic photo → the automatic map appears; the job is in the list
        job1, ph1 = self.new_job_with_photo("Synthetic kitchen 1")
        r = self.map_photo(ph1)
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(r.json()["maps_left_today"], 4)
        self.assertEqual(self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["status"], "done")
        m1 = self.a.get(f"/api/v1/photos/{ph1}/map").json()
        self.assertEqual((m1["version"], m1["source"]), (1, "auto"))
        self.assertGreaterEqual(len(m1["map"]["fronts"]), 4)
        self.assertEqual([p["project_id"] for p in self.a.get("/api/v1/projects").json()], [job1])

        # 3. move a line (12 px), save on top of version 1, reload: the line is where it was left
        edited = copy.deepcopy(m1["map"])
        name = edited["fronts"][0]["sides"][0]
        before = edited["lines"][name]
        edited["lines"][name] = [[x + 12, y + 12] for x, y in before]
        r = self.a.put(f"/api/v1/photos/{ph1}/map", json={"map": edited, "base_version": 1})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["version"], r.json()["source"]), (2, "edit"))
        reload = Client(self.app, {"Authorization": f"Bearer fake:{CARPENTER}"})           # a fresh app start
        m2 = reload.get(f"/api/v1/photos/{ph1}/map").json()
        self.assertEqual(m2["version"], 2)
        self.assertEqual(m2["map"]["lines"][name], edited["lines"][name])
        self.assertNotEqual(m2["map"]["lines"][name], before)
        self.assertEqual(m2["map"]["fronts"], m1["map"]["fronts"])
        # a stale save (still on version 1) is refused, not silently lost
        r = self.a.put(f"/api/v1/photos/{ph1}/map", json={"map": m1["map"], "base_version": 1})
        self.assertEqual((r.status_code, r.json()["reason"]), (409, "MAP_CONFLICT"))

        # 4. render the edited map ($0 fake renderer): done, a JPEG
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph1, "request_id": base.rid(), "color": "#2F3E4E"})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        rj = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(rj["status"], "done", rj)
        img = self.a.get(f"/api/v1/jobs/{rj['job_id']}/image")
        self.assertEqual((img.status_code, img.content[:2]), (200, b"\xff\xd8"))

        # 5. PDF export: the customer copy of the edited map, he + en; the mm order sheet stays off (D-113)
        for lang in ("he", "en"):
            r = self.a.post(f"/api/v1/photos/{ph1}/elevation/pdf", json={"lang": lang})
            self.assertEqual(r.status_code, 200, r.content[:200])
            self.assertIn("application/pdf", r.headers["content-type"])
            self.assertEqual(r.content[:5], b"%PDF-")
            self.assertGreater(len(r.content), 1000)
        r = self.a.post(f"/api/v1/photos/{ph1}/elevation/pdf-mm", json={"lang": "he", "final_quote_signed": True,
                                                                         "scale": {"front_id": "U1", "width_mm": 600}})
        self.assertEqual((r.status_code, r.json()["reason"]), (501, "ELEVATION_MM_OFF"))   # T-032: the status too

        # 8. daily limit 5: maps 2-5 on new jobs; the 6th (a new job) is refused with USER_DAILY + reset time
        photos = [ph1]
        for i in range(2, 6):
            _, ph = self.new_job_with_photo(f"Synthetic kitchen {i}")
            r = self.map_photo(ph)
            self.assertEqual(r.status_code, 202, r.content)
            self.assertEqual(r.json()["maps_left_today"], 5 - i)
            photos.append(ph)
        _, ph6 = self.new_job_with_photo("Synthetic kitchen 6")
        r = self.map_photo(ph6)
        self.assertEqual(r.status_code, 429, r.content)
        body = r.json()
        self.assertEqual(body["reason"], "USER_DAILY")
        self.assertEqual(body["params"], {"limit": 5})
        self.assertEqual(datetime.fromisoformat(body["resets_at"]), MIDNIGHT)
        self.assertIn("12", body["message"])                                    # 12 h until midnight, in Hebrew
        self.assertEqual(self.provider.calls, 5)                                # no paid call for the 6th
        self.assertEqual(len(self.ledger()), 5)
        self.assertEqual(self.a.get("/api/v1/me").json()["limits"]["maps_left_today"], 0)
        # the refused photo is mapped by hand ($0): an empty map, then a front drawn and saved
        self.assertEqual(self.a.get(f"/api/v1/photos/{ph6}/map").status_code, 404)
        hand = {"lines": {"T": [[300, 200], [700, 200]], "B": [[300, 600], [700, 600]],
                          "L": [[300, 200], [300, 600]], "R": [[700, 200], [700, 600]]},
                "fronts": [{"id": "F1", "kind": "door", "sides": ["T", "R", "B", "L"]}]}
        r = self.a.put(f"/api/v1/photos/{ph6}/map", json={"map": hand})
        self.assertEqual((r.status_code, r.json()["version"]), (200, 1), r.content)
        self.assertEqual(self.provider.calls, 5)
        # one minute after midnight the 6th map goes through (the reset time was the real one)
        self.clock.t = MIDNIGHT + timedelta(minutes=1)
        _, ph7 = self.new_job_with_photo("Synthetic kitchen 7")
        r = self.map_photo(ph7)
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(r.json()["maps_left_today"], 4)
        self.assertEqual(self.provider.calls, 6)
        photos += [ph6, ph7]

        # 6. delete account → every file and row gone, the login refused afterwards; the ledger stays (billing)
        self.assertGreater(len(self.objects_of(CARPENTER)), len(photos))         # photos + the render
        other = self.c.post("/api/v1/projects", json={"title": "other"}).json()["project_id"]
        r = self.a.delete("/api/v1/me")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual(self.objects_of(CARPENTER), [])
        self.assert_no_rows(CARPENTER)
        self.assertEqual(len(self.ledger()), 6)
        r = self.a.get("/api/v1/me")
        self.assertEqual((r.status_code, r.json()["reason"]), (401, "AUTH_INVALID"))     # → the app's login screen
        for ph in photos:
            self.assertEqual(self.a.get(f"/api/v1/photos/{ph}/image").status_code, 401)
        self.assertIsNone(self.app.state.repo.get_profile(CARPENTER))           # nothing re-created
        if self.SUPABASE:
            self.assertNotIn(CARPENTER, self.fake.auth_users)
            self.assertNotIn(inv.EMAIL[CARPENTER], self.fake.invites)
        self.assertEqual([p["project_id"] for p in self.c.get("/api/v1/projects").json()], [other])

    # 7. the two pilot refusals
    def test_not_invited_refused_everywhere_with_reason(self):
        self.make()
        for method, path, body in (("GET", "/api/v1/me", None), ("GET", "/api/v1/projects", None),
                                   ("POST", "/api/v1/projects", {"title": "x"})):
            r = self.b.request(method, path, json=body)
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "NOT_INVITED"), path)
            self.assertTrue(r.json()["message"])
        self.assertIsNone(self.app.state.repo.get_profile(STRANGER))
        self.assertEqual(self.objects_of(STRANGER), [])

    def test_upload_not_allowed_without_flag(self):
        self.make()
        r = self.c.post("/api/v1/projects", json={"title": "no upload"})
        self.assertEqual(r.status_code, 201, r.content)
        pid = r.json()["project_id"]
        r = self.c.post(f"/api/v1/projects/{pid}/photos", content=base.jpeg(base.synthetic_kitchen()),
                        params={"request_id": base.rid()}, headers={"content-type": "image/jpeg"})
        self.assertEqual((r.status_code, r.json()["reason"]), (403, "UPLOAD_NOT_ALLOWED"))
        self.assertTrue(r.json()["message"])
        self.assertEqual(self.c.get(f"/api/v1/projects/{pid}").json()["photos"], [])
        self.assertEqual(self.objects_of(NO_UPLOAD), [])
        self.assertEqual(self.provider.calls, 0)


class SupabaseCarpenterDay(TestCarpenterDay):
    SUPABASE = True


if __name__ == "__main__":
    unittest.main()
