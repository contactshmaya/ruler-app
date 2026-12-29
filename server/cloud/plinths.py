"""T-085: plinths in live maps. After the agent's auto map is back (and paid for), the engine's map post-step
(engine/map_post.py:post_map -> engine/plinth.py:add_plinths, the pack's `plinth_rule`) adds plinth parts. $0, no
network, no extra paid call; it runs only while the pack's `plinth_rule.enabled` is on.

Fail-safe: the step never fails the job. Any error, a timeout, a map that would no longer validate, or a result that
changes anything but plinth parts keeps the agent's map as it came (a log line with a code, never map or image data).
T-113 follow-up sync (Ruler T9p r2): with the pack's `thin_panel` on, the same post_map call first drops a thin "panel"
the agent put in the gap between two fronts (engine/thin_panel.py); the guard then accepts exactly the panels that step
reports as dropped (kind panel, gone with only the lines no other part uses) - any other non-plinth change still keeps
the agent's map.
T-128 sync (Ruler T12, D-286): with the pack's `seam_gap` on, post_map last moves a same-material seam's line onto the
photo's gap centre and adds a top-level "seam_gaps" entry {line, gap_px, at}. The guard accepts exactly those changes:
each line the step reports, moved so that no corner of a front on it moves more than SEAM_MOVE_MAX_PX, with a
seam_gaps entry whose "at" is the new line and gap_px <= SEAM_GAP_CAP_PX. Anything else still keeps the agent's map.
Version-agnostic: whatever engine/plinth.py is copied in (T-082: Ruler 36d5bda), the step only calls post_map.
"""
import copy
import math
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import numpy as np

from .mapdoc import MapInvalid, validate_map

log = logging.getLogger("ruler.plinths")

PLINTH_TIMEOUT_S = 60.0          # Ruler's 44 bench maps: 2-12 s each on the dev box
SEAM_MOVE_MAX_PX = 10.0          # T-128: a seam_gap move never shifts a front corner further (engine: <= 8 px on 2016)
SEAM_GAP_CAP_PX = 12.0           # T-128: = engine/seam_gap.MAX_GAP_CAP and the renderer's allow-list cap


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


def seam_gap_lines(rep):
    """Lines the seam_gap step (if it ran) reports as moved onto a gap centre."""
    return [g["line"] for st in (rep or {}).get("steps", []) if st.get("rule") == "seam_gap"
            for g in st.get("gaps", []) if isinstance(g.get("line"), str)]


def undo_seam_gaps(old, new, lines):
    """T-128: `new` with the seam_gap step's changes taken back (each reported line back to old's, seam_gaps back to
    old's), or None when those changes are not exactly what the step may do: a line not in old, a front corner moved by
    more than SEAM_MOVE_MAX_PX, a missing / wider / stale seam_gaps entry, or an entry for a line the step did not
    report."""
    from engine.quads import quads
    if not lines:
        return new if new.get("seam_gaps") == old.get("seam_gaps") else None
    lines = set(lines)
    gaps = new.get("seam_gaps")
    if not isinstance(gaps, list):
        return None
    old_g = old.get("seam_gaps") if isinstance(old.get("seam_gaps"), list) else []
    added = [g for g in gaps if g not in old_g]
    if {g.get("line") if isinstance(g, dict) else None for g in added} != lines or len(added) != len(lines):
        return None
    for g in added:
        w = g.get("gap_px")
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not 0 < w <= SEAM_GAP_CAP_PX:
            return None
        if g.get("line") not in old["lines"] or g.get("at") != new["lines"].get(g.get("line")):
            return None
    users = [f for f in new.get("fronts", []) if set(f.get("sides", [])) & lines]
    try:
        qo = quads({"lines": old["lines"], "fronts": users})
        qn = quads({"lines": new["lines"], "fronts": users})
    except Exception:                                               # noqa: BLE001
        return None
    for f in users:
        a, b = qo.get(f["id"]), qn.get(f["id"])
        if a is None or b is None:
            return None
        d = np.abs(np.asarray(a, float) - np.asarray(b, float))
        if not np.isfinite(d).all() or float(np.hypot(d[:, 0], d[:, 1]).max()) > SEAM_MOVE_MAX_PX:
            return None
    out = copy.deepcopy(new)
    for k in lines:
        out["lines"][k] = copy.deepcopy(old["lines"][k])
    if "seam_gaps" in old:
        out["seam_gaps"] = copy.deepcopy(old["seam_gaps"])
    else:
        out.pop("seam_gaps", None)
    return out


def open_bays(rep):
    """T-160 (D-245, D-69 I23; rulebook a5): bays the plinth rule carried a plinth on under - the photo shows plinth
    there, so the bay is probably a missing door for the carpenter to confirm. From the post_map report only (a flag:
    the map is not changed). "end": an open cabinet at a plinth end (engine end report "open_bay", distances in px along
    the plinth from that end inward; parts = the plinth's run parts); "line": an open bay between two plinths on one line (T9m line_bay, listed once,
    from the first plinth). Bad entries are skipped."""
    num = (int, float)
    out = []
    for st in (rep or {}).get("steps", []) if isinstance(rep, dict) else []:
        if not isinstance(st, dict) or st.get("rule") != "plinth_rule":
            continue
        for pl in st.get("plinths") or []:
            ends = pl.get("ends") if isinstance(pl, dict) else None
            if not isinstance(pl, dict) or not isinstance(pl.get("id"), str) or not isinstance(ends, list):
                continue
            parts = [i for i in pl.get("parts") or [] if isinstance(i, str)]
            for side, e in enumerate(ends[:2]):
                if not isinstance(e, dict):
                    continue
                ob = e.get("open_bay")
                if isinstance(ob, dict) and all(isinstance(ob.get(k), num) and not isinstance(ob.get(k), bool)
                                                for k in ("from_px", "to_px")):
                    out.append({"plinth": pl["id"], "side": side, "kind": "end",
                                "from_px": float(ob["from_px"]), "to_px": float(ob["to_px"]), "parts": parts})
                if e.get("action") == "line_bay" and e.get("to") == "next" and isinstance(e.get("px"), num):
                    nxt = next((q.get("id") for q in st.get("plinths") or [] if isinstance(q, dict)
                                and isinstance(q.get("ends"), list) and q["ends"]
                                and isinstance(q["ends"][0], dict) and q["ends"][0].get("action") == "line_bay"
                                and q["ends"][0].get("to") == "previous" and q is not pl), None)
                    out.append({"plinth": pl["id"], "side": side, "kind": "line", "next": nxt,
                                "gap_px": float(e["px"]), "parts": parts})
    return out


OPEN_BAY_COVER = 0.5             # T-160: an appliance / opening part over >= this share of a bay's width: no flag
OPEN_BAY_SAME_VIEW_PT = 3.0      # T-161: a re-run's bay is the same bay when both x edges are within this many pt of
                                 # the 1366 pt view (engine/plinth_clip.py TOL_VIEW_PX, the line finder's error)
VIEW_LONG_PT = 1366.0            # the view's long side in pt (engine/masks.py view_long_pt)
OPEN_BAY_ANSWERS = ("front", "open")


def _x_span(q):
    xs = [float(p[0]) for p in q]
    return min(xs), max(xs)


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


OPEN_BAY_FREE = 0.5              # T-160 r2: the open part left beside mapped fronts must be >= this share of the bay


def _free_box(x0, x1, ytop, ybot, mapped):
    """T-160 r2 (owner's eye): the bay box covers only open space. A mapped part whose middle lies above the box lowers
    its top to the part's bottom; a part beside it (middle inside the box's height) cuts its x range. Returns the widest
    open x range (x0, x1, top) or None when less than OPEN_BAY_FREE of the bay's width is left (the bay is mapped).
    Definition (CTO 12-29), photo px, x widths only (not areas): each part's x span = min..max x of its quad corners;
    the spans are subtracted from [x0, x1] one by one (overlapping parts count once, as their union); open width = the
    widest single gap left (not the sum); kept when open width >= OPEN_BAY_FREE x (x1 - x0), None when below."""
    boxes = [(*_x_span(q), float(np.min(q[:, 1])), float(np.max(q[:, 1]))) for q in mapped]
    top = ytop
    for bx0, bx1, by0, by1 in boxes:
        if _overlap(x0, x1, bx0, bx1) > 0 and (by0 + by1) / 2 < ytop and by1 > top:
            top = by1
    if ybot - top <= 1.0:
        return None
    free = [(x0, x1)]
    for bx0, bx1, by0, by1 in boxes:
        if _overlap(top, ybot, by0, by1) <= 0 or (by0 + by1) / 2 < ytop:
            continue
        nxt = []
        for a, b in free:
            if bx1 <= a or bx0 >= b:
                nxt.append((a, b))
                continue
            if bx0 > a:
                nxt.append((a, bx0))
            if bx1 < b:
                nxt.append((bx1, b))
        free = nxt
    if not free:
        return None
    a, b = max(free, key=lambda r: r[1] - r[0])
    if b - a < OPEN_BAY_FREE * (x1 - x0):
        return None
    return a, b, top


def open_bay_hints(doc, bays, img_h=None):
    """T-160: the open bays as map hints `{id, plinth, kind, quad}` (quad [top-left, top-right, bottom-right,
    bottom-left] in photo px: the bay's width on the plinth's top line, as tall as the plinth's own parts). A preview to
    confirm, never a part: no front or line is added. No hint where an appliance or an opening part of the map stands
    over the bay (>= OPEN_BAY_COVER of its width): an appliance bay (dishwasher, oven, fridge) never raises the flag,
    and an opening is already asked by the openings rule (D-69 I23). Bays whose plinth is no longer in the map are
    skipped."""
    from engine.quads import quads
    if not bays:
        return []
    try:
        qs = quads(doc)
    except Exception:                                               # noqa: BLE001 - a hint never fails the job
        return []
    fronts = doc.get("fronts", [])
    mapped = [qs[f["id"]] for f in fronts if f["id"] in qs and not is_plinth(f)]
    blockers = [qs[f["id"]] for f in fronts if f["id"] in qs and not is_plinth(f)
                and ("appliance" in (f.get("type"), f.get("kind")) or "opening" in (f.get("type"), f.get("kind")))]
    out = []
    for b in bays:
        pieces = [f for f in fronts if is_plinth(f) and f["id"] in qs and b["plinth"] in (f["id"], f.get("run"))]
        if not pieces:
            continue
        tops = sorted(((qs[f["id"]][0], qs[f["id"]][1]) for f in pieces), key=lambda t: float(t[0][0]))
        left, right = np.asarray(tops[0][0], float), np.asarray(tops[-1][1], float)
        length = float(np.hypot(*(right - left)))
        if not np.isfinite(length) or length <= 0:
            continue
        ux = abs(float(right[0] - left[0])) / length
        if b["kind"] == "end":
            x0, x1 = ((left[0] + b["from_px"] * ux, left[0] + b["to_px"] * ux) if b["side"] == 0
                      else (right[0] - b["to_px"] * ux, right[0] - b["from_px"] * ux))
        else:
            x0, x1 = right[0] - b["gap_px"] * ux, right[0]
        x0, x1 = float(min(x0, x1)), float(max(x0, x1))
        if not x1 - x0 > 1.0:
            continue

        def top_y(x):
            for tl, tr in tops:
                if min(tl[0], tr[0]) <= x <= max(tl[0], tr[0]) and tr[0] != tl[0]:
                    return float(tl[1] + (x - tl[0]) * (tr[1] - tl[1]) / (tr[0] - tl[0]))
            return float(left[1] if abs(x - left[0]) < abs(x - right[0]) else right[1])
        hs = [float(np.max(qs[i][:, 1]) - np.min(qs[i][:, 1])) for i in b.get("parts") or [] if i in qs]
        h = float(np.median(hs)) if hs else (0.25 * img_h if img_h else 0.0)
        y0, y1 = top_y(x0), top_y(x1)
        if not all(np.isfinite(v) for v in (x0, x1, y0, y1)) or h <= 0:
            continue
        ytop, ybot = min(y0, y1) - h, max(y0, y1)
        covered = False
        for q in blockers:
            bx0, bx1 = _x_span(q)
            by0, by1 = float(np.min(q[:, 1])), float(np.max(q[:, 1]))
            if _overlap(x0, x1, bx0, bx1) >= OPEN_BAY_COVER * (x1 - x0) and _overlap(ytop, ybot, by0, by1) > 0:
                covered = True
                break
        if covered:
            continue
        box = _free_box(x0, x1, ytop, ybot, mapped)       # r2: only the open space, never over a mapped front
        if box is None:
            continue
        fx0, fx1, ftop = box
        quad = [[fx0, max(top_y(fx0) - h, ftop)], [fx1, max(top_y(fx1) - h, ftop)], [fx1, top_y(fx1)], [fx0, top_y(fx0)]]
        quad = [[math.ceil(quad[0][0] * 10) / 10, math.ceil(quad[0][1] * 10) / 10],
                [math.floor(quad[1][0] * 10) / 10, math.ceil(quad[1][1] * 10) / 10],
                [math.floor(quad[2][0] * 10) / 10, round(quad[2][1], 1)],
                [math.ceil(quad[3][0] * 10) / 10, round(quad[3][1], 1)]]
        if quad[1][0] - quad[0][0] <= 1.0 or quad[3][1] - quad[0][1] <= 1.0:
            continue
        out.append({"id": f"OB{len(out) + 1}", "plinth": b["plinth"], "kind": b["kind"], "quad": quad})
    return out


def carry_open_bay_answers(old, new, long_px):
    """T-160 / T-161: a re-run keeps the carpenter's "open on purpose" answers, and only for the same bay.
    A hint of `new` without an answer takes "open" from a hint of the `old` map when all of these hold (T-161, Vera):
    - same span: |new x0 - old x0| <= tol and |new x1 - old x1| <= tol, with x0 / x1 = min / max x of the quad's
      corners (photo px) and tol = OPEN_BAY_SAME_VIEW_PT x long_px / VIEW_LONG_PT (3.0 pt of the 1366 pt view, the
      T-144 / T-147 line finder's error on true lines, TOL_VIEW_PX in engine/plinth_clip.py; long_px = the photo's long
      side, the view_long_pt convention of engine/masks.py); bounds inclusive. A narrower bay inside an old one is asked
      again;
    - one to one: the new hint's x span overlaps (> 0 px) no other old hint, and the old hint's overlaps no other new
      hint. A bay that split or merged is asked again;
    - the old answer is "open". A "front" answer ("I'll draw it") is never carried: the re-run still flags the bay, so
      there is no front there and the question comes back.
    Only the hints' `answer` fields change; returns `new` itself when nothing is carried."""
    def span(h):
        return _x_span(h["quad"]) if isinstance(h, dict) and isinstance(h.get("quad"), list) \
            and len(h["quad"]) == 4 else None
    olds = [(h, span(h)) for h in ((old or {}).get("open_bay_hints") or [])]
    olds = [(h, s) for h, s in olds if s is not None]
    hints = (new or {}).get("open_bay_hints")
    if not any(h.get("answer") == "open" for h, _ in olds) or not isinstance(hints, list) \
            or not isinstance(long_px, (int, float)) or not long_px > 0:
        return new
    tol = OPEN_BAY_SAME_VIEW_PT * float(long_px) / VIEW_LONG_PT
    news = [span(h) for h in hints]
    out, changed = [], False
    for h, ns in zip(hints, news):
        if ns is not None and "answer" not in h:
            hit = [(o, s) for o, s in olds if _overlap(*ns, *s) > 0]
            if len(hit) == 1:
                o, s = hit[0]
                back = [n for n in news if n is not None and _overlap(*n, *s) > 0]
                if (o.get("answer") == "open" and len(back) == 1
                        and abs(ns[0] - s[0]) <= tol and abs(ns[1] - s[1]) <= tol):
                    h = dict(h, answer="open")
                    changed = True
        out.append(h)
    return dict(new, open_bay_hints=out) if changed else new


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
        if (self.pack.get("seam_gap") or {}).get("enabled"):
            pack["seam_gap"] = self.pack["seam_gap"]                    # ... and the seam gaps after it (T-128, T12)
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
        gap_lines = seam_gap_lines(rep)
        base = undo_seam_gaps(doc, new, gap_lines)
        if base is None:
            log.warning("plinth step kept the agent map: SEAM_GAP_CHANGE")
            return doc, {"added": [], "kept": "seam_gap_change"}
        if not only_plinths_changed(doc, base, dropped):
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
        if gap_lines:
            info["seam_gaps"] = gap_lines                               # T-128: lines moved onto a gap centre
        bays = open_bays(rep)
        if bays:
            info["open_bays"] = bays                                    # T-160 (D-245): the engine's notes
            hints = open_bay_hints(new, bays, img.shape[0] if hasattr(img, "shape") else None)
            if hints:                                                   # flag only: a top-level hint list, no part,
                new = dict(new, open_bay_hints=hints)                   # no line, no plinth changed
                info["open_bay_hints"] = len(hints)
        return new, info
