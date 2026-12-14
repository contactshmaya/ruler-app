"""Login check behind an adapter (architecture §5): every call carries the Supabase login token (JWT).

- `SupabaseHS256Verifier`: checks a Supabase access token signed with the project's JWT secret (HS256), with the
  standard library only (hmac + hashlib). Checks signature, `exp`, `aud == "authenticated"`, `iss`
  (`<SUPABASE_URL>/auth/v1`, same as the JWKS path), `sub`.
- `SupabaseJwksVerifier`: tokens signed with the project's asymmetric signing keys (ES256 / RS256), public keys from
  `<SUPABASE_URL>/auth/v1/.well-known/jwks.json` (cached 10 min), PyJWT[crypto] (D-95). Also checks the issuer.
- `SupabaseVerifier`: picks one of the two by the token's `alg` (HS256 only when a JWT secret is configured).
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
    def __init__(self, secret: str, issuer: str, audience: str = "authenticated", leeway_s: int = 30,
                 clock=time.time):
        if not secret:
            raise ValueError("SUPABASE_JWT_SECRET is empty")
        if not issuer:
            raise ValueError("the issuer (SUPABASE_URL) is needed for the HS256 check")
        self._key, self._aud, self._leeway, self._clock = secret.encode(), audience, leeway_s, clock
        self._iss = issuer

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
        if payload.get("iss") != self._iss:
            raise ApiError("AUTH_INVALID")
        return Identity(_uuid(payload.get("sub")))


class FakeVerifier:
    PREFIX = "fake:"

    def verify(self, token: str) -> Identity:
        if not token.startswith(self.PREFIX):
            raise ApiError("AUTH_INVALID")
        return Identity(_uuid(token[len(self.PREFIX):]))


def issuer_for(supabase_url: str) -> str:
    return f"{supabase_url.rstrip('/')}/auth/v1"


def make_hs256_token(secret: str, sub: str, exp: float, aud: str = "authenticated", iss: str | None = None) -> str:
    """Test helper: a Supabase-shaped HS256 token (tests only; the real ones come from Supabase Auth)."""
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    claims = {"sub": sub, "exp": exp, "aud": aud, "role": "authenticated", **({"iss": iss} if iss else {})}
    h, p = enc({"alg": "HS256", "typ": "JWT"}), enc(claims)
    sig = hmac.new(secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
    return f"{h}.{p}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode()}"


class SupabaseJwksVerifier:
    ALGS = ("ES256", "RS256")

    def __init__(self, supabase_url: str, audience: str = "authenticated", leeway_s: int = 30, jwk_client=None):
        import jwt                                          # PyJWT[crypto], D-95
        base = supabase_url.rstrip("/")
        self._jwt, self._aud, self._leeway, self._iss = jwt, audience, leeway_s, issuer_for(base)
        self._keys = jwk_client or jwt.PyJWKClient(f"{base}/auth/v1/.well-known/jwks.json", cache_keys=True,
                                                   lifespan=600, timeout=10)

    def verify(self, token: str) -> Identity:
        jwt = self._jwt
        try:
            key = self._keys.get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientConnectionError:
            raise ApiError("ENGINE_DOWN")                   # can't fetch the public keys: our outage, not the user's
        except (jwt.PyJWKClientError, jwt.InvalidTokenError):
            raise ApiError("AUTH_INVALID")
        try:
            payload = jwt.decode(token, key, algorithms=list(self.ALGS), audience=self._aud, issuer=self._iss,
                                 leeway=self._leeway, options={"require": ["exp", "sub", "aud"]})
        except jwt.ExpiredSignatureError:
            raise ApiError("AUTH_EXPIRED")
        except jwt.InvalidTokenError:
            raise ApiError("AUTH_INVALID")
        return Identity(_uuid(payload.get("sub")))


class SupabaseVerifier:
    """HS256 (legacy JWT secret) or asymmetric keys (JWKS), chosen by the token header's `alg`. Both check the issuer,
    so both need SUPABASE_URL."""

    def __init__(self, supabase_url: str | None, jwt_secret: str | None, jwk_client=None):
        if jwt_secret and not supabase_url:
            raise ValueError("SUPABASE_JWT_SECRET needs SUPABASE_URL (issuer check)")
        self._hs = SupabaseHS256Verifier(jwt_secret, issuer_for(supabase_url)) if jwt_secret else None
        self._jwks = SupabaseJwksVerifier(supabase_url, jwk_client=jwk_client) if supabase_url else None

    def verify(self, token: str) -> Identity:
        try:
            alg = json.loads(_b64d(token.split(".")[0])).get("alg")
        except (ValueError, TypeError, AttributeError, IndexError):
            raise ApiError("AUTH_INVALID")
        if alg == "HS256" and self._hs:
            return self._hs.verify(token)
        if alg in SupabaseJwksVerifier.ALGS and self._jwks:
            return self._jwks.verify(token)
        raise ApiError("AUTH_INVALID")
