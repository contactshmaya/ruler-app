"""handle_plan - המקום האחד שקובע איפה יש ידית (מנוע 10, 20.11.2026).
הכללים: "מתכנן ידיות 1" - kitchen\\bench-מחקר-10\\ידיות\\מתכנן-ידיות-כללים.md.  המספרים: handles.json ("planner" + mount).
plan(fronts, mm, img_w, old_side, P, floor) -> {id: {role, handle: bar|none, orient: h|v, n, us, side: L|R|C, line_mm,
line_from, hole_mm, len_mm, row, how, why}} - אותה תכנית למוט ולאינטגרלית (render._plan_handles / render.groove_plan קוראים מכאן).
מנוע 15 (21.11.2026) - כללים גרסה 2.1: lift במפה גובר על יחס הקלפה (0.95) · צד הידית הישנה בצילום = שלב 1 (עם hinge) ·
דלת גבוהה: מרכז 1000 מהרצפה (אין רצפה - 900 מעל תחתית הדלת) · שורת מגירות צרות - רק כשכל השורה צרה ·
מוט ארוך (292) במגירה מ-700 מ"מ, לפי עמודה (יובל 10:47 / 10:59).
No numpy, no engine imports: pure rules, easy to test."""
import json
import math
import os

DEFAULTS = dict(drawer_center_from_top_mm=60, door_bar_end_from_edge_mm=60, door_bar_center_from_side_mm=40,
                tall_center_from_floor_mm=1000, tall_center_above_bottom_if_no_floor_mm=900, tall_floor_max_bottom_mm=400,
                tall_min_h_mm=1200, max_bars_per_front=1,
                min_margin_mm=16, min_drawer_w_mm=240, min_drawer_h_mm=90, min_front_w_mm=120,
                narrow_door_center_w_mm=200, narrow_row_all_below_mm=360, klafa_w_over_h=0.95, pair_width_tol=0.15,
                pair_max_w_mm=650, false_front_h_tol=0.30, top_row_max_frac=0.40, wall_doors_handle=False,
                long_bar_from_w_mm=700, long_bar_hole_mm=292, old_handle_max_w_frac=0.35, old_handle_max_h_frac=0.45,
                len_mm=208, hole_mm=192)
_CAT = None


def catalog(path=None):
    """handles.json next to this file ({} if missing or broken - the defaults then)."""
    global _CAT
    if _CAT is None or path:
        try:
            with open(path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "handles.json"), encoding="utf-8") as fh:
                _CAT = json.load(fh)
        except Exception:
            _CAT = {}
    return _CAT


def handle(hid=None):
    c = catalog()
    hid = hid or c.get("default_bar")
    return next((h for h in c.get("handles", []) if h.get("id") == hid), {})


def params(hid=None):
    P = dict(DEFAULTS)
    P.update({k: v for k, v in (catalog().get("planner") or {}).items() if k in DEFAULTS})
    m = handle(hid).get("mount") or {}
    for k in ("len_mm", "hole_mm"):
        if m.get(k):
            P[k] = m[k]
    lh = P.get("long_bar_hole_mm")                              # the long bar of the same series (drawers from 700 mm)
    P["long_bar_len_mm"] = next((e.get("len_mm") for e in (handle(hid).get("lengths") or []) if isinstance(e, dict)
                                 and e.get("hole_mm") == lh and e.get("len_mm")), None) or ((lh or 0) + P["len_mm"] - P["hole_mm"])
    return P


def _box(q):
    xs = [p[0] for p in q]
    ys = [p[1] for p in q]
    d = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
    return dict(x0=min(q[0][0], q[3][0]), x1=max(q[1][0], q[2][0]), y0=min(q[0][1], q[1][1]), y1=max(q[2][1], q[3][1]),
                cx=sum(xs) / 4.0, wpx=(d(q[0], q[1]) + d(q[3], q[2])) / 2, hpx=(d(q[0], q[3]) + d(q[1], q[2])) / 2,
                xl=min(q[0][0], q[3][0]), xr=max(q[1][0], q[2][0]))


def plan(fronts, mm=None, img_w=1512, old_side=None, P=None, floor=None):
    """fronts: the map's fronts with "quad" (TL TR BR BL, px).  mm: {id: (W, H)} in mm for the fronts the engine can
    draw on (None = sizes unknown: only the scale-free rules - flaps and skipped fronts - for the integrated pull).
    old_side: {id: "L"|"R"} the side of the old handle in the photo (v2: a fact - the hinges stay - right after "hinge").
    floor: {id: mm} how high the bottom edge of a front is above the floor (None / missing = no floor in the photo)."""
    P = P or params()
    old_side = old_side or {}
    floor = floor or {}
    sized = mm is not None
    mm = mm or {}
    F, out = {}, {}
    for f in fronts:
        if f.get("quad") is None or f.get("id") is None:
            continue
        g = dict(f)
        g.update(_box([tuple(map(float, p)) for p in f["quad"]]))
        g["grp"] = str(f.get("group", ""))[:1]
        g["tgrp"] = str(f.get("_group_label") or f.get("group", ""))[:1]
        g["W"], g["H"] = mm.get(f["id"], (None, None))
        F[f["id"]] = g
    k = img_w / 1512.0

    def below_of(f):                                            # a front / an appliance right under it (oven tower)
        for g in F.values():
            if g is f:
                continue
            ov = min(f["x1"], g["x1"]) - max(f["x0"], g["x0"])
            if abs(g["y0"] - f["y1"]) < 25 * k and ov > 0.5 * (f["x1"] - f["x0"]):
                return g["id"]
        return None

    def false_front(f):                                         # a fixed panel in a row of drawers (over the sink)
        mates = [g for g in F.values() if g is not f and g.get("kind") == "drawer" and g["grp"] == f["grp"]
                 and g["sides"][0] == f["sides"][0]]
        return bool(mates) and all(abs(g["hpx"] - f["hpx"]) / max(g["hpx"], 1e-6) <= P["false_front_h_tol"] for g in mates)

    def top_rows():                                             # יובל 21.11 10:00: the top row over the fridge / over a
        T = [g for g in F.values() if g["tgrp"] == "T"]         # tall cabinet (group T) = a wall cabinet - no handle
        if not T:                                               # (geom renames T to B and keeps the map's letter in _group_label)
            return set()
        tol, frac, res = 25 * k, P["top_row_max_frac"], {}
        wd, ht = (lambda g: g["x1"] - g["x0"]), (lambda g: g["y1"] - g["y0"])
        for f in T:
            over = [g for g in T if g is not f and min(f["x1"], g["x1"]) - max(f["x0"], g["x0"]) > 0.5 * min(wd(f), wd(g))]
            below = [g for g in over if g["y0"] >= f["y1"] - tol]
            if any(g["y1"] <= f["y0"] + tol for g in over):
                res[f["id"]] = False                            # something of the tall run above it: not the top row
            elif below:                                         # its bottom edge is in the top part of its own column
                res[f["id"]] = ht(f) <= frac * (max(g["y1"] for g in below) - f["y0"])
            else:
                res[f["id"]] = None                             # nothing mapped under it (the fridge is not in the map)
        again = True
        while again:                                            # ... then it goes with its neighbour in the same row
            again = False
            for f in T:
                if res[f["id"]] is not None:
                    continue
                for g in T:
                    if res[g["id"]] and max(f["x0"], g["x0"]) - min(f["x1"], g["x1"]) < tol \
                            and min(f["y1"], g["y1"]) - max(f["y0"], g["y0"]) > 0.5 * max(ht(f), ht(g)):
                        res[f["id"]] = again = True
                        break
        top, bot = min(g["y0"] for g in T), max(g["y1"] for g in T)
        for f in T:                                             # alone: by the height of the whole tall run
            if res[f["id"]] is None:
                res[f["id"]] = len(T) > 1 and f["y1"] <= top + frac * (bot - top)
        return set(i for i, v in res.items() if v)

    TOP = top_rows()

    for fid, f in F.items():
        kind, typ, why = f.get("kind"), f.get("type", "front"), None
        if kind == "panel" and typ == "front" and f.get("price", True) is not False and f.get("facing") != "side" and false_front(f):
            kind = f["kind"] = "drawer"
            f["false_front"] = True
        if typ in ("appliance", "glass") or kind in ("appliance", "panel", "shelf"):
            why = {"appliance": "מכשיר", "glass": "זכוכית"}.get(typ, "פנל/מדף")
        elif f.get("price", True) is False:
            why = "לא בעבודה (price false)"
        elif f.get("facing") == "side":
            why = "חזית בזווית"
        elif f.get("handle_bar", True) is False:
            why = "handle_bar false במפה"
        elif kind not in ("door", "drawer"):
            why = "לא דלת ולא מגירה"
        elif sized and f["W"] is None:
            why = "אין גאומטריה (המנוע לא מצייר עליה)"
        elif sized and f["W"] < P["min_front_w_mm"]:
            why = "צרה מדי"
        if why:
            out[fid] = dict(role="skip", handle="none", why=why)
            continue
        ref = str(f.get("ref", ""))
        if kind == "drawer" or ref == "dishwasher" or f.get("_was_appliance"):   # an integrated dishwasher: like a top drawer
            role = "drawer"
        elif (sized and f["H"] > P["tall_min_h_mm"]) or ref == "fridge":
            role = "tall_door"
        elif f["grp"] == "U" or below_of(f) or fid in TOP:
            f["_top_of_tall"] = fid in TOP and f["grp"] != "U"
            ratio = (f["W"] / f["H"]) if sized else (f["wpx"] / max(f["hpx"], 1e-6))
            lift = f.get("lift")                                # v2: "lift" in the map wins (true / false); no field - the ratio
            role = "klafa" if (bool(lift) if lift is not None else ratio >= P["klafa_w_over_h"]) else "wall_door"
        else:
            role = "klafa" if f.get("lift") else "base_door"
        out[fid] = dict(role=role)
        if sized:
            out[fid].update(W=round(f["W"]), H=round(f["H"]))
        if role in ("drawer", "base_door"):
            out[fid]["row"] = "top:%s" % f["sides"][0]
        elif role == "wall_door":
            out[fid]["row"] = "bottom:%s" % f["sides"][2]
    for fid, o in out.items():
        if o["role"] == "klafa":
            o.update(handle="none", why="קלפה")
        elif o["role"] == "wall_door" and not P.get("wall_doors_handle"):   # יובל 20.11 23:47: wall cabinets have no
            o.update(handle="none", why="ארון קיר – בלי ידית")              # handles (the doors are made a little longer)
        if o.get("handle") == "none" and F[fid].get("_top_of_tall"):
            o["why"] = "שורה עליונה מעל מקרר / ארון גבוה = ארון קיר – בלי ידית"
    if not sized:
        for o in out.values():
            o.setdefault("handle", "bar")
        return out
    doors = [i for i, o in out.items() if o["role"] in ("base_door", "wall_door", "tall_door")]
    paired = {}
    for a in sorted(doors, key=lambda i: F[i]["cx"]):          # pairs, left to right: the handles at the middle seam
        if a in paired:
            continue
        for b in doors:
            if b == a or b in paired or out[b]["role"] != out[a]["role"] or F[a]["sides"][1] != F[b]["sides"][3]:
                continue
            wa, wb = F[a]["W"], F[b]["W"]
            if abs(wa - wb) / max(wa, wb) <= P["pair_width_tol"] and max(wa, wb) <= P["pair_max_w_mm"]:
                paired[a], paired[b] = (b, "R"), (a, "L")
            break
    centers = {}
    for g in set(F[i]["grp"] for i in out):
        xs = [F[i]["cx"] for i, o in out.items() if F[i]["grp"] == g and o["role"] != "skip"]
        if xs:
            centers[g] = (min(xs) + max(xs)) / 2

    def corner_side(f):                                         # the neighbour at an angle: the hinge is there
        for side, ln in (("L", f["sides"][3]), ("R", f["sides"][1])):
            for g in F.values():
                if g is not f and g.get("facing") == "side" and ((side == "L" and g["sides"][1] == ln) or (side == "R" and g["sides"][3] == ln)):
                    return side
        return None
    L, mg = P["len_mm"], P["min_margin_mm"]
    narrow_rows, row_w = set(), {}
    for fid, o in out.items():                                  # every drawer of a row (the group + the top line)
        if o["role"] == "drawer":
            row_w.setdefault((F[fid]["grp"], F[fid]["sides"][0]), []).append(F[fid]["W"])
    for fid, o in out.items():
        f = F[fid]
        W, H, r = f["W"], f["H"], o["role"]
        if r in ("skip", "klafa") or o.get("handle") == "none":
            continue
        if r == "drawer":
            if H < P["min_drawer_h_mm"]:
                o.update(handle="none", why="מגירה נמוכה מ־%d" % P["min_drawer_h_mm"])
                continue
            if W < max(P["min_drawer_w_mm"], L + 2 * mg):
                o.update(handle="none", why="צרה מ־%d – המוט לא נכנס" % max(P["min_drawer_w_mm"], L + 2 * mg))
                narrow_rows.add((f["grp"], f["sides"][0]))
                continue
            us = [0.5]                                          # יובל 21.11 00:59 / 10:48: ידית אחת לחזית, תמיד, במרכז (max_bars_per_front 1)
            o.update(handle="bar", orient="h", n=len(us), us=us, side="C", line_from="top", hole_mm=P["hole_mm"], len_mm=L,
                     line_mm=round(min(P["drawer_center_from_top_mm"], H / 2.0)))
            if f.get("false_front"):
                o["how"] = "חזית מדומה – ידית לאחידות השורה"
            elif str(f.get("ref", "")) == "dishwasher":              # מנוע 12: היה kind - משתנה מהלולאה הקודמת, סימן כל מגירה
                o["how"] = "מדיח משולב – כמו מגירה עליונה"
            elif f.get("_was_appliance"):                         # מנוע 13: geom מוחק ref במכשיר משולב (מדיח של מטבח-E) – נשאר רק _was_appliance
                o["how"] = "מכשיר משולב (מדיח) – כמו מגירה עליונה"
            continue
        hinge = str(f.get("hinge", "")).upper()[:1]
        if hinge in ("L", "R"):
            sd, how = ("R" if hinge == "L" else "L"), "ציר מהמפה"
        elif old_side.get(fid) in ("L", "R") and W >= P["narrow_door_center_w_mm"]:   # v2: the hinges stay where they are -
            sd, how = old_side[fid], "צד הידית הישנה בצילום (הציר נשאר)"   # the old handle in the photo is a fact, step 1
        elif fid in paired:
            sd, how = paired[fid][1], "זוג עם %s" % paired[fid][0]
        elif corner_side(f):
            sd, how = ("R" if corner_side(f) == "L" else "L"), "ציר בצד הפינה"
        elif W < P["narrow_door_center_w_mm"]:
            sd, how = "C", "דלת צרה – מרכז"
        else:
            sd, how = ("L" if f["cx"] > centers.get(f["grp"], f["cx"]) else "R"), "לכיוון מרכז הריצה (ברירת מחדל)"
        if (sd == "L" and f["xl"] <= 3) or (sd == "R" and f["xr"] >= img_w - 3):
            o.update(handle="none", why="צד הידית מחוץ לתמונה")
            continue
        if r != "tall_door" and H < P["door_bar_end_from_edge_mm"] + L + mg:
            o.update(handle="none", why="הדלת נמוכה – המוט לא נכנס")
            continue
        o.update(handle="bar", orient="v", n=1, side=sd, how=how, hole_mm=P["hole_mm"], len_mm=L)
        if r == "tall_door":                                    # v2: the centre 1000 mm above the floor
            fb = floor.get(fid)
            if fb is not None and -50 <= fb <= P["tall_floor_max_bottom_mm"]:
                o.update(line_from="bottom_center", line_mm=round(P["tall_center_from_floor_mm"] - fb), floor_mm=round(fb),
                         line_how="מרכז %d מהרצפה" % P["tall_center_from_floor_mm"])
            else:
                o.update(line_from="bottom_center", line_mm=P["tall_center_above_bottom_if_no_floor_mm"],
                         line_how="אין רצפה – %d מעל תחתית הדלת" % P["tall_center_above_bottom_if_no_floor_mm"])
        else:
            o.update(line_from="top" if r == "base_door" else "bottom", line_mm=P["door_bar_end_from_edge_mm"])
    for fid, o in out.items():                                  # a row of spice drawers: all of it without - v2: only when
        f = F[fid]                                              # every drawer of the row is narrow (one narrow drawer in a
        rk = (f["grp"], f["sides"][0])                          # regular row: only that one)
        if o.get("handle") == "bar" and o["role"] == "drawer" and rk in narrow_rows \
                and all(w is not None and w < P["narrow_row_all_below_mm"] for w in row_w.get(rk, [])):
            o.update(handle="none", why="שורת מגירות צרות – כל השורה בלי")
    lw, lh, ll = P.get("long_bar_from_w_mm"), P.get("long_bar_hole_mm"), P.get("long_bar_len_mm")
    if lw and lh and ll:                                        # יובל 21.11 10:47: the long bar (292) on a drawer from 700 mm -
        dr = [i for i, o in out.items() if o["role"] == "drawer" and o.get("handle") == "bar"   # by the column, 2 lengths only
              and str(F[i].get("ref", "")) != "dishwasher" and not F[i].get("_was_appliance")]    # (a dishwasher front is 600: 192)
        col = {i: i for i in dr}

        def root(i):
            while col[i] != i:
                i = col[i]
            return i
        for a in dr:
            for b in dr:
                fa, fb_ = F[a], F[b]
                if a == b or fa["grp"] != fb_["grp"]:
                    continue
                ov = min(fa["x1"], fb_["x1"]) - max(fa["x0"], fb_["x0"])
                if (fa["sides"][1] == fb_["sides"][1] and fa["sides"][3] == fb_["sides"][3]) \
                        or ov >= 0.8 * max(fa["x1"] - fa["x0"], fb_["x1"] - fb_["x0"]):
                    col[root(a)] = root(b)
        cols = {}
        for i in dr:
            cols.setdefault(root(i), []).append(i)
        for ids in cols.values():
            if max(F[i]["W"] for i in ids) < lw:
                continue
            for i in ids:
                if F[i]["W"] >= ll + 2 * mg:                    # (a drawer of the column that is too narrow keeps 192)
                    out[i].update(hole_mm=lh, len_mm=ll, col_w=round(max(F[j]["W"] for j in ids)),
                                  len_how="מגירה מ־%d (עמודה) – מוט %d" % (lw, lh))
    return out
