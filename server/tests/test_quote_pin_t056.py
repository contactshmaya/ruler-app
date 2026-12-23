"""T-056: the price-screen code per account on the server (cloud/quote_pin.py). $0, memory repo and the same tests through
the Supabase adapters + the fake Supabase. Synthetic codes only."""
import hashlib
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.quote_pin import DEVICE, PBKDF2, wait_s  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402

PIN = "/api/v1/me/quote-pin"


class QuotePinApi(ApiCase):
    def setUp(self):
        self.make()

    def verify(self, pin, c=None):
        r = (c or self.a).post(f"{PIN}/verify", json={"pin": pin})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_set_once_then_check(self):
        self.assertEqual(self.a.get(PIN).json(), {"set": False, "ok": None, "wait_ms": 0, "code_id": None})
        self.assertEqual(self.verify("1234"), {"set": False, "ok": False, "wait_ms": 0, "code_id": None})     # nothing to check
        r = self.a.put(PIN, json={"pin": "1234"})
        self.assertEqual((r.status_code, r.json()["ok"]), (200, True))
        self.assertTrue(self.a.get(PIN).json()["set"])
        self.assertTrue(self.verify("1234")["ok"])
        self.assertFalse(self.verify("4321")["ok"])

    def test_a_second_set_without_the_old_code_changes_nothing(self):
        self.a.put(PIN, json={"pin": "1234"})
        self.assertEqual(self.a.put(PIN, json={"pin": "9999"}).json()["ok"], False)
        self.assertEqual(self.a.put(PIN, json={"pin": "9999", "current": "0000"}).json()["ok"], False)
        self.assertTrue(self.verify("1234")["ok"])
        self.assertEqual(self.a.put(PIN, json={"pin": "9999", "current": "1234"}).json()["ok"], True)
        self.assertFalse(self.verify("1234")["ok"])
        self.assertTrue(self.verify("9999")["ok"])

    def test_wrong_tries_wait_on_the_server(self):
        self.a.put(PIN, json={"pin": "1234"})
        for i in range(4):
            self.assertEqual({k: v for k, v in self.verify("0000").items() if k != "code_id"}, {"set": True, "ok": False, "wait_ms": 0}, i)
        self.assertEqual(self.verify("0000")["wait_ms"], wait_s(5) * 1000)                   # the 5th: 30 s
        blocked = self.verify("1234")                                                        # right, but not checked
        self.assertEqual((blocked["ok"], blocked["wait_ms"]), (False, 30_000))
        self.assertEqual(self.a.get(PIN).json()["wait_ms"], 30_000)
        self.clock.t += timedelta(seconds=31)
        self.assertEqual(self.verify("0000")["wait_ms"], 60_000)                             # the 6th: 1 min
        self.clock.t += timedelta(seconds=61)
        self.assertTrue(self.verify("1234")["ok"])                                           # right: count cleared
        self.assertEqual(self.verify("0000")["wait_ms"], 0)
        self.assertEqual(wait_s(40), 15 * 60)

    def test_a_device_code_moves_in_once_and_is_rehashed(self):
        salt = "5c0ffee0-1111-4222-8333-444455556666"
        h = hashlib.sha256(f"{salt}:2468".encode()).hexdigest()
        r = self.a.put(PIN, json={"device": {"salt": salt, "hash": h}})
        self.assertEqual({k: v for k, v in r.json().items() if k != "code_id"}, {"set": True, "ok": True, "wait_ms": 0})
        self.assertRegex(r.json()["code_id"], r"^[0-9a-f]{16}$")
        self.assertFalse(self.verify("1357")["ok"])
        self.assertTrue(self.verify("2468")["ok"])
        self.assertTrue(self.verify("2468")["ok"])                                           # still right after rehash
        # one exists now: another device's code never replaces it
        other = hashlib.sha256(f"{salt}:1111".encode()).hexdigest()
        self.assertEqual(self.a.put(PIN, json={"device": {"salt": salt, "hash": other}}).json()["ok"], False)
        self.assertFalse(self.verify("1111")["ok"])
        self.assertTrue(self.verify("2468")["ok"])

    @staticmethod
    def dev(pin, salt="5c0ffee0-1111-4222-8333-444455556666"):
        return {"salt": salt, "hash": hashlib.sha256(f"{salt}:{pin}".encode()).hexdigest()}

    def test_offline_first_code_arrives_later(self):                          # T-056 r2 (Vera QA 1)
        r = self.a.put(PIN, json={"device": self.dev("2468")}).json()
        self.assertEqual((r["set"], r["ok"]), (True, True))
        self.assertTrue(self.verify("2468")["ok"])

    def test_offline_change_applies_onto_the_code_it_was_made_from(self):    # T-056 r2
        base = self.a.put(PIN, json={"pin": "1234"}).json()["code_id"]
        self.assertEqual(self.a.get(PIN).json()["code_id"], base)
        r = self.a.put(PIN, json={"device": self.dev("9876"), "base": base}).json()
        self.assertEqual((r["ok"], r["set"]), (True, True))
        self.assertNotEqual(r["code_id"], base)
        self.assertFalse(self.verify("1234")["ok"])
        self.assertTrue(self.verify("9876")["ok"])

    def test_offline_change_onto_a_code_changed_elsewhere_loses(self):       # T-056 r2: the account's code wins
        base = self.a.put(PIN, json={"pin": "1234"}).json()["code_id"]
        self.assertTrue(self.a.put(PIN, json={"pin": "5555", "current": "1234"}).json()["ok"])   # another device
        r = self.a.put(PIN, json={"device": self.dev("9876"), "base": base}).json()
        self.assertEqual((r["ok"], r["set"]), (False, True))
        self.assertTrue(self.verify("5555")["ok"])
        self.assertFalse(self.verify("9876")["ok"])
        # an offline first code (no base) never replaces an existing one either
        self.assertFalse(self.a.put(PIN, json={"device": self.dev("4444")}).json()["ok"])

    def test_offline_change_after_forgot_elsewhere_is_stored(self):          # no code left: the device's goes in
        base = self.a.put(PIN, json={"pin": "1234"}).json()["code_id"]
        self.a.request("DELETE", PIN)
        self.assertTrue(self.a.put(PIN, json={"device": self.dev("9876"), "base": base}).json()["ok"])
        self.assertTrue(self.verify("9876")["ok"])

    def test_bad_bodies(self):
        for body in ({}, {"pin": "12345"}, {"pin": "12a4"}, {"pin": "1234", "device": {"salt": "abcdefgh", "hash": "0" * 64}},
                     {"device": {"salt": "abcdefgh", "hash": "XYZ"}}, {"pin": "1234", "base": "0" * 16},
                     {"device": {"salt": "abcdefgh", "hash": "0" * 64}, "base": "short"}):
            self.assertEqual(self.a.put(PIN, json=body).status_code, 422, body)
        self.assertEqual(self.a.post(f"{PIN}/verify", json={"pin": "1"}).status_code, 422)

    def test_forgot_removes_it(self):
        self.a.put(PIN, json={"pin": "1234"})
        self.assertEqual(self.a.request("DELETE", PIN).status_code, 204)
        self.assertFalse(self.a.get(PIN).json()["set"])
        self.assertTrue(self.a.put(PIN, json={"pin": "5678"}).json()["ok"])

    def test_one_account_never_reaches_another(self):
        self.a.put(PIN, json={"pin": "1234"})
        self.assertFalse(self.b.get(PIN).json()["set"])
        self.assertEqual(self.verify("1234", self.b)["ok"], False)
        self.assertTrue(self.b.put(PIN, json={"pin": "9999"}).json()["ok"])
        self.b.request("DELETE", PIN)
        self.assertTrue(self.verify("1234")["ok"])                                           # A's code untouched

    def test_account_delete_takes_it(self):
        self.a.put(PIN, json={"pin": "1234"})
        self.assertEqual(self.a.request("DELETE", "/api/v1/me").status_code, 204)
        self.assertFalse(self.a.get(PIN).json()["set"])


class QuotePinStore(unittest.TestCase):
    """The stored row: never the code itself; the device form turns into pbkdf2 at the first right check."""

    def test_row_holds_no_plain_code(self):
        from cloud.quote_pin import matches, new_hash
        p = new_hash("u", "1234")
        self.assertEqual(p.algo, PBKDF2)
        self.assertNotIn("1234", p.hash + p.salt)
        self.assertTrue(matches(p, "1234"))
        self.assertFalse(matches(p, "1235"))
        self.assertNotEqual(new_hash("u", "1234").hash, p.hash)                              # a new salt each time

    def test_device_form_matches_the_web_hash(self):
        from cloud.quote_pin import matches
        from cloud.repo import QuotePin
        salt = "11111111-2222-4333-8444-555555555555"
        p = QuotePin("u", DEVICE, salt, hashlib.sha256(f"{salt}:0042".encode()).hexdigest())
        self.assertTrue(matches(p, "0042"))
        self.assertFalse(matches(p, "0043"))


class QuotePinApiSupabase(QuotePinApi):
    SUPABASE = True

    def test_requests_are_filtered_by_user(self):
        self.a.put(PIN, json={"pin": "1234"})
        self.verify("0000")
        self.assertTrue(any(p.endswith("/quote_pins") and m == "PATCH" for m, p, _ in self.fake.requests))
        for method, path, params in self.fake.requests:
            if path.endswith("/quote_pins") and method != "POST":                    # an insert carries it in the row
                self.assertEqual(params.get("user_id"), f"eq.{self.A}", (method, params))


if __name__ == "__main__":
    unittest.main()
