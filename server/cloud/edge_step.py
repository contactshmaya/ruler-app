"""T-132 A: near-edge refinement in live maps (T-126 C1). After the agent's auto map is back (and paid for), and BEFORE
the plinth step (cloud/plinths.py), engine/edge_refine.py:refine_edges (the pack's `edge_refine`) moves each painted
front's outer sides onto the photo's own edges, per front: a run's one long shared line becomes one segment per
front. $0, no network, no extra paid call; it runs only while the pack's `edge_refine.enabled` is on.

Own guard (the plinth step's only_plinths_changed is not touched and still judges the plinth step on its own):
  - the same fronts, ids and order; every front key equal except "sides", and a side may only be renamed to
    "<line>~<front id>" (this front's own copy of a shared line);
  - lines: an old line keeps its value unless exactly one front used it (then it moved with that front); new lines are
    exactly the copies the fronts now use; a moved line is never one of the agent's `fixed_lines`;
  - config.shared may only gain copies of lines that were joints; every other top-level key is unchanged;
  - per front, no corner moves more than EDGE_MOVE_MAX_PX (on a 2016 px long side, scaled).
A front whose edit breaks the per-front rules is reverted on its own (logged with its id and a code); any other break,
an error, a timeout or a map that would no longer validate keeps the agent's map as it came. Logs carry ids and codes
only, never map or image data.
"""
import copy
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import numpy as np

from .mapdoc import MapInvalid, validate_map

log = logging.getLogger("ruler.edges")

EDGE_TIMEOUT_S = 30.0
EDGE_MOVE_MAX_PX = 10.0          # = engine/edge_refine DEFAULTS max_move_px (on 2016 px); see the engine's note
LONG_REF_PX = 2016.0


def _corners(spec, ids):
    from engine.quads import quads
    sub = {"lines": spec["lines"], "fronts": [f for f in spec["fronts"] if f["id"] in ids]}
    return quads(sub)


def check_edges(old, new, long_px):
    """→ (map, reverted ids) with every front edit outside the rules undone, or (None, code) when the change is not
    one this step may make at all."""
    of, nf = old.get("fronts", []), new.get("fronts", [])
    if [f["id"] for f in of] != [f["id"] for f in nf]:
        return None, "FRONTS_CHANGED"
    rest_o = {k: v for k, v in old.items() if k not in ("fronts", "lines", "config")}
    rest_n = {k: v for k, v in new.items() if k not in ("fronts", "lines", "config")}
    if rest_o != rest_n:
        return None, "OTHER_KEY_CHANGED"
    use = {}
    for f in of:
        for s in f["sides"]:
            use[s] = use.get(s, 0) + 1
    fixed = set(old.get("fixed_lines") or [])
    out = copy.deepcopy(new)
    edited, copies = {}, set()
    for a, b in zip(of, nf):
        if {k: v for k, v in a.items() if k != "sides"} != {k: v for k, v in b.items() if k != "sides"}:
            return None, "FRONT_KEY_CHANGED"
        if len(a["sides"]) != len(b["sides"]):
            return None, "FRONT_KEY_CHANGED"
        for so, sn in zip(a["sides"], b["sides"]):
            if sn != so:
                if sn != f"{so}~{a['id']}" or sn in old["lines"]:
                    return None, "SIDE_RENAMED"
                copies.add(sn)
            moved = sn != so or old["lines"].get(so) != new["lines"].get(so)
            if moved:
                if so in fixed:
                    return None, "FIXED_LINE_MOVED"
                if sn == so and use.get(so, 0) != 1:
                    return None, "SHARED_LINE_MOVED"
                edited.setdefault(a["id"], []).append((so, sn))
    in_place = {so for e in edited.values() for so, sn in e if sn == so}
    for k, v in old["lines"].items():
        if k not in new["lines"]:
            return None, "LINE_REMOVED"
        if new["lines"][k] != v and k not in in_place:
            return None, "LINE_CHANGED"
    if set(new["lines"]) - set(old["lines"]) != copies:
        return None, "LINE_ADDED"
    co, cn = old.get("config"), new.get("config")
    if co != cn:
        if not (isinstance(co, dict) and isinstance(cn, dict)):
            return None, "CONFIG_CHANGED"
        if {k: v for k, v in co.items() if k != "shared"} != {k: v for k, v in cn.items() if k != "shared"}:
            return None, "CONFIG_CHANGED"
        so_, sn_ = co.get("shared"), cn.get("shared")
        if not (isinstance(so_, list) and isinstance(sn_, list)) or sn_[:len(so_)] != so_:
            return None, "CONFIG_CHANGED"
        joints = set(so_) | {k for k, n in use.items() if n > 1}
        for s in sn_[len(so_):]:
            if s not in copies or s.split("~")[0] not in joints:
                return None, "CONFIG_CHANGED"
    bound = EDGE_MOVE_MAX_PX * long_px / LONG_REF_PX
    ids = set(edited)
    try:
        qo, qn = _corners(old, ids), _corners(new, ids)
    except Exception:                                                   # noqa: BLE001
        return None, "QUAD_ERROR"
    reverted = []
    for fid in edited:
        a, b = qo.get(fid), qn.get(fid)
        ok = a is not None and b is not None
        if ok:
            dd = np.asarray(a, float) - np.asarray(b, float)
            ok = bool(np.isfinite(dd).all()) and float(np.hypot(dd[:, 0], dd[:, 1]).max()) <= bound + 1e-6
        if ok:
            continue
        reverted.append(fid)
        f = next(x for x in out["fronts"] if x["id"] == fid)
        for so, sn in edited[fid]:
            if sn != so:
                out["lines"].pop(sn, None)
                if isinstance((out.get("config") or {}).get("shared"), list) and sn in out["config"]["shared"]:
                    out["config"]["shared"] = [s for s in out["config"]["shared"] if s != sn]
            else:
                out["lines"][so] = copy.deepcopy(old["lines"][so])
        f["sides"] = list(next(x for x in of if x["id"] == fid)["sides"])
    return out, reverted


class EdgeStep:
    """`pack_overrides` (tests / review runs only) are merged over the kitchens pack."""

    def __init__(self, pack_overrides=None, timeout_s=EDGE_TIMEOUT_S):
        from engine.rulepack import load_pack
        self.cfg = load_pack("kitchens", pack_overrides).get("edge_refine") or {}
        self.ready = bool(self.cfg.get("enabled"))
        self.timeout_s = timeout_s
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="edges") if self.ready else None

    def _run(self, doc, img):
        from engine.edge_refine import refine_edges
        return refine_edges(doc, img, self.cfg)

    def apply(self, doc, img):
        """Returns (map, info). info["moved"] = number of sides moved; info["kept"] = why the agent's map was kept."""
        from engine.map_post import map_checked
        if not self.ready:
            return doc, {"moved": 0, "kept": "off"}
        if map_checked(doc):
            return doc, {"moved": 0, "kept": "checked"}
        try:
            fut = self._pool.submit(self._run, copy.deepcopy(doc), img)
            new, rep = fut.result(timeout=self.timeout_s)
        except FutureTimeout:
            log.warning("edge step kept the agent map: TIMEOUT")
            return doc, {"moved": 0, "kept": "timeout"}
        except Exception as e:                                          # noqa: BLE001 - never fails the job
            log.warning("edge step kept the agent map: %s", type(e).__name__)
            return doc, {"moved": 0, "kept": "error"}
        new, reverted = check_edges(doc, new, float(max(img.shape[:2])))
        if new is None:
            log.warning("edge step kept the agent map: %s", reverted)
            return doc, {"moved": 0, "kept": str(reverted).lower()}
        for fid in reverted:
            log.warning("edge step reverted front %s: OVER_BOUND", fid)
        try:
            new = validate_map(new)
        except MapInvalid:
            log.warning("edge step kept the agent map: MAP_INVALID")
            return doc, {"moved": 0, "kept": "invalid"}
        moved = [m for m in rep.get("moved", []) if m["id"] not in reverted]
        info = {"moved": len(moved), "kept": None}
        if reverted:
            info["reverted"] = reverted
        return new, info
