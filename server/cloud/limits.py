"""Request limits (T-030 items 5 + 6; security review F1/F2, billing review 4/5).

- BodyLimit (ASGI middleware, outside the routes): a request body larger than MAX_BODY_KB (photo upload:
  MAX_UPLOAD_MB) is refused with 413 before the login check and before the body is kept. A declared Content-Length
  is refused at once; a body without one is counted while it streams. Reason REQUEST_TOO_LARGE (photo upload:
  PHOTO_TOO_LARGE, its existing text).
- RateLimiter: per-user counts per action (upload, render, straighten, pdf) in sliding windows (a minute, an hour).
  Over a count → 429 RATE_<ACTION> with when it ends (resets_at, minutes).
- InFlight: at most N at the same time per key (parallel photo uploads per user → 429 UPLOADS_BUSY). The slot is
  given back on every path (success, refusal, error) by the caller's `finally`.
- Early answers on the photo upload (T-033 join): the upload route answers some requests before it reads the body
  (UPLOAD_NOT_ALLOWED, NOT_INVITED, AUTH_*, RATE_UPLOAD, UPLOADS_BUSY, NOT_FOUND, PHOTO_LIMIT, a repeated request id).
  A server that answers and closes with body bytes still unread makes a proxy (vite preview, a hosting edge) give the
  browser a reset / 502 instead of the answer. So before such an answer goes out, BodyLimit reads the rest of the
  body and drops it (never kept, never logged), up to the upload limit and DRAIN_S seconds; past either it stops and
  the answer goes out with `Connection: close`. Every other route's body is already read whole by BodyLimit.
- Drain cap by login (T-035, T-034 follow-up 5): the full drain (upload limit, DRAIN_S) only for a request whose login
  the route has already accepted (`trusted(scope)`: the route's own login check passed: token signature + expiry,
  invited, not deleted). Any other early answer (no token, bad / expired token, not invited) drains at most
  ANON_DRAIN_BYTES / ANON_DRAIN_S, then `Connection: close`. So an anonymous sender can make the engine read 4 MB /
  10 s per request, not 25 MB / 30 s. Why these numbers (QA, T-035): the app sends one work image, JPEG quality 0.9,
  long side ≤ 2016 px (web/src/adapters/photo.ts). Measured on synthetic images at quality 90 (Pillow): 2016 x 1512
  drawn kitchen 0.06 MiB, + sensor-like noise σ 8 / 16: 0.77 / 1.25 MiB, pure random noise (worst case, no real
  photo is busier): 2.61 MiB; 2016 x 2016 pure noise 3.47 MiB. 4 MiB covers every work image, so a carpenter whose
  login ran out mid-upload still gets the clean AUTH_EXPIRED answer through a proxy; 10 s covers 4 MiB at ~3.4
  Mbit/s. The login is not checked a second time here: the route's check (same verifier, no extra key fetch, no
  database) has already run when its early answer starts.
All state is in this process (the engine runs one process, 1 replica in the Railway dashboard, --workers 1). Logs: ids only.
"""
import asyncio
import json
import math
import threading
import time
from collections import deque

from .errors import ApiError, pick_lang


class RateLimiter:
    """At most n hits per window_s seconds for every (n, window_s) rule of an action, per user. A refused hit is not
    counted. `now` is a monotonic clock (tests replace it)."""

    def __init__(self, rules: dict[str, tuple[tuple[int, float], ...]], now=time.monotonic):
        self.rules, self.now = rules, now
        self._hits: dict[tuple[str, str], deque] = {}
        self._lock = threading.Lock()

    def wait(self, user_id: str, action: str) -> float | None:
        """Record a hit and return None, or return the seconds until the next hit is allowed (nothing recorded)."""
        rules = self.rules[action]
        longest = max(w for _, w in rules)
        keep = max(n for n, _ in rules)
        with self._lock:
            t = self.now()
            q = self._hits.setdefault((user_id, action), deque())
            while q and q[0] <= t - longest:
                q.popleft()
            wait = 0.0
            for n, w in rules:
                inside = [x for x in q if x > t - w]
                if len(inside) >= n:
                    wait = max(wait, inside[len(inside) - n] + w - t)
            if wait > 0:
                return wait
            q.append(t)
            while len(q) > keep:
                q.popleft()
            return None

    def refund(self, user_id: str, action: str) -> None:
        """Give back the user's latest hit of an action (T-107: a request that started nothing, e.g. a render handed
        back to its open job, spends no token)."""
        with self._lock:
            q = self._hits.get((user_id, action))
            if q:
                q.pop()


class InFlight:
    """At most `limit` at once per key."""

    def __init__(self, limit: int):
        self.limit = limit
        self._n: dict[str, int] = {}
        self._lock = threading.Lock()

    def enter(self, key: str) -> bool:
        with self._lock:
            if self._n.get(key, 0) >= self.limit:
                return False
            self._n[key] = self._n.get(key, 0) + 1
            return True

    def leave(self, key: str) -> None:
        with self._lock:
            n = self._n.get(key, 0) - 1
            if n > 0:
                self._n[key] = n
            else:
                self._n.pop(key, None)

    def count(self, key: str) -> int:
        with self._lock:
            return self._n.get(key, 0)


class BodyLimit:
    """Pure ASGI middleware. `upload(scope)` says whether the request is the photo upload, which streams its own
    body after the login (and counts it again); every other body is read here, counted, at most `max_bytes`, and
    then handed to the route as one piece."""

    DRAIN_S = 30.0       # longest wait for the rest of an upload body before an early answer (then Connection: close)
    ANON_DRAIN_BYTES = 4 * 1024 * 1024    # T-035: body bytes read in all before an early answer without an accepted login
    ANON_DRAIN_S = 10.0                   # T-035: longest wait for them

    def __init__(self, app, *, max_bytes: int, upload_max_bytes: int, upload, log=None, drain_s: float | None = None,
                 trusted=None):
        self.app, self.max_bytes, self.upload_max_bytes, self.upload, self.log = app, max_bytes, upload_max_bytes, upload, log
        self.drain_s = self.DRAIN_S if drain_s is None else drain_s
        self.trusted = trusted or (lambda scope: False)     # no way to tell = every early answer gets the small cap

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        upload = self.upload(scope)
        limit = self.upload_max_bytes if upload else self.max_bytes
        reason = "PHOTO_TOO_LARGE" if upload else "REQUEST_TOO_LARGE"
        headers = dict(scope.get("headers") or [])
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                n = int(declared)
            except ValueError:
                n = -1
            if n > limit:
                return await self._refuse(scope, send, reason, limit)
        if upload:
            return await self._upload(scope, receive, send, limit)
        chunks, size = [], 0
        while True:
            msg = await receive()
            if msg["type"] != "http.request":         # the client left before the body was complete
                return
            body = msg.get("body", b"")
            size += len(body)
            if size > limit:
                return await self._refuse(scope, send, reason, limit)
            chunks.append(body)
            if not msg.get("more_body", False):
                break
        given = False

        async def replay():
            nonlocal given
            if not given:
                given = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)

    async def _upload(self, scope, receive, send, limit: int):
        """The upload route reads its own body. If it answers before the body is complete (an early refusal, a
        repeat), the rest is read here first and dropped, at most up to `limit` bytes in all and `drain_s` seconds
        (without an accepted login: ANON_DRAIN_BYTES / ANON_DRAIN_S); past either, nothing more is read and the answer
        says Connection: close."""
        st = {"size": 0, "done": False, "gone": False}

        async def counted():
            msg = await receive()
            if msg["type"] == "http.request":
                st["size"] += len(msg.get("body", b""))
                st["done"] = not msg.get("more_body", False)
            else:                                       # http.disconnect: the client left
                st["gone"] = True
            return msg

        async def drained(message):
            if message["type"] == "http.response.start" and not st["done"] and not st["gone"]:
                full = self.trusted(scope)
                if full:
                    cap, wait = limit, self.drain_s
                else:                                   # T-035: no accepted login: small cap
                    cap, wait = min(limit, self.ANON_DRAIN_BYTES), min(self.drain_s, self.ANON_DRAIN_S)
                if not await self._drain(counted, st, cap, wait):
                    keep = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"connection"]
                    message = {**message, "headers": [*keep, (b"connection", b"close")]}
                    if self.log:
                        self.log.info("upload answered %s before its body ended: rest not read, connection closed "
                                  "(login accepted: %s)", message.get("status"), full)
            await send(message)

        return await self.app(scope, counted, drained)

    async def _drain(self, counted, st, limit: int, wait_s: float) -> bool:
        """Read and drop the rest of the body. True when it ended (or the client left) within the limits."""
        loop = asyncio.get_running_loop()
        end = loop.time() + wait_s
        while not st["done"] and not st["gone"]:
            if st["size"] > limit:
                return False
            left = end - loop.time()
            if left <= 0:
                return False
            try:
                await asyncio.wait_for(counted(), left)       # the chunk is dropped here: not kept, not logged
            except asyncio.TimeoutError:
                return False
        return st["size"] <= limit

    async def _refuse(self, scope, send, reason: str, limit: int):
        headers = dict(scope.get("headers") or [])
        lang = pick_lang((headers.get(b"accept-language") or b"").decode("latin-1"))
        mb = max(1, math.floor(limit / (1024 * 1024)))
        body = json.dumps(ApiError(reason, max_mb=mb).body(lang)).encode()
        if self.log:
            self.log.info("%s %s refused: body over %d bytes", scope.get("method"), reason, limit)   # no path: ids
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})
