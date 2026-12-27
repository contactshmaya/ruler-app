__version__ = "T12"
"""Map post-steps after the auto map (T9d, D-179 "plinth rule on", D-173 point 4): the one place where the pack's
map rules run on a fresh agent map, before the map is saved for the carpenter. $0, no network, pure numpy / OpenCV.

    from engine.map_post import post_map
    new_map, report = post_map(agent_map, photo_bgr, pack)      # pack = engine.rulepack.load_pack("kitchens")

Order (each step only when its pack switch is on):
  0. near_edge    (engine/near_edge.py:snap_near_edges) - kitchens: ON since T11 (D-173 rule 1: near edge of a band)
  1. bottom_snap  (engine/bottom_snap.py:snap_bottoms)  - kitchens: OFF (false bs06 plinths, T9b)
  2. thin_panel   (engine/thin_panel.py:drop_thin_panels) - kitchens: ON since T9p r2 (T-113 point 10: a thin "panel"
                  in the gap between two fronts is dropped)
  3. plinth_rule  (engine/plinth.py:add_plinths)        - kitchens: ON since T9d (D-179)
  4. seam_gap     (engine/seam_gap.py:add_seam_gaps)    - kitchens: ON since T12 (T-128, D-286: a same-material seam's
                  line moves onto the photo's gap centre and the map gets a "seam_gaps" entry {line, gap_px, at};
                  unsure seams keep the one line). Last, so the plinth rule sees the agent's lines.

Guards (the map is returned unchanged, with the reason in the report):
  - checked map: a map the owner or the carpenter has checked ("owner_checked", "carpenter_checked" or
    "checked": true) is never changed here. The post-steps belong to the fresh auto map only; a checked map is the
    carpenter's / owner's truth and must not change silently.
  - "no_plinth" (app rule I11: the carpenter says there is no plinth to map) or "tile_plinth" (I12: tile plinth, not
    replaced, not mapped): no plinth is added.
  - no duplicates: a run that already has a plinth part under it is not a floor row for the rule (engine/plinth.py
    floor_row), and any added plinth that overlaps an existing plinth part by more than dup_share of its own area is
    dropped again (reported). Running post_map twice adds nothing the second time.
The input map is never changed (a new dict is returned). Added parts are type / kind "plinth", "plinth": "auto",
"source": "plinth_rule T#"; with paint_types ["front"] they are not painted, the app shows them for checking.
"""
import copy

import cv2
import numpy as np

DUP_SHARE = 0.05        # an added plinth overlapping existing plinth parts by more than this share of its area is a
                        # duplicate (shared edges between neighbouring runs rasterise to a 1-px column, well below it)
CHECK_KEYS = ("owner_checked", "carpenter_checked")


def map_checked(spec):
    """Owner- or carpenter-checked map (app: map-level ISO timestamps; older Ruler maps: "checked": true)."""
    return bool(any(spec.get(k) for k in CHECK_KEYS) or spec.get("checked") is True)


def is_plinth(f):
    return f.get("type") == "plinth" or f.get("kind") == "plinth"


def _quads(spec):
    from engine.harness import quads
    return quads(spec)


def _mask(q, shape):
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(q, float)).astype(np.int32)], 1)
    return m.astype(bool)


def drop_duplicate_plinths(old, new, shape, share=DUP_SHARE):
    """Remove from `new` every part added by the rule (not in `old`) that overlaps an existing plinth part of `old`
    by > share of its own area, with the lines only it used. Returns (map, [dropped ids])."""
    old_ids = {f["id"] for f in old["fronts"]}
    existing = [f["id"] for f in old["fronts"] if is_plinth(f)]
    added = [f for f in new["fronts"] if f["id"] not in old_ids]
    if not existing or not added:
        return new, []
    Qo, Qn = _quads(old), _quads(new)
    ex = np.zeros(shape[:2], bool)
    for i in existing:
        if i in Qo:
            ex |= _mask(Qo[i], shape)
    dropped = []
    for f in added:
        if f["id"] not in Qn:
            continue
        m = _mask(Qn[f["id"]], shape)
        if (m & ex).sum() > share * max(int(m.sum()), 1):
            dropped.append(f["id"])
    if not dropped:
        return new, []
    out = copy.deepcopy(new)
    out["fronts"] = [f for f in out["fronts"] if f["id"] not in dropped]
    used = {s for f in out["fronts"] for s in f["sides"]}
    for k in list(out["lines"]):
        if k not in old["lines"] and k not in used:
            del out["lines"][k]
    return out, dropped


def post_map(spec, img, pack):
    """Run the pack's map post-steps on a fresh auto map. Returns (new_map, report); spec is not changed."""
    rep = {"version": __version__, "steps": [], "changed": False}
    new = copy.deepcopy(spec)
    bs = (pack or {}).get("bottom_snap") or {}
    pl = (pack or {}).get("plinth_rule") or {}
    ne = (pack or {}).get("near_edge") or {}
    tp = (pack or {}).get("thin_panel") or {}
    sg = (pack or {}).get("seam_gap") or {}
    if not (bs.get("enabled") or pl.get("enabled") or ne.get("enabled") or tp.get("enabled") or sg.get("enabled")):
        rep["skipped"] = "no map rule on in the pack"
        return new, rep
    if map_checked(spec):
        rep["skipped"] = "checked map: not changed (post-steps run on the fresh auto map only)"
        return new, rep
    if ne.get("enabled"):
        from engine.near_edge import snap_near_edges
        new, r = snap_near_edges(new, img, ne)
        rep["steps"].append(r)
    if bs.get("enabled"):
        from engine.bottom_snap import snap_bottoms
        new, r = snap_bottoms(new, img, bs)
        rep["steps"].append(r)
    if tp.get("enabled"):
        from engine.thin_panel import drop_thin_panels
        new, r = drop_thin_panels(new, img.shape, tp, img)
        rep["steps"].append(r)
    if pl.get("enabled"):
        if spec.get("no_plinth") or spec.get("tile_plinth"):
            rep["steps"].append({"rule": "plinth_rule", "skipped": "map says no_plinth / tile_plinth", "runs": []})
        else:
            from engine.plinth import add_plinths
            before = new
            new, r = add_plinths(before, img, pl)
            new, dropped = drop_duplicate_plinths(before, new, img.shape)
            r["dropped_duplicates"] = dropped
            r["added"] = [f["id"] for f in new["fronts"] if f["id"] not in {g["id"] for g in before["fronts"]}]
            rep["steps"].append(r)
    if sg.get("enabled"):
        from engine.seam_gap import add_seam_gaps
        new, r = add_seam_gaps(new, img, sg)
        rep["steps"].append(r)
    rep["changed"] = new != spec
    return new, rep
