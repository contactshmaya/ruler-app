"""Cloud engine entry point (Railway / Docker):  uvicorn cloud_app:app --host 0.0.0.0 --port $PORT   (from server/)

Settings come from environment variables (cloud/config.py; names listed in the handover). Startup fails closed on a
bad or unsafe setting. The local map editor keeps its own app (app.py, 127.0.0.1 only) – they are separate servers.
"""
import logging
import sys

from cloud.api import create_app
from cloud.config import ConfigError, Settings
from cloud.supabase import quiet_http_logs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
quiet_http_logs()          # T-036 QA: no request URLs (project, bucket, object paths with ids) in the engine log
try:
    # T-037b: every bad variable is collected first (names + rules, never values), so one line lists them all
    app = create_app(Settings.from_env(startup=True))
except ConfigError as e:
    # T-037: a bad setting = one clear line naming the variable (never its value) and exit code 1, no traceback.
    # Refusing to start (not a degraded start) keeps Railway on the last good deployment: its health check needs
    # HTTP 200 and /api/v1/health answers 200 even with ok=false, so a degraded engine would replace a working one.
    logging.getLogger("cloud").critical("engine not started: %s", e)
    sys.exit(1)
