"""The local engine for `npm run e2e` only (T-062): cloud_app's start-up, but on the run's pinned clock.

    python e2e_engine.py <server dir> <pin ISO> <real ms> <port>

Every engine time (the daily map limit's day and reset, job times, the quote code's wait, feedback times) is
`pin + (real now - real ms)`: the run starts at the pin (12:00 Israel time, chosen by scripts/e2e.mjs) and its clock
runs on from there, so a run can never cross the engine's midnight, whatever the wall clock says. The browser gets the
same clock (e2e/helpers.ts pinClock).

Test engine only (T-062 r2, Vera F1): before anything is imported it refuses to start unless every mode is the fake /
local one (`REQUIRED`) and no real-service URL, key, secret or token is set (`real_service_names`). The refusal names
the variable, never its value. Tested by server/tests/test_e2e_engine_guard_t062.py.
"""
import os
import re
import sys

# variable -> the values the test engine accepts (a missing variable is refused too: no silent default)
REQUIRED = {
    "RULER_ENV": ("development", "test"),
    "AUTH_MODE": ("fake",),
    "DATA_MODE": ("memory",),
    "SPEND_MODE": ("memory",),
    "STORAGE_MODE": ("local",),
    "AUTO_MAP_PROVIDER": ("fake",),
    "RENDER_ENGINE": ("fake",),
}
# T-094 r2: a photo this wide (the e2e run's 1700 px copy of the synthetic kitchen) gets an unfinished automatic map
# from the fake provider, as the agent answers after a deadline stop with a checked map; every other photo as before
UNFINISHED_W = 1700
# T-095: a photo this wide (the e2e run's 1650 px copy) is held inside the fake provider while the file named by
# E2E_MAP_HOLD exists (at most HOLD_MAX_S), so a test sees a map that "takes long", leaves the screen and comes back
HOLD_W = 1650
HOLD_MAX_S = 100

# names that carry a real service's address or credentials (SUPABASE_URL, SUPABASE_SECRET_KEY, ANTHROPIC_API_KEY, …)
REAL_SERVICE = re.compile(r"^(SUPABASE_|ANTHROPIC_|OPENAI_|GEMINI_|GOOGLE_|STRIPE_|RAILWAY_|VERCEL_)"
                          r"|(_KEY|_SECRET|_TOKEN|_URL|_PASSWORD|_DSN)$", re.IGNORECASE)


def real_service_names(env) -> list:
    """The set (non-empty) variables whose name says real service address or credentials, sorted."""
    return sorted(k for k, v in env.items() if v and REAL_SERVICE.search(k))


def problems(env) -> list:
    """Why this environment may not start the test engine: one line per variable, naming it, never its value."""
    out = []
    for name, ok in REQUIRED.items():
        v = env.get(name)
        if v is None or v == "":
            out.append(f"{name} is not set (the e2e engine needs {name}={' or '.join(ok)})")
        elif v not in ok:
            out.append(f"{name} is not a test value (the e2e engine needs {name}={' or '.join(ok)})")
    for name in real_service_names(env):
        out.append(f"{name} is set (the e2e engine starts with no real-service URL, key, secret or token)")
    return out


def main(argv) -> None:
    bad = problems(os.environ)
    if bad:
        for line in bad:
            print(f"e2e engine not started: {line}", file=sys.stderr)
        sys.exit(2)

    import logging
    import time
    from datetime import datetime, timedelta

    server, pin_iso, real_ms, port = argv[1], argv[2], float(argv[3]), int(argv[4])
    sys.path.insert(0, server)
    import uvicorn

    from cloud.api import create_app
    from cloud.config import ConfigError, Settings
    from cloud.supabase import quiet_http_logs

    pin = datetime.fromisoformat(pin_iso)
    if pin.tzinfo is None:
        sys.exit("e2e engine not started: the pin needs a time zone")
    real0 = real_ms / 1000.0

    def clock() -> datetime:
        return pin + timedelta(seconds=time.time() - real0)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    quiet_http_logs()
    try:
        s = Settings.from_env(startup=True)
        # the same rule on the parsed settings (the values the engine really runs with)
        if (s.auth_mode, s.data_mode, s.spend_mode, s.storage_mode, s.auto_map_provider, s.render_engine) != \
                ("fake", "memory", "memory", "local", "fake", "fake") or s.env not in REQUIRED["RULER_ENV"]:
            sys.exit("e2e engine not started: the parsed settings are not the test modes")
        from cloud.providers import FakeMapProvider, MapResult

        class E2eMapProvider(FakeMapProvider):
            def auto_map(self, image_bgr, job_params=None):
                hold = os.environ.get("E2E_MAP_HOLD", "")
                if hold and image_bgr.shape[1] == HOLD_W:
                    t0 = time.time()
                    while os.path.exists(hold) and time.time() - t0 < HOLD_MAX_S:
                        time.sleep(0.1)
                r = super().auto_map(image_bgr, job_params)
                if image_bgr.shape[1] != UNFINISHED_W:
                    return r
                return MapResult(r.map, r.cost_usd, {**(r.info or {}), "finished": False, "reason": "deadline"})

        app = create_app(s, clock=clock, map_provider=E2eMapProvider())
    except ConfigError as e:
        logging.getLogger("cloud").critical("engine not started: %s", e)
        sys.exit(1)

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main(sys.argv)
