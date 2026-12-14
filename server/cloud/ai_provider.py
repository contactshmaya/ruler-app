"""The one module that calls a paid AI service (app-CLAUDE §0: all AI calls through ai_provider.py).

`AgentMapProvider` = AUTO_MAP_PROVIDER=agent: Yuval's front-mapping agent (our copy in `vendor/yuval/agent/`, the T7
config of `Ruler/tests/run_t7_agent_maps.py`: Opus 5.5, up to 45 turns, verify off, the model's default effort). The
photo goes inline to the Anthropic API only; nothing is uploaded to a file store.

Money (app-CLAUDE §5). The job runner reserves AUTO_MAP_EST_USD before the call and settles with `MapResult.cost_usd`
or `ProviderError.cost_usd` after it, on every path. Inside one map this module also:
- counts the real cost of every model turn from its token usage (Opus 5.5 prices in the agent copy);
- refuses to START a turn when the map's spend + one turn's upper estimate (`est_turn_usd`) would pass the reserved
  amount (`max_usd`), or when too little time is left before the job timeout → ProviderError with what was spent;
- a turn that timed out or came back unreadable is counted at `est_turn_usd` (assume charged, fail closed);
- a request the API rejected before any work (connection refused, 429, 5xx, overloaded) is retried at most
  `turn_retries` times (default 1, nothing was charged for it); never a loop, never a retry after a charged turn;
- a model refusal (`stop_reason` "refusal") or a reply without a checked map → ProviderError (job PROVIDER_DOWN).
`turn_guard` (optional, development only): an object with `before(est_usd)` / `after(usd)` called around every
turn – the dev check script passes the gatekeeper budget guard here (D-93).

Secrets: the key is read only from the environment variable named by `api_key_env` (ANTHROPIC_API_KEY); errors and
logs name the variable, never its value, and never carry the API's error text, the photo or the map.
"""
import logging
import time

from .providers import MapResult, NotConfigured, ProviderError

log = logging.getLogger("ruler.engine.ai")

KEY_ENV = "ANTHROPIC_API_KEY"
MODEL = "claude-opus-5-5"            # T7 config (run_t7_agent_maps.py)
MAX_TURNS = 45
TRANSIENT_STATUS = (408, 429, 500, 502, 503, 504, 529)


class AgentStop(Exception):
    """Stops the agent before or during a turn; `what` is a short code, safe to log."""

    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


def _classify(e: Exception) -> str:
    """'timeout' (maybe charged), 'transient' (rejected before any work, not charged) or 'fatal'."""
    try:
        import anthropic
    except ImportError:                                    # pragma: no cover – package is pinned (D-95)
        return "fatal"
    if isinstance(e, anthropic.APITimeoutError):
        return "timeout"
    if isinstance(e, anthropic.APIConnectionError):
        return "transient"
    if isinstance(e, anthropic.APIStatusError) and getattr(e, "status_code", None) in TRANSIENT_STATUS:
        return "transient"
    return "fatal"


class _Meter:
    """Spend and time of one map."""

    def __init__(self, *, prices, est_turn_usd, max_usd, timeout_s, turn_retries, turn_guard, sleep, clock):
        self.prices, self.est_turn, self.max_usd = prices, float(est_turn_usd), float(max_usd)
        self.turn_retries, self.guard, self.sleep, self.clock = int(turn_retries), turn_guard, sleep, clock
        self.t0 = clock()
        self.deadline = self.t0 + float(timeout_s)
        self.spent, self.turns, self.retries = 0.0, 0, 0

    def remaining(self) -> float:
        return self.deadline - self.clock()

    def charge(self, usd: float) -> None:
        self.spent += usd
        if self.guard is not None:
            self.guard.after(usd)

    def cost(self, usage) -> float:
        p = self.prices
        return (usage.input_tokens * p["in"] + usage.output_tokens * p["out"]
                + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * p["cache_write"]
                + (getattr(usage, "cache_read_input_tokens", 0) or 0) * p["cache_read"]) / 1e6

    def gate(self, min_turn_s: float) -> float:
        """Before a request: money and time left? → the request's timeout in seconds."""
        if self.spent + self.est_turn > self.max_usd + 1e-9:
            raise AgentStop("map_cap")
        left = self.remaining()
        if left < min_turn_s:
            raise AgentStop("deadline")
        if self.guard is not None:
            self.guard.before(self.est_turn)           # BudgetStop here → this turn is never sent
        return left


class _Turn:
    """Context manager standing in for `client.messages.stream(...)`: runs one guarded model turn."""

    def __init__(self, client, meter, min_turn_s, kw):
        self.client, self.m, self.min_turn_s, self.kw = client, meter, min_turn_s, kw
        self.msg = None

    def __enter__(self):
        m = self.m
        for attempt in range(m.turn_retries + 1):
            left = m.gate(self.min_turn_s)
            try:
                with self.client.messages.stream(timeout=left, **self.kw) as st:
                    msg = st.get_final_message()
            except Exception as e:                                    # noqa: BLE001
                kind = _classify(e)
                if kind == "timeout":
                    m.charge(m.est_turn)                              # the model may have worked: assume charged
                    raise AgentStop("turn_timeout") from None
                if kind == "transient" and attempt < m.turn_retries:
                    m.retries += 1
                    m.sleep(min(2.0 * (attempt + 1), max(0.0, m.remaining() - self.min_turn_s)))
                    continue
                raise AgentStop("api_error" if kind == "fatal" else "api_unavailable") from None
            break
        try:
            usd = m.cost(msg.usage)
        except Exception:                                             # noqa: BLE001 – no usage: assume charged
            m.charge(m.est_turn)
            raise AgentStop("malformed_reply") from None
        m.charge(usd)
        m.turns += 1
        if getattr(msg, "stop_reason", None) == "refusal":
            raise AgentStop("refusal")
        if not isinstance(getattr(msg, "content", None), list):
            raise AgentStop("malformed_reply")
        self.msg = msg
        return self

    def get_final_message(self):
        return self.msg

    def __exit__(self, *exc):
        return False


class _GuardedClient:
    """Duck-typed client for the agent's run_agent: only `messages.stream` exists, and every call is guarded."""

    def __init__(self, client, meter, min_turn_s):
        class _Messages:
            def stream(self, **kw):
                return _Turn(client, meter, min_turn_s, kw)

        self.messages = _Messages()


def _default_client(api_key: str):
    import anthropic
    return anthropic.Anthropic(api_key=api_key, max_retries=0)       # retries are ours (bounded, see above)


class AgentMapProvider:
    """AUTO_MAP_PROVIDER=agent. `ready` = the key variable is set and the `anthropic` package loads."""
    name, service = "agent", "anthropic_opus"

    def __init__(self, *, env=None, api_key_env: str = KEY_ENV, model: str = MODEL, max_turns: int = MAX_TURNS,
                 verify: bool = False, effort: str | None = None, max_usd: float = 1.0, est_turn_usd: float = 0.15,
                 timeout_s: float = 175.0, min_turn_s: float = 10.0, turn_retries: int = 1, client_factory=None,
                 turn_guard=None, sleep=time.sleep, clock=time.monotonic):
        import os
        self.env = os.environ if env is None else env
        self.api_key_env, self.model, self.max_turns = api_key_env, model, int(max_turns)
        self.verify, self.effort = bool(verify), effort
        self.max_usd, self.est_turn_usd, self.timeout_s = float(max_usd), float(est_turn_usd), float(timeout_s)
        self.min_turn_s, self.turn_retries = float(min_turn_s), int(turn_retries)
        self.client_factory, self.turn_guard, self.sleep, self.clock = client_factory, turn_guard, sleep, clock

    @classmethod
    def from_settings(cls, settings, env=None) -> "AgentMapProvider":
        """Spend per map ≤ the reservation (AUTO_MAP_EST_USD); stop 5 s before the job's MAP_TIMEOUT_S."""
        return cls(env=env, max_usd=settings.auto_map_est_usd, timeout_s=max(1.0, settings.map_timeout_s - 5.0))

    @property
    def ready(self) -> bool:
        if not self.env.get(self.api_key_env):
            return False
        if self.client_factory is not None:
            return True
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    def auto_map(self, image_bgr) -> MapResult:
        key = self.env.get(self.api_key_env)
        if not key:
            raise NotConfigured(f"{self.api_key_env} is not set")
        from vendor.yuval.agent import agent as A
        model = A.SHORT.get(self.model, self.model)
        meter = _Meter(prices=A.PRICES[model], est_turn_usd=self.est_turn_usd, max_usd=self.max_usd,
                       timeout_s=self.timeout_s, turn_retries=self.turn_retries, turn_guard=self.turn_guard,
                       sleep=self.sleep, clock=self.clock)
        try:
            client = (self.client_factory or _default_client)(key)
        except Exception as e:                                        # noqa: BLE001
            raise ProviderError(f"client: {type(e).__name__}", 0.0) from None
        del key
        try:
            spec, rep = A.run_agent(image_bgr, _GuardedClient(client, meter, self.min_turn_s), self.max_turns,
                                    log=lambda _s: None, model=model, verify=self.verify, effort=self.effort)
        except AgentStop as e:
            self._log("stopped", meter, e.what)
            raise ProviderError(f"agent stopped: {e.what}", round(meter.spent, 6)) from None
        except Exception as e:                                        # noqa: BLE001 – the guard's BudgetStop too
            self._log("error", meter, type(e).__name__)
            raise ProviderError(f"agent error: {type(e).__name__}", round(meter.spent, 6)) from None
        if spec is None:
            self._log("no_map", meter, "no checked map")
            raise ProviderError("agent stopped: no_map", round(meter.spent, 6))
        cfg = spec.get("config")
        if isinstance(cfg, dict) and cfg.get("light_box"):
            try:                                                      # as agent.main did: light colour for the renderer
                L = A.light_from_box(image_bgr, cfg["light_box"])
                cfg["light"] = {"U": L, "B": L}
            except Exception:                                         # noqa: BLE001 – optional
                pass
        info = {"model": model, "turns": meter.turns, "tool_calls": rep.get("tool_calls"),
                "finished": bool(rep.get("finished")), "retries": meter.retries, "tokens": rep.get("tokens"),
                "seconds": round(meter.clock() - meter.t0, 1), "agent_cost_usd": rep.get("cost_usd"),
                "notes": rep.get("notes", "")}
        self._log("done", meter, "finished" if info["finished"] else "unfinished")
        return MapResult(spec, round(meter.spent, 6), info)

    @staticmethod
    def _log(status, meter, what):
        log.info("agent map %s (%s) turns=%d retries=%d cost=%.3f s=%.1f", status, what, meter.turns, meter.retries,
                 meter.spent, meter.clock() - meter.t0)
