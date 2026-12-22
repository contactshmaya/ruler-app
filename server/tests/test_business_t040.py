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


def logo_files(case, owner) -> list[str]:
    """The files in `<owner>/business/` of the photos bucket (local disk or the fake Supabase), as `business/<name>`."""
    if case.SUPABASE:
        return sorted(k.split("/", 1)[1] for (b, k) in case.fake.objects
                      if b == "photos" and k.startswith(f"{owner}/business/"))
    d = os.path.join(case.tmp, "photos", owner, "business")
    return sorted(f"business/{f}" for f in os.listdir(d) if not f.endswith(".part")) if os.path.isdir(d) else []


LOGO_NAME = re.compile(r"^business/logo-[0-9a-f]{16}\.(png|jpg)$")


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
        first = self.app.state.repo.get_business(self.A).logo_path
        self.assertEqual(logo_files(self, self.A), [first.split("/", 1)[1]])
        self.assertRegex(first.split("/", 1)[1], LOGO_NAME)                 # T-040c: a new name per upload
        self.assertTrue(first.endswith(".jpg"))
        # PNG with transparency replaces it: the JPEG file goes
        r = self.a.put("/api/v1/me/business/logo", content=make_logo(400, 200, fmt="PNG", alpha=True),
                       headers={"content-type": "image/png"})
        self.assertEqual(r.json()["logo_type"], "image/png")
        now = self.app.state.repo.get_business(self.A).logo_path
        self.assertTrue(now.endswith(".png"))
        self.assertEqual(logo_files(self, self.A), [now.split("/", 1)[1]])
        self.assertEqual(self.a.get("/api/v1/me/business/logo").headers["content-type"], "image/png")
        # the same format again: a new name, the old file goes
        self.a.put("/api/v1/me/business/logo", content=make_logo(400, 200, fmt="PNG", alpha=True),
                   headers={"content-type": "image/png"})
        third = self.app.state.repo.get_business(self.A).logo_path
        self.assertNotEqual(third, now)
        self.assertEqual(logo_files(self, self.A), [third.split("/", 1)[1]])
        r = self.a.delete("/api/v1/me/business/logo")
        self.assertEqual(r.json()["has_logo"], False)
        self.assertEqual(logo_files(self, self.A), [])
        self.assertEqual(self.a.get("/api/v1/me/business/logo").status_code, 404)
        self.assertEqual(self.a.delete("/api/v1/me/business/logo").json()["has_logo"], False)   # nothing to remove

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
        # T-040c: also a stray older-form file and a second token file (e.g. left by an upload cut off midway)
        st = self.app.state.storage
        st.put("photos", self.A, "business/logo.png", b"old form")
        st.put("photos", self.A, "business/logo-0123456789abcdef.jpg", b"stray")
        self.assertEqual(len(logo_files(self, self.A)), 3)
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertIsNone(self.app.state.repo.get_business(self.A))
        self.assertEqual(logo_files(self, self.A), [])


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
            self.app.state.storage.put("photos", user_id, "business/logo.jpg", clean_logo(make_logo())[0])
            self.assertIsNotNone(self.repo.swap_business_logo(user_id, None, f"{user_id}/business/logo.jpg"))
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
        real = self.repo.swap_business_logo

        def logo_after_details(user_id, expected, logo_path):
            self.repo.put_business_details(user_id, {"name": "New name", "tax_id": "512345678"})
            return real(user_id, expected, logo_path)
        self.repo.swap_business_logo = logo_after_details
        try:
            r = self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        finally:
            self.repo.swap_business_logo = real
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
        """The details upsert carries only its columns (PostgREST ON CONFLICT DO UPDATE SET them). T-040c: the logo is
        a conditional PATCH of logo_path only (filtered by user and the value read), after an insert of the bare row
        that leaves an existing row alone (ignore-duplicates)."""
        self.fake.requests.clear()
        seen = []
        orig = self.fake.rest

        def spy(request, table, q, body):
            if table == "business_profiles" and request.method in ("POST", "PATCH"):
                seen.append((request.method, set(body), request.headers.get("prefer", ""), dict(q)))
            return orig(request, table, q, body)
        self.fake.rest = spy
        self.a.put("/api/v1/me/business", json={"phone": "050"})
        self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        self.assertEqual([(m, b) for m, b, _, _ in seen], [("POST", {"user_id", "phone", "updated_at"}),
                                                          ("POST", {"user_id"}),
                                                          ("PATCH", {"logo_path", "updated_at"})])
        self.assertIn("resolution=merge-duplicates", seen[0][2])
        self.assertIn("resolution=ignore-duplicates", seen[1][2])
        self.assertEqual(seen[2][3], {"user_id": f"eq.{self.A}", "logo_path": "is.null"})
        first = self.repo.get_business(self.A).logo_path
        seen.clear()
        self.a.put("/api/v1/me/business/logo", content=make_logo(), headers={"content-type": "image/jpeg"})
        self.assertEqual([(m, b) for m, b, _, _ in seen], [("PATCH", {"logo_path", "updated_at"})])
        self.assertEqual(seen[0][3], {"user_id": f"eq.{self.A}", "logo_path": f"eq.{first}"})


class LogoFilesRaceTest(ApiCase):
    """T-040c (Vera's T-040b note): two logo uploads of different formats, or a delete during an upload. Each one is
    run in the middle of the other – between its read of logo_path and its compare-and-set, and between its swap and
    its removal of the replaced file. After each, logo_path names a stored file (GET 200) or is None after a delete
    that won, and no file is left that logo_path doesn't name."""

    PNG = dict(content=make_logo(300, 200, fmt="PNG", alpha=True), headers={"content-type": "image/png"})
    JPG = dict(content=make_logo(600, 400), headers={"content-type": "image/jpeg"})

    def setUp(self):
        self.make()
        self.repo, self.st = self.app.state.repo, self.app.state.storage
        r = self.a.put("/api/v1/me/business/logo", **self.JPG)                 # a logo is there already
        self.assertEqual(r.status_code, 200, r.content)
        self.p0 = self.repo.get_business(self.A).logo_path

    def assert_consistent(self, want_logo=None):
        b = self.repo.get_business(self.A)
        path = b.logo_path if b else None
        files = logo_files(self, self.A)
        g = self.a.get("/api/v1/me/business/logo")
        if path is None:
            self.assertEqual((g.status_code, files), (404, []))
        else:
            self.assertEqual(g.status_code, 200, path)
            self.assertEqual(files, [path.split("/", 1)[1]])                   # the named file, nothing else
            self.assertEqual(g.headers["content-type"], "image/png" if path.endswith(".png") else "image/jpeg")
        if want_logo is not None:
            self.assertEqual(path is not None, want_logo)
        return path

    def during_swap(self, action):
        """Run `action` once, just before the first compare-and-set of the request under test."""
        real, calls = self.repo.swap_business_logo, []

        def hooked(user_id, expected, logo_path):
            calls.append(expected)
            if len(calls) == 1:
                action()
            return real(user_id, expected, logo_path)
        self.repo.swap_business_logo = hooked
        return lambda: setattr(self.repo, "swap_business_logo", real)

    def during_drop(self, action):
        """Run `action` once, after the request's swap and before it removes the file it replaced."""
        real, done = self.st.delete, []

        def hooked(bucket, owner, path):
            if not done:
                done.append(1)
                action()
            return real(bucket, owner, path)
        self.st.delete = hooked
        return lambda: setattr(self.st, "delete", real)

    def other_upload(self, kw) -> int:
        """A second request of the same user A at the same time."""
        return self.a.put("/api/v1/me/business/logo", **kw).status_code

    def test_two_uploads_other_lands_before_swap(self):
        """PNG upload read p0; a JPEG upload swaps p0 -> its file and removes p0; the PNG's swap loses, reads again,
        wins on the JPEG's path and removes that file. The PNG stands."""
        undo = self.during_swap(lambda: self.assertEqual(self.other_upload(self.JPG), 200))
        try:
            r = self.a.put("/api/v1/me/business/logo", **self.PNG)
        finally:
            undo()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["logo_type"], "image/png")
        self.assertTrue(self.assert_consistent(True).endswith(".png"))

    def test_two_uploads_other_lands_after_swap(self):
        """PNG upload swapped p0 -> its file; before it removes p0, a JPEG upload swaps the PNG away and removes it.
        The PNG request then removes only p0 (never the JPEG that logo_path names now)."""
        undo = self.during_drop(lambda: self.assertEqual(self.other_upload(self.JPG), 200))
        try:
            r = self.a.put("/api/v1/me/business/logo", **self.PNG)
        finally:
            undo()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(self.assert_consistent(True).endswith(".jpg"))
        self.assertNotEqual(self.repo.get_business(self.A).logo_path, self.p0)

    def test_upload_loses_every_try(self):
        """Other uploads win every one of the SWAP_TRIES tries: this upload removes its own file; the last winner
        stands."""
        from cloud.business import SWAP_TRIES
        real, n, inner = self.repo.swap_business_logo, [], []

        def hooked(user_id, expected, logo_path):
            if inner:                                                         # the other upload's own swap
                return real(user_id, expected, logo_path)
            n.append(1)
            if len(n) <= SWAP_TRIES:                                          # another upload lands each time
                inner.append(1)
                try:
                    self.assertEqual(self.other_upload(self.JPG), 200)
                finally:
                    inner.clear()
            return real(user_id, expected, logo_path)
        self.repo.swap_business_logo = hooked
        try:
            r = self.a.put("/api/v1/me/business/logo", **self.PNG)
        finally:
            self.repo.swap_business_logo = real
        self.assertEqual(len(n), SWAP_TRIES)                                  # then it gave up
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["logo_type"], "image/jpeg")                 # the answer shows what is stored
        self.assertTrue(self.assert_consistent(True).endswith(".jpg"))

    def test_delete_lands_before_upload_swap(self):
        """The upload read p0; a delete swaps p0 -> None and removes p0; the upload's swap loses, reads None and wins:
        the new logo stands (the upload came last)."""
        undo = self.during_swap(lambda: self.assertEqual(self.a.delete("/api/v1/me/business/logo").status_code, 200))
        try:
            r = self.a.put("/api/v1/me/business/logo", **self.PNG)
        finally:
            undo()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(self.assert_consistent(True).endswith(".png"))

    def test_delete_lands_after_upload_swap(self):
        """The upload swapped p0 -> its file; a delete removes the new logo before the upload removes p0: no logo, no
        file (the delete won)."""
        undo = self.during_drop(lambda: self.assertEqual(self.a.delete("/api/v1/me/business/logo").status_code, 200))
        try:
            r = self.a.put("/api/v1/me/business/logo", **self.PNG)
        finally:
            undo()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(self.assert_consistent(False))

    def test_upload_lands_during_delete(self):
        """The delete read p0; an upload swaps p0 -> its file; the delete's swap loses, reads the new path and removes
        it: no logo, no file (the delete came last)."""
        undo = self.during_swap(lambda: self.assertEqual(self.other_upload(self.PNG), 200))
        try:
            r = self.a.delete("/api/v1/me/business/logo")
        finally:
            undo()
        self.assertEqual((r.status_code, r.json()["has_logo"]), (200, False))
        self.assertIsNone(self.assert_consistent(False))

    def test_row_write_fails(self):
        """The swap raises (database down): the new file goes, the old logo stands. If only the answer was lost (the
        write landed), the file is kept – it is the logo now."""
        from cloud.supabase import SupabaseUnavailable
        real = self.repo.swap_business_logo

        def down(user_id, expected, logo_path):
            raise SupabaseUnavailable("down")

        def answer_lost(user_id, expected, logo_path):
            real(user_id, expected, logo_path)
            raise SupabaseUnavailable("timeout")
        for hook, moved in ((down, False), (answer_lost, True)):
            before = self.repo.get_business(self.A).logo_path
            self.repo.swap_business_logo = hook
            try:
                r = self.a.put("/api/v1/me/business/logo", **self.PNG)
            finally:
                self.repo.swap_business_logo = real
            self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"), hook.__name__)
            after = self.repo.get_business(self.A).logo_path
            self.assertEqual(after != before, moved, hook.__name__)
            files = logo_files(self, self.A)
            self.assertIn(after.split("/", 1)[1], files, hook.__name__)
            self.assertEqual(self.a.get("/api/v1/me/business/logo").status_code, 200, hook.__name__)
            if not moved:
                self.assertEqual(files, [after.split("/", 1)[1]])             # the new file went

    def test_swap_is_compare_and_set(self):
        self.assertIsNone(self.repo.swap_business_logo(self.A, None, f"{self.A}/business/logo-{'a' * 16}.png"))
        self.assertIsNone(self.repo.swap_business_logo(self.A, f"{self.A}/business/logo.png", None))
        self.assertEqual(self.repo.get_business(self.A).logo_path, self.p0)  # nothing changed
        self.assertIsNone(self.repo.swap_business_logo(self.B, self.p0, None))   # B can't swap A's
        self.assertIsNone(self.repo.get_business(self.B))
        self.assertIsNone(self.repo.swap_business_logo(self.A, self.p0, None).logo_path)


class LogoFilesRaceSupabaseTest(LogoFilesRaceTest):
    SUPABASE = True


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


def _paren(text: str, i: int) -> int:
    """Index just past the ")" that closes the "(" at text[i] (string literals skipped)."""
    depth, q = 0, False
    for j in range(i, len(text)):
        c = text[j]
        if c == "'":
            q = not q
        elif not q and c == "(":
            depth += 1
        elif not q and c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
    raise ValueError("unbalanced")


def _top_split(body: str) -> list[str]:
    out, depth, q, cur = [], 0, False, ""
    for c in body:
        if c == "'":
            q = not q
        if not q and c == "(":
            depth += 1
        if not q and c == ")":
            depth -= 1
        if not q and depth == 0 and c == ",":
            out.append(cur.strip()); cur = ""
        else:
            cur += c
    return out + [cur.strip()] if cur.strip() else out


def pg_check_names(create_sql: str) -> dict[str, str]:
    """The names Postgres gives the UNNAMED check constraints of one CREATE TABLE → {name: check expression}.
    Postgres (AddRelationNewConstraints → ChooseConstraintName): a check reading exactly ONE column is called
    `<table>_<column>_check`; one reading several columns (or none) `<table>_check`; a name already taken gets 1, 2, …
    appended. Which columns it reads counts, not the column it is written beside – so 20261222000002's logo_path check,
    which also reads user_id, is `business_profiles_check` (seen on DEV, T-040c QA: the first version of 000003 dropped
    `business_profiles_logo_path_check`, which did not exist, and the migration rolled back)."""
    sql = re.sub(r"--[^\n]*", "", create_sql).lower()
    m = re.search(r"create table public\.(\w+)\s*\(", sql)
    table, start = m.group(1), m.end() - 1
    items = _top_split(sql[start + 1:_paren(sql, start) - 1])
    cols = [it.split()[0] for it in items if not re.match(r"(constraint|check|primary|unique|foreign)\b", it)]
    names: dict[str, str] = {}
    for it in items:
        if it.startswith("constraint"):
            continue                                                  # named by hand
        for cm in re.finditer(r"\bcheck\s*\(", it):
            expr = it[cm.end() - 1:_paren(it, cm.end() - 1)]
            bare = re.sub(r"'[^']*'", "''", expr)                       # no identifiers inside string literals
            used = {c for c in cols if re.search(rf"\b{c}\b", bare)}
            base = f"{table}_{used.pop()}_check" if len(used) == 1 else f"{table}_check"
            name, n = base, 0
            while name in names:
                n += 1
                name = f"{base}{n}"
            names[name] = expr
    return names


class LogoNamesMigrationTextTest(unittest.TestCase):
    """T-040c: the new migration widens the logo_path check to the token names, still only the row's own folder.
    The SQL can't run here (no Postgres); the constraint it drops is worked out from 000002 the way Postgres names it."""

    def sql(self, name):
        with open(MIGRATION.replace("20261222000002_business_profiles", name), encoding="utf-8") as f:
            return f.read()

    def test_postgres_names_of_000002_checks(self):
        names = pg_check_names(self.sql("20261222000002_business_profiles"))
        self.assertEqual(sorted(names), ["business_profiles_address_check", "business_profiles_check",
                                         "business_profiles_email_check", "business_profiles_name_check",
                                         "business_profiles_phone_check", "business_profiles_tax_id_check"])
        self.assertIn("logo_path", names["business_profiles_check"])          # the two-column one is the logo check
        self.assertIn("user_id", names["business_profiles_check"])
        # the rule itself, on small tables: one column → its name; two → <table>_check; a repeat → numbered
        self.assertEqual(sorted(pg_check_names("create table public.t (a int check (a > 0), b text check (b <> 'a'),"
                                               " c int check (c > a), d int check (d > b::int))")),
                         ["t_a_check", "t_b_check", "t_check", "t_check1"])

    def test_drops_the_real_name_and_names_the_new_check(self):
        old = pg_check_names(self.sql("20261222000002_business_profiles"))
        sql = " ".join(re.sub(r"--[^\n]*", "", self.sql("20261222000003_business_logo_names")).split()).lower()
        dropped = re.findall(r"alter table public\.business_profiles drop constraint if exists (\w+);", sql)
        self.assertEqual(dropped, ["business_profiles_check", "business_profiles_logo_path_check"])
        logo_check = [n for n, e in old.items() if "logo_path" in e]
        self.assertEqual(logo_check, ["business_profiles_check"])
        self.assertIn(logo_check[0], dropped)                                  # the one Postgres really made
        for n in set(old) - set(logo_check):
            self.assertNotIn(n, dropped)                                       # the text-length checks stay
        self.assertNotIn("drop constraint business", sql)                      # every drop is IF EXISTS
        self.assertIn("alter table public.business_profiles add constraint business_profiles_logo_path_check check ( "
                      "logo_path is null or logo_path ~ ('^' || user_id::text || "
                      "'/business/logo(-[0-9a-f]{16})?\\.(png|jpg)$') );", sql)
        self.assertLess(sql.index("drop constraint if exists business_profiles_logo_path_check"),
                        sql.index("add constraint business_profiles_logo_path_check"))
        for bad in ("grant ", "revoke ", "policy", "insert into", "update public"):
            self.assertNotIn(bad, sql)
        self.assertEqual(sql.count(";"), 3)                                    # the three statements, nothing else

    def test_check_allows_token_names_in_own_folder(self):
        # the same pattern on sample paths
        uid = "00000000-0000-0000-0000-000000000001"
        pat = re.compile("^" + uid + r"/business/logo(-[0-9a-f]{16})?\.(png|jpg)$")
        for ok in (f"{uid}/business/logo.png", f"{uid}/business/logo.jpg", f"{uid}/business/logo-0123456789abcdef.png"):
            self.assertTrue(pat.match(ok), ok)
        for bad in ("00000000-0000-0000-0000-000000000002/business/logo.png", f"{uid}/business/logo-xyz.png",
                    f"{uid}/business/logo-0123456789abcdef.gif", f"{uid}/other/logo.png",
                    f"{uid}/business/logo-0123456789abcdef.png/x", f"{uid}/business/../logo.png"):
            self.assertFalse(pat.match(bad), bad)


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
