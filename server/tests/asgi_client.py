"""Minimal in-process ASGI client for the API tests (FastAPI's TestClient needs httpx, a package not installed)."""
import asyncio
import json as _json
from urllib.parse import urlencode


class Resp:
    def __init__(self, status, headers, body):
        self.status_code, self.headers, self.content = status, headers, body

    def json(self):
        return _json.loads(self.content)


class Client:
    def __init__(self, app, headers=None, client=("127.0.0.1", 1)):
        self.app, self.headers, self.peer = app, dict(headers or {}), client

    def request(self, method, path, *, json=None, content=None, params=None, headers=None):
        hdrs = {**self.headers, **(headers or {})}
        body = b""
        if json is not None:
            body = _json.dumps(json).encode()
            hdrs.setdefault("content-type", "application/json")
        elif content is not None:
            body = content
        query = urlencode({k: (str(v).lower() if isinstance(v, bool) else v) for k, v in (params or {}).items()})
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
                 "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": query.encode(),
                 "root_path": "", "server": ("test", 80), "client": self.peer,
                 "headers": [(k.lower().encode(), str(v).encode()) for k, v in hdrs.items()]}
        out = {"status": None, "headers": {}, "body": b""}
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        async def send(msg):
            if msg["type"] == "http.response.start":
                out["status"] = msg["status"]
                out["headers"] = {k.decode().lower(): v.decode() for k, v in msg.get("headers", [])}
            elif msg["type"] == "http.response.body":
                out["body"] += msg.get("body", b"")

        asyncio.run(self.app(scope, receive, send))
        return Resp(out["status"], out["headers"], out["body"])

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, **kw):
        return self.request("POST", path, **kw)

    def put(self, path, **kw):
        return self.request("PUT", path, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)
