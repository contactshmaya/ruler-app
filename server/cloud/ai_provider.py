"""The one module that calls a paid AI service (app-CLAUDE §0: all AI calls through ai_provider.py).

`AgentMapProvider` = AUTO_MAP_PROVIDER=agent: Yuval's front-mapping agent (our copy in `vendor/yuval/agent/`, the T7
config of `Ruler/tests/run_t7_agent_maps.py`: Opus 5.5, up to 45 turns, verify off, the model's default effort). The
photo goes inline to the Anthropic API only; nothing is uploaded to a file store.

Money (app-CLAUDE §5). The job runner reserves AUTO_MAP_EST_USD before the call and settles with `MapResult.cost_usd`
or `ProviderError.cost_usd` after it, on every path. Inside one map this module keeps **spend ≤ the reservation**
(`max_usd`), so settling a timed-out job at the reservation always covers what was really spent (T-011 QA 2, 3):
- Every turn's real cost is counted from its token usage (Opus 5.5 prices in the agent copy).
- Before a turn, its WORST-CASE cost is computed from the request about to be sent: output = `max_output_tokens`
  (the agent asks for 32,000; we cap it at 12,000 – T7's largest turn was 9,040 – so one turn's output is ≤ $0.24)
  and input = the previous turn's exact prompt tokens + its output + the new tool results (UTF-8 bytes of their
  text, a token is at least one byte, + 5,000 per image: the agent's `fit_size` keeps an image ≤ 4,784 tokens),
  all at the highest input price (cache write). The first turn: bytes of system + tools + text + images.
  A turn is started only if spend + that worst case ≤ `max_usd` (else ProviderError "map_cap").
- Any failure after the API accepted the request (a read timeout, a dropped stream, an error event mid-reply, a
  reply we cannot read, the hard deadline) is charged at that worst case – fail closed (T-011 QA 1). Any error
  once the stream is open counts as accepted. Only a request the API REJECTED before any response costs $0: a
  connection error (not a timeout) or an HTTP error status (4xx / 5xx). Of those, connection errors and 408/429/5xx/529 are retried at most `turn_retries` times
  (default 1); nothing else is ever retried.
- Hard deadline (T-011 QA 3): each request gets the time left as its read timeout, and the stream is read event by
  event and closed as soon as the provider's deadline (MAP_TIMEOUT_S − 5 s) passes, so no turn runs on unseen
  after the job's own timeout.
- A model refusal, a reply cut at max_tokens or a run without a checked map → ProviderError (job PROVIDER_DOWN).
`turn_guard` (optional, development only): an object with `before(est_usd)` / `after(usd)` called around every
turn – the dev check script passes the gatekeeper budget guard here (D-93).

Secrets: the key is read only from the environment variable named by `api_key_env` (ANTHROPIC_API_KEY); errors and
logs name the variable, never its value, and never carry the API's error text, the photo or the map.
"""
import json
import logging
import time

from .providers import MapResult, NotConfigured, ProviderError

log = logging.getLogger("ruler.engine.ai")

KEY_ENV = "ANTHROPIC_API_KEY"
MODEL = "claude-opus-5-5"            # T7 config (run_t7_agent_maps.py)
MAX_TURNS = 45
MAX_OUTPUT_TOKENS = 12_000           # cap on the agent's 32,000 (T7 max per turn 9,040)
IMAGE_TOKENS = 5_000                 # ≥ the agent's 4,784-token image limit
BLOCK_TOKENS = 50                    # framing per content block / message (generous)
RETRY_STATUS = (408, 429, 500, 502, 503, 504, 529)


class AgentStop(Exception):
    """Stops the agent before or during a turn; `what` is a short code, safe to log."""

    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


def _classify(e: Exception) -> str:
    """'retry' / 'rejected' = the API refused the request before any work ($0); 'charged' = anything else (the
    request may have been accepted and worked on: fail closed)."""
    try:
        import anthropic
    except ImportError:                                    # pragma: no cover – package is pinned (D-95)
        return "charged"
    if isinstance(e, anthropic.APITimeoutError):
        return "charged"
    if isinstance(e, anthropic.APIConnectionError):        # raised only before response headers
        return "retry"
    if isinstance(e, anthropic.APIStatusError):
        code = getattr(e, "status_code", None)
        if isinstance(code, int) and 400 <= code < 600:    # an HTTP error reply; a mid-stream error event is 200
            return "retry" if code in RETRY_STATUS else "rejected"
    return "charged"


def _tokens_bound(blocks) -> int:
    """Upper bound of the prompt tokens of some content (text: UTF-8 bytes; images: IMAGE_TOKENS each)."""
    n = 0
    if isinstance(blocks, str):
        return len(blocks.encode("utf-8")) + BLOCK_TOKENS
    for b in blocks or []:
        if isinstance(b, dict) and b.get("type") == "image":
            n += IMAGE_TOKENS + BLOCK_TOKENS
        elif isinstance(b, dict) and b.get("type") == "tool_result":
            n += _tokens_bound(b.get("content")) + BLOCK_TOKENS + len(str(b.get("tool_use_id", "")))
        elif isinstance(b, dict):
            n += len(json.dumps(b, ensure_ascii=False).encode("utf-8")) + BLOCK_TOKENS
        else:
            n += len(str(b).encode("utf-8")) + BLOCK_TOKENS
    return n


class _Meter:
    """Spend and time of one map."""

    def __init__(self, *, prices, max_usd, max_output_tokens, timeout_s, turn_retries, turn_guard, sleep, clock):
        self.prices, self.max_usd, self.max_out = prices, float(max_usd), int(max_output_tokens)
        self.turn_retries, self.guard, self.sleep, self.clock = int(turn_retries), turn_guard, sleep, clock
        self.t0 = clock()
        self.deadline = self.t0 + float(timeout_s)
        self.spent, self.turns, self.retries = 0.0, 0, 0
        self.prev_prompt, self.prev_out, self.prev_n = None, 0, 0     # exact tokens of the last answered turn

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

    def worst_case(self, kw) -> float:
        """Upper bound of what the request in `kw` can cost."""
        msgs = kw.get("messages") or []
        if self.prev_prompt is None:
            tok = (_tokens_bound(kw.get("system") or "") + _tokens_bound(kw.get("tools") or [])
                   + sum(_tokens_bound(m.get("content")) for m in msgs))
        else:                     # the previous prompt + its answer (exact) + what was added after the answer
            tok = self.prev_prompt + self.prev_out + sum(_tokens_bound(m.get("content")) + BLOCK_TOKENS
                                                         for m in msgs[self.prev_n + 1:])
        tok += BLOCK_TOKENS * (len(msgs) + 2)
        p = self.prices
        return (tok * max(p["in"], p["cache_write"], p["cache_read"]) + int(kw["max_tokens"]) * p["out"]) / 1e6

    def gate(self, worst: float, min_turn_s: float) -> float:
        """Before a request: money and time left? → the request's timeout in seconds."""
        if self.spent + worst > self.max_usd + 1e-9:
            raise AgentStop("map_cap")
        left = self.remaining()
        if left < min_turn_s:
            raise AgentStop("deadline")
        if self.guard is not None:
            self.guard.before(worst)                   # BudgetStop here → this turn is never sent
        return left


class _Turn:
    """Context manager standing in for `client.messages.stream(...)`: runs one guarded model turn."""

    def __init__(self, client, meter, min_turn_s, kw):
        self.client, self.m, self.min_turn_s = client, meter, min_turn_s
        self.kw = dict(kw, max_tokens=min(int(kw.get("max_tokens", meter.max_out)), meter.max_out))
        self.msg, self.accepted = None, False

    def _read(self, left):
        """One request; the stream is read event by event and closed when the hard deadline passes."""
        self.accepted = False
        with self.client.messages.stream(timeout=left, **self.kw) as st:
            self.accepted = True                                      # response headers in: the API took it
            for _event in st:
                if self.m.remaining() <= 0:
                    close = getattr(st, "close", None)
                    if close:
                        close()
                    raise AgentStop("deadline")
            return st.get_final_message()

    def __enter__(self):
        m = self.m
        worst = m.worst_case(self.kw)
        for attempt in range(m.turn_retries + 1):
            left = m.gate(worst, self.min_turn_s)
            try:
                msg = self._read(left)
            except AgentStop:
                m.charge(worst)                                       # stopped mid-reply: assume the worst
                raise
            except Exception as e:                                    # noqa: BLE001
                kind = "charged" if self.accepted else _classify(e)
                if kind == "charged":
                    m.charge(worst)                                   # accepted, then failed: fail closed
                    raise AgentStop("turn_failed") from None
                if kind == "retry" and attempt < m.turn_retries:
                    m.retries += 1
                    m.sleep(min(2.0 * (attempt + 1), max(0.0, m.remaining() - self.min_turn_s)))
                    continue
                raise AgentStop("api_unavailable" if kind == "retry" else "api_error") from None
            break
        try:
            usd = m.cost(msg.usage)
            u = msg.usage
            prompt = (u.input_tokens + (getattr(u, "cache_creation_input_tokens", 0) or 0)
                      + (getattr(u, "cache_read_input_tokens", 0) or 0))
            out = int(u.output_tokens)
        except Exception:                                             # noqa: BLE001 – no usage: assume the worst
            m.charge(worst)
            raise AgentStop("malformed_reply") from None
        m.charge(usd)
        m.turns += 1
        m.prev_prompt, m.prev_out, m.prev_n = prompt, out, len(self.kw.get("messages") or [])
        if getattr(msg, "stop_reason", None) == "refusal":
            raise AgentStop("refusal")
        if getattr(msg, "stop_reason", None) == "max_tokens":
            raise AgentStop("max_tokens")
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
                 verify: bool = False, effort: str | None = None, max_usd: float = 1.5,
                 max_output_tokens: int = MAX_OUTPUT_TOKENS,
                 timeout_s: float = 295.0, min_turn_s: float = 10.0, turn_retries: int = 1, client_factory=None,
                 turn_guard=None, sleep=time.sleep, clock=time.monotonic):
        import os
        self.env = os.environ if env is None else env
        self.api_key_env, self.model, self.max_turns = api_key_env, model, int(max_turns)
        self.verify, self.effort = bool(verify), effort
        self.max_usd, self.max_output_tokens, self.timeout_s = float(max_usd), int(max_output_tokens), float(timeout_s)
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
        meter = _Meter(prices=A.PRICES[model], max_usd=self.max_usd, max_output_tokens=self.max_output_tokens,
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
