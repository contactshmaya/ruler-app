"""T-056 step 1 ("auth first"): every engine API v1 route refuses a call without a valid login with 401, and no refusal
carries the account's data. $0: memory repo, fake map provider, synthetic image only.

The app runs with the REAL login check (AUTH_MODE=supabase, HS256 tokens signed here with a test secret), not the fake
login. One user's job, photo, map, auto-map job, kitchen and business profile are seeded with a valid token first, so a
leak would have real ids to show. Then every route the app has (read from the app itself, so a new route is covered
without editing this file) is called with: no header, a non-Bearer header, junk, an expired token, a token with the
wrong issuer, the wrong audience, a wrong signature, a token with no `sub` (the shape of the public anon key) and the
fake-login form. Each must answer 401 with an AUTH_* reason, and the answer must not contain any seeded id or title.
Only /api/v1/health answers without a login (status only, no user data).
"""
import os
import sys
import time
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.auth import issuer_for, make_hs256_token  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_cloud_api import ApiCase, jpeg, rid, synthetic_kitchen  # noqa: E402

URL = "https://abcdefghijklmnopqrst.supabase.co"
SECRET = "t056-test-secret-" + "x" * 32
PUBLIC = {("GET", "/api/v1/health")}
TITLE = "t056-secret-title"


class EveryRouteNeedsLogin(ApiCase):
    def setUp(self):
        self.make(auth_mode="supabase", supabase_url=URL, supabase_jwt_secret=SECRET)
        self.iss = issuer_for(URL)
        self.user = str(uuid.uuid4())
        good = make_hs256_token(SECRET, self.user, time.time() + 600, iss=self.iss)
        c = Client(self.app, {"Authorization": f"Bearer {good}", "Accept-Language": "en"})
        r = c.post("/api/v1/projects", json={"title": TITLE})
        self.assertEqual(r.status_code, 201, r.content)              # positive control: the real login works
        self.project = r.json()["project_id"]
        r = c.post(f"/api/v1/projects/{self.project}/photos", content=jpeg(synthetic_kitchen()),
                   params={"request_id": rid(), "homeowner_consent": True}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201, r.content)
        self.photo = r.json()["photo_id"]
        r = c.post("/api/v1/jobs/auto-map", json={"photo_id": self.photo, "request_id": rid(), "provider_consent": True,
                                                   "consent_version": "2026-12-22"})
        self.assertEqual(r.status_code, 202, r.content)
        self.job = r.json()["job_id"]
        self.drain()
        self.assertEqual(c.get(f"/api/v1/photos/{self.photo}/map").status_code, 200)
        self.assertEqual(c.get("/api/v1/projects").status_code, 200)
        self.secrets = [self.user, self.project, self.photo, self.job, TITLE]

    def tokens(self):
        now = time.time()
        return {
            "no header": None,
            "not bearer": f"Basic {self.user}",
            "junk": "Bearer not-a-token",
            "empty bearer": "Bearer ",
            "expired": "Bearer " + make_hs256_token(SECRET, self.user, now - 3600, iss=self.iss),
            "wrong issuer": "Bearer " + make_hs256_token(SECRET, self.user, now + 600, iss="https://other.supabase.co/auth/v1"),
            "no issuer": "Bearer " + make_hs256_token(SECRET, self.user, now + 600),
            "wrong audience": "Bearer " + make_hs256_token(SECRET, self.user, now + 600, aud="anon", iss=self.iss),
            "wrong signature": "Bearer " + make_hs256_token("another-secret-" + "y" * 32, self.user, now + 600, iss=self.iss),
            "no sub (anon-key shape)": "Bearer " + make_hs256_token(SECRET, "", now + 600, aud="anon", iss=self.iss),
            "fake login form": f"Bearer fake:{self.user}",
        }

    def routes(self):
        ids = {"project_id": self.project, "photo_id": self.photo, "job_id": self.job}
        out = []
        for r in self.app.routes:
            path = getattr(r, "path", "")
            if not path.startswith("/api/v1/"):
                continue
            for m in sorted(getattr(r, "methods", None) or ()):
                if m in ("HEAD", "OPTIONS"):
                    continue
                p = path
                for k, v in ids.items():
                    p = p.replace("{" + k + "}", v)
                self.assertNotIn("{", p, f"unknown path parameter in {path}: add it to this test")
                out.append((m, path, p))
        return out

    def test_every_route_401_without_a_valid_login(self):
        routes = self.routes()
        self.assertGreaterEqual(len(routes), 30)                     # the whole API, not a few routes
        checked = 0
        for method, template, path in routes:
            if (method, template) in PUBLIC:
                continue
            for name, header in self.tokens().items():
                hdrs = {"Accept-Language": "en", "content-type": "application/json"}
                if header is not None:
                    hdrs["Authorization"] = header
                r = Client(self.app, hdrs).request(method, path, content=b"{}")
                with self.subTest(route=f"{method} {template}", token=name):
                    self.assertEqual(r.status_code, 401, r.content[:200])
                    self.assertIn(r.json()["reason"], ("AUTH_REQUIRED", "AUTH_INVALID", "AUTH_EXPIRED"))
                    body = r.content.decode("utf-8", "replace")
                    for s in self.secrets:
                        self.assertNotIn(s, body)
                checked += 1
        self.assertGreaterEqual(checked, 30 * len(self.tokens()))

    def test_health_is_the_only_open_route_and_has_no_user_data(self):
        r = Client(self.app).get("/api/v1/health")
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        for s in self.secrets:
            self.assertNotIn(s, body)

    def test_expired_token_says_expired(self):
        tok = make_hs256_token(SECRET, self.user, time.time() - 3600, iss=self.iss)
        r = Client(self.app, {"Authorization": f"Bearer {tok}"}).get("/api/v1/projects")
        self.assertEqual((r.status_code, r.json()["reason"]), (401, "AUTH_EXPIRED"))


if __name__ == "__main__":
    unittest.main()
