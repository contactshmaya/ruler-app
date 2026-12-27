"""T-085: plinths in live maps. After the agent's auto map is back (and paid for), the engine's map post-step
(engine/map_post.py:post_map -> engine/plinth.py:add_plinths, the pack's `plinth_rule`) adds plinth parts. $0, no
network, no extra paid call; it runs only while the pack's `plinth_rule.enabled` is on.

Fail-safe: the step never fails the job. Any error, a timeout, a map that would no longer validate, or a result that
changes anything but plinth parts keeps the agent's map as it came (a log line with a code, never map or image data).
T-113 follow-up sync (Ruler T9p r2): with the pack's `thin_panel` on, the same post_map call first drops a thin "panel"
the agent put in the gap between two fronts (engine/thin_panel.py); the guard then accepts exactly the panels that step
reports as dropped (kind panel, gone with only the lines no other part uses) - any other non-plinth change still keeps
the agent's map.
Version-agnostic: whatever engine/plinth.py is copied in (T-082: Ruler 36d5bda), the step only calls post_map.
"""
import copy
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from .mapdoc import MapInvalid, validate_map

log = logging.getLogger("ruler.plinths")

PLINTH_TIMEOUT_S = 60.0          # Ruler's 44 bench maps: 2-12 s each on the dev box


def is_plinth(f):
    return f.get("type") == "plinth" or f.get("kind") == "plinth"


def only_plinths_changed(old, new, dropped=()):
    """True when new = old plus / minus / with changed plinth parts only: every non-plinth front and every line a
    non-plinth front uses are the same. `dropped` (T-113, thin_panel's report): ids of panels that may be gone - each
    must be a non-plinth part of kind "panel" in old; config.shared may then lose only names no longer in new's
    lines."""
    a = {f["id"]: f for f in old.get("fronts", []) if not is_plinth(f)}
    drop = set(dropped or ())
    if any(i not in a or a[i].get("kind") != "panel" for i in drop):
        return False
    a = {k: v for k, v in a.items() if k not in drop}
    b = {f["id"]: f for f in new.get("fronts", []) if not is_plinth(f)}
    if a != b:
        return False
    used = {s for f in a.values() for s in f.get("sides", [])}
    if any(old["lines"].get(k) != new["lines"].get(k) for k in used):
        return False
    rest = {k: v for k, v in old.items() if k not in ("fronts", "lines")}
    if drop and isinstance((rest.get("config") or {}).get("shared"), list):
        rest = copy.deepcopy(rest)
        rest["config"]["shared"] = [k for k in rest["config"]["shared"] if k in new.get("lines", {})]
    return rest == {k: v for k, v in new.items() if k not in ("fronts", "lines")}


def thin_panel_dropped(rep):
    """Ids the thin_panel step (if it ran) reports as dropped."""
    return [d["id"] for st in (rep or {}).get("steps", []) if st.get("rule") == "thin_panel"
            for d in st.get("dropped", [])]


class PlinthStep:
    """`pack_overrides` (tests / review runs only) are merged over the kitchens pack."""

    def __init__(self, pack_overrides=None, timeout_s=PLINTH_TIMEOUT_S):
        from engine.rulepack import load_pack
        self.pack = load_pack("kitchens", pack_overrides)
        self.ready = bool((self.pack.get("plinth_rule") or {}).get("enabled"))
        self.timeout_s = timeout_s
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="plinths") if self.ready else None

    def _run(self, doc, img):
        from engine.map_post import post_map
        pack = {"plinth_rule": self.pack.get("plinth_rule")}          # this step runs the plinth rule ...
        if (self.pack.get("thin_panel") or {}).get("enabled"):
            pack["thin_panel"] = self.pack["thin_panel"]                # ... and thin_panel before it (T-113, T9p r2)
        return post_map(doc, img, pack)

    def apply(self, doc, img):
        """Returns (map, info). info["added"] = plinth ids added; info["kept"] = why the agent's map was kept."""
        if not self.ready:
            return doc, {"added": [], "kept": "off"}
        if any(str(f.get("source", "")).startswith("plinth_rule") for f in doc.get("fronts", [])):
            # the step's own output: it runs once per fresh agent map. add_plinths run again on its own result can
            # add one more plinth in a gap the first pass left (bench: sh08 t7, own_075348), so it is not re-run.
            return doc, {"added": [], "kept": "done_before"}
        try:
            fut = self._pool.submit(self._run, copy.deepcopy(doc), img)
            new, rep = fut.result(timeout=self.timeout_s)
        except FutureTimeout:
            log.warning("plinth step kept the agent map: TIMEOUT")
            return doc, {"added": [], "kept": "timeout"}
        except Exception as e:                                          # noqa: BLE001 - never fails the job
            log.warning("plinth step kept the agent map: %s", type(e).__name__)
            return doc, {"added": [], "kept": "error"}
        dropped = thin_panel_dropped(rep)
        if not only_plinths_changed(doc, new, dropped):
            log.warning("plinth step kept the agent map: NON_PLINTH_CHANGE")
            return doc, {"added": [], "kept": "non_plinth_change"}
        try:
            new = validate_map(new)
        except MapInvalid:
            log.warning("plinth step kept the agent map: MAP_INVALID")
            return doc, {"added": [], "kept": "invalid"}
        old_ids = {f["id"] for f in doc["fronts"]}
        added = [f["id"] for f in new["fronts"] if f["id"] not in old_ids]
        if rep.get("skipped"):
            return doc, {"added": [], "kept": "skipped"}
        info = {"added": added, "kept": None}
        if dropped:
            info["dropped"] = dropped                                   # T-113: thin "panels" in a gap, removed
        return new, info
