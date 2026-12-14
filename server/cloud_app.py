"""Cloud engine entry point (Railway / Docker):  uvicorn cloud_app:app --host 0.0.0.0 --port $PORT   (from server/)

Settings come from environment variables (cloud/config.py; names listed in the handover). Startup fails closed on a
bad or unsafe setting. The local map editor keeps its own app (app.py, 127.0.0.1 only) – they are separate servers.
"""
import logging

from cloud.api import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = create_app()
