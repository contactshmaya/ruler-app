"""T-056: the carpenter's price-screen code (D-131), kept per account on the server – hashed, never the code itself.

Before T-056 the code lived only on the device (web adapters/quoteStore.ts), so another tablet, another browser, the
home-screen app or a cleared storage asked for a new one. Now:
  GET    /api/v1/me/quote-pin          {set, wait_ms}: does this account have a code, and how long until the next try
  PUT    /api/v1/me/quote-pin          set the code: {pin} when the account has none; to change it, {pin, current}
                                       (the old code, checked and counted like a try). Or {device: {salt, hash}}: a
                                       code that was set on a device before T-056 moves here once (its salted SHA-256,
                                       never the code), only when the account has none. T-056 r2: a code set or
                                       changed on a device while offline arrives the same way at the next online look:
                                       {device} alone = a first code (only when the account has none); {device, base}
                                       = a change made offline from the code `base` names (a `code_id` this engine gave
                                       the device): it replaces the account's code only if that code is still `base`.
                                       Otherwise the engine's code stands ("the account's code wins", see the card).
  POST   /api/v1/me/quote-pin/verify   {pin} → {ok, wait_ms}: a right code clears the wrong-try count; a wrong one counts
  DELETE /api/v1/me/quote-pin          "forgot": the code goes; the app ends the login and, after the email login, the
                                       carpenter sets a new one
Wrong tries (same rule as web core/quoteFlow): the first PIN_FREE_TRIES are free, then each wrong code makes the next
try wait 30 s, 1 min, 2 min … up to 15 min. The wait is kept here, so neither a reload nor another device resets it.
Hash: PBKDF2-HMAC-SHA256, 16-byte random salt per code. A 4-digit code has only 10 000 values, so the wait between wrong
tries is the real guard; the hash keeps the code out of the table in plain form. Logs: user ids and outcomes only.
Rows: table quote_pins (migration 20261223000003, RLS on, no browser grant at all), goes with the profile.
"""
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta

from fastapi import Depends, Response
from pydantic import BaseModel, Field

from .errors import ApiError
from .repo import Profile, QuotePin

log = logging.getLogger("ruler.quote_pin")

PIN_LENGTH = 4
PIN_RE = rf"^\d{{{PIN_LENGTH}}}$"
PIN_FREE_TRIES = 5
PIN_FIRST_WAIT_S = 30
PIN_MAX_WAIT_S = 15 * 60
ITERATIONS = 200_000
CAS_TRIES = 5                     # compare-and-set tries per request (each loss = another request changed the row)
PBKDF2, DEVICE = "pbkdf2-sha256", "device-sha256"


def wait_s(fails: int) -> int:
    """Seconds to wait after `fails` wrong codes in a row (web core/quoteFlow pinWaitMs, in seconds)."""
    return 0 if fails < PIN_FREE_TRIES else min(PIN_FIRST_WAIT_S * 2 ** (fails - PIN_FREE_TRIES), PIN_MAX_WAIT_S)


def new_hash(user_id: str, pin: str) -> QuotePin:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return QuotePin(user_id, PBKDF2, salt, h, ITERATIONS)


def code_id(p: QuotePin | None) -> str | None:
    """T-056 r2: a short name of the stored code (16 hex of sha256 of its salt): tells a device which code its offline
    copy follows, so an offline change can be applied only to that code. Says nothing about the code itself."""
    return hashlib.sha256(p.salt.encode()).hexdigest()[:16] if p is not None else None


def matches(p: QuotePin, pin: str) -> bool:
    if p.algo == PBKDF2:
        got = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(p.salt), p.iterations or ITERATIONS).hex()
    elif p.algo == DEVICE:
        got = hashlib.sha256(f"{p.salt}:{pin}".encode()).hexdigest()
    else:
        return False
    return hmac.compare_digest(got, p.hash)


class DeviceCode(BaseModel):
    """A code set on a device before T-056: the device's salt (a uuid) and sha256("<salt>:<code>") in hex."""
    salt: str = Field(..., pattern=r"^[A-Za-z0-9-]{8,64}$")
    hash: str = Field(..., pattern=r"^[0-9a-f]{64}$")


class QuotePinSet(BaseModel):
    pin: str | None = Field(None, pattern=PIN_RE, description=f"the new code ({PIN_LENGTH} digits)")
    current: str | None = Field(None, pattern=PIN_RE, description="the old code, needed when the account has one")
    device: DeviceCode | None = Field(None, description="a device code: from before T-056, or set / changed offline")
    base: str | None = Field(None, pattern=r"^[0-9a-f]{16}$",
                             description="with device: the code_id the offline change was made from")


class QuotePinTry(BaseModel):
    pin: str = Field(..., pattern=PIN_RE)


class QuotePinOut(BaseModel):
    set: bool = Field(..., description="the account has a code")
    ok: bool | None = Field(None, description="verify / change: the code was right (None: nothing was checked)")
    wait_ms: int = Field(0, description="ms until the next code is checked (wrong tries); 0 = now")
    code_id: str | None = Field(None, description="T-056 r2: the stored code's short name (null: none)")


def add_routes(app, *, repo, current_user, errors: dict, clock) -> None:
    def left_ms(p: QuotePin | None, now: datetime) -> int:
        if p is None or p.blocked_until is None:
            return 0
        return max(0, int((p.blocked_until - now).total_seconds() * 1000))

    def check(user_id: str, pin: str) -> tuple[bool, int, QuotePin | None]:
        """One counted try: (right?, ms to wait, the row after). A blocked account checks nothing. A right code clears
        the count (and turns a device hash into pbkdf2); a wrong one adds one and sets the wait. Compare-and-set."""
        for _ in range(CAS_TRIES):
            cur = repo.get_quote_pin(user_id)
            now = clock()
            if cur is None:
                return False, 0, None
            wait = left_ms(cur, now)
            if wait:
                return False, wait, cur
            ok = matches(cur, pin)
            if ok:
                nxt = new_hash(user_id, pin) if cur.algo != PBKDF2 else QuotePin(
                    user_id, cur.algo, cur.salt, cur.hash, cur.iterations, 0, None)
                if (cur.fails, cur.algo) == (0, PBKDF2) or repo.replace_quote_pin(cur, nxt):
                    return True, 0, nxt
                continue
            fails = cur.fails + 1
            w = wait_s(fails)
            nxt = QuotePin(user_id, cur.algo, cur.salt, cur.hash, cur.iterations, fails,
                           now + timedelta(seconds=w) if w else None)
            if repo.replace_quote_pin(cur, nxt):
                return False, w * 1000, nxt
        raise ApiError("SERVER_ERROR")                     # the row changed CAS_TRIES times in a row: not counted

    @app.get("/api/v1/me/quote-pin", response_model=QuotePinOut, responses=errors, tags=["account"],
             summary="T-056: whether my account has a price-screen code, and the wait before the next try")
    def get_pin(p: Profile = Depends(current_user)):
        cur = repo.get_quote_pin(p.user_id)
        return QuotePinOut(set=cur is not None, wait_ms=left_ms(cur, clock()), code_id=code_id(cur))

    @app.put("/api/v1/me/quote-pin", response_model=QuotePinOut, responses=errors, tags=["account"],
             summary="T-056: set my price-screen code (a change needs the old code; a device code moves in once)")
    def put_pin(body: QuotePinSet, p: Profile = Depends(current_user)):
        if (body.pin is None) == (body.device is None) or (body.base is not None and body.device is None):
            raise ApiError("REQUEST_INVALID", detail="send pin or device")
        if body.device is not None:
            row = QuotePin(p.user_id, DEVICE, body.device.salt, body.device.hash)
            made = repo.create_quote_pin(row)
            if not made and body.base is not None:            # an offline change: only onto the code it was made from
                for _ in range(CAS_TRIES):
                    cur = repo.get_quote_pin(p.user_id)
                    if cur is None:
                        made = repo.create_quote_pin(row)
                    elif code_id(cur) == body.base:
                        made = repo.replace_quote_pin(cur, row)
                    else:
                        break                                 # changed elsewhere meanwhile: the engine's code stands
                    if made:
                        break
            log.info("quote pin from device %s user=%s", "stored" if made else "not stored (another code stands)", p.user_id)
            cur = repo.get_quote_pin(p.user_id)
            return QuotePinOut(set=cur is not None, ok=made, wait_ms=left_ms(cur, clock()), code_id=code_id(cur))
        fresh = new_hash(p.user_id, body.pin)
        if repo.create_quote_pin(fresh):
            log.info("quote pin set user=%s", p.user_id)
            return QuotePinOut(set=True, ok=True, code_id=code_id(fresh))
        # the account has a code: a change needs the old one (one counted try)
        if body.current is None:
            cur = repo.get_quote_pin(p.user_id)
            return QuotePinOut(set=True, ok=False, wait_ms=left_ms(cur, clock()), code_id=code_id(cur))
        ok, wait, cur = check(p.user_id, body.current)
        if not ok:
            log.info("quote pin change refused (old code) user=%s", p.user_id)
            return QuotePinOut(set=cur is not None, ok=False, wait_ms=wait, code_id=code_id(cur))
        for _ in range(CAS_TRIES):
            nxt = new_hash(p.user_id, body.pin)
            if repo.replace_quote_pin(cur, nxt):
                log.info("quote pin changed user=%s", p.user_id)
                return QuotePinOut(set=True, ok=True, code_id=code_id(nxt))
            cur = repo.get_quote_pin(p.user_id)
            if cur is None:                                   # "forgot" ran meanwhile: set it fresh
                if repo.create_quote_pin(nxt):
                    return QuotePinOut(set=True, ok=True, code_id=code_id(nxt))
                cur = repo.get_quote_pin(p.user_id)
        raise ApiError("SERVER_ERROR")

    @app.post("/api/v1/me/quote-pin/verify", response_model=QuotePinOut, responses=errors, tags=["account"],
              summary="T-056: check my price-screen code (wrong tries counted here; a wait after 5)")
    def verify_pin(body: QuotePinTry, p: Profile = Depends(current_user)):
        ok, wait, cur = check(p.user_id, body.pin)
        if not ok:
            log.info("quote pin wrong user=%s wait_ms=%d", p.user_id, wait)
        return QuotePinOut(set=cur is not None, ok=ok, wait_ms=wait, code_id=code_id(cur))

    @app.delete("/api/v1/me/quote-pin", status_code=204, responses=errors, tags=["account"],
                summary="T-056: forget my price-screen code (\"forgot\"; a new one is set after the email login)")
    def delete_pin(p: Profile = Depends(current_user)):
        repo.delete_quote_pin(p.user_id)
        log.info("quote pin removed user=%s", p.user_id)
        return Response(status_code=204)
