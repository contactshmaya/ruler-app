"""T-119: the demo code lock that holds live.

Live (T-109 probe on 2be5067) fresh connections never locked and fake X-Forwarded-For values got past a lock. Now:
- a GLOBAL cap: GLOBAL_MAX_FAILS wrong codes within GLOBAL_WINDOW_S from anyone pause every code check (right codes
  too) for GLOBAL_PAUSE_S → 429 SIM_CODE_PAUSED, logged once per trip; no address, no header can dodge it;
- a per-visitor lock only with SIM_LOCK_KEY=x-real-ip (off by default until a live read shows Railway's edge
  overwrites X-Real-IP): exactly one header with one address, else no key (the global cap still counts the try).

Synthetic addresses, fake code. $0. Run from server/:  .venv/Scripts/python -m unittest tests.test_sim_lock_t119 -v
"""
import hmac
import re
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cloud import sim as SIM  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.errors import STATUS, message  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_sim_t073 import SimCase, fake_code  # noqa: E402

PROXY = ("10.20.30.40", 41000)          # the hosting proxy's address, the same for every visitor
ALICE, MALLORY = "81.2.69.160", "88.198.12.34"


class Base(SimCase):
    LOCK_KEY = "off"

    def setUp(self):
        self.code = fake_code()
        self.make(sim_demo_code=self.code, sim_daily_usd=10.0, sim_lock_key=self.LOCK_KEY)
        self.t = 1000.0
        self.sim.gate._now = lambda: self.t

    def req(self, code="__same__", headers=None, raw=None):
        """One request through the proxy. `raw` = extra header lines as (name, value) pairs, repeats allowed."""
        h = {"Accept-Language": "en", "X-Sim-Visitor": str(uuid.uuid4())}
        h["X-Sim-Code"] = self.code if code == "__same__" else code
        h.update(headers or {})
        c = Client(self.app, h, client=PROXY)
        if raw:
            orig = c.request

            def request(method, path, **kw):        # add repeated header lines to the ASGI scope
                app = c.app

                async def wrapped(scope, receive, send):
                    scope = {**scope, "headers": list(scope["headers"]) + [(k.lower().encode(), v.encode()) for k, v in raw]}
                    await app(scope, receive, send)
                c.app = wrapped
                try:
                    return orig(method, path, **kw)
                finally:
                    c.app = app
            c.request = request
        return c.get("/api/v1/sim/demo")

    def wrong(self, n, **kw):
        for _ in range(n):
            r = self.req(code="wrong-code-x", **kw)
            self.assertEqual(r.status_code, 403, r.content)


class GlobalCapTest(Base):
    def test_numbers(self):
        self.assertEqual((SIM.GLOBAL_MAX_FAILS, SIM.GLOBAL_WINDOW_S, SIM.GLOBAL_PAUSE_S), (30, 600.0, 600.0))
        self.assertEqual(STATUS["SIM_CODE_PAUSED"], 429)
        self.assertEqual(Settings.from_env({"RULER_ENV": "test"}).sim_lock_key, "off")

    def test_fresh_connections_from_everywhere_trip_the_cap_and_right_codes_wait_too(self):
        for i in range(SIM.GLOBAL_MAX_FAILS):        # every try a new client, a new fake address in every header
            r = self.req(code="wrong-code-x", headers={"X-Forwarded-For": f"1.2.3.{i}", "X-Real-IP": f"5.6.7.{i}"})
            self.assertEqual(r.status_code, 403)
        r = self.req()
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "SIM_CODE_PAUSED"))
        self.assertEqual(r.json()["message"], message("SIM_CODE_PAUSED", "en"))
        for h in ({"X-Forwarded-For": ALICE}, {"X-Real-IP": ALICE}, {"Forwarded": f"for={ALICE}"}, {}):
            self.assertEqual(self.req(headers=h).json()["reason"], "SIM_CODE_PAUSED", h)

    def test_the_pause_ends_after_its_time_and_the_window_slides(self):
        self.wrong(SIM.GLOBAL_MAX_FAILS)
        self.t += SIM.GLOBAL_PAUSE_S - 1
        self.assertEqual(self.req().json()["reason"], "SIM_CODE_PAUSED")
        self.t += 1
        self.assertEqual(self.req().status_code, 200)
        # wrong codes spread wider than the window never add up
        for _ in range(SIM.GLOBAL_MAX_FAILS * 2):
            self.wrong(1)
            self.t += SIM.GLOBAL_WINDOW_S / (SIM.GLOBAL_MAX_FAILS - 2)
        self.assertEqual(self.req().status_code, 200)

    def test_real_visitors_mistyping_do_not_trip_it(self):
        for _ in range(SIM.GLOBAL_MAX_FAILS // 3 - 1):  # 9 visitors, each 2 typos then the right code: 18 wrong
            self.wrong(2)
            self.assertEqual(self.req().status_code, 200)
        self.wrong(SIM.GLOBAL_MAX_FAILS - 18 - 1)      # 29 in the window: still open
        self.assertEqual(self.req().status_code, 200)

    def test_each_trip_is_logged_once_without_address_or_code(self):
        with self.assertLogs("ruler.engine.sim", level="WARNING") as logs:
            self.wrong(SIM.GLOBAL_MAX_FAILS, headers={"X-Real-IP": ALICE})
            for _ in range(5):
                self.req(code="wrong-code-x")
        trips = [x for x in logs.output if "SIM_CODE_GLOBAL_CAP" in x]
        self.assertEqual(len(trips), 1, logs.output)
        for x in logs.output:
            self.assertNotIn(ALICE, x)
            self.assertNotIn(self.code, x)
            self.assertNotIn("wrong-code-x", x)

    def test_with_the_switch_off_x_real_ip_is_ignored(self):
        self.wrong(SIM.MAX_CODE_FAILS, headers={"X-Real-IP": MALLORY})
        self.assertEqual(self.req(headers={"X-Real-IP": MALLORY}).status_code, 200)   # no per-visitor lock


class BypassClosedTest(SimCase):
    """Vera (T-119): the live bypass itself, with no new setting names, so it also runs on 2be5067's server code."""

    def test_35_wrong_codes_each_with_another_forwarded_for_end_paused(self):
        last = None
        for i in range(35):                         # a fresh connection each time, a different X-Forwarded-For, no X-Real-IP
            c = Client(self.app, {"Accept-Language": "en", "X-Sim-Visitor": str(uuid.uuid4()), "X-Sim-Code": "wrong-code-x",
                                  "X-Forwarded-For": f"81.2.{i}.{i + 1}"}, client=PROXY)
            last = c.get("/api/v1/sim/demo")
        self.assertEqual((last.status_code, last.json()["reason"]), (429, "SIM_CODE_PAUSED"), last.content)


class RealIpKeyTest(Base):
    LOCK_KEY = "x-real-ip"

    def test_one_visitor_locks_alone(self):
        self.wrong(SIM.MAX_CODE_FAILS, headers={"X-Real-IP": MALLORY})
        r = self.req(headers={"X-Real-IP": MALLORY})
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "SIM_CODE_LOCKED"))
        self.assertEqual(self.req(headers={"X-Real-IP": ALICE}).status_code, 200)

    def test_spoofed_rotating_x_real_ip_still_meets_the_global_cap(self):
        # if the edge did NOT overwrite the header, a visitor could rotate it: the global cap still stops guessing
        for i in range(SIM.GLOBAL_MAX_FAILS):
            self.assertEqual(self.req(code="wrong-code-x", headers={"X-Real-IP": f"81.2.69.{i}"}).status_code, 403)
        self.assertEqual(self.req(headers={"X-Real-IP": "81.2.70.1"}).json()["reason"], "SIM_CODE_PAUSED")

    def test_doubled_header_gives_no_key(self):
        # two X-Real-IP lines (one visitor-sent, one edge-set, order unknown): trust neither
        self.wrong(SIM.MAX_CODE_FAILS, raw=[("X-Real-IP", MALLORY), ("X-Real-IP", "1.1.1.1")])
        self.assertEqual(self.req(raw=[("X-Real-IP", MALLORY), ("X-Real-IP", "1.1.1.1")]).status_code, 200)
        self.assertEqual(self.req(headers={"X-Real-IP": MALLORY}).status_code, 200)   # those tries keyed no one

    def test_missing_or_junk_header_falls_back_to_the_global_cap_only(self):
        for h in ({}, {"X-Real-IP": ""}, {"X-Real-IP": f"{MALLORY}, 1.1.1.1"}, {"X-Real-IP": f"{MALLORY}:443"},
                  {"X-Real-IP": "garbage"}):
            self.wrong(2, headers=h)
            self.assertEqual(self.req(headers=h).status_code, 200, h)
        self.wrong(SIM.GLOBAL_MAX_FAILS - 10)
        self.assertEqual(self.req().json()["reason"], "SIM_CODE_PAUSED")

    def test_ipv6_locks_per_slash_64(self):
        self.wrong(SIM.MAX_CODE_FAILS, headers={"X-Real-IP": "2a01:4f8:1:2::1"})
        self.assertEqual(self.req(headers={"X-Real-IP": "2a01:4f8:1:2:ffff::9"}).json()["reason"], "SIM_CODE_LOCKED")
        self.assertEqual(self.req(headers={"X-Real-IP": "2a01:4f8:1:3::1"}).status_code, 200)


class PassTest(Base):
    """T-119 r2: a visitor who passed the code keeps going through a pause (leads included); passes cannot be made up."""

    def setUp(self):
        super().setUp()
        self.wall = 1_800_000_000.0
        self.sim.gate._wall = lambda: self.wall

    def visitor_client(self, code=None, sim_pass=None, maker_visitor=None):
        h = {"Accept-Language": "en", "X-Sim-Visitor": maker_visitor or str(uuid.uuid4())}
        if code is not None:
            h["X-Sim-Code"] = code
        if sim_pass is not None:
            h["X-Sim-Pass"] = sim_pass
        return Client(self.app, h, client=PROXY)

    def get_pass(self, maker="demo"):
        r = self.visitor_client(self.code).get(f"/api/v1/sim/{maker}")
        self.assertEqual(r.status_code, 200, r.content)
        p = r.json()["sim_pass"]
        self.assertTrue(p.startswith(f"{maker}."), p)
        self.assertNotIn(self.code, p)
        return p

    def pause(self):
        self.wrong(SIM.GLOBAL_MAX_FAILS)
        self.assertEqual(self.req().json()["reason"], "SIM_CODE_PAUSED")

    def lead(self, c):
        body = {"request_id": str(uuid.uuid4()), "first_name": "Synthname", "contact": "synthetic@example.test",
                "region": "centre", "privacy_consent": True, "photo_ids": [], "model_code": "Q205",
                "colour_code": "P236", "lang": "he"}
        return c.post("/api/v1/sim/demo/leads", json=body)

    def test_a_pass_keeps_working_through_a_pause_leads_included(self):
        p = self.get_pass()
        self.pause()
        c = self.visitor_client(sim_pass=p)
        r = c.get("/api/v1/sim/demo")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["sim_pass"])              # a pass never makes a new pass
        self.assertEqual(self.lead(c).status_code, 201)
        self.assertEqual(self.visitor_client(code=self.code, sim_pass=p).get("/api/v1/sim/demo").status_code, 200)

    def test_expired_forged_other_maker_and_old_code_passes_fail(self):
        p = self.get_pass()
        other = self.get_pass("formex")
        maker, exp, sig = p.split(".")
        later = int(exp) + 10
        bad = {
            "expired": None,
            "forged signature": f"{maker}.{exp}.{'0' * 32}",
            "moved expiry": f"{maker}.{later}.{sig}",
            "other maker": other,
            "other maker name, same signature": f"formex.{exp}.{sig}",
            "junk": "x", "empty": "", "too long": "a" * 300, "four parts": p + ".x",
        }
        self.pause()
        for name, value in bad.items():
            if name == "expired":
                self.wall += SIM.PASS_S
                value = p
            r = self.visitor_client(sim_pass=value).get("/api/v1/sim/demo")
            self.assertEqual(r.json()["reason"], "SIM_CODE_PAUSED", name)     # ignored: the code check runs (paused)
            if name == "expired":
                self.wall -= SIM.PASS_S
        # a pass made under another code (the code was changed) is void
        self.sim.gate.__init__(fake_code(), lambda: self.t, lambda: self.wall)
        self.assertEqual(self.visitor_client(sim_pass=p).get("/api/v1/sim/demo").json()["reason"], "SIM_CODE")

    def test_a_pass_never_skips_the_first_code_check(self):
        for code in (None, "wrong-code-x", ""):
            r = self.visitor_client(code=code).get("/api/v1/sim/demo")
            self.assertEqual(r.status_code, 403, code)
            self.assertNotIn("sim_pass", r.json())
        self.assertEqual(self.visitor_client(sim_pass="demo.1800007200." + "a" * 32).get("/api/v1/sim/demo").status_code, 403)

    def test_the_pass_is_issued_for_two_hours_only(self):
        p = self.get_pass()
        self.assertEqual(int(p.split(".")[1]), int(self.wall) + SIM.PASS_S)
        self.wall += SIM.PASS_S - 1
        self.assertEqual(self.visitor_client(sim_pass=p).get("/api/v1/sim/demo").status_code, 200)
        self.wall += 1
        self.assertEqual(self.visitor_client(sim_pass=p).get("/api/v1/sim/demo").status_code, 403)


class CorsPreflightTest(Base):
    """Vera (T-119 r2): live, the browser's pre-check refused X-Sim-Pass (400 "Disallowed CORS headers") right after the
    right code. Every header the web simulator client sends must pass the pre-check."""
    WEB = "https://app.example.test"

    def setUp(self):
        self.code = fake_code()
        self.make(sim_demo_code=self.code, sim_daily_usd=10.0, cors_origins=(self.WEB,))

    def preflight(self, headers):
        return Client(self.app).request("OPTIONS", "/api/v1/sim/demo", headers={
            "Origin": self.WEB, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": headers})

    def test_the_pass_header_passes_the_pre_check(self):
        r = self.preflight("x-sim-pass")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("x-sim-pass", r.headers.get("access-control-allow-headers", "").lower())

    def test_every_header_the_web_sim_client_sends_passes(self):
        src = (Path(__file__).resolve().parents[2] / "web" / "src" / "core" / "sim.ts").read_text(encoding="utf-8")
        sent = set(re.findall(r"'((?:X-[A-Za-z-]+)|Accept-Language|Content-Type)'", src))
        self.assertTrue({"X-Sim-Code", "X-Sim-Visitor", "X-Sim-Pass"} <= sent, sent)
        r = self.preflight(", ".join(sorted(h.lower() for h in sent)))
        self.assertEqual(r.status_code, 200, (sent, r.content))

    def test_an_unknown_header_is_still_refused(self):
        self.assertEqual(self.preflight("x-sim-pass, x-not-allowed").status_code, 400)


class PassKeyTest(unittest.TestCase):
    """T-119 r3: the pass key = HMAC(K, "sim-pass-v1" + code); K from SUPABASE_SECRET_KEY (through HMAC with a label)
    or 32 random bytes per boot. Fake secrets only."""
    CODE, SECRET, OTHER = "t-passkeycode1", "sb_secret_TEST_ONLY_passkey-1", "sb_secret_TEST_ONLY_passkey-2"

    def gate(self, secret=None, code=None):
        return SIM.CodeGate(code or self.CODE, wall=lambda: 1_800_000_000.0, server_secret=secret)

    def test_a_pass_made_under_one_k_fails_under_another(self):
        p = self.gate(self.SECRET).issue_pass("demo")
        self.assertTrue(self.gate(self.SECRET).pass_ok(p, "demo"))          # same K (a restart with the secret key)
        self.assertFalse(self.gate(self.OTHER).pass_ok(p, "demo"))
        self.assertFalse(self.gate(None).pass_ok(p, "demo"))
        self.assertFalse(self.gate(self.SECRET, code="t-othercode22").pass_ok(p, "demo"))   # a new code voids it

    def test_without_the_secret_key_passes_end_on_restart(self):
        g = self.gate(None)
        p = g.issue_pass("demo")
        self.assertTrue(g.pass_ok(p, "demo"))
        self.assertFalse(self.gate(None).pass_ok(p, "demo"))                # a new process: a new random K

    def test_the_secret_key_is_never_used_raw(self):
        raw = hmac.new(self.SECRET.encode(), b"sim-pass-v1" + self.CODE.encode(), "sha256").digest()
        self.assertNotEqual(self.gate(self.SECRET)._pass_key, raw)

    def test_production_cannot_start_without_the_secret_key(self):
        env = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
               "DATA_MODE": "supabase", "SPEND_MODE": "supabase", "STORAGE_MODE": "supabase", "APP_TZ": "UTC",
               "DEFAULT_USER_TZ": "UTC", "CORS_ORIGINS": "https://app.example.test", "SIM_DEMO_CODE": self.CODE}
        with self.assertRaises(ConfigError) as e:
            Settings.from_env(env, startup=True)
        self.assertIn("SUPABASE_SECRET_KEY", str(e.exception))


class PassKeyNeverShownTest(Base):
    def setUp(self):
        self.code = fake_code()
        self.secret = "sb_secret_TEST_ONLY_" + uuid.uuid4().hex
        self.make(sim_demo_code=self.code, sim_daily_usd=10.0, supabase_secret_key=self.secret)
        self.t = 1000.0
        self.sim.gate._now = lambda: self.t

    def test_the_derived_key_never_appears_in_logs_or_answers(self):
        key = self.sim.gate._pass_key
        k = hmac.new(self.secret.encode(), b"ruler-sim-pass-k-v1", "sha256").digest()
        needles = [x.hex() for x in (key, k)] + [self.secret, self.code]
        bodies = []
        with self.assertLogs("ruler.engine", level="DEBUG") as logs:
            r = self.req()
            p = r.json()["sim_pass"]
            bodies.append(r.content.decode())
            h = {"Accept-Language": "en", "X-Sim-Visitor": str(uuid.uuid4()), "X-Sim-Pass": p}
            bodies.append(Client(self.app, h, client=PROXY).get("/api/v1/sim/demo").content.decode())
            self.wrong(SIM.GLOBAL_MAX_FAILS)
            bodies.append(self.req().content.decode())
        text = "\n".join(bodies + logs.output + [repr(self.app.state.sim.s)])
        for n in needles:
            self.assertNotIn(n, text)
        self.assertNotIn(key.hex()[:32], text.replace(p, ""))


class LockKeyTest(unittest.TestCase):
    def test_keys(self):
        k = SIM.lock_key
        self.assertIsNone(k("off", [ALICE]))
        self.assertEqual(k("x-real-ip", [ALICE]), f"ip4:{ALICE}")
        self.assertEqual(k("x-real-ip", [f" {ALICE} "]), f"ip4:{ALICE}")
        self.assertEqual(k("x-real-ip", [f"::ffff:{ALICE}"]), f"ip4:{ALICE}")
        self.assertEqual(k("x-real-ip", ["2a01:4f8:1:2::1"]), "ip6:2a01:4f8:1:2::/64")
        for bad in ([], [ALICE, ALICE], [f"{ALICE},{MALLORY}"], [f"{ALICE}:80"], ["x"], [""]):
            self.assertIsNone(k("x-real-ip", bad), bad)

    def test_setting(self):
        self.assertEqual(Settings.from_env({"RULER_ENV": "test", "SIM_LOCK_KEY": "x-real-ip"}).sim_lock_key, "x-real-ip")


if __name__ == "__main__":
    unittest.main()
