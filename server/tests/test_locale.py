"""T-018: the account's country → locale (cloud/locale.py) on the shared cases (web/src/core/locale.test.ts runs the
same ones), the profile's country through GET / PUT /me (also through the Supabase adapters), and the elevation PDFs:
date and paper follow the country (request, else stored, else the language's home), never the app language. $0,
synthetic kitchen only."""
import json
import os
import re
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reportlab.lib.pagesizes import A4, landscape, letter  # noqa: E402

from cloud import api as API  # noqa: E402
from cloud.dates import format_day  # noqa: E402
from cloud.locale import (COUNTRIES, DEFAULT_COUNTRY, country_of_lang, is_country, locale_for, pdf_pagesize,  # noqa: E402
                          resolve_country)
from tests.test_cloud_api import ApiCase  # noqa: E402
from tests.test_elevation_pdf import FONT, kitchen_map, pdf_strings  # noqa: E402

CASES = json.loads((Path(__file__).resolve().parents[2] / "schema" / "rules.cases.json").read_text(encoding="utf-8"))["locale"]


class TestSharedLocale(unittest.TestCase):
    def test_derive(self):
        self.assertEqual(COUNTRIES, ("US", "IL"))                 # US first (D-157)
        self.assertEqual(DEFAULT_COUNTRY, "US")
        for c in CASES["derive"]:
            loc = locale_for(c["country"])
            self.assertEqual([loc[k] for k in ("country", "currency", "paper", "units", "tax_kind", "tax_rate_pct")],
                             [c[k] for k in ("country", "currency", "paper", "units", "tax_kind", "tax_rate_pct")])
        self.assertFalse(is_country("GB"))
        self.assertFalse(is_country(None))

    def test_dates_by_country_not_language(self):
        for c in CASES["dates"]:
            self.assertEqual(format_day(date.fromisoformat(c["iso"]), c["country"]), c["day"], c)

    def test_language_alone(self):
        for c in CASES["lang_fallback"]:
            self.assertEqual(country_of_lang(c["lang"]), c["country"], c)
        self.assertEqual(country_of_lang(None), "US")

    def test_resolve_and_paper(self):
        self.assertEqual(resolve_country("IL", "US", "en"), "IL")        # the request's (display only)
        self.assertEqual(resolve_country(None, "US", "he"), "US")        # else the stored one: a US account in Hebrew
        self.assertEqual(resolve_country(None, None, "he"), "IL")        # else the language's home
        self.assertEqual(resolve_country("XX", None, "en"), "US")
        self.assertEqual(pdf_pagesize("US"), landscape(letter))
        self.assertEqual(pdf_pagesize("IL"), landscape(A4))


def media_box(pdf: bytes) -> tuple[float, float]:
    m = re.search(rb"/MediaBox \[ *0 +0 +([\d.]+) +([\d.]+) *\]", pdf)
    return (round(float(m.group(1)), 1), round(float(m.group(2)), 1))


def page(size) -> tuple[float, float]:
    """A page size as the PDF writes it (4 decimals) → 0.1 pt."""
    return (round(size[0], 1), round(size[1], 1))


class TestMeCountry(ApiCase):
    def test_country_missing_until_chosen_then_kept(self):
        self.make()
        self.assertIsNone(self.a.get("/api/v1/me").json()["country"])        # first sign-in: the app asks
        r = self.a.put("/api/v1/me", json={"country": "US"})
        self.assertEqual((r.status_code, r.json()["country"]), (200, "US"))
        self.assertEqual(self.a.get("/api/v1/me").json()["country"], "US")
        self.assertIsNone(self.b.get("/api/v1/me").json()["country"])        # B's own profile, untouched
        r = self.a.put("/api/v1/me", json={"lang": "he"})                    # the language is separate
        self.assertEqual((r.json()["lang"], r.json()["country"]), ("he", "US"))
        self.assertEqual(self.a.put("/api/v1/me", json={"country": "IL"}).json()["country"], "IL")

    def test_unknown_country_refused(self):
        self.make()
        for bad in ("GB", "us", "", 5):
            r = self.a.put("/api/v1/me", json={"country": bad})
            self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"), bad)
        self.assertIsNone(self.a.get("/api/v1/me").json()["country"])


class TestMeCountrySupabase(TestMeCountry):
    SUPABASE = True


class TestPdfLocale(ApiCase):
    """Clock: 2026-12-13 10:00 UTC, user time zone +02:00 → 13 December 2026."""

    def setUp(self):
        self.make(elevation_font_path=FONT, elevation_mm_enabled=True)
        ph = self.photo()
        m, _, _ = kitchen_map()
        self.assertEqual(self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m}).status_code, 200)
        self.url = f"/api/v1/photos/{ph['photo_id']}/elevation"

    def pdf(self, body, path="/pdf"):
        r = self.a.post(self.url + path, json=body)
        self.assertEqual(r.status_code, 200, r.content)
        return r.content

    def date_line(self, pdf):
        return [t for t in pdf_strings(pdf) if t.startswith("Date:")]

    def test_stored_country_sets_date_and_paper(self):
        self.a.put("/api/v1/me", json={"country": "IL"})
        pdf = self.pdf({"lang": "en"})                                       # an Israeli account in English
        self.assertTrue(any("13.12.2026" in t for t in self.date_line(pdf)), self.date_line(pdf))
        self.assertEqual(media_box(pdf), page(landscape(A4)))
        self.a.put("/api/v1/me", json={"country": "US"})
        pdf = self.pdf({"lang": "en"})
        self.assertTrue(any("12/13/2026" in t for t in self.date_line(pdf)), self.date_line(pdf))
        self.assertEqual(media_box(pdf), page(landscape(letter)))

    def test_request_country_wins_for_display(self):
        self.a.put("/api/v1/me", json={"country": "US"})
        pdf = self.pdf({"lang": "en", "country": "IL"})
        self.assertTrue(any("13.12.2026" in t for t in self.date_line(pdf)))
        self.assertEqual(media_box(pdf), page(landscape(A4)))
        mm = self.pdf({"lang": "en", "country": "IL", "final_quote_signed": True,
                       "scale": {"front_id": "F1", "width_mm": 600}}, "/pdf-mm")
        self.assertEqual(media_box(mm), page(landscape(A4)))
        r = self.a.post(self.url + "/pdf", json={"lang": "en", "country": "GB"})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"))

    def test_no_country_stored_uses_the_language_home(self):
        self.assertTrue(any("12/13/2026" in t for t in self.date_line(self.pdf({"lang": "en"}))))   # as before T-018

    def test_us_account_in_hebrew_gets_us_date_and_letter(self):
        """Hebrew text is drawn with an embedded font (not readable here): check what the route hands the PDF."""
        self.a.put("/api/v1/me", json={"country": "US", "lang": "he"})
        seen = {}
        real = API.build_pdf

        def spy(*a, **kw):
            seen.update(lang=a[3], date_text=kw["date_text"], pagesize=kw["pagesize"])
            return real(*a, **kw)
        with mock.patch.object(API, "build_pdf", spy):
            self.pdf({"lang": "he"})
        self.assertEqual(seen, {"lang": "he", "date_text": "12/13/2026", "pagesize": landscape(letter)})
        self.a.put("/api/v1/me", json={"country": "IL"})
        with mock.patch.object(API, "build_pdf", spy):
            self.pdf({"lang": "he"})
        self.assertEqual(seen, {"lang": "he", "date_text": "13.12.2026", "pagesize": landscape(A4)})


if __name__ == "__main__":
    unittest.main()
