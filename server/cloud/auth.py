"""Login check behind an adapter (architecture §5): every call carries the Supabase login token (JWT).

- `SupabaseHS256Verifier`: checks a Supabase access token signed with the project's JWT secret (HS256), with the
  standard library only (hmac + hashlib). Checks signature, `exp`, `aud == "authenticated"`, `sub`.
  TODO(auth-jwks): projects that switched to asymmetric signing keys (ES256 / RS256 via the JWKS endpoint) need a
  crypto package (PyJWT[crypto]) – in the package list awaiting the owner.
- `FakeVerifier`: tokens `fake:<user-uuid>` for local development and tests. Refused in production (config.py).
Errors never echo the token.
"""
import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from typing import Protocol

from .errors import ApiError


@dataclass(frozen=True)
class Identity:
    user_id: str                    # Supabase auth user id (uuid) – the owner key of every row and file


class Verifier(Protocol):
    def verify(self, token: str) -> Identity: ...


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _uuid(s) -> str:
    try:
        return str(uuid.UUID(str(s)))
    except (ValueError, TypeError, AttributeError):
        raise ApiError("AUTH_INVALID")


class SupabaseHS256Verifier:
    def __init__(self, secret: str, audience: str = "authenticated", leeway_s: int = 30, clock=time.time):
        if not secret:
            raise ValueError("SUPABASE_JWT_SECRET is empty")
        self._key, self._aud, self._leeway, self._clock = secret.encode(), audience, leeway_s, clock

    def verify(self, token: str) -> Identity:
        try:
            h64, p64, s64 = token.split(".")
            header = json.loads(_b64d(h64))
            payload = json.loads(_b64d(p64))
            sig = _b64d(s64)
        except (ValueError, TypeError):
            raise ApiError("AUTH_INVALID")
        if not isinstance(header, dict) or header.get("alg") != "HS256" or not isinstance(payload, dict):
            raise ApiError("AUTH_INVALID")
        want = hmac.new(self._key, f"{h64}.{p64}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(want, sig):
            raise ApiError("AUTH_INVALID")
        exp = payload.get("exp")
        if not isinstance(exp, (int, float)):
            raise ApiError("AUTH_INVALID")
        if exp + self._leeway < self._clock():
            raise ApiError("AUTH_EXPIRED")
        aud = payload.get("aud")
        if (aud if isinstance(aud, list) else [aud]).count(self._aud) == 0:
            raise ApiError("AUTH_INVALID")
        return Identity(_uuid(payload.get("sub")))


class FakeVerifier:
    PREFIX = "fake:"

    def verify(self, token: str) -> Identity:
        if not token.startswith(self.PREFIX):
            raise ApiError("AUTH_INVALID")
        return Identity(_uuid(token[len(self.PREFIX):]))


def make_hs256_token(secret: str, sub: str, exp: float, aud: str = "authenticated") -> str:
    """Test helper: a Supabase-shaped HS256 token (tests only; the real ones come from Supabase Auth)."""
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    h, p = enc({"alg": "HS256", "typ": "JWT"}), enc({"sub": sub, "exp": exp, "aud": aud, "role": "authenticated"})
    sig = hmac.new(secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
    return f"{h}.{p}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode()}"
