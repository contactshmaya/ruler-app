"""T-034 ($0): the server's daily-limit texts (USER_DAILY, APP_DAILY) name the real reset time on the account's clock
(the profile's tz; Israel for every account in the Israel pilot, D-200) and its zone; without a known reset time the
text without a time; no fixed "00:00" left in either language.

Run from server/:  .venv/Scripts/python -m unittest tests.test_reset_texts_t034 -v
"""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.errors import LANGS, NO_TIME, REASONS, ApiError, _MESSAGES, clock_time  # noqa: E402
from cloud.spend import InMemorySpendGuard, Limits  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_cloud_api import ApiCase, CountingProvider  # noqa: E402

IL = ZoneInfo("Asia/Jerusalem")
NOW = datetime(2026, 12, 21, 15, 30, tzinfo=timezone.utc)
RESET = datetime(2026, 12, 22, 4, 30, tzinfo=timezone.utc)              # 06:30 in Israel (winter, GMT+2): not midnight


class TestResetTexts(unittest.TestCase):
    def test_clock_time(self):
        self.assertEqual(clock_time(RESET, IL), ("06:30", "GMT+2"))
        self.assertEqual(clock_time(RESET, ZoneInfo("America/New_York")), ("23:30", "GMT-5"))
        self.assertEqual(clock_time(RESET, ZoneInfo("Asia/Kolkata")), ("10:00", "GMT+5:30"))
        self.assertEqual(clock_time(RESET, timezone.utc), ("04:30", "GMT"))
        self.assertEqual(clock_time(RESET.astimezone(IL)), ("06:30", "GMT+2"))           # no tz: the moment's own zone
        self.assertEqual(clock_time(datetime(2026, 7, 1, 21, 0, tzinfo=timezone.utc), IL), ("00:00", "GMT+3"))   # summer

    def test_user_daily_non_midnight_he_en(self):
        e = ApiError("USER_DAILY", RESET, limit=5)
        en = e.body("en", NOW, IL)
        self.assertEqual(en["message"], "You've used your 5 automatic maps for today. They reset at 06:30 GMT+2 "
                                        "(in 13 h 0 min). You can still mark fronts by hand, recolour and quote.")
        self.assertEqual(en["resets_at"], RESET.isoformat())
        self.assertEqual(en["params"], {"limit": 5})                    # the app makes its own text from resets_at
        he = e.body("he", NOW, IL)["message"]
        self.assertIn("ב-06:30 GMT+2", he)
        self.assertIn("בעוד 13 שע' 0 דק'", he)
        # no account clock given: the moment's own zone (here UTC), still a real time with its zone, never 00:00
        self.assertIn("ב-04:30 GMT ", e.body("he", NOW)["message"])
        # on another account clock the same moment reads differently (the zone is always named)
        self.assertIn("23:30 GMT-5", e.body("en", NOW, ZoneInfo("America/New_York"))["message"])

    def test_app_daily_non_midnight_he_en(self):
        e = ApiError("APP_DAILY", datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc))   # the app's day on UTC
        self.assertEqual(e.body("en", NOW, IL)["message"], "Automatic maps are paused for everyone until 02:00 GMT+2 "
                         "(daily pilot limit reached). Marking by hand, recolour and quote still work.")
        self.assertIn("עד 02:00 GMT+2", e.body("he", NOW, IL)["message"])
        self.assertIn("until 02:00 GMT+2", e.body("en", None, IL)["message"])         # no "now" needed for this one

    def test_no_reset_known_uses_the_text_without_a_time(self):
        for reason in NO_TIME:
            for lang in LANGS:
                m = ApiError(reason, None, limit=5).body(lang, NOW, IL)["message"]
                self.assertEqual(m, _MESSAGES[lang][NO_TIME[reason]])
                self.assertNotRegex(m, r"00:00|\{")
        # USER_DAILY without "now" can't say "in h min": also the text without a time
        self.assertEqual(ApiError("USER_DAILY", RESET, limit=5).body("en")["message"], _MESSAGES["en"]["USER_DAILY_short"])

    def test_no_fixed_midnight_left_and_every_placeholder_filled(self):
        for lang in LANGS:
            self.assertEqual(set(_MESSAGES[lang]), set(REASONS) | set(NO_TIME.values()), lang)
            for k, t in _MESSAGES[lang].items():
                self.assertNotIn("00:00", t, (lang, k))
            for reason in NO_TIME:
                want = ["time", "zone"] if reason == "APP_DAILY" else ["hours", "limit", "minutes", "time", "zone"]
                self.assertEqual(sorted(re.findall(r"\{(\w+)\}", _MESSAGES[lang][reason])), want, (lang, reason))
                self.assertEqual(re.findall(r"\{(\w+)\}", _MESSAGES[lang][NO_TIME[reason]]), [], (lang, reason))
                m = ApiError(reason, RESET, limit=5).body(lang, NOW, IL)["message"]
                self.assertNotIn("{", m)
                self.assertIn("06:30 GMT+2", m)


class TestResetTextsApi(ApiCase):
    """Through the API: the refusal's message is told on the caller's profile clock (default Israel, D-200)."""

    def test_app_daily_on_the_profile_clock(self):
        # the app's day ends at 00:00 UTC; the profile (default +02:00, Israel winter) reads it as 02:00
        utc_guard = InMemorySpendGuard(Limits(False, 20, 2.0, 3.0), timezone.utc)
        self.make(provider=CountingProvider(cost=1.0), spend=utc_guard, caps=(20, 2.0, 3.0), est=1.0)
        ph = self.photo()
        for _ in range(2):
            self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)
            self.drain()   # T-102: one open map per photo, so each map waits for the last
        # $2.00 spent today
        r = self.auto_map(ph["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["resets_at"]),
                         (429, "APP_DAILY", "2026-12-14T00:00:00+00:00"))
        self.assertIn("until 02:00 GMT+2 ", r.json()["message"])
        self.assertNotIn("00:00", r.json()["message"])
        he = self.auto_map(ph["photo_id"], c=Client(self.app, {"Authorization": f"Bearer fake:{self.A}",
                                                                "Accept-Language": "he"})).json()
        self.assertIn("עד 02:00 GMT+2 ", he["message"])
        # an account on another clock (only the engine API can set it; the app never does, D-200)
        self.assertEqual(self.a.put("/api/v1/me", json={"tz": "America/New_York"}).status_code, 200)
        r = self.auto_map(ph["photo_id"])
        self.assertIn("until 19:00 GMT-5 ", r.json()["message"])

    def test_user_daily_on_the_profile_clock(self):
        self.make(caps=(1, 10.0, 200.0), est=0.5)
        ph = self.photo()
        self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)
        r = self.auto_map(self.photo()["photo_id"])                            # a new job: the hard stop
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))
        self.assertIn("They reset at 00:00 GMT+2 (in 12 h 0 min)", r.json()["message"])   # midnight here, told as such
        self.assertEqual(r.json()["resets_at"], "2026-12-14T00:00:00+02:00")


if __name__ == "__main__":
    unittest.main()
