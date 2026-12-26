"""T-109: the sim wrong-code lock-out is per real client, not one lock for everyone behind the hosting proxy.

Behind Railway every request reaches uvicorn from the proxy's own (non-public) address, so a lock keyed on
`request.client.host` was one lock for all visitors; with FORWARDED_ALLOW_IPS="*" uvicorn puts the visitor-chosen
leftmost X-Forwarded-For entry there instead. The lock now keys on the rightmost public hop of the raw header, which
Railway's edge appends: a value the visitor sends sits left of it. The Dockerfile keeps the non-secret settings
(FORWARDED_ALLOW_IPS at uvicorn's safe default, SIM_LEADS=supabase) in the repo.

Addresses are synthetic. $0. Run from server/:  .venv/Scripts/python -m unittest tests.test_sim_lockout_t109 -v
"""
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cloud import sim as SIM  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_sim_t073 import SimCase  # noqa: E402
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware  # noqa: E402

PROXY = ("10.20.30.40", 41000)          # the hosting proxy's private address, the same for every visitor
ALICE, MALLORY = "81.2.69.160", "88.198.12.34"


class LockPerClientTest(SimCase):
    def via_proxy(self, xff, code="__same__", peer=PROXY, extra=None, app=None):
        h = {"Accept-Language": "en", "X-Sim-Visitor": str(uuid.uuid4())}
        h["X-Sim-Code"] = self.code if code == "__same__" else code
        if xff is not None:
            h["X-Forwarded-For"] = xff
        h.update(extra or {})
        return Client(app or self.app, h, client=peer)

    def lock_out(self, client):
        for _ in range(SIM.MAX_CODE_FAILS):
            self.assertEqual(client.get("/api/v1/sim/demo").status_code, 403)
        r = client.get("/api/v1/sim/demo")
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "SIM_CODE_LOCKED"))

    def test_one_visitor_locked_out_does_not_lock_another_behind_the_same_proxy(self):
        self.lock_out(self.via_proxy(MALLORY, code="wrong-code-1"))
        r = self.via_proxy(ALICE).get("/api/v1/sim/demo")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_spoofed_header_does_not_reset_the_attackers_own_lock(self):
        self.lock_out(self.via_proxy(MALLORY, code="wrong-code-1"))
        for fake in ("1.1.1.1", ALICE, "1.1.1.1, 9.9.9.9", "garbage", "10.0.0.1", "127.0.0.1"):
            # the visitor sends X-Forwarded-For: <fake>; the proxy appends the address it saw
            r = self.via_proxy(f"{fake}, {MALLORY}").get("/api/v1/sim/demo")
            self.assertEqual(r.json()["reason"], "SIM_CODE_LOCKED", fake)
        for extra in ({"X-Real-IP": "1.1.1.1"}, {"Forwarded": "for=1.1.1.1"}):
            r = self.via_proxy(MALLORY, extra=extra).get("/api/v1/sim/demo")
            self.assertEqual(r.json()["reason"], "SIM_CODE_LOCKED", extra)

    def test_inner_proxy_hops_are_skipped(self):
        self.lock_out(self.via_proxy(f"{MALLORY}, 100.64.1.2", code="wrong-code-1"))
        r = self.via_proxy(f"{MALLORY}, 10.9.8.7, 100.64.3.4").get("/api/v1/sim/demo")
        self.assertEqual(r.json()["reason"], "SIM_CODE_LOCKED")
        self.assertEqual(self.via_proxy(f"{ALICE}, 100.64.1.2").get("/api/v1/sim/demo").status_code, 200)

    def test_rotating_fake_headers_do_not_dodge_the_lock_when_uvicorn_trusts_every_proxy(self):
        # FORWARDED_ALLOW_IPS="*" (set in Railway on 2026-12-24): uvicorn replaces the peer with the leftmost entry
        app = ProxyHeadersMiddleware(self.app, trusted_hosts="*")
        self.lock_out(self.via_proxy(f"1.1.1.1, {MALLORY}", code="wrong-code-1", app=app))
        for fake in ("9.9.9.9", ALICE, "8.8.4.4, 1.0.0.1"):
            r = self.via_proxy(f"{fake}, {MALLORY}", app=app).get("/api/v1/sim/demo")
            self.assertEqual(r.json()["reason"], "SIM_CODE_LOCKED", fake)
        self.assertEqual(self.via_proxy(f"1.1.1.1, {ALICE}", app=app).get("/api/v1/sim/demo").status_code, 200)

    def test_ipv6_visitors_lock_per_slash_64(self):
        self.lock_out(self.via_proxy("2a01:4f8:1:2::1", code="wrong-code-1"))
        r = self.via_proxy("2a01:4f8:1:2:ffff::9").get("/api/v1/sim/demo")      # same /64: same visitor
        self.assertEqual(r.json()["reason"], "SIM_CODE_LOCKED")
        self.assertEqual(self.via_proxy("2a01:4f8:1:3::1").get("/api/v1/sim/demo").status_code, 200)

    def test_no_forwarded_header_falls_back_to_the_peer(self):
        self.lock_out(self.via_proxy(None, code="wrong-code-1"))
        r = self.via_proxy(None).get("/api/v1/sim/demo")
        self.assertEqual(r.json()["reason"], "SIM_CODE_LOCKED")


class ClientKeyTest(unittest.TestCase):
    def test_keys(self):
        k = SIM.client_key
        self.assertEqual(k("10.0.0.1", [f"1.1.1.1, {ALICE}"]), f"ip4:{ALICE}")
        self.assertEqual(k("10.0.0.1", ["1.1.1.1", ALICE]), f"ip4:{ALICE}")           # two header lines, in order
        self.assertEqual(k("10.0.0.1", [f"{ALICE}:443"]), f"ip4:{ALICE}")
        self.assertEqual(k("10.0.0.1", ["[2a01:4f8:1:2::1]:443"]), "ip6:2a01:4f8:1:2::/64")
        self.assertEqual(k("10.0.0.1", [f"::ffff:{ALICE}"]), f"ip4:{ALICE}")
        self.assertEqual(k(MALLORY, [ALICE]), f"ip4:{ALICE}")              # a rewritten peer (FORWARDED_ALLOW_IPS=*)
        self.assertEqual(k(ALICE, []), f"ip4:{ALICE}")
        self.assertEqual(k("10.0.0.1", []), "ip4:10.0.0.1")
        self.assertEqual(k("10.0.0.1", [f"{ALICE}, junk"]), "ip4:10.0.0.1")              # junk right of the hop: peer
        self.assertEqual(k("testclient", []), "peer:testclient")
        self.assertEqual(k(None, []), "peer:-")


class DockerfileSettingsTest(unittest.TestCase):
    """Owner's rule (2026-12-26): settings that are not secrets live in the repo; a Railway variable may override."""

    def env(self):
        text = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text(encoding="utf-8")
        joined = text.replace("\\\n", " ").replace("\\\r\n", " ")
        out = {}
        for line in joined.splitlines():
            if line.startswith("ENV "):
                for part in line[4:].split():
                    k, _, v = part.partition("=")
                    out[k] = v
        return out, text

    def test_non_secret_settings_are_in_the_image_with_safe_values(self):
        env, text = self.env()
        self.assertEqual(env.get("FORWARDED_ALLOW_IPS"), "127.0.0.1,::1")
        self.assertEqual(env.get("SIM_LEADS"), "supabase")
        self.assertNotIn("SIM_DEMO_CODE", env)                  # a secret: Railway only
        self.assertIn("--proxy-headers", text)


if __name__ == "__main__":
    unittest.main()
