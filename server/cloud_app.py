"""Cloud engine entry point (Railway / Docker):  uvicorn cloud_app:app --host 0.0.0.0 --port $PORT   (from server/)

Settings come from environment variables (cloud/config.py; names listed in the handover). Startup fails closed on a
bad or unsafe setting. The local map editor keeps its own app (app.py, 127.0.0.1 only) – they are separate servers.
"""
import logging

from cloud.api import create_app
from cloud.supabase import quiet_http_logs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
quiet_http_logs()          # T-036 QA: no request URLs (project, bucket, object paths with ids) in the engine log
app = create_app()
