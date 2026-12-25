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
- Budget relay (D-172, `product-governance/vault/INTERFACE.md`): when RULER_RELAY is set, the client talks to
  `RULER_RELAY/anthropic` with the header `x-ruler-task` (RULER_TASK, else "ruler-app-auto-map") and no key of ours
  (the relay puts in its own; this module then reads no key at all). The relay's refusal is HTTP 402 with
  `error.type == "ruler_relay"`: a budget stop – never retried, the map stops with ProviderError
  "agent stopped: relay_budget", and that turn costs $0 here (the relay did not send it on). The relay's message text
  is never logged. A 402 of any other type is an ordinary rejection, as before. Without RULER_RELAY: the key path.
- Hard deadline (T-011 QA 3): each request gets the time left as its read timeout, and the stream is read event by
  event and closed as soon as the provider's deadline (MAP_TIMEOUT_S − 5 s) passes, so no turn runs on unseen
  after the job's own timeout.
- A model refusal, a reply cut at max_tokens or a run without a checked map → ProviderError (job PROVIDER_DOWN).
- T-094: a stop at the hard deadline AFTER the agent stored a checked map (check_map OK, `ws.map`) returns that map
  with info `finished: False, reason: "deadline"`, at the same spend the stop counted (the cut turn at its worst
  case); without a checked map it is still ProviderError "agent stopped: deadline". Every other stop is unchanged.
  A run that used all its turns with a checked map is returned as before, now with `reason: "turns"`.
- T-094 trace: `MapResult.info["trace"]` / `ProviderError.trace` = one entry per request attempt: turn index,
  attempt, start and length in seconds, outcome code, usd, token counts, stop reason, tool names (known names only)
  and the API message id (`msg_…` shape only). Never image bytes, prompt / tool / model text, maps or file names.
`turn_guard` (optional, development only): an object with `before(est_usd)` / `after(usd)` called around every
turn – the dev check script passes the gatekeeper budget guard here (D-93).

Privacy (T-039, D-184, D-209), before any client is made or any request is sent:
- the job's per-photo consent is checked again (`job_params["provider_consent"] is True`, defence in depth behind
  the API's PROVIDER_CONSENT_REQUIRED) – missing → ConsentMissing, $0, nothing sent;
- the agent gets ONLY the blurred copy of the work image (`privacy_blur.blur_for_provider`: people, framed / printed
  photos, papers, screens). Every image the agent sends (the photo and its crops / previews) is made from that copy.
  The copy has the same size, so the map's coordinates match the work image; the stored photo, the editor image and
  the light colour (read locally from the unblurred image) are unchanged. If the blur raises → BlurFailed, $0,
  nothing sent (fail closed). Only the blur's counts and time are logged.

Image frame (T-074, port of Ruler T-068): the agent's img_block would let the API shrink a photo over its image budget
(e.g. a 2016 x 2016 work image) while its prompt and tools still use the photo's own pixels. The blurred copy is
therefore shrunk here first (`agent_image.fit_for_api`, the agent's own `fit_size`) and the map is mapped back to work
image pixels (`scale_map_back`; a null / empty `light_box` = none); a map field that cannot be placed, or any
error in that step → ProviderError "agent error: map_frame" with what was really spent. A photo within the budget
(every 4:3 work image) is sent unchanged.

Secrets: the key is read only from the environment variable named by `api_key_env` (ANTHROPIC_API_KEY), and only
when RULER_RELAY is not set; errors and
logs name the variable, never its value, and never carry the API's error text, the photo or the map.
"""
import json
import logging
import re
import time

from . import privacy_blur
from .agent_image import fit_for_api, scale_map_back
from .providers import BlurFailed, ConsentMissing, MapResult, NotConfigured, ProviderError, has_provider_consent

log = logging.getLogger("ruler.engine.ai")

KEY_ENV = "ANTHROPIC_API_KEY"
RELAY_ENV = "RULER_RELAY"            # D-172 budget relay base URL (no key of ours goes through it)
TASK_ENV = "RULER_TASK"              # the relay's x-ruler-task; when unset: TASK
TASK = "ruler-app-auto-map"
MODEL = "claude-opus-5-5"            # T7 config (run_t7_agent_maps.py)
MAX_TURNS = 45
MAX_OUTPUT_TOKENS = 12_000           # cap on the agent's 32,000 (T7 max per turn 9,040)
IMAGE_TOKENS = 5_000                 # ≥ the agent's 4,784-token image limit
BLOCK_TOKENS = 50                    # framing per content block / message (generous)
RETRY_STATUS = (408, 429, 500, 502, 503, 504, 529)
# T-094 per-turn trace: only these names / codes are written as they are; anything else becomes "other"
TRACE_TOOLS = ("view", "segments", "profile", "check_map", "finish")
TRACE_STOPS = ("end_turn", "tool_use", "max_tokens", "refusal", "stop_sequence", "pause_turn")
TRACE_MAX = 120                      # entries per map (45 turns x a retry each fits)
_MSG_ID = re.compile(r"^msg_[A-Za-z0-9_]{1,64}$")


class AgentStop(Exception):
    """Stops the agent before or during a turn; `what` is a short code, safe to log."""

    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


def _relay_refusal(e) -> bool:
    """HTTP 402 whose JSON body has error.type == "ruler_relay": the budget relay said no (only the type is read)."""
    if getattr(e, "status_code", None) != 402:
        return False
    body = getattr(e, "body", None)
    if not isinstance(body, dict):
        try:
            body = e.response.json()
        except Exception:                                  # noqa: BLE001 – no JSON body: not the relay's
            return False
    err = body.get("error") if isinstance(body, dict) else None
    return isinstance(err, dict) and err.get("type") == "ruler_relay"


def _classify(e: Exception) -> str:
    """'retry' / 'rejected' = the API refused the request before any work ($0); 'relay_budget' = the budget relay
    refused it ($0, never retried); 'charged' = anything else (the request may have been accepted and worked on:
    fail closed)."""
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
            if _relay_refusal(e):
                return "relay_budget"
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
        # T-094: one entry per request attempt. Timings use the wall clock (time.monotonic), not `clock`, so the
        # trace never changes the deadline maths. Ids, timings, token counts and tool names only (app-CLAUDE §3).
        self.trace, self._w0 = [], time.monotonic()

    def note(self, *, turn, attempt, t, outcome, usd, msg=None) -> None:
        """Add one trace entry. `msg` (an answered reply) adds its token counts, stop reason, tool names and id."""
        if len(self.trace) >= TRACE_MAX:
            return
        now = time.monotonic()
        e = {"turn": int(turn), "attempt": int(attempt), "t_s": round(t - self._w0, 2), "s": round(now - t, 2),
             "outcome": outcome if re.fullmatch(r"[a-z_]{1,24}", str(outcome)) else "other", "usd": round(usd, 6)}
        if msg is not None:
            try:
                u = msg.usage
                e.update({"in": int(u.input_tokens), "out": int(u.output_tokens),
                          "cache_write": int(getattr(u, "cache_creation_input_tokens", 0) or 0),
                          "cache_read": int(getattr(u, "cache_read_input_tokens", 0) or 0)})
            except Exception:                                         # noqa: BLE001 – no usage: counts left out
                pass
            stop = getattr(msg, "stop_reason", None)
            e["stop"] = stop if stop in TRACE_STOPS else "other"
            content = getattr(msg, "content", None)
            if isinstance(content, list):
                e["tools"] = [(n if n in TRACE_TOOLS else "other") for b in content
                              if getattr(b, "type", None) == "tool_use" for n in [getattr(b, "name", None)]]
            mid = getattr(msg, "id", None)
            if isinstance(mid, str) and _MSG_ID.match(mid):
                e["msg_id"] = mid
        self.trace.append(e)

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
        turn = m.turns
        for attempt in range(m.turn_retries + 1):
            t = time.monotonic()
            note = lambda outcome, usd=0.0, msg=None: m.note(turn=turn, attempt=attempt, t=t,  # noqa: E731
                                                             outcome=outcome, usd=usd, msg=msg)
            try:
                left = m.gate(worst, self.min_turn_s)
            except AgentStop as e:                                    # not sent: map_cap / deadline, $0
                note(e.what)
                raise
            except Exception:                                         # noqa: BLE001 – the dev guard said no, $0
                note("guard_stop")
                raise
            try:
                msg = self._read(left)
            except AgentStop as e:
                m.charge(worst)                                       # stopped mid-reply: assume the worst
                note(e.what, worst)
                raise
            except Exception as e:                                    # noqa: BLE001
                kind = "charged" if self.accepted else _classify(e)
                if kind == "relay_budget":                            # the relay's budget stop: $0, no retry
                    note("relay_budget")
                    raise AgentStop("relay_budget") from None
                if kind == "charged":
                    m.charge(worst)                                   # accepted, then failed: fail closed
                    note("turn_failed", worst)
                    raise AgentStop("turn_failed") from None
                if kind == "retry" and attempt < m.turn_retries:
                    note("retry")
                    m.retries += 1
                    m.sleep(min(2.0 * (attempt + 1), max(0.0, m.remaining() - self.min_turn_s)))
                    continue
                what = "api_unavailable" if kind == "retry" else "api_error"
                note(what)
                raise AgentStop(what) from None
            break
        try:
            usd = m.cost(msg.usage)
            u = msg.usage
            prompt = (u.input_tokens + (getattr(u, "cache_creation_input_tokens", 0) or 0)
                      + (getattr(u, "cache_read_input_tokens", 0) or 0))
            out = int(u.output_tokens)
        except Exception:                                             # noqa: BLE001 – no usage: assume the worst
            m.charge(worst)
            note("malformed_reply", worst)
            raise AgentStop("malformed_reply") from None
        m.charge(usd)
        m.turns += 1
        m.prev_prompt, m.prev_out, m.prev_n = prompt, out, len(self.kw.get("messages") or [])
        stop = getattr(msg, "stop_reason", None)
        what = ("refusal" if stop == "refusal" else "max_tokens" if stop == "max_tokens"
                else None if isinstance(getattr(msg, "content", None), list) else "malformed_reply")
        note(what or "ok", usd, msg)
        if what:
            raise AgentStop(what)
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


def _default_client(api_key: str | None, *, relay: str | None = None, task: str | None = None):
    """The Anthropic client; retries are ours (bounded, see above). With `relay` (RULER_RELAY): the budget relay,
    `api_key` unused (the relay puts in its own key). Without: the key path, as before."""
    import anthropic
    if relay:
        return anthropic.Anthropic(base_url=relay.rstrip("/") + "/anthropic", api_key="relay",
                                   default_headers={"x-ruler-task": task or TASK}, max_retries=0)
    return anthropic.Anthropic(api_key=api_key, max_retries=0)


class AgentMapProvider:
    """AUTO_MAP_PROVIDER=agent. `ready` = RULER_RELAY or the key variable is set, and the `anthropic` package loads.

    `client_factory(key)` builds the client on the key path; with RULER_RELAY it is called as
    `client_factory(None, relay=<RULER_RELAY>, task=<x-ruler-task>)` and no key is read."""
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
        if not self.env.get(RELAY_ENV) and not self.env.get(self.api_key_env):    # relay first: then no key read
            return False
        if self.client_factory is not None:
            return True
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    @staticmethod
    def blurred_copy(image_bgr):
        """The only image that may leave us (T-039). Raises BlurFailed on any problem (nothing is sent)."""
        import cv2
        try:
            rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
            out, rep = privacy_blur.blur_for_provider(rgb)
            sent = cv2.cvtColor(out, cv2.COLOR_RGB2BGR)
        except Exception as e:                                        # noqa: BLE001 – fail closed
            log.warning("agent map blur failed (%s): nothing sent", type(e).__name__)
            raise BlurFailed(f"blur failed: {type(e).__name__}") from None
        if sent.shape != image_bgr.shape:
            log.warning("agent map blur changed the size: nothing sent")
            raise BlurFailed("blur failed: size")
        log.info("agent map blur %s", rep.as_log())
        return sent

    def auto_map(self, image_bgr, job_params=None) -> MapResult:
        if not has_provider_consent(job_params):                     # defence in depth (T-039): $0, nothing sent
            log.warning("agent map refused: no provider consent on the job")
            raise ConsentMissing()
        relay = self.env.get(RELAY_ENV)
        key = None if relay else self.env.get(self.api_key_env)      # with the relay, no key is read
        if not relay and not key:
            raise NotConfigured(f"{self.api_key_env} is not set")
        from vendor.yuval.agent import agent as A
        model = A.SHORT.get(self.model, self.model)
        sent_bgr = self.blurred_copy(image_bgr)                        # BlurFailed → nothing sent, $0
        # T-074 (T-068): a photo over the agent's image budget is shrunk here, not by the API, so the image shown,
        # the W x H in the prompt and every tool share one frame; the map is mapped back to photo px below.
        sent_bgr, frame = fit_for_api(sent_bgr, A.tools.fit_size)
        meter = _Meter(prices=A.PRICES[model], max_usd=self.max_usd, max_output_tokens=self.max_output_tokens,
                       timeout_s=self.timeout_s, turn_retries=self.turn_retries, turn_guard=self.turn_guard,
                       sleep=self.sleep, clock=self.clock)
        try:
            factory = self.client_factory or _default_client
            client = (factory(None, relay=relay, task=self.env.get(TASK_ENV) or TASK) if relay else factory(key))
        except Exception as e:                                        # noqa: BLE001
            raise ProviderError(f"client: {type(e).__name__}", 0.0) from None
        del key

        def fail(what):                                               # spend so far + the trace (T-094)
            return ProviderError(what, round(meter.spent, 6), list(meter.trace))

        ws_out = {}
        reason = None
        try:
            # T-094: the agent's own text log (`log=`) carries tool inputs and model text, so it stays dropped; the
            # trace kept instead is built from the guarded turns (meter.trace: ids, timings, tokens, tool names).
            spec, rep = A.run_agent(sent_bgr, _GuardedClient(client, meter, self.min_turn_s), self.max_turns,
                                    log=lambda _s: None, model=model, verify=self.verify, effort=self.effort,
                                    ws_out=ws_out)
        except AgentStop as e:
            ws = ws_out.get("ws")
            kept = getattr(ws, "map", None) if e.what == "deadline" else None
            if kept is None:
                self._log("stopped", meter, e.what)
                raise fail(f"agent stopped: {e.what}") from None
            # T-094: the hard deadline came after a checked map: return that map, marked unfinished. Spend is what
            # the meter counted (the cut turn at its worst case), exactly as the stop settled before.
            spec, reason = kept, "deadline"
            tok = {"in": 0, "out": 0, "cache_write": 0, "cache_read": 0}
            for t in meter.trace:
                for k in tok:
                    tok[k] += int(t.get(k, 0))
            rep = {"finished": False, "tool_calls": sum(len(t.get("tools", ())) for t in meter.trace),
                   "tokens": tok, "cost_usd": None, "notes": ""}
        except Exception as e:                                        # noqa: BLE001 – the guard's BudgetStop too
            self._log("error", meter, type(e).__name__)
            raise fail(f"agent error: {type(e).__name__}") from None
        if spec is None:
            self._log("no_map", meter, "no checked map")
            raise fail("agent stopped: no_map")
        if reason is None and not rep.get("finished"):
            reason = "turns"                                          # max_turns reached with a checked map
        if frame is not None:
            try:
                spec = scale_map_back(spec, frame)
            except Exception:                                         # noqa: BLE001 – a field we cannot place (or
                # any other error here): never a map in the wrong frame, and the job settles what was really spent
                self._log("error", meter, "map_frame")
                raise fail("agent error: map_frame") from None
        cfg = spec.get("config")
        if isinstance(cfg, dict) and cfg.get("light_box"):
            try:                                                      # as agent.main did: light colour for the renderer
                L = A.light_from_box(image_bgr, cfg["light_box"])
                cfg["light"] = {"U": L, "B": L}
            except Exception:                                         # noqa: BLE001 – optional
                pass
        info = {"model": model, "turns": meter.turns, "tool_calls": rep.get("tool_calls"),
                "finished": bool(rep.get("finished")), "reason": reason, "retries": meter.retries,
                "tokens": rep.get("tokens"), "seconds": round(meter.clock() - meter.t0, 1),
                "agent_cost_usd": rep.get("cost_usd"), "notes": rep.get("notes", ""), "trace": list(meter.trace)}
        if frame is not None:
            info["sent_size"] = [int(sent_bgr.shape[1]), int(sent_bgr.shape[0])]
            info["sent_scale"] = [round(frame[0], 6), round(frame[1], 6)]
        self._log("done", meter, "finished" if info["finished"] else f"unfinished: {reason}")
        return MapResult(spec, round(meter.spent, 6), info)

    @staticmethod
    def _log(status, meter, what):
        log.info("agent map %s (%s) turns=%d retries=%d cost=%.3f s=%.1f", status, what, meter.turns, meter.retries,
                 meter.spent, meter.clock() - meter.t0)
