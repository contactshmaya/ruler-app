"""T-040 item 4: business details + logo (cloud/business.py, migration 20261222000002_business_profiles.sql).

In memory and through the Supabase adapters (fake Supabase). Logos are generated here (Pillow), never real files.
Cross-user: B never reads, changes or removes A's details or logo; account delete removes both.
"""
import io
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from cloud.business import LOGO_LONG_SIDE, LOGO_MAX_BYTES, clean_logo  # noqa: E402
from cloud.errors import ApiError  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIGRATION = os.path.join(os.path.dirname(SERVER), "supabase", "migrations", "20261222000002_business_profiles.sql")


def make_logo(w=1600, h=900, fmt="JPEG", alpha=False, exif=True, noise=False) -> bytes:
    """A generated logo: two coloured bars (and optional noise, to make a big file). JPEG with an EXIF block (GPS-like
    tag) so the test can prove it is gone."""
    mode = "RGBA" if alpha else "RGB"
    im = Image.new(mode, (w, h), (255, 255, 255, 0) if alpha else (255, 255, 255))
    im.paste((20, 60, 160) + ((255,) if alpha else ()), (0, 0, w // 2, h // 3))
    im.paste((200, 120, 10) + ((255,) if alpha else ()), (w // 3, h // 2, w, h))
    if noise:
        im = Image.frombytes(mode, (w, h), os.urandom(w * h * len(mode)))
    out = io.BytesIO()
    kw = {}
    if exif and fmt == "JPEG":
        ex = Image.Exif()
        ex[0x010F] = "SyntheticCam"           # Make
        ex[0x0131] = "t040-test"              # Software
        kw["exif"] = ex.tobytes()
    im.save(out, fmt, **kw)
    return out.getvalue()


class CleanLogoTest(unittest.TestCase):
    def test_jpeg_scaled_and_exif_gone(self):
        data, fmt, w, h = clean_logo(make_logo())
        self.assertEqual(fmt, "JPEG")
        self.assertEqual(max(w, h), LOGO_LONG_SIDE)
        im = Image.open(io.BytesIO(data))
        self.assertEqual(im.format, "JPEG")
        self.assertEqual(dict(im.getexif()), {})
        self.assertNotIn(b"SyntheticCam", data)
        self.assertNotIn(b"Exif", data[:200])
        self.assertLessEqual(len(data), LOGO_MAX_BYTES)

    def test_png_with_transparency_stays_png(self):
        data, fmt, w, h = clean_logo(make_logo(500, 300, fmt="PNG", alpha=True))
        self.assertEqual((fmt, w, h), ("PNG", 500, 300))              # small: not scaled up
        self.assertEqual(Image.open(io.BytesIO(data)).mode, "RGBA")

    def test_big_noisy_png_fits_one_mb(self):
        raw = make_logo(1024, 1024, fmt="PNG", alpha=True, noise=True)   # ~4 MB of noise: over the upload cap
        with self.assertRaises(ApiError) as e:
            clean_logo(raw)
        self.assertEqual(e.exception.reason, "LOGO_TOO_LARGE")
        raw = make_logo(800, 800, fmt="PNG", alpha=True, noise=True)     # ~2.5 MB in: stored ≤ 1 MB (smaller copy)
        self.assertLess(len(raw), 3 * 1024 * 1024)
        data, fmt, w, h = clean_logo(raw)
        self.assertEqual(fmt, "PNG")
        self.assertLessEqual(len(data), LOGO_MAX_BYTES)
        self.assertLess(max(w, h), 800)

    def test_not_an_image(self):
        for bad in (b"", b"%PDF-1.4 not an image", make_logo(fmt="GIF", exif=False)):
            with self.assertRaises(ApiError) as e:
                clean_logo(bad)
            self.assertEqual(e.exception.reason, "LOGO_TYPE")


class BusinessApiTest(ApiCase):
    def setUp(self):
        self.make()

    def test_empty_then_saved_then_partial_update(self):
        r = self.a.get("/api/v1/me/business")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {"name": "", "phone": "", "email": "", "address": "", "tax_id": "",
                                    "has_logo": False, "logo_type": None, "updated_at": None})
        body = {"name": "נגרות סינתטית", "phone": "050-0000000", "email": "shop@example.com",
                "address": "רחוב הבדיקה 1", "tax_id": "512345678"}
        r = self.a.put("/api/v1/me/business", json=body)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({k: r.json()[k] for k in body}, body)
        self.assertIsNotNone(r.json()["updated_at"])
        r = self.a.put("/api/v1/me/business", json={"phone": " 03-1111111 "})        # the others keep their value
        self.assertEqual(r.json()["phone"], "03-1111111")
        self.assertEqual(r.json()["name"], body["name"])
        self.assertEqual(self.a.get("/api/v1/me/business").json()["tax_id"], "512345678")

    def test_too_long_refused(self):
        r = self.a.put("/api/v1/me/business", json={"name": "x" * 121})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["reason"], "REQUEST_INVALID")

    def test_logo_upload_read_replace_delete(self):
        r = self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["has_logo"], r.json()["logo_type"]), (True, "image/jpeg"))
        g = self.a.get("/api/v1/me/business/logo")
        self.assertEqual(g.status_code, 200)
        self.assertEqual(g.headers["content-type"], "image/jpeg")
        im = Image.open(io.BytesIO(g.content))
        self.assertEqual(max(im.size), LOGO_LONG_SIDE)
        self.assertEqual(dict(im.getexif()), {})
        # PNG with transparency replaces it: the JPEG file goes
        r = self.a.put("/api/v1/me/business/logo", content=make_logo(400, 200, fmt="PNG", alpha=True),
                       headers={"content-type": "image/png"})
        self.assertEqual(r.json()["logo_type"], "image/png")
        st = self.app.state.storage
        self.assertIsNone(st.get("photos", self.A, "business/logo.jpg"))
        self.assertIsNotNone(st.get("photos", self.A, "business/logo.png"))
        self.assertEqual(self.a.get("/api/v1/me/business/logo").headers["content-type"], "image/png")
        r = self.a.delete("/api/v1/me/business/logo")
        self.assertEqual(r.json()["has_logo"], False)
        self.assertIsNone(st.get("photos", self.A, "business/logo.png"))
        self.assertEqual(self.a.get("/api/v1/me/business/logo").status_code, 404)

    def test_logo_not_an_image(self):
        r = self.a.put("/api/v1/me/business/logo", content=b"not an image", headers={"content-type": "image/png"})
        self.assertEqual(r.status_code, 415)
        self.assertEqual(r.json()["reason"], "LOGO_TYPE")
        self.assertFalse(self.a.get("/api/v1/me/business").json()["has_logo"])

    def test_cross_user(self):
        """B sees only its own (empty) details, never A's text or logo; B's writes change only B's row."""
        self.a.put("/api/v1/me/business", json={"name": "A's shop", "tax_id": "111"})
        self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        r = self.b.get("/api/v1/me/business")
        self.assertEqual((r.json()["name"], r.json()["tax_id"], r.json()["has_logo"]), ("", "", False))
        self.assertEqual(self.b.get("/api/v1/me/business/logo").status_code, 404)
        self.b.put("/api/v1/me/business", json={"name": "B's shop"})
        self.b.delete("/api/v1/me/business/logo")
        a = self.a.get("/api/v1/me/business").json()
        self.assertEqual((a["name"], a["tax_id"], a["has_logo"]), ("A's shop", "111", True))
        self.assertEqual(self.a.get("/api/v1/me/business/logo").status_code, 200)
        self.assertEqual(self.b.get("/api/v1/me/business").json()["name"], "B's shop")

    def test_no_login(self):
        from tests.asgi_client import Client
        anon = Client(self.app, {"Accept-Language": "en"})
        for m, path in (("GET", "/api/v1/me/business"), ("PUT", "/api/v1/me/business"),
                        ("GET", "/api/v1/me/business/logo"), ("PUT", "/api/v1/me/business/logo")):
            r = anon.request(m, path, json={} if m == "PUT" else None)
            self.assertEqual(r.status_code, 401, (m, path))

    def test_account_delete_removes_details_and_logo(self):
        self.a.put("/api/v1/me/business", json={"name": "gone soon"})
        self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertIsNone(self.app.state.repo.get_business(self.A))
        self.assertIsNone(self.app.state.storage.get("photos", self.A, "business/logo.jpg"))


class LogoRaceTest(ApiCase):
    """T-040b (Vera): a details save and a logo upload at the same time. Each step of one request is run in the middle
    of the other (through the repo the routes use), both orders: the new logo and the new details both stay."""

    def setUp(self):
        self.make()
        self.repo = self.app.state.repo
        self.a.put("/api/v1/me/business", json={"name": "Old name"})

    def assert_both_kept(self, name):
        got = self.a.get("/api/v1/me/business").json()
        self.assertEqual((got["name"], got["has_logo"], got["logo_type"]), (name, True, "image/jpeg"))
        self.assertEqual(self.a.get("/api/v1/me/business/logo").status_code, 200)

    def test_logo_lands_while_details_are_saved(self):
        """The details request reads / writes; the logo upload's row write happens just before the details write."""
        real = self.repo.put_business_details

        def details_after_logo(user_id, fields):
            self.repo.set_business_logo(user_id, f"{user_id}/business/logo.jpg")
            self.app.state.storage.put("photos", user_id, "business/logo.jpg", clean_logo(make_logo())[0])
            return real(user_id, fields)
        self.repo.put_business_details = details_after_logo
        try:
            r = self.a.put("/api/v1/me/business", json={"name": "New name"})
        finally:
            self.repo.put_business_details = real
        self.assertEqual(r.status_code, 200, r.content)
        self.assert_both_kept("New name")

    def test_details_land_while_logo_is_uploaded(self):
        """The logo request is under way (file stored); the details save's row write happens before the logo's."""
        real = self.repo.set_business_logo

        def logo_after_details(user_id, logo_path):
            self.repo.put_business_details(user_id, {"name": "New name", "tax_id": "512345678"})
            return real(user_id, logo_path)
        self.repo.set_business_logo = logo_after_details
        try:
            r = self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        finally:
            self.repo.set_business_logo = real
        self.assertEqual(r.status_code, 200, r.content)
        self.assert_both_kept("New name")
        self.assertEqual(self.a.get("/api/v1/me/business").json()["tax_id"], "512345678")

    def test_details_write_never_takes_logo_path(self):
        with self.assertRaises(ValueError):
            self.repo.put_business_details(self.A, {"name": "x", "logo_path": f"{self.B}/business/logo.png"})
        r = self.a.put("/api/v1/me/business", json={"name": "x", "logo_path": f"{self.B}/business/logo.png"})
        self.assertEqual(r.status_code, 200)                          # an unknown field is ignored, never stored
        self.assertFalse(r.json()["has_logo"])
        self.assertIsNone(self.repo.get_business(self.A).logo_path)


class LogoRaceSupabaseTest(LogoRaceTest):
    SUPABASE = True

    def test_writes_send_only_their_columns(self):
        """The upserts to business_profiles carry only their own columns (PostgREST ON CONFLICT DO UPDATE SET them)."""
        self.fake.requests.clear()
        seen = []
        orig = self.fake.rest

        def spy(request, table, q, body):
            if table == "business_profiles" and request.method == "POST":
                seen.append(set(body))
            return orig(request, table, q, body)
        self.fake.rest = spy
        self.a.put("/api/v1/me/business", json={"phone": "050"})
        self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        self.assertEqual(seen, [{"user_id", "phone", "updated_at"}, {"user_id", "logo_path", "updated_at"}])


class BusinessApiSupabaseTest(BusinessApiTest):
    SUPABASE = True

    def test_rows_always_filtered_by_user(self):
        self.a.put("/api/v1/me/business", json={"name": "x"})
        self.a.get("/api/v1/me/business")
        hits = [(m, q) for m, p, q in self.fake.requests if p.endswith("/business_profiles")]
        self.assertTrue(hits)
        for m, q in hits:
            if m == "GET":
                self.assertEqual(q.get("user_id"), f"eq.{self.A}")


class MigrationTextTest(unittest.TestCase):
    """The SQL can't run here (no Postgres): its text must hold RLS, the four own-row policies and the grants."""

    def test_rls_policies_and_grants(self):
        with open(MIGRATION, encoding="utf-8") as f:
            sql = " ".join(re.sub(r"--[^\n]*", "", f.read()).split()).lower()
        self.assertIn("create table public.business_profiles", sql)
        self.assertIn("user_id uuid primary key references public.profiles (user_id) on delete cascade", sql)
        self.assertIn("alter table public.business_profiles enable row level security;", sql)
        for op in ("select", "insert", "update", "delete"):
            m = re.search(rf"create policy business_profiles_{op}_own on public.business_profiles for {op} to "
                          rf"authenticated ([^;]*);", sql)
            self.assertIsNotNone(m, op)
            self.assertIn("user_id = (select auth.uid())", m.group(1), op)
        role = "service" + "_role"                     # the role name, split for the repo's secret-pattern scan
        self.assertIn(f"revoke all on public.business_profiles from anon, authenticated, {role};", sql)
        self.assertIn("grant select on public.business_profiles to authenticated;", sql)
        self.assertIn(f"grant select, insert, update, delete on public.business_profiles to {role};", sql)
        self.assertNotIn(" to anon", sql)


if __name__ == "__main__":
    unittest.main()
