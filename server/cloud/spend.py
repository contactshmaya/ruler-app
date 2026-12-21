"""Server spend guard (design `product-governance/design/2026-11-28_server-spend-guard.md`, caps D-11).

Every paid call: `reserve` → call → `settle`. Checks in order: kill switch · user's automatic maps today (5 by D-196, user's
own midnight) · app spend today ($10, Israel day) · app spend this month ($200, Israel month). Any "no" raises
ApiError with the reason code and when the limit ends. A repeated (user, request id) returns the first reservation
(a double tap or a retry is charged once) – but only while the kill switch is off: the kill switch is checked first,
so nothing at all gets through once it is on (T-006 finding 5). And only for the same job while that reservation is
still open (T-030, billing review B1): a settled / failed row or another job id → REQUEST_ID_REUSED, so a request id
reused after its job was deleted can never start an unrecorded paid call. Anything unexpected → the caller fails
closed (ENGINE_DOWN, no call).

`ceiling` (T-030, billing review B2): the engine's env settings (SPEND_KILL_SWITCH, CAP_*) sent with each call in
Supabase mode; the stricter of the guard's own limits and the ceiling applies.

User's day after a time-zone change (T-006 finding 7): each ledger row keeps the time zone it was made in, and a map
counts toward "today" while it is today in EITHER that zone or the user's current one. So changing the zone can
never free up quota early (it can only keep a map counted a little longer); the reset time shown is when the last
counted map stops counting (the user's next midnight when none is counted).

`InMemorySpendGuard` implements the design exactly, with one lock serialising reservations (the Postgres version uses
pg_advisory_xact_lock). It forgets everything on restart, so config.py refuses it in production.
TODO(spend-supabase): `SupabaseSpendGuard` calling billing.reserve / billing.settle (SQL in the design) – needs an
HTTP client package, awaiting the owner.

D-151 (owner 12-17), grace for a started job: `reserve(..., grace=True)` skips ONLY the user's daily map count (kill
switch and the app's day / month caps still apply). The engine (api.py `started_job`) decides when a job is started;
the grace map is counted like any other (it keeps the user at 0 left until their midnight).

One deliberate difference from the design text, on the safe side: money actually charged on a *failed* call
(`actual_usd > 0`) also counts toward the app caps (the design sums reserved + settled only).
"""
import threading
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
from typing import Protocol

from .errors import ApiError
from .repo import new_id

ALERT_STEP_USD = 100.0


@dataclass
class LedgerRow:
    id: str
    user_id: str
    job_id: str
    request_id: str
    service: str
    kind: str
    est_usd: float
    created_at: datetime
    actual_usd: float | None = None
    status: str = "reserved"          # reserved | settled | failed
    settled_at: datetime | None = None
    user_tz: tzinfo | None = None     # the user's time zone when the row was made (finding 7)

    def cost(self) -> float:
        if self.status == "failed":
            return self.actual_usd or 0.0
        return self.est_usd if self.actual_usd is None else self.actual_usd


@dataclass
class Reservation:
    ledger_id: str
    maps_left_today: int
    user_resets_at: datetime
    repeated: bool


@dataclass
class Limits:
    kill_switch: bool
    per_user_daily_maps: int
    daily_usd: float
    monthly_usd: float


class SpendGuard(Protocol):
    def reserve(self, *, user_id: str, job_id: str, request_id: str, service: str, kind: str, est_usd: float,
                user_tz: tzinfo, now: datetime, grace: bool = False) -> Reservation: ...
    def settle(self, ledger_id: str, actual_usd: float, ok: bool, now: datetime) -> None: ...
    def status(self, *, user_id: str | None, user_tz: tzinfo, now: datetime) -> dict: ...


def next_midnight(now: datetime, tz: tzinfo) -> datetime:
    local = now.astimezone(tz)
    nxt = datetime.combine(local.date() + timedelta(days=1), time(0), tz)
    return nxt


def next_month_start(now: datetime, tz: tzinfo) -> datetime:
    local = now.astimezone(tz)
    y, m = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
    return datetime(y, m, 1, tzinfo=tz)


class InMemorySpendGuard:
    def __init__(self, limits: Limits, app_tz: tzinfo):
        self.limits, self.app_tz = limits, app_tz
        self._rows: dict[str, LedgerRow] = {}
        self._by_req: dict[tuple[str, str], str] = {}
        self._lock = threading.Lock()
        self.alerts: list[dict] = []
        self._alerted: set = set()

    # -- helpers (call with the lock held)
    def _user_day(self, user_id, user_tz, now) -> tuple[int, datetime]:
        """(maps counted today, when that count is sure to be back to 0). See the module note on time-zone changes."""
        same_day = lambda tz, r: r.created_at.astimezone(tz).date() == now.astimezone(tz).date()
        drops = []                                   # when each counted map stops counting
        for r in self._rows.values():
            if r.user_id != user_id or r.kind != "map" or r.status == "failed":
                continue
            own = r.user_tz or user_tz
            ends = ([next_midnight(now, user_tz)] if same_day(user_tz, r) else []) + \
                   ([next_midnight(now, own)] if same_day(own, r) else [])
            if ends:
                drops.append(max(ends))
        return len(drops), (max(drops) if drops else next_midnight(now, user_tz))

    def _user_maps_today(self, user_id, user_tz, now) -> int:
        return self._user_day(user_id, user_tz, now)[0]

    def _spend(self, now, monthly: bool) -> float:
        loc = now.astimezone(self.app_tz)
        def same(r):
            c = r.created_at.astimezone(self.app_tz)
            return (c.year, c.month) == (loc.year, loc.month) if monthly else c.date() == loc.date()
        return sum(r.cost() for r in self._rows.values() if same(r))

    def _effective(self, ceiling: Limits | None) -> Limits:
        """The stricter of the guard's own limits and a ceiling (T-030: the engine's env settings sent with each
        call in Supabase mode; the SQL does the same with p_env_*). No ceiling = the guard's own limits."""
        L = self.limits
        if ceiling is None:
            return L
        pick = lambda own, env: own if env is None else min(own, env)   # noqa: E731
        return Limits(bool(L.kill_switch or ceiling.kill_switch), pick(L.per_user_daily_maps, ceiling.per_user_daily_maps),
                      pick(L.daily_usd, ceiling.daily_usd), pick(L.monthly_usd, ceiling.monthly_usd))

    def _refusal(self, *, user_id, user_tz, now, est_usd, L: Limits | None = None) -> ApiError | None:
        L = L or self.limits
        if L.kill_switch:
            return ApiError("KILL")
        if user_id is not None:
            used, resets = self._user_day(user_id, user_tz, now)
            if used >= L.per_user_daily_maps:
                return ApiError("USER_DAILY", resets, limit=L.per_user_daily_maps)
        if self._spend(now, False) + est_usd > L.daily_usd:
            return ApiError("APP_DAILY", next_midnight(now, self.app_tz))
        if self._spend(now, True) + est_usd > L.monthly_usd:
            return ApiError("APP_MONTHLY", next_month_start(now, self.app_tz))
        return None

    # -- API
    def reserve(self, *, user_id, job_id, request_id, service, kind, est_usd, user_tz, now, grace=False,
                ceiling: Limits | None = None) -> Reservation:
        with self._lock:
            L = self._effective(ceiling)
            if L.kill_switch:                                    # before the repeat check (finding 5)
                raise ApiError("KILL")
            key = (user_id, request_id)
            if key in self._by_req:
                # T-030 (billing B1): the same reservation only for the same job while it is still open. A settled /
                # failed row, or another job (the first one was deleted with its photo), never covers a new paid call.
                old = self._rows[self._by_req[key]]
                if old.job_id != job_id or old.status != "reserved":
                    raise ApiError("REQUEST_ID_REUSED")
                used, resets = self._user_day(user_id, user_tz, now)
                return Reservation(old.id, max(0, L.per_user_daily_maps - used), resets, True)
            # D-151 grace: the user's daily count is not checked; kill switch and app caps are
            stop = self._refusal(user_id=user_id if kind == "map" and not grace else None, user_tz=user_tz, now=now,
                                 est_usd=est_usd, L=L)
            if stop:
                raise stop
            row = LedgerRow(new_id(), user_id, job_id, request_id, service, kind, float(est_usd), now, user_tz=user_tz)
            self._rows[row.id] = row
            self._by_req[key] = row.id
            used, resets = self._user_day(user_id, user_tz, now)
            return Reservation(row.id, max(0, L.per_user_daily_maps - used), resets, False)

    def settle(self, ledger_id, actual_usd, ok, now) -> None:
        with self._lock:
            r = self._rows.get(ledger_id)
            if r is None or r.status != "reserved":
                return
            before = self._spend(now, True) - r.cost()           # the month without this call
            r.actual_usd, r.status, r.settled_at = float(actual_usd), ("settled" if ok else "failed"), now
            after = before + r.cost()                            # ... with its real cost
            loc = now.astimezone(self.app_tz)
            month = (loc.year, loc.month)
            for step in range(int(before // ALERT_STEP_USD) + 1, int(after // ALERT_STEP_USD) + 1):
                self._alert(month, "usage_100", step * ALERT_STEP_USD, now)
            if after >= self.limits.monthly_usd:
                self._alert(month, "monthly_cap", round(after, 2), now)

    def _alert(self, month, level, amount, now) -> None:
        """One alert per (month, level, step) – never a repeat (lock held)."""
        key = (month, level, amount if level == "usage_100" else None)
        if key not in self._alerted:
            self._alerted.add(key)
            self.alerts.append({"level": level, "amount_usd": amount, "created_at": now})

    def expire_stale(self, now: datetime, max_age: timedelta = timedelta(hours=1)) -> int:
        """Nightly job: reservations older than max_age (engine died mid-call) → failed at est_usd (fail closed)."""
        n = 0
        with self._lock:
            for r in self._rows.values():
                if r.status == "reserved" and now - r.created_at > max_age:
                    r.status, r.actual_usd, r.settled_at = "failed", r.est_usd, now
                    n += 1
        return n

    def status(self, *, user_id, user_tz, now, ceiling: Limits | None = None) -> dict:
        """For the banner (architecture §4): paused reason + until when; the user's maps left today."""
        with self._lock:
            L = self._effective(ceiling)
            stop = self._refusal(user_id=None, user_tz=user_tz, now=now, est_usd=0.0, L=L)
            if stop is None and self._spend(now, False) >= L.daily_usd:
                stop = ApiError("APP_DAILY", next_midnight(now, self.app_tz))
            if stop is None and self._spend(now, True) >= L.monthly_usd:
                stop = ApiError("APP_MONTHLY", next_month_start(now, self.app_tz))
            out = {"paused": stop.reason if stop else None,
                   "paused_until": stop.resets_at.isoformat() if stop and stop.resets_at else None}
            if user_id is not None:
                used, resets = self._user_day(user_id, user_tz, now)
                out["maps_left_today"] = max(0, L.per_user_daily_maps - used)
                out["maps_per_day"] = L.per_user_daily_maps
                out["maps_reset_at"] = resets.isoformat()
            return out

    # test / admin view
    def rows(self) -> list[LedgerRow]:
        with self._lock:
            return list(self._rows.values())
