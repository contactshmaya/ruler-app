"""T-073: the maker-site simulator (D-235 product 1): a homeowner sees their own kitchen in a maker's models and colours.

Routes `/api/v1/sim/{maker}/…`, added to the engine app by `add_sim_routes`. They are unlisted and behind a demo
access code:
- SIM_DEMO_CODE unset → every sim route answers 404 SIM_OFF (fail closed). The code is the owner's, set in Railway;
  it is never in code, logs or tests (tests use a fake value of their own). Compared in constant time.
- The app sends the code in the `X-Sim-Code` header. A wrong code → 403 SIM_CODE.
- T-119: the address-free defence is a GLOBAL cap: GLOBAL_MAX_FAILS wrong codes within GLOBAL_WINDOW_S, from anyone,
  pause every code check (right codes included) for GLOBAL_PAUSE_S → 429 SIM_CODE_PAUSED; each trip is logged as a
  warning (`SIM_CODE_GLOBAL_CAP`, no address, no code) for the daily review. It holds whatever headers arrive.
- Per visitor lock (MAX_CODE_FAILS wrong codes within CODE_LOCK_S → 429 SIM_CODE_LOCKED) only behind the setting
  SIM_LOCK_KEY: `off` (default: global cap only) | `x-real-ip` (Railway documents X-Real-IP as the client's address;
  it is trusted only once a live read shows the edge overwrites a visitor-sent value). Exactly one X-Real-IP holding
  one address, else no per-visitor key (the global cap still counts the try). IPv6 keys on the /64.
- T-119 r2: a visitor who passed the code keeps going through a pause: the config answer (GET …/sim/{maker}, only when
  the request carried the right code) holds `sim_pass`, "<maker>.<expiry unix s>.<HMAC-SHA256, 32 hex>", valid
  PASS_S for that maker only. Later requests send it as `X-Sim-Pass`, checked instead of the code (so a pause does not
  stop them, leads included). Signing key (r3) = HMAC(K, "sim-pass-v1" + code): K = HMAC(SUPABASE_SECRET_KEY,
  "ruler-sim-pass-k-v1") when that server-only key is set (always in production), else 32 random bytes made at start
  (passes then end on restart). No new secret; a new code ends every pass; a leaked pass gives no offline handle on
  the code. NOTE: with more than one replica, the random fallback would break passes across replicas (each has its
  own K); production uses the secret key, so its replicas agree. A pass is never issued from a pass (it ends PASS_S after the code was typed);
  a bad, expired or other-maker pass is ignored and the code check runs as usual.
  T-109's X-Forwarded-For key is gone: live, its rightmost hop changed per connection (T-119 probe), and uvicorn's
  `request.client.host` is the proxy (or, with FORWARDED_ALLOW_IPS="*", a visitor-chosen value), so neither is used.
- Every sim answer carries `X-Robots-Tag: noindex, nofollow` and `Cache-Control: no-store` (middleware in api.py).

No login: a visitor is the random id the app keeps on the device (`X-Sim-Visitor`, a UUID), turned into a per-maker
pseudonymous user id (uuid5) for the job runner and the spend guard. Per visitor and app day (Israel): at most
SIM_PHOTOS_PER_DAY photos (one automatic map each) and SIM_RENDERS_PER_DAY recolours. The route has its own daily
spend cap (SIM_DAILY_USD) on top of the engine's spend guard (kill switch, app day / month caps): when it is reached
the app shows "contact us" (429 SIM_CAP).

The pipeline is the engine's own (cloud/jobs.py JobRunner: provider consent, privacy blur before the provider, spend
reserve → call → settle, the 0.00 % bleed assert on every render), run on a memory-only store: a visitor's photos,
maps and renders never reach the database or the buckets, and are dropped after KEEP_S. The work image is cleaned
(EXIF dropped, ≤ 2016 px) and faces, framed pictures and papers on it are blurred before it is stored (T-117; fail
closed: BLUR_FAILED).

Leads ("send to a carpenter"): stored only, never sent anywhere (no email, webhook or outside call). SIM_LEADS=memory
(default, demo: kept in this engine until it restarts) or supabase (table public.sim_leads, migration
20261224000001_sim_leads.sql; the photos go to the private `photos` bucket under the visitor's pseudonymous id).
Logs: ids, maker and timings only – never names, contacts, image bytes or the code.

No prices anywhere: a maker config with any key that names a price is refused when it is loaded.
"""
import hmac
import ipaddress
import os
import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np
from fastapi import Depends, FastAPI, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from .config import resolve_tz
from .errors import ApiError
from .jobs import JobRunner, photo_path, render_path
from .photos import clean_photo
from .repo import InMemoryRepo, Job, Photo, new_id
from .spend import next_midnight

log = logging.getLogger("ruler.engine.sim")

SIM_PREFIX = "/api/v1/sim/"
SIM_UPLOAD_PATH = re.compile(r"^/api/v1/sim/[^/]+/photos/?$")
MAKERS_DIR = Path(__file__).resolve().parent.parent / "sim" / "makers"
MAKER_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
CODE = re.compile(r"^[A-Z][A-Z0-9-]{1,15}$")             # Q-style model codes, P-style colour codes
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
PRICE_WORDS = re.compile(r"price|cost|mehir|מחיר", re.IGNORECASE)   # מחיר
MAX_CODE_FAILS = 10
CODE_LOCK_S = 600.0
GLOBAL_MAX_FAILS = 30            # T-119: wrong codes from everyone together within GLOBAL_WINDOW_S → pause the demo
GLOBAL_WINDOW_S = 600.0
GLOBAL_PAUSE_S = 600.0
PASS_S = 2 * 3600                # T-119 r2: a code pass lasts this long from the right code
LOCK_KEYS = ("off", "x-real-ip")
KEEP_S = 6 * 3600.0              # a visitor's photos, maps and renders stay in memory this long
MAX_PHOTOS_HELD = 400            # all visitors together (memory bound); the oldest go first
CONSENT_VERSION = "sim-2026-12-24"
ROBOTS = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}
JPEG_HEADERS = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex, nofollow"}
SIM_NS = uuid.UUID("6c1d0b8e-7a3f-4f6e-9d55-1f0d4c7a2b73")    # visitor id → pseudonymous user id (uuid5)
REGIONS = ("north", "centre", "south")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,63}$")
PHONE = re.compile(r"^\+?[0-9][0-9 \-]{6,18}[0-9]$")

# T-141 (D-301): a model's profile -> the painter's (style, handles), passed per render job. flat = slab with the
# engine's default handles (as before: nothing passed); frame = shaker 65 mm with no handle in the picture (D-287);
# handleless = slab with the integrated finger pull; groove = not built yet, slab as before.
PROFILE_LOOK = {"flat": ("slab", None), "frame": ("shaker", "none"), "handleless": ("slab", "integrated"),
                "groove": ("slab", None)}


def profile_look(profile: str) -> tuple[str, str | None]:
    return PROFILE_LOOK.get(profile, ("slab", None))


# ---------------------------------------------------------------- maker config
class MakerInvalid(ValueError):
    pass


def _names(v, where: str) -> dict:
    if not isinstance(v, dict) or set(v) != {"he", "en"} or not all(isinstance(x, str) and 0 < len(x) <= 60 for x in v.values()):
        raise MakerInvalid(f"{where}: needs he and en names (1-60 characters)")
    return {"he": v["he"], "en": v["en"]}


def _no_prices(obj, where="maker") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if PRICE_WORDS.search(str(k)):
                raise MakerInvalid(f"{where}: no prices in a maker config ({k})")
            _no_prices(v, f"{where}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _no_prices(v, f"{where}[{i}]")


def parse_maker(doc: dict, base: Path | None = None) -> dict:
    """A maker config (server/sim/makers/<id>.json) checked and reduced to what the app may see."""
    if not isinstance(doc, dict):
        raise MakerInvalid("maker: not an object")
    _no_prices(doc)
    mid = doc.get("id")
    if not isinstance(mid, str) or not MAKER_ID.match(mid):
        raise MakerInvalid("maker.id: lowercase letters, digits and '-' (2-32)")
    theme = doc.get("theme") or {}
    for k in ("primary", "accent", "background", "text"):
        if not isinstance(theme.get(k), str) or not HEX.match(theme[k]):
            raise MakerInvalid(f"maker.theme.{k}: #RRGGBB")
    models, colours = doc.get("models"), doc.get("colours")
    if not isinstance(models, list) or not 1 <= len(models) <= 24:
        raise MakerInvalid("maker.models: 1-24 models")
    if not isinstance(colours, list) or not 1 <= len(colours) <= 40:
        raise MakerInvalid("maker.colours: 1-40 colours")
    out_models, out_colours, seen = [], [], set()
    for i, m in enumerate(models):
        code = m.get("code") if isinstance(m, dict) else None
        if not isinstance(code, str) or not CODE.match(code) or code in seen:
            raise MakerInvalid(f"maker.models[{i}].code: unique, like Q101")
        seen.add(code)
        prof = m.get("profile", "flat")
        if prof not in ("flat", "frame", "groove", "handleless"):
            raise MakerInvalid(f"maker.models[{i}].profile: flat | frame | groove | handleless")
        if not isinstance(m.get("show_code", True), bool):          # T-141: a made-up code that only repeats the name
            raise MakerInvalid(f"maker.models[{i}].show_code: true or false")
        out_models.append({"code": code, "name": _names(m.get("name"), f"maker.models[{i}].name"), "profile": prof,
                           "image": _image(m.get("image"), base, f"maker.models[{i}].image"),
                           "show_code": m.get("show_code", True)})
    for i, c in enumerate(colours):
        code = c.get("code") if isinstance(c, dict) else None
        if not isinstance(code, str) or not CODE.match(code) or code in seen:
            raise MakerInvalid(f"maker.colours[{i}].code: unique, like P110")
        seen.add(code)
        if not isinstance(c.get("hex"), str) or not HEX.match(c["hex"]):
            raise MakerInvalid(f"maker.colours[{i}].hex: #RRGGBB")
        if not isinstance(c.get("hidden", False), bool):
            raise MakerInvalid(f"maker.colours[{i}].hidden: true or false")
        if c.get("hidden"):                     # kept in the file, never offered: not listed, not renderable, no lead
            continue
        out_colours.append({"code": code, "name": _names(c.get("name"), f"maker.colours[{i}].name"),
                            "hex": c["hex"].upper(), "image": _image(c.get("image"), base, f"maker.colours[{i}].image")})
    if not out_colours:
        raise MakerInvalid("maker.colours: at least one colour not hidden")
    lead = doc.get("lead_colour")              # owner's eye F6: the colour the result opens on (else the first shown)
    if lead is not None and lead not in [c["code"] for c in out_colours]:
        raise MakerInvalid("maker.lead_colour: one of the shown (not hidden) colour codes")
    leads = doc.get("leads") or {"mode": "store"}
    if leads.get("mode") != "store":
        raise MakerInvalid("maker.leads.mode: only 'store' (the demo never sends a lead anywhere)")
    limits = doc.get("limits") or {}
    for k in ("photos_per_day", "renders_per_day"):
        if k in limits and (not isinstance(limits[k], int) or not 0 <= limits[k] <= 100):
            raise MakerInvalid(f"maker.limits.{k}: 0-100")
    return {"id": mid, "name": _names(doc.get("name"), "maker.name"),
            "tagline": _names(doc.get("tagline"), "maker.tagline") if doc.get("tagline") else None,
            "theme": {k: theme[k].upper() for k in ("primary", "accent", "background", "text")},
            "logo": _image(doc.get("logo"), base, "maker.logo"),
            "models": out_models, "colours": out_colours, "limits": {k: limits[k] for k in limits},
            "leads": {"mode": "store"}, "demo_only": bool(doc.get("demo_only", False)),
            "lead_colour": lead or out_colours[0]["code"]}


def _image(v, base: Path | None, where: str) -> str | None:
    """An optional image file next to the config (demo-only assets; only the Formex logo + shown swatches are in git,
    D-240): a plain file name. Raster only: a maker's SVG is rasterised offline first (T-073: downloaded SVG is never
    served or inlined)."""
    if v is None:
        return None
    if not isinstance(v, str) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.(png|jpg|jpeg|webp)$", v):
        raise MakerInvalid(f"{where}: a plain file name (.png .jpg .webp)")
    return v


def _is_raster(b: bytes, kind: str) -> bool:
    return {"image/png": b[:8] == b"\x89PNG\r\n\x1a\n", "image/jpeg": b[:3] == b"\xff\xd8\xff",
            "image/webp": b[:4] == b"RIFF" and b[8:12] == b"WEBP"}[kind]


def load_makers(folder: Path = MAKERS_DIR) -> dict[str, dict]:
    """Every <id>.json in the folder (its file name = its id). A bad file stops the engine (fail closed)."""
    out = {}
    for p in sorted(Path(folder).glob("*.json")):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise MakerInvalid(f"{p.name}: unreadable ({type(e).__name__})")
        m = parse_maker(doc, p.parent)
        if m["id"] != p.stem:
            raise MakerInvalid(f"{p.name}: id must equal the file name")
        m["_dir"] = str(p.parent / m["id"])            # its images, if any: <folder>/<id>/<file>
        out[m["id"]] = m
    return out


def public_maker(m: dict) -> dict:
    return {k: v for k, v in m.items() if not k.startswith("_")}


# ---------------------------------------------------------------- gate, limits, memory stores
def lock_key(mode: str, real_ip: list[str]) -> str | None:
    """T-119: the per-visitor lock key, or None (global cap only). `real_ip` = every X-Real-IP header line as sent."""
    if mode != "x-real-ip" or len(real_ip) != 1:      # off, missing, or doubled (who wrote which?): no key
        return None
    try:
        a = ipaddress.ip_address(real_ip[0].strip())  # one bare address; a list, a port or junk → no key
    except ValueError:
        return None
    if a.version == 6 and a.ipv4_mapped is not None:
        a = a.ipv4_mapped
    if a.version == 4:
        return f"ip4:{a}"
    return f"ip6:{ipaddress.ip_network(f'{a}/64', strict=False)}"


class CodeGate:
    """Constant-time code check; a global cap on wrong codes (T-119) and, with a key, a per-visitor lock (module doc)."""

    def __init__(self, code: str | None, now=time.monotonic, wall=time.time, server_secret: str | None = None):
        self._code = code.encode() if code else None
        self._now, self._wall = now, wall
        # T-119 r3: K never leaves this object; the secret key is only used through HMAC with a label, never raw. The
        # random fallback (no secret key: development / test / staging without Supabase) is per process: with more than
        # one replica it would break passes across replicas.
        k = (hmac.new(server_secret.encode(), b"ruler-sim-pass-k-v1", "sha256").digest() if server_secret
             else os.urandom(32))
        self._pass_key = hmac.new(k, b"sim-pass-v1" + self._code, "sha256").digest() if self._code else None
        self._fails: dict[str, list[float]] = {}
        self._all: list[float] = []                   # every wrong code's time, all visitors (within GLOBAL_WINDOW_S)
        self._paused_until = 0.0
        self._lock = threading.Lock()

    @property
    def on(self) -> bool:
        return self._code is not None

    def _sign(self, maker: str, exp: int) -> str:
        return hmac.new(self._pass_key, f"v1|{maker}|{exp}".encode(), "sha256").hexdigest()[:32]

    def issue_pass(self, maker: str) -> str:
        """T-119 r2: a pass for this maker, PASS_S from now (call only after the right code)."""
        exp = int(self._wall()) + PASS_S
        return f"{maker}.{exp}.{self._sign(maker, exp)}"

    def pass_ok(self, given: str | None, maker: str) -> bool:
        if self._pass_key is None or not given or len(given) > 200:
            return False
        parts = given.split(".")
        if len(parts) != 3 or parts[0] != maker or not parts[1].isdigit():
            return False
        exp, now = int(parts[1]), self._wall()
        if not now < exp <= now + PASS_S + 60:
            return False
        return hmac.compare_digest(parts[2].encode("ascii", "replace"), self._sign(maker, exp).encode())

    def reset(self) -> None:
        """Forget every wrong code and end a pause (tests that send many wrong codes on purpose)."""
        with self._lock:
            self._fails.clear()
            self._all, self._paused_until = [], 0.0

    def check(self, given: str | None, client: str | None) -> None:
        if self._code is None:
            raise ApiError("SIM_OFF")
        t = self._now()
        with self._lock:
            if t < self._paused_until:                    # the whole demo is paused: right codes wait too
                raise ApiError("SIM_CODE_PAUSED", minutes=int(GLOBAL_PAUSE_S // 60))
            fails: list[float] = []
            if client is not None:
                fails = [x for x in self._fails.get(client, []) if t - x < CODE_LOCK_S]
                self._fails[client] = fails
                if len(fails) >= MAX_CODE_FAILS:
                    raise ApiError("SIM_CODE_LOCKED", minutes=int(CODE_LOCK_S // 60))
            ok = given is not None and hmac.compare_digest(given.encode("utf-8", "replace"), self._code)
            if ok:
                return
            self._all = [x for x in self._all if t - x < GLOBAL_WINDOW_S] + [t]
            if len(self._all) >= GLOBAL_MAX_FAILS:
                self._paused_until, self._all = t + GLOBAL_PAUSE_S, []
                log.warning("SIM_CODE_GLOBAL_CAP tripped: %d wrong codes within %d s from all visitors; every sim code "
                            "check answers 429 SIM_CODE_PAUSED for %d s", GLOBAL_MAX_FAILS, int(GLOBAL_WINDOW_S),
                            int(GLOBAL_PAUSE_S))
            if client is not None:
                fails.append(t)
                if len(self._fails) > 10_000:               # memory bound: forget the oldest clients
                    for k in list(self._fails)[:5000]:
                        self._fails.pop(k, None)
            raise ApiError("SIM_CODE")


class DailyCounts:
    """Per (visitor, kind) counts on the app's day."""

    def __init__(self):
        self._n: dict[tuple[str, str, str], int] = {}
        self._lock = threading.Lock()

    def used(self, who: str, kind: str, day: str) -> int:
        with self._lock:
            return self._n.get((who, kind, day), 0)

    def take(self, who: str, kind: str, day: str, limit: int, reason: str, resets: datetime) -> None:
        with self._lock:
            k = (who, kind, day)
            if self._n.get(k, 0) >= limit:
                raise ApiError(reason, resets)
            self._n[k] = self._n.get(k, 0) + 1
            if len(self._n) > 50_000:
                for old in [x for x in self._n if x[2] != day]:
                    self._n.pop(old, None)

    def give_back(self, who: str, kind: str, day: str) -> None:
        with self._lock:
            k = (who, kind, day)
            if self._n.get(k, 0) > 0:
                self._n[k] -= 1


class MemoryStorage:
    """The Storage protocol (cloud/storage.py) in memory: the simulator's photos and renders never touch a disk or a bucket."""

    def __init__(self):
        self._d: dict[tuple[str, str, str], bytes] = {}
        self._lock = threading.Lock()

    def put(self, bucket, owner, path, data: bytes) -> None:
        with self._lock:
            self._d[(bucket, owner, path)] = bytes(data)

    def get(self, bucket, owner, path):
        with self._lock:
            return self._d.get((bucket, owner, path))

    def delete(self, bucket, owner, path) -> int:
        with self._lock:
            return 1 if self._d.pop((bucket, owner, path), None) is not None else 0

    def delete_prefix(self, bucket, owner, prefix) -> int:
        with self._lock:
            ks = [k for k in self._d if k[0] == bucket and k[1] == owner and (k[2] == prefix or k[2].startswith(prefix + "/"))]
            for k in ks:
                del self._d[k]
            return len(ks)

    def delete_owner(self, owner: str) -> int:
        with self._lock:
            ks = [k for k in self._d if k[1] == owner]
            for k in ks:
                del self._d[k]
            return len(ks)

    def count(self) -> int:
        with self._lock:
            return len(self._d)


class SimSpend:
    """The route's own daily spend cap (SIM_DAILY_USD, app day) in front of the engine's spend guard. Reserve checks the
    cap first (SIM_CAP, nothing reserved), then the engine guard (kill switch, app caps). Settle passes through.
    Memory only: after a restart the route's sum starts at 0 again, the engine guard's caps still hold."""

    def __init__(self, inner, cap_usd: float, app_tz, clock):
        self.inner, self.cap, self.app_tz, self.clock = inner, float(cap_usd), app_tz, clock
        self._rows: dict[str, tuple[str, float]] = {}       # ledger id -> (app day, counted usd)
        self._lock = threading.Lock()

    def _day(self, now) -> str:
        return now.astimezone(self.app_tz).date().isoformat()

    def spent_today(self, now=None) -> float:
        d = self._day(now or self.clock())
        with self._lock:
            return sum(v for day, v in self._rows.values() if day == d)

    def capped(self, est_usd: float, now=None) -> bool:
        return self.spent_today(now) + est_usd > self.cap

    def reserve(self, *, user_id, job_id, request_id, service, kind, est_usd, user_tz, now, grace=False):
        with self._lock:
            d = self._day(now)
            spent = sum(v for day, v in self._rows.values() if day == d)
            if spent + float(est_usd) > self.cap:
                raise ApiError("SIM_CAP", next_midnight(now, self.app_tz))
            res = self.inner.reserve(user_id=user_id, job_id=job_id, request_id=request_id, service=service, kind=kind,
                                     est_usd=est_usd, user_tz=user_tz, now=now)
            if not res.repeated:
                self._rows[res.ledger_id] = (d, float(est_usd))
            return res

    def settle(self, ledger_id, actual_usd, ok, now) -> None:
        with self._lock:
            row = self._rows.get(ledger_id)
            if row is not None:                          # the real cost replaces the estimate (a failed call: what it cost)
                self._rows[ledger_id] = (row[0], max(0.0, float(actual_usd or 0.0)))
        self.inner.settle(ledger_id, actual_usd, ok, now)

    def status(self, **kw):
        return self.inner.status(**kw)


def blur_people(bgr: np.ndarray) -> np.ndarray:
    """The stored work image gets the same blur as the model's copy (T-117, owner D-270): faces, framed / printed
    pictures and papers only, within the size caps (cloud/privacy_blur.py). A missing or changed model raises: the
    photo is not stored (BLUR_FAILED)."""
    from . import privacy_blur as PB
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    out, _rep = PB.blur_for_provider(rgb)
    if out.shape != rgb.shape:
        raise RuntimeError("blur changed the image size")
    if np.array_equal(out, rgb):
        return bgr
    return cv2.cvtColor(out, cv2.COLOR_RGB2BGR)


# ---------------------------------------------------------------- leads
@dataclass
class Lead:
    id: str
    maker: str
    visitor: str
    request_id: str
    first_name: str
    contact: str
    contact_kind: str
    region: str
    marketing_opt_in: bool
    model_code: str | None
    colour_code: str | None
    fronts: int
    lang: str
    created_at: datetime
    consent_version: str = CONSENT_VERSION
    photos: list = field(default_factory=list, repr=False)       # work JPEG bytes (memory mode)


class MemoryLeads:
    """SIM_LEADS=memory: kept in this engine only (lost on restart). Never sent anywhere."""

    def __init__(self):
        self._rows: dict[tuple[str, str], Lead] = {}
        self._lock = threading.Lock()

    def add(self, lead: Lead) -> tuple[Lead, bool]:
        with self._lock:
            k = (lead.visitor, lead.request_id)
            if k in self._rows:
                return self._rows[k], False
            self._rows[k] = lead
            return lead, True

    def all(self) -> list[Lead]:
        with self._lock:
            return list(self._rows.values())


class SupabaseLeads:
    """SIM_LEADS=supabase: a row in public.sim_leads (service role only, RLS on, no client policy) and the photos in
    the private `photos` bucket under the visitor's pseudonymous id. Never sent anywhere else."""

    def __init__(self, client, storage):
        self.sb, self.storage = client, storage

    def add(self, lead: Lead) -> tuple[Lead, bool]:
        old = self.sb.select("sim_leads", {"user_id": f"eq.{lead.visitor}", "request_id": f"eq.{lead.request_id}",
                                           "select": "id"})
        if old:
            lead.id = old[0]["id"]
            return lead, False
        paths = []
        for i, data in enumerate(lead.photos):
            p = f"sim-leads/{lead.id}/{i + 1}.jpg"
            self.storage.put("photos", lead.visitor, p, data)
            paths.append(p)
        self.sb.insert("sim_leads", {
            "id": lead.id, "maker": lead.maker, "user_id": lead.visitor, "request_id": lead.request_id,
            "first_name": lead.first_name, "contact": lead.contact, "contact_kind": lead.contact_kind,
            "region": lead.region, "privacy_consent": True, "consent_version": lead.consent_version,
            "marketing_opt_in": lead.marketing_opt_in, "model_code": lead.model_code, "colour_code": lead.colour_code,
            "fronts": lead.fronts, "photo_paths": paths, "lang": lead.lang, "created_at": lead.created_at.isoformat()})
        return lead, True


# ---------------------------------------------------------------- API models
class SimName(BaseModel):
    he: str
    en: str


class SimModel(BaseModel):
    code: str
    name: SimName
    profile: Literal["flat", "frame", "groove", "handleless"]
    image: str | None = Field(None, description="File name of its picture (GET …/assets/{file}); null = drawn by the app")
    show_code: bool = Field(True, description="T-141: false = the app shows the name only (a generic code that would "
                            "only repeat the name); the code is still what a render or lead sends")


class SimColour(BaseModel):
    code: str
    name: SimName
    hex: str
    image: str | None = None


class SimTheme(BaseModel):
    primary: str
    accent: str
    background: str
    text: str


class SimLeft(BaseModel):
    photos: int
    renders: int
    photos_per_day: int
    renders_per_day: int
    resets_at: str


class SimServices(BaseModel):
    auto_map: bool
    render: bool
    capped: bool = Field(description="The route's daily spend cap is reached: new photos can't be mapped today")


class SimConfig(BaseModel):
    id: str
    name: SimName
    tagline: SimName | None = None
    theme: SimTheme
    logo: str | None = Field(None, description="Logo file name (GET …/assets/{file}); null = the name as a word mark")
    models: list[SimModel]
    colours: list[SimColour]
    lead_colour: str = Field(description="The colour code the result opens on (a shown colour; the maker's choice)")
    left: SimLeft | None = Field(None, description="This visitor's photos and previews left today (with X-Sim-Visitor)")
    services: SimServices
    gallery: bool = Field(description="A pre-rendered example gallery is available")
    sim_pass: str | None = Field(None, description="T-119: only when this request carried the right code: send it as "
                                 "X-Sim-Pass on later sim requests instead of the code (2 h, this maker only); it keeps "
                                 "working while too many wrong codes pause the code check")


class SimPhotoOut(BaseModel):
    photo_id: str
    width: int
    height: int
    photos_left: int


class SimMapIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_id: str
    request_id: str


class SimRenderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_id: str
    request_id: str
    colour_code: str = Field(max_length=16)
    model_code: str = Field(max_length=16)


class SimJobError(BaseModel):
    reason: str
    resets_at: str | None = None


class SimJobOut(BaseModel):
    job_id: str
    kind: Literal["auto_map", "render"]
    status: Literal["queued", "running", "done", "failed"]
    photo_id: str
    fronts: int | None = Field(None, description="Auto map: painted fronts found (kept for the lead; the app shows no numbers)")
    outlines: list[list[list[float]]] | None = Field(None, description="T-121: a finished auto map's painted fronts, one "
                                                     "quad each ([top-left, top-right, bottom-right, bottom-left] in work "
                                                     "image px), so a swatch tap can flash exactly the fronts it changes")
    colour_code: str | None = None
    model_code: str | None = None
    error: SimJobError | None = None
    renders_left: int | None = None


class SimLeadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str
    first_name: str = Field(min_length=1, max_length=60)
    contact: str = Field(min_length=3, max_length=254, description="Phone or email")
    region: Literal["north", "centre", "south"]
    privacy_consent: bool = Field(description="Required: only the JSON value true counts")
    marketing_opt_in: bool = Field(False, description="Separate, unticked by default: only the JSON value true counts")
    photo_ids: list[str] = Field(default=[], max_length=3)
    model_code: str | None = Field(None, max_length=16)
    colour_code: str | None = Field(None, max_length=16)
    lang: Literal["he", "en"] = "he"

    @field_validator("privacy_consent", "marketing_opt_in", mode="before")
    @classmethod
    def _strict(cls, v):
        return v is True


class SimLeadOut(BaseModel):
    lead_id: str
    received_at: str
    duplicate: bool


class SimGalleryVariant(BaseModel):
    colour_code: str
    model_code: str | None = None


class SimGalleryKitchen(BaseModel):
    id: str
    variants: list[SimGalleryVariant]


class SimGallery(BaseModel):
    kitchens: list[SimGalleryKitchen]


# ---------------------------------------------------------------- the simulator
class Sim:
    def __init__(self, *, settings, spend, map_provider, render_engine, clock, sleep=time.sleep, makers=None,
                 blur=blur_people, leads=None, gate_clock=time.monotonic):
        s = settings
        self.s, self.clock, self.blur = s, clock, blur
        self.app_tz = resolve_tz(s.app_tz)
        self.makers = makers if makers is not None else load_makers()
        self.gate = CodeGate(s.sim_demo_code, gate_clock, server_secret=s.supabase_secret_key)
        self.counts = DailyCounts()
        self.repo, self.storage = InMemoryRepo(), MemoryStorage()
        self.spend = SimSpend(spend, s.sim_daily_usd, self.app_tz, clock)
        self.map_provider, self.render_engine = map_provider, render_engine
        self.runner = JobRunner(repo=self.repo, storage=self.storage, spend=self.spend, map_provider=map_provider,
                                render_engine=render_engine, settings=s, clock=clock, sleep=sleep)
        self.leads = leads or MemoryLeads()
        self._held: dict[str, tuple[str, float]] = {}        # photo id -> (owner, monotonic time stored)
        self._hlock = threading.Lock()
        self.submit_lock = threading.Lock()
        self.gallery_dir = Path(s.sim_gallery_dir) if s.sim_gallery_dir else None

    # -- helpers
    def day(self) -> tuple[str, datetime]:
        now = self.clock()
        return now.astimezone(self.app_tz).date().isoformat(), next_midnight(now, self.app_tz)

    def limit(self, maker: dict, kind: str) -> int:
        own = maker["limits"].get(f"{kind}_per_day")
        env = self.s.sim_photos_per_day if kind == "photos" else self.s.sim_renders_per_day
        return env if own is None else min(own, env)

    def left(self, maker: dict, who: str) -> SimLeft:
        d, resets = self.day()
        lp, lr = self.limit(maker, "photos"), self.limit(maker, "renders")
        return SimLeft(photos=max(0, lp - self.counts.used(who, "photos", d)),
                       renders=max(0, lr - self.counts.used(who, "renders", d)),
                       photos_per_day=lp, renders_per_day=lr, resets_at=resets.isoformat())

    def user_of(self, maker_id: str, visitor: str | None) -> str:
        try:
            v = str(uuid.UUID(visitor or ""))
        except ValueError:
            raise ApiError("SIM_VISITOR_INVALID")
        return str(uuid.uuid5(SIM_NS, f"{maker_id}:{v}"))

    def hold(self, owner: str, photo_id: str) -> None:
        with self._hlock:
            self._held[photo_id] = (owner, time.monotonic())

    def sweep(self) -> int:
        """Drop photos (with their maps and renders) older than KEEP_S, and the oldest past MAX_PHOTOS_HELD."""
        t = time.monotonic()
        with self._hlock:
            old = [(pid, o) for pid, (o, at) in self._held.items() if t - at > KEEP_S]
            extra = sorted(self._held.items(), key=lambda kv: kv[1][1])[:max(0, len(self._held) - MAX_PHOTOS_HELD)]
            old += [(pid, o) for pid, (o, _) in extra if (pid, o) not in old]
            for pid, _ in old:
                self._held.pop(pid, None)
        for pid, owner in old:
            self.storage.delete_prefix("photos", owner, f"{owner}/{pid}")
            self.storage.delete_prefix("renders", owner, f"{owner}/{pid}")
            self.repo.delete_photo(owner, pid)
        if old:
            log.info("sim sweep dropped %d photos", len(old))
        return len(old)

    def job_out(self, j: Job, renders_left: int | None = None) -> SimJobOut:
        r = j.result or {}
        err = None
        if j.error:
            err = SimJobError(reason=j.error.get("reason") or "SERVER_ERROR", resets_at=j.error.get("resets_at"))
        return SimJobOut(job_id=j.id, kind=j.kind, status=j.status, photo_id=j.photo_id,
                         fronts=r.get("fronts") if j.kind == "auto_map" else None,
                         outlines=self.outlines_of(j.user_id, j.photo_id) if j.kind == "auto_map" and j.status == "done" else None,
                         colour_code=(j.params or {}).get("colour_code"), model_code=(j.params or {}).get("model_code"),
                         error=err, renders_left=renders_left)

    def own_photo(self, owner: str, photo_id: str) -> Photo:
        try:
            pid = str(uuid.UUID(photo_id))
        except ValueError:
            raise ApiError("NOT_FOUND")
        ph = self.repo.get_photo(owner, pid)
        if ph is None:
            raise ApiError("NOT_FOUND")
        return ph

    def fronts_of(self, owner: str, photo_id: str) -> int:
        mv = self.repo.latest_map(owner, photo_id)
        if mv is None:
            return 0
        from .providers import paints
        return sum(1 for f in (mv.map or {}).get("fronts", []) if paints(f))

    def outlines_of(self, owner: str, photo_id: str) -> list[list[list[float]]]:
        """T-121: the quads the render paints (the same `paints` rule as the render engine), rounded to 0.1 px."""
        mv = self.repo.latest_map(owner, photo_id)
        doc = (mv.map or {}) if mv is not None else {}
        if not doc.get("fronts") or not doc.get("lines"):
            return []
        from .providers import paints
        from engine.quads import quads
        try:
            qs = quads({"lines": doc["lines"], "fronts": [f for f in doc["fronts"] if paints(f)]})
            return [[[round(float(x), 1), round(float(y), 1)] for x, y in q] for q in qs.values()
                    if np.isfinite(np.asarray(q, dtype=float)).all()]
        except Exception as e:                                       # noqa: BLE001 – a broken map flashes nothing
            log.warning("sim outlines skipped %s", type(e).__name__)
            return []


def _rid(s: str) -> str:
    try:
        return str(uuid.UUID(s))
    except (ValueError, TypeError, AttributeError):
        raise ApiError("REQUEST_ID_INVALID")


def add_sim_routes(app: FastAPI, sim: Sim, errors: dict, login_ok_key: str) -> None:
    """The /api/v1/sim routes (tag "sim")."""

    def gate(request: Request, maker: str, x_sim_code: str | None = Header(None),
             x_sim_pass: str | None = Header(None)) -> dict:
        if sim.gate.on and sim.gate.pass_ok(x_sim_pass, maker):
            request.scope["ruler.sim.by_code"] = False   # T-119 r2: a valid pass, checked instead of the code
        else:
            client = lock_key(sim.s.sim_lock_key, request.headers.getlist("x-real-ip"))
            sim.gate.check(x_sim_code, client)
            request.scope["ruler.sim.by_code"] = True
        m = sim.makers.get(maker)
        if m is None:
            raise ApiError("NOT_FOUND")
        request.scope[login_ok_key] = True           # the code passed: an early answer may drain the upload in full
        sim.sweep()
        return m

    def visitor(maker: str, x_sim_visitor: str | None = Header(None)) -> str:
        return sim.user_of(maker, x_sim_visitor)

    @app.get("/api/v1/sim/{maker}", response_model=SimConfig, responses=errors, tags=["sim"],
             summary="T-073: the maker's simulator settings (catalogue codes, theme; never prices). X-Sim-Code required")
    def sim_config(request: Request, m: dict = Depends(gate), x_sim_visitor: str | None = Header(None)):
        left = sim.left(m, sim.user_of(m["id"], x_sim_visitor)) if x_sim_visitor else None
        has_gallery = bool(sim.gallery_dir and (sim.gallery_dir / m["id"] / "manifest.json").is_file())
        return SimConfig(**{k: v for k, v in public_maker(m).items() if k in SimConfig.model_fields},
                         left=left, gallery=has_gallery,
                         sim_pass=sim.gate.issue_pass(m["id"]) if request.scope.get("ruler.sim.by_code") else None,
                         services=SimServices(auto_map=bool(sim.map_provider.ready), render=bool(sim.render_engine.ready),
                                              capped=sim.spend.capped(float(sim.s.auto_map_est_usd))))

    @app.get("/api/v1/sim/{maker}/assets/{name}", responses={**errors, 200: {"content": {"image/*": {}}}},
             response_class=Response, tags=["sim"], summary="T-073: a maker's logo or swatch picture (demo assets)")
    def sim_asset(name: str, m: dict = Depends(gate)):
        allowed = {m.get("logo")} | {x.get("image") for x in m["models"] + m["colours"]}
        if name not in allowed - {None}:
            raise ApiError("NOT_FOUND")
        p = Path(m["_dir"]) / name
        if not p.is_file():
            raise ApiError("NOT_FOUND")
        kind = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}[p.suffix.lower()]
        data = p.read_bytes()
        if not _is_raster(data, kind):                          # demo assets come from outside: the bytes must match
            raise ApiError("NOT_FOUND")
        return Response(data, media_type=kind, headers=dict(JPEG_HEADERS))

    @app.post("/api/v1/sim/{maker}/photos", response_model=SimPhotoOut, status_code=201, responses=errors, tags=["sim"],
              summary="T-073: upload a kitchen photo (raw JPEG / PNG / HEIC body); cleaned, faces, pictures and papers blurred, "
                      "held in memory only",
              openapi_extra={"requestBody": {"required": True, "content": {
                  "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                  "image/png": {"schema": {"type": "string", "format": "binary"}},
                  "image/heic": {"schema": {"type": "string", "format": "binary"}}}}})
    async def sim_upload(request: Request, response: Response, m: dict = Depends(gate), owner: str = Depends(visitor),
                         request_id: str = Query(..., description="Client UUID; a repeat returns the same photo"),
                         provider_consent: str = Query("", description="'true' = the visitor tapped the notice that a "
                                                       "blurred copy goes to the AI provider; anything else → 403")):
        rid = _rid(request_id)
        if provider_consent != "true":
            raise ApiError("PROVIDER_CONSENT_REQUIRED")
        again = sim.repo.photo_by_request(owner, rid)
        if again is not None:
            response.status_code = 200
            return SimPhotoOut(photo_id=again.id, width=again.width, height=again.height,
                               photos_left=sim.left(m, owner).photos)
        d, resets = sim.day()
        sim.counts.take(owner, "photos", d, sim.limit(m, "photos"), "SIM_PHOTOS_DAILY", resets)
        try:
            limit = int(sim.s.max_upload_mb * 1024 * 1024)
            chunks, size = [], 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise ApiError("PHOTO_TOO_LARGE", max_mb=int(sim.s.max_upload_mb))
                chunks.append(chunk)
            jpeg, w, h, small = await run_in_threadpool(clean_photo, b"".join(chunks), True, sim.s.max_upload_mb,
                                                        int(sim.s.max_photo_mp * 1_000_000))
            jpeg = await run_in_threadpool(_blurred, sim.blur, jpeg)
        except BaseException:
            sim.counts.give_back(owner, "photos", d)          # nothing stored: the photo does not count
            raise
        ph = Photo(new_id(), owner, owner, w, h, small, rid, sim.clock())
        sim.storage.put("photos", owner, photo_path(owner, ph.id), jpeg)
        sim.repo.add_photo(ph)
        sim.hold(owner, ph.id)
        log.info("sim %s photo %s stored %dx%d", m["id"], ph.id, w, h)
        return SimPhotoOut(photo_id=ph.id, width=w, height=h, photos_left=sim.left(m, owner).photos)

    @app.get("/api/v1/sim/{maker}/photos/{photo_id}/image", responses={**errors, 200: {"content": {"image/jpeg": {}}}},
             response_class=Response, tags=["sim"], summary="T-073: the visitor's own (blurred) work image")
    def sim_photo_image(photo_id: str, m: dict = Depends(gate), owner: str = Depends(visitor)):
        ph = sim.own_photo(owner, photo_id)
        data = sim.storage.get("photos", owner, photo_path(owner, ph.id))
        if data is None:
            raise ApiError("NOT_FOUND")
        return Response(data, media_type="image/jpeg", headers=JPEG_HEADERS)

    @app.post("/api/v1/sim/{maker}/maps", response_model=SimJobOut, status_code=202, responses=errors, tags=["sim"],
              summary="T-073: start the automatic map of a photo (paid: route cap SIM_CAP + the engine's spend guard)")
    def sim_map(response: Response, body: SimMapIn, m: dict = Depends(gate), owner: str = Depends(visitor)):
        rid = _rid(body.request_id)
        ph = sim.own_photo(owner, body.photo_id)
        with sim.submit_lock:
            j = sim.repo.job_by_request(owner, "auto_map", rid)
            if j is not None:
                if j.fingerprint != ph.id:
                    raise ApiError("REQUEST_ID_REUSED")
                response.status_code = 200
                return sim.job_out(j)
            if not sim.map_provider.ready:
                raise ApiError("AUTO_MAP_OFF")
            if sim.repo.auto_map_jobs(owner, ph.id):          # one map per photo (the photo count is the limit)
                done = [x for x in sim.repo.auto_map_jobs(owner, ph.id) if x.status != "failed"]
                if done:
                    response.status_code = 200
                    return sim.job_out(done[-1])
            job_id = new_id()
            est = float(sim.s.auto_map_est_usd)
            try:
                res = sim.spend.reserve(user_id=owner, job_id=job_id, request_id=rid, service=sim.map_provider.service,
                                        kind="map", est_usd=est, user_tz=sim.app_tz, now=sim.clock())
            except ApiError:
                raise
            except Exception as e:                                    # noqa: BLE001 – fail closed, no call
                log.error("sim spend reserve failed %s", type(e).__name__)
                raise ApiError("ENGINE_DOWN")
            if res.repeated:
                raise ApiError("REQUEST_ID_REUSED")
            job = Job(job_id, owner, "auto_map", rid, ph.id, ph.id,
                      {"est_usd": est, "small_override": ph.small_override, "provider_consent": True,
                       "consent_version": CONSENT_VERSION, "sim": m["id"]},
                      ledger_id=res.ledger_id, created_at=sim.clock())
            job, _ = sim.repo.add_job_or_existing(job)
        sim.runner.submit(job)
        return sim.job_out(job)

    @app.post("/api/v1/sim/{maker}/renders", response_model=SimJobOut, status_code=202, responses=errors, tags=["sim"],
              summary="T-073: paint the photo's fronts in a catalogue colour ($0; refused if any pixel outside the fronts changes)")
    def sim_render(response: Response, body: SimRenderIn, m: dict = Depends(gate), owner: str = Depends(visitor)):
        rid = _rid(body.request_id)
        ph = sim.own_photo(owner, body.photo_id)
        colour = next((c for c in m["colours"] if c["code"] == body.colour_code), None)
        model = next((x for x in m["models"] if x["code"] == body.model_code), None)
        if colour is None or model is None:
            raise ApiError("COLOR_INVALID")
        fp = f"{ph.id}|{colour['code']}|{model['code']}"
        with sim.submit_lock:
            j = sim.repo.job_by_request(owner, "render", rid)
            if j is not None:
                if j.fingerprint != fp:
                    raise ApiError("REQUEST_ID_REUSED")
                response.status_code = 200
                return sim.job_out(j, sim.left(m, owner).renders)
            if not sim.render_engine.ready:
                raise ApiError("RENDER_OFF")
            mv = sim.repo.latest_map(owner, ph.id)
            if mv is None:
                raise ApiError("NOT_FOUND")
            d, resets = sim.day()
            sim.counts.take(owner, "renders", d, sim.limit(m, "renders"), "SIM_RENDERS_DAILY", resets)
            job = Job(new_id(), owner, "render", rid, fp, ph.id,
                      {"color": colour["hex"], "map_version": mv.version, "colour_code": colour["code"],
                       "model_code": model["code"], "sim": m["id"], **_look_params(model)}, created_at=sim.clock())
            job, _ = sim.repo.add_job_or_existing(job)
        sim.runner.submit(job)
        return sim.job_out(job, sim.left(m, owner).renders)

    @app.get("/api/v1/sim/{maker}/jobs/{job_id}", response_model=SimJobOut, responses=errors, tags=["sim"],
             summary="T-073: a simulator job's status (poll until done / failed; a failure carries the reason code)")
    def sim_job(job_id: str, m: dict = Depends(gate), owner: str = Depends(visitor)):
        try:
            jid = str(uuid.UUID(job_id))
        except ValueError:
            raise ApiError("NOT_FOUND")
        j = sim.repo.get_job(owner, jid)
        if j is None:
            raise ApiError("NOT_FOUND")
        return sim.job_out(j)

    @app.get("/api/v1/sim/{maker}/jobs/{job_id}/image", responses={**errors, 200: {"content": {"image/jpeg": {}}}},
             response_class=Response, tags=["sim"], summary="T-073: a finished simulator render")
    def sim_job_image(job_id: str, m: dict = Depends(gate), owner: str = Depends(visitor)):
        try:
            jid = str(uuid.UUID(job_id))
        except ValueError:
            raise ApiError("NOT_FOUND")
        j = sim.repo.get_job(owner, jid)
        if j is None or j.kind != "render" or j.status != "done":
            raise ApiError("NOT_FOUND")
        data = sim.storage.get("renders", owner, render_path(owner, j.photo_id, j.id))
        if data is None:
            raise ApiError("NOT_FOUND")
        return Response(data, media_type="image/jpeg", headers=JPEG_HEADERS)

    @app.post("/api/v1/sim/{maker}/leads", response_model=SimLeadOut, status_code=201, responses=errors, tags=["sim"],
              summary="T-073: \"send to a carpenter\": the visitor's details, stored only (never sent anywhere)")
    def sim_lead(response: Response, body: SimLeadIn, m: dict = Depends(gate), owner: str = Depends(visitor)):
        rid = _rid(body.request_id)
        if body.privacy_consent is not True:
            raise ApiError("SIM_CONSENT_REQUIRED")
        name = " ".join(body.first_name.split())
        contact = body.contact.strip()
        kind = "email" if EMAIL.match(contact) else "phone" if PHONE.match(contact) else None
        if not name or kind is None or any(ord(ch) < 32 for ch in name):
            raise ApiError("SIM_LEAD_INVALID")
        codes_m = {x["code"] for x in m["models"]}
        codes_c = {x["code"] for x in m["colours"]}
        if (body.model_code and body.model_code not in codes_m) or (body.colour_code and body.colour_code not in codes_c):
            raise ApiError("SIM_LEAD_INVALID")
        photos, fronts = [], 0
        for pid in dict.fromkeys(body.photo_ids):
            ph = sim.own_photo(owner, pid)
            data = sim.storage.get("photos", owner, photo_path(owner, ph.id))
            if data is not None:
                photos.append(data)
            fronts += sim.fronts_of(owner, ph.id)
        lead = Lead(new_id(), m["id"], owner, rid, name, contact, kind, body.region, body.marketing_opt_in is True,
                    body.model_code, body.colour_code, fronts, body.lang, sim.clock(), photos=photos)
        saved, new = sim.leads.add(lead)
        if not new:
            response.status_code = 200
        log.info("sim %s lead %s stored new=%s photos=%d", m["id"], saved.id, new, len(photos))
        return SimLeadOut(lead_id=saved.id, received_at=saved.created_at.isoformat(), duplicate=not new)

    @app.get("/api/v1/sim/{maker}/gallery", response_model=SimGallery, responses=errors, tags=["sim"],
             summary="T-073: the pre-rendered example kitchens (before + colours), if this engine has them")
    def sim_gallery(m: dict = Depends(gate)):
        return SimGallery(kitchens=[SimGalleryKitchen(**k) for k in _gallery(sim, m)])

    @app.get("/api/v1/sim/{maker}/gallery/{kitchen}/{variant}", responses={**errors, 200: {"content": {"image/jpeg": {}}}},
             response_class=Response, tags=["sim"], summary="T-073: one gallery picture: 'before' or a colour code")
    def sim_gallery_image(kitchen: str, variant: str, m: dict = Depends(gate)):
        k = next((x for x in _gallery(sim, m) if x["id"] == kitchen), None)
        if k is None or (variant != "before" and variant not in {v["colour_code"] for v in k["variants"]}):
            raise ApiError("NOT_FOUND")
        p = sim.gallery_dir / m["id"] / kitchen / f"{variant}.jpg"
        if not p.is_file():
            raise ApiError("NOT_FOUND")
        return Response(p.read_bytes(), media_type="image/jpeg", headers=JPEG_HEADERS)


def _look_params(model: dict) -> dict:
    """T-141: the render job's style + handles for its model; none for the as-before look (flat / groove), so those jobs
    are exactly the old ones."""
    style, handles = profile_look(model["profile"])
    return {} if (style, handles) == ("slab", None) else {"style": style, "handles": handles}


GALLERY_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


def _gallery(sim: Sim, m: dict) -> list[dict]:
    """<SIM_GALLERY_DIR>/<maker>/manifest.json: {"kitchens": [{"id", "variants": [{"colour_code", "model_code"}]}]}.
    Only ids and codes the maker has are listed; a bad manifest lists nothing (logged)."""
    if sim.gallery_dir is None:
        return []
    p = sim.gallery_dir / m["id"] / "manifest.json"
    if not p.is_file():
        return []
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        codes_c = {x["code"] for x in m["colours"]}
        codes_m = {x["code"] for x in m["models"]}
        out = []
        for k in doc.get("kitchens", [])[:8]:
            if not GALLERY_ID.match(str(k.get("id", ""))):
                continue
            vs = [{"colour_code": v["colour_code"], "model_code": v.get("model_code") if v.get("model_code") in codes_m else None}
                  for v in k.get("variants", [])[:6] if v.get("colour_code") in codes_c]
            if vs:
                out.append({"id": k["id"], "variants": vs})
        return out
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
        log.error("sim %s gallery manifest unreadable: %s", m["id"], type(e).__name__)
        return []


def _blurred(blur, jpeg: bytes) -> bytes:
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ApiError("PHOTO_TYPE")
    try:
        out = blur(img)
    except Exception as e:                                       # noqa: BLE001 – fail closed: nothing stored
        log.error("sim blur failed %s", type(e).__name__)
        raise ApiError("BLUR_FAILED")
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ApiError("BLUR_FAILED")
    return buf.tobytes()
