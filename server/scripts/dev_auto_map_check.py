"""PAID development check of AUTO_MAP_PROVIDER=agent (T-011, D-93): runs real bench photos through the whole cloud
job path (upload clean → reserve → agent → settle → map saved) and writes each map + a report to OUT_DIR.

Money: every model turn also goes through the gatekeeper budget guard (product-governance/gatekeeper/budget.py:
`enforce` before, `record` after – the dev $15/day limit), besides the server spend guard (reserve / settle).
A photo whose map already exists in OUT_DIR is skipped (a re-run never re-pays).
Secrets: the key is read only from the environment variable named by --key-env (default ANTHROPIC_API_KEY; set by
the owner in the shell, never printed); the provider gets it as ANTHROPIC_API_KEY. Photos and maps are written only to OUT_DIR (outside git) and a
temporary storage folder that is deleted at the end.

Usage (from server/):
  .venv\\Scripts\\python scripts\\dev_auto_map_check.py OUT_DIR PHOTO.jpg [PHOTO.jpg ...] [--key-env NAME]
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GATEKEEPER = os.environ.get("RULER_GATEKEEPER_DIR", r"C:\DIR\AIDIR\product-governance\gatekeeper")
TASK = "t011_cloud_automap_check:anthropic"


class GatekeeperGuard:
    """Turn guard for the provider: the gatekeeper's budget module (fails closed if it cannot be loaded)."""

    def __init__(self):
        if GATEKEEPER not in sys.path:
            sys.path.insert(0, GATEKEEPER)
        import budget                                      # ImportError → no paid call at all
        self.b, self.run_spent = budget, 0.0

    def before(self, est):
        self.b.enforce(TASK, float(est), run_spent=self.run_spent)

    def after(self, usd):
        self.run_spent += float(usd)
        self.b.record(float(usd), "anthropic", TASK)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("photos", nargs="+")
    ap.add_argument("--key-env", default="ANTHROPIC_API_KEY")
    ap.add_argument("--timeout", type=float, default=300.0)
    a = ap.parse_args()

    if not os.environ.get(a.key_env):
        sys.exit(f"{a.key_env} is not set")
    env = {"ANTHROPIC_API_KEY": os.environ[a.key_env]}

    from cloud.api import create_app
    from cloud.config import Settings
    from cloud.providers import make_map_provider
    from tests.asgi_client import Client

    os.makedirs(a.out, exist_ok=True)
    guard = GatekeeperGuard()
    tmp = tempfile.mkdtemp(prefix="ruler-automap-check-")
    s = Settings(app_tz="UTC", default_user_tz="UTC", local_storage_dir=tmp, auto_map_provider="agent",
                 map_timeout_s=a.timeout)
    prov = make_map_provider("agent", s)
    prov.env, prov.turn_guard = env, guard
    app = create_app(s, map_provider=prov)
    c = Client(app, {"Authorization": f"Bearer fake:{uuid.uuid4()}", "Accept-Language": "en"})
    try:
        for path in a.photos:
            k = os.path.splitext(os.path.basename(path))[0]
            if os.path.exists(os.path.join(a.out, k + ".json")):
                print(k, "exists, skipped", flush=True)
                continue
            pid = c.post("/api/v1/projects", json={"title": "bench"}).json()["project_id"]
            with open(path, "rb") as fh:
                r = c.post(f"/api/v1/projects/{pid}/photos", content=fh.read(),
                           params={"request_id": str(uuid.uuid4()), "homeowner_consent": True},
                           headers={"content-type": "image/jpeg"})
            if r.status_code != 201:
                print(k, "upload refused", r.status_code, r.json().get("reason"), flush=True)
                continue
            ph = r.json()
            t = time.time()
            r = c.post("/api/v1/jobs/auto-map", json={"photo_id": ph["photo_id"], "request_id": str(uuid.uuid4()),
                                                      "provider_consent": True, "consent_version": "2026-12-22"})
            if r.status_code != 202:
                print(k, "auto-map refused", r.status_code, r.json().get("reason"), flush=True)
                break
            app.state.runner.drain(a.timeout + 30)
            j = c.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
            [row] = [x for x in app.state.spend.rows() if x.job_id == j["job_id"]]
            rep = {"kitchen": k, "status": j["status"], "error": j.get("error"), "seconds": round(time.time() - t, 1),
                   "ledger": {"status": row.status, "est_usd": row.est_usd, "actual_usd": row.actual_usd},
                   "size": [ph.get("width"), ph.get("height")], "gatekeeper_run_spent": round(guard.run_spent, 4)}
            if j["status"] == "done":
                m = c.get(f"/api/v1/photos/{ph['photo_id']}/map").json()["map"]
                with open(os.path.join(a.out, k + ".json"), "w", encoding="utf-8") as fh:
                    json.dump(m, fh, ensure_ascii=False, indent=1)
                rep["fronts"] = sum(1 for f in m["fronts"] if f.get("type", "front") == "front")
            with open(os.path.join(a.out, k + "_report.json"), "w", encoding="utf-8") as fh:
                json.dump(rep, fh, ensure_ascii=False, indent=1)
            print(k, json.dumps(rep), flush=True)
            if j["status"] != "done":
                break                                              # stop on a failure (strict stopping rule)
    finally:
        app.state.runner.drain(a.timeout + 30)
        app.state.runner.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"run spent ${guard.run_spent:.4f}")


if __name__ == "__main__":
    main()
