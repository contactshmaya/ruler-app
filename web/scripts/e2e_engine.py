"""The local engine for `npm run e2e` only (T-062): cloud_app's start-up, but on the run's pinned clock.

    python e2e_engine.py <server dir> <pin ISO> <real ms> <port>

Every engine time (the daily map limit's day and reset, job times, the quote code's wait, feedback times) is
`pin + (real now - real ms)`: the run starts at the pin (12:00 Israel time, chosen by scripts/e2e.mjs) and its clock
runs on from there, so a run can never cross the engine's midnight, whatever the wall clock says. The browser gets the
same clock (e2e/helpers.ts pinClock). Test engine only: it refuses any data, spend or storage mode but memory / local.
"""
import logging
import sys
import time
from datetime import datetime, timedelta

server, pin_iso, real_ms, port = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
sys.path.insert(0, server)

import uvicorn  # noqa: E402

from cloud.api import create_app  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.supabase import quiet_http_logs  # noqa: E402

pin = datetime.fromisoformat(pin_iso)
if pin.tzinfo is None:
    sys.exit("e2e engine: the pin needs a time zone")
real0 = real_ms / 1000.0


def clock() -> datetime:
    return pin + timedelta(seconds=time.time() - real0)


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
quiet_http_logs()
try:
    s = Settings.from_env(startup=True)
    if (s.data_mode, s.spend_mode, s.storage_mode) != ("memory", "memory", "local"):
        sys.exit("e2e engine: test modes only (DATA_MODE=memory, SPEND_MODE=memory, STORAGE_MODE=local)")
    app = create_app(s, clock=clock)
except ConfigError as e:
    logging.getLogger("cloud").critical("engine not started: %s", e)
    sys.exit(1)

uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
