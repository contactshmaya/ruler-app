__version__ = "T9q"
"""Plinth rule (D-173 rule 4, owner 2026-12-19 "Yes, start plinths"): add the plinth (toe-kick) strips to a map.

A deterministic post-step on a finished map (agent or hand), $0, pure numpy / OpenCV, no network. It never moves,
removes or retypes an existing line or front; it only appends lines and parts of type "plinth".

Steps
1. Floor-row parts: painted / appliance parts of the floor-standing groups (`groups`, default base B and tall T) with
   no other part below them in their column. Side / end panels (kind "panel") never start a plinth run: they usually
   run down to the floor. A floor-row part must reach below the highest base-row top (a tall-row cabinet over an
   unmapped fridge or niche does not stand on the floor).
2. Runs: floor-row parts are chained left to right while their bottom edges are one straight line (angle <= join_deg,
   next part's bottom-left corner <= join_tol of the run's line) and they touch (gap <= join_gap x column height).
   Anything else between them - a tall unit, a floor-standing appliance, a panel down to the floor, a corner - ends
   the run, so each run is one continuous straight plinth.
   An appliance whose bottom lies lower than its neighbours' (a free-standing cooker, fridge, dishwasher) breaks the
   chain (its bottom is not on the run's line); a run made only of appliances gets no plinth (standalone_types).
   A base-row column more than tall_factor x the photo's median base column is a tall unit labelled B.
3. Floor line: the plinth is the band between the run's bottom line (door bottoms, D-173 rule 2) and the floor. Its
   height prior is physical: plinth 80-200 mm under base fronts of ~700-800 mm -> ratio_min..ratio_max of the base
   column height measured in the photo (tall columns: tall_base_share of their height). Candidate floor lines point at
   the wall's vanishing point (vp_correct.fit_vp on the run parts' own top and bottom lines; +-tilt_px for lens / VP
   error) and are scored with line_fit.seam_response (brightness step or thin dark gap, median along the line).
   Occluder polygons of the map give no response.
4. Visible or not: a plinth is added only if the chosen floor line
   - is a line at all: median response >= min_resp (line_fit's "the photo shows no line here" floor),
   - stands out: >= prominence x the median score of all candidate lines in the band (texture, legs and clutter give
     flat scores),
   - runs along the plinth: >= support of the visible samples on it respond >= min_resp, with >= visible of the
     samples not hidden by an occluder,
   - the run is >= min_len_px long, its bottom edge is <= max_tilt_deg from horizontal, and the floor line lies
     inside the photo (border_px) along >= min_visible_share of the run; samples outside the photo give no response,
     like occluders, and the straight floor line found is carried along the whole run.
   Among the candidate heights, the FIRST local peak from the run's bottom down that passes these tests is the floor
   (a stronger edge further down - a tile joint, a mat, a table edge - must not win, as line_fit F2).
   Otherwise the run is reported with its reason and no part is added ("if none is visible, add none").
Switched by packs/<vertical>/rules.json -> "plinth_rule" (enabled false until the owner's review of the T9 sheets).
"""
import copy

import cv2

import numpy as np

from engine import vp_correct as V
from engine.line_fit import _path_scores, seam_response, work_image

DEFAULTS = {
    "enabled": False,
    "groups": ["B", "T"],              # floor-standing rows (map group); maps without groups: every part
    "part_types": ["front", "appliance", "glass"],
    "ratio_min": 0.07,                 # plinth height / base column height (80-200 mm under ~700-800 mm of fronts,
    "ratio_max": 0.32,                 # widened for perspective and worktop differences)
    "tall_base_share": 0.36,           # tall column (~2.1-2.3 m) -> base-height equivalent (~0.8 m)
    "tall_factor": 1.6,                # a base-row column > this x the photo's median base column is a tall unit
    "join_deg": 6.0,
    "join_tol_frac": 0.03, "join_tol_min_px": 4.0,
    "join_gap_frac": 0.15,
    "lower_frac": 0.5,                 # a part whose bottom is lower than the run line by > lower_frac x the smallest
                                       # plinth height stands on the floor (not a run member)
    "min_resp": 4.0,                   # line_fit's min_resp (L units 0-255)
    "prominence": 1.5,
    "support": 0.6,
    "visible": 0.5,
    "tilt_px": 2.0,
    "border_px": 6.0,
    "min_len_px": 40.0,
    "image": "L",
    "standalone_types": ["appliance"],  # a run of only these (a free-standing dishwasher, cooker, wine cooler)
                                       # stands on its own feet / kick plate: no cabinet plinth
    "max_tilt_deg": 50.0,              # a run whose bottom edge is steeper than this is no floor line (side views)
    "min_visible_share": 0.4,          # the plinth band must be in the photo along >= this share of the run
    # T9e geometry (owner review of the T9 sheets, OWNER_REVIEW_20261219.md); "T9" = the T9 geometry unchanged
    "geometry": "T9e",
    "ratio_min_t9e": 0.03,             # ref plinths measure 0.024-0.06 of the column height on bs05 / bs06 / bs07
    "min_plinth_px": 4.0,              # (T9's 0.07 forced the floor line below the real seam there)
    "top_share": 0.02, "top_min_px": 3.0, "top_gain": 1.25,       # trace_top: search depth, needs 1.25 x the map line
    "shade_ratio": 2.0,                # a later edge this much stronger, stepping the same way: first = shading
    "shade_dl": 5.0, "shade_chroma": 8.0, "shade_de": 8.0,        # shadow_over (see there)
    "cp_skip_px": 2.0,                 # plinth colour: rows from here (under the door gap) to 2 px above the seam
    "cp_floor_min_px": 8.0, "cp_floor_share": 0.5,                # floor colour: rows below the seam
    "trace_share": 0.25, "trace_min_cols": 0.3,                  # angle: per-column edge within +-share x height
    "tilt_share": 0.8, "mid_share": 0.25,                         # angle: ends apart by <= tilt_share x height
    "end_step_px": 2.0, "end_min_contrast": 8.0, "end_de": 15.0,  # ends: plinth vs floor colour (Lab dE)
    "end_reach": 0.15, "end_gap_steps": 2, "end_trim": 0.25,      # x column height out / in
    "end_local_colour": False,         # T9m (T-097): the outward walk judges by the colours at this end (the plinth just
                                       # inside it, followed step by step, and the floor directly under the band), not by
                                       # the run's medians - the light can change along a run. Engine default off; the
                                       # kitchens pack turns it on
    "end_local_len": 0.15,             # x column height: the least run end the local look needs; the band window at each end for line_bay
    "end_local_keep": 8,               # accepted steps that make the followed reference (median)
    "end_local_floor_px": (4, 6, 8, 10),   # px under the floor line where the floor under the band is read
    "line_bay": False,                 # T9m (T-097): two plinths on one straight line with an open bay between them meet
                                       # in one joint when the band across the gap is plinth (corner_bay_reach /
                                       # corner_bay_share, the corner bay rule's limits). Engine default off; pack on
    "corner_reach": 0.5, "corner_in_share": 0.5,                  # corner meeting point within reach of both ends
    "corner_max_lean_deg": 35.0,       # T9e only: the corner seam (top crossing -> floor crossing) stands roughly
                                       # upright and is 0.4-2.5 x the plinth height long
    # T9f (owner review of the T9e sheets, OWNER_REVIEW_20261220.md rules 1-4): ends and corner joints are vertical
    "vertical_ends": True,             # False = T9e ends (perpendicular to the plinth, corner seam top -> floor crossing)
    "vert_max_lean_deg": 12.0,         # a cabinet / tower side line counts as "the vertical" up to this lean
    "vert_reach": 0.5,                 # x column height: the nearest such line within this gives the end's direction
    "snap_kept": 1.0,                  # x plinth height: a map end / corner moves onto a cabinet line this close
    "snap_photo": 0.3,                 # x plinth height: an end found in the photo (walk, object in front) - less
    "snap_corner": 0.0,                # x plinth height: a corner joint stays on the plinths' own floor crossing
                                       # (T9g rule 6: the plinth is set back, its corner is not under the cabinet's)
    "front_min_steps": 3,              # object in front (fridge): >= this many steps of neither plinth nor door colour
    "front_max_share": 0.5,            # trim at most this share of the plinth for an object in front
    "corner_min_h": 0.4, "corner_max_h": 2.5,   # corner joint height (top line to floor crossing) x plinth height
    # T9g (owner review of the T9f sheets, OUTPUT T9f_plinth_vertical_20261220/OWNER_REVIEW_20261220.md rules 1-6)
    "walk_bridges_appliance": False,   # True = T9e: the photo walk jumps a whole built-in appliance unchecked
    "void_open_dl": 30.0, "void_open_share": 0.4, "void_open_min": 0.3,   # T9h: only a dark void splits
    "appliance_breaks_run": True, "bridge_max_share": 1.5,  # ... joined again only where the plinth colour runs
                                       # on under the appliance (<= 1.5 x column height)      # rule 1: a plinth never crosses an appliance opening (dishwasher); False = T9e
                                       # bridging (one plinth under a built-in appliance)
    "void_dl": 0.0, "void_share": 0.2,  # rule 2 (OFF: on the 44 maps it cut 20+ good ends by 28-80 px; 12.0 = on):
                                       # the band is a void / shadow when its L is below the plinth's by
                                       # >= max(void_dl, void_share x plinth L) and dE >= end_de
    "void_min_steps": 2,
    "open_de": 20.0, "open_len": 2.0, "open_gap": 1.0, "open_dark_dl": 30.0, "open_dark_share": 0.5, "open_p75_dl": 100.0,  # rule 1 (T9g): an open cabinet (no door) above the end -
                                       # door strip dE > open_de over >= open_len x plinth height from the end
                                       # (gaps <= open_gap x height) -> the plinth stops at its door
    "shared_joint": True,              # rule 3: both plinths' top lines pass through one joint top point
    "joint_max_tilt": 0.35,            # x plinth height: largest move of a top line's end to reach the shared point
    "line_guard": 10.0,                # rule: a run whose map bottom line shows no edge (top response < this) AND
                                       # whose floor line is weak (< this) is a wrong agent line ...
    "realign": True, "realign_share": 0.25, "realign_keep": 0.6,   # T9h ... re-aligned, never dropped
    "parallel_tol": 1.3,               # rule 4: end heights of the plinth keep the run's perspective (ratio of the
                                       # column heights at its ends) within this factor; None = off (T9e)
    # T9i end rules (owner review INTEG 2026-12-21): a free end is found from the end front above (guide), not from
    # brightness; then corner / flush (appliance, wall, object down to the floor) / set back (open space)
    "end_rules": False,                # engine default off (T9e-T9h behaviour); the kitchens pack switches it on
    "end_guide_reach": 0.08,           # x column height: photo search for the cabinet side around the guide end
    "end_strip": [0.02, 0.10],         # x column height above the plinth top: the door strip sampled for that side
    "corner_in_len": 0.0,              # T9i (owner T9h crops 3, 4, 6): share of a plinth's length its corner may lie
                                       # inside its end - plinths that cross are trimmed to the crossing
    "corner_past_open": False,         # T9i (owner T9h crop 2): a corner is still made next to an open cabinet end
    "occlusion_trim": False,           # T9i (owner T9h crop 9): a corner joint's top point stays below the fronts in
                                       # front (a horizontal trim by map quads cut bs06's good left end: not used)
    "end_side_de": 30.0,               # Lab dE: a sharp step from the doors' colour (either way) = the cabinet side
    "end_side_min": 0.025,             # x column height: a photo side closer than this to the map's side is not used
    "end_out_min": 0.03,               # x column height: beyond the side, the non-door stretch must be this long
    "setback_max": 0.6,                # x plinth height: open end, where the visible plinth end is searched
    "setback_de": 12.0,                # Lab dE: a visible plinth end needs this contrast (either direction)
    "setback_default": 0.15,           # x plinth height (~ 18 mm under a ~ 120 mm plinth) when no end is visible
    "setback_out": 0.15,               # x plinth height (>= 6 px): beyond a visible end the band stays off the plinth
                                       # colour this long - a thin joint between two boards is never an end
    "end_band_cap": 0.06,              # x column height: deepest band sample for the end rules (ref plinths 0.024-0.06)
    "end_one_object_de": 20.0,         # Lab dE: strip and band beyond the end within this = one object (appliance)
    "wall_gap": 0.07,                  # x plinth height (~ 8 mm, the skirting tile) short of the wall line
    "wall_recess": False,              # T9q (ruler-app T-132 A): a wall end also stops where the RECESSED plinth meets
                                       # the wall seen from the camera (_wall_recess_px), not at the door plane's line
    "recess_ratio": 0.5,               # plinth set-back behind the door face / plinth height (~ 50-60 mm behind a
                                       # 100-120 mm plinth; the low end, so the end is never pulled in too far)
    "appliance_door_end": False,       # T9q (T-132 A, CTO rule): an appliance end stops at the photo's visible plinth end,
                                       # else under the end door's outer edge, never beyond it
    "side_strip": False,               # T9q r5 (ruler-app T-138, 075418 dishwasher end): at an appliance end, a cabinet
                                       # side seen as a strip between the plinth and the appliance ends the plinth at the
                                       # strip's inner edge (_side_strip; setback_de / end_de / setback_out unchanged)
    "recess_focal_35mm": 26.0,         # 35 mm-equivalent focal length of a phone's main camera (no EXIF on the work image)
    "floor_joints": False,             # T9q r3 (ruler-app T-142, owner's high-angle demo points 1, 2, 7): an edge is never
                                       # skipped as shading (shade_ratio / shadow_over) when the floor's tile joints run
                                       # on up through the band under it and end at it - that band is floor in the
                                       # cabinet's shadow, not lit plinth (plinth and tiles can share one colour cast) -
                                       # and the photo's other plinths agree: edge k's depth / column height is nearer
                                       # their median than the lower edge's (no other plinth: no change). Engine default
                                       # off; the kitchens pack turns it on (_floor_joints_end_at, add_plinths pass 2)
    "jt_dl": 6.0,                      # L units: a joint is a thin line this much darker than the row around it
    "jt_shear": 1.0,                   # px along the run per px down: joint lean searched (+-45 deg off the normal)
    "jt_keep": 0.5,                    # the joint's darkness in the band above j >= this x its darkness under j
    "jt_end": 0.35,                    # ... and in the plinth's upper half <= this x its darkness in that band
    "jt_min": 2,                       # joints that do so (one tile joint alone can be a plinth board seam)
    "jt_hp_px": 15,                    # px: the row's local mean for the darkness of a line
    "jt_nms_px": 8,                    # px: two joints closer than this are one
    "border_run_on": False,            # T9q r4 (ruler-app T-143, owner's high-angle demo points 5, 6): where the front beyond
                                       # an end is cut by the photo's edge (its bottom edge on the photo frame, so its own
                                       # run is refused as outside the photo), the plinth runs on under it to its visible
                                       # end - the photo frame - instead of stopping flush at that front as at an
                                       # appliance (_border_run_on). Engine default off; the kitchens pack turns it on
    # T9j (owner review of the T9i sheet, output/T9i_plinth_ends_20261221/review/QUESTIONS.md)
    "seam_gap_keep": False,            # a floor line that is no thin dark gap moves up, parallel, onto the dark plinth-
    "seam_gap_up": 0.3,                # floor gap within this x plinth height above (own_075348: the shadow's edge)
    "ajar_door_ends": False,           # a door ajar in front ends the plinth at its edge (_ajar_end)
    "door_min_steps": 4,               # px: the band keeps the open door's colour this long beyond its edge
    "ajar_nearest": False,             # T9l (T-083, owner T9j crop 5, own_075348): the door's edge is where the band
                                       # turns from the plinth's colour (this row, inside the run) to nearer the door's
                                       # than the plinth's, >= end_de from the plinth - the door's face over the plinth
                                       # may be in shade, far from the door strip above
    "end_colour_trim": False,          # T9l (T-083, owner T9j crop 6): a kept / walked end moves in (never out) to
    "end_colour_trim_max": 0.15,       # the plinth's own colour edge, up to this x plinth height, at ends of these
    "end_colour_trim_types": ["appliance", "object"],     # end_rules end types (something standing on the floor)
    "end_seam": False,                 # T9l r2 (owner's eye on the T9l crop 5, own_075418): within that window a dark
                                       # seam across the band (>= end_de darker than both sides, <= 3 px wide) on most
                                       # rows is the plinth's end - the appliance's kick beside it may share its colour
    "reach_object": False,             # an open end runs on past the cabinet side to an object on the floor (corner)
    "reach_win": 5,                    # px: median window along the band for _reach_object
    "tall_by_neighbour": False,        # a base-row column > tall_factor x its corner / side neighbour's is a tall unit
    # T9k (owner review of the T9j sheet, output/T9j_plinth_fixes_20261221/review/QUESTIONS.md)
    "wall_line": False,                # #10 sh08: a run whose map bottom line is off takes its same-wall neighbour's
    "wall_line_deg": 15.0,             # top line (angle <= this, ends within wall_line_reach x column height) when
    "wall_line_reach": 0.5,            # the photo's door-bottom edge follows that line better on this run's own
    "wall_line_gain": 1.5,             # stretch (>= gain x its own line's response and >= line_guard)
    "corner_top": False,               # #4 / #8 bs07: a corner joint's top point moves down (never up) onto the photo's
    "corner_top_max": 0.2,             # plinth top on the joint line - a sharp colour step (>= corner_top_de within
    "corner_top_de": 30.0,
    "corner_bay": False,               # owner eye on T9k crops 1, 2 (sh08 old): a plinth reaches a corner out of
    "corner_bay_reach": 1.0,           # corner_reach when the photo shows plinth the whole way there (an open bay, no
    "corner_bay_share": 0.9,           # map part on the band) - up to this x column height, on this share of samples;
    "corner_bay_search": 0.06,         # the corner then sits on the photo's floor seam under the bay, searched within
                                       # this x column height of the extended floor line
    "corner_bay_search_fit": 0.08,     # T9k r3: the bay part's own top / floor fit, within this x column height;
    "corner_bay_split_px": 2.0,        # split off as its own plinth when > this px off the extended lines at the corner
    "open_bay_band": False,            # D-245 (owner, replaces rule 1 for open cabinets): under an open cabinet / bay the
                                       # photo decides - the band there shows plinth (nearer the plinth's colour than
                                       # the floor's on >= corner_bay_share of the samples) -> the plinth continues
                                       # under it (a missing door: the end report gets "open_bay" for the carpenter to
                                       # confirm); no plinth in the band -> a cavity (appliance space), the plinth stops
    "panel_corner": False,             # T9n (T-104, D-266, own_hob_low W1): under an end side panel on the run's line,
                                       # when the walk found plinth under it, the plinth runs to the panel's outer side
                                       # (the corner) unless the band shows floor or a map part stands on it first.
                                       # Engine default off; the kitchens pack turns it on
    "top_below_parts": False,          # T9n (T-104, D-266): the top line never rises into a front / panel above it
    "top_below_tol": 1.0,              # px: a top end more than this inside a part's bottom line moves down onto it
    "floor_clamp": False,              # T9o (T-113 c): the plinth's bottom never lies below the floor line found in the
                                       # photo (floor_seam: the plinth -> floor colour change across the band). No line
                                       # found -> nothing changes. Moves the bottom up only. Engine default off; pack on
    "floor_cols": 24,                  # sample columns along the plinth (5 %-95 % of its length)
    "floor_de": 15.0,                  # Lab dE plinth colour vs floor colour (as end_de): below it a column has no seam
    "floor_share": 0.8,                # a seam: >= this share of the band below it (down to the bottom) is floor-like
    "floor_inlier_px": 4.0,            # column seams within this of the fitted line (or 0.08 x plinth height) agree
    "floor_support": 0.6,              # >= this share of the valid columns agree -> the floor line is found
    "floor_min_cols": 6,               # fewer valid columns (occluded, outside the photo, no contrast) -> none found
    "floor_min_move": 6.0,             # px (or 0.08 x plinth height): a smaller gap is left alone (the thin dark seam gap, T9j)
    "floor_edge": 1.5,                 # the seam's colour step >= this x the step at the current bottom (and >= floor_de)
    "floor_min_h": 0.25,               # the seam lies >= this share of the plinth's height below its top
    "floor_gap": False,                # T9p (T-113 follow-up, owner point 4, own_075318 PL1): when the clamp moves a
                                       # bottom onto a line that is no thin dark gap (the edge of the floor's shadow), the
                                       # nearest thin dark plinth-floor gap above it (within seam_gap_up x the plinth
                                       # height, darker than both sides by shade_dl, as T9j) is the floor line. Pack on
    "floor_gap_support": 0.5,          # T9p: ... and darker so on >= this share of the columns (scattered dark rows of a
                                       # texture or a figure in front are no gap: hp15 old PL2 reaches 0.27)
    "corner_part_clip": False,         # T9p r2 (T-113 follow-up, owner point 9, own_075418): a map part (a side panel)
                                       # whose slanted bottom edge crosses a plinth's top line near a corner joint covers
                                       # part of the plinth's quad (lit from the part's face: a light triangle) - the
                                       # shared joint's top point moves to that crossing, its bottom point (the real
                                       # corner, D-266) stays. Up to corner_clip_reach x plinth height from the joint,
                                       # joint lean <= corner_max_lean_deg. Pack on
    "corner_clip_reach": 1.0,
    "bay_floor": False,                # T9p r5 (T-113 follow-up, owner point 3, own_075318): the open-bay joint
                                       # (line_bay) is judged with the floor line found in the photo (floor_seam) where
                                       # a plinth's own floor line lies below it. Pack on
    "top_snap": False,                 # T9p r4 (T-113 follow-up, owner point 1, own_075318 PL2): the plinth's top line
                                       # snaps to the bottom line of the fronts standing on it (bottom along the top
                                       # within join_deg, corners within max(join_tol_min_px, top_snap_near x plinth
                                       # height)); where their bottoms are not one line (within top_below_tol + 1 px),
                                       # the plinth is split at that front's side, each piece on its own fronts' line -
                                       # no strip between fronts and plinth, no top inside a part (T9n). Pack on
    "bay_run": False,                  # T9p r7 (T-113 follow-up, owner's eye on the synced render, own_075318): a
                                       # plinth carried across an open bay (line_bay, joint with the next plinth) takes
                                       # the run id of the plinth it continues - a renderer lights a run as one. Pack on
    "top_snap_near": 0.25,
    "top_snap_max": 0.2,               # x plinth height: a larger move at a piece's end is a wrong line, not a sliver
    "top_snap_min_len": 40.0,          # px: a piece shorter than this -> no split, nothing changes
    "corner_bay_min_len": 0.2,         # (bay part >= this x column height)             # 1.5 px) up to this x the plinth height below it
}


def _quads(spec):
    from engine.harness import quads
    return quads(spec)


def _y_at(a, b, x):
    """y of segment a-b's line at x (a, b: 2-vectors)."""
    if abs(b[0] - a[0]) < 1e-6:
        return float(max(a[1], b[1]))
    t = (x - a[0]) / (b[0] - a[0])
    return float(a[1] + t * (b[1] - a[1]))


def _xov(qa, qb):
    a0, a1 = qa[:, 0].min(), qa[:, 0].max()
    b0, b1 = qb[:, 0].min(), qb[:, 0].max()
    ov = min(a1, b1) - max(a0, b0)
    return ov / max(min(a1 - a0, b1 - b0), 1e-6)


def _parts(spec, Q, c):
    has_groups = any(f.get("group") for f in spec["fronts"])
    out = []
    for f in spec["fronts"]:
        if f["id"] not in Q or f.get("type", "front") not in c["part_types"]:
            continue
        if has_groups and f.get("group") not in c["groups"]:
            continue
        out.append(f)
    return out


def _column_height(f, q, cand, Q, H, c):
    """Base-equivalent height (px) above the part's bottom middle, and whether its top is cut by the photo."""
    xm = float((q[2][0] + q[3][0]) / 2)
    yb = _y_at(q[3], q[2], xm)
    top = _y_at(q[0], q[1], xm)
    cut = min(q[0][1], q[1][1]) <= c["border_px"]
    for o in cand:
        if o["id"] == f["id"] or o.get("group") != f.get("group"):
            continue
        qo = Q[o["id"]]
        if _xov(q, qo) < 0.5 or qo[:, 1].mean() > q[:, 1].mean():
            continue
        yt = _y_at(qo[0], qo[1], xm)
        if yt < top:
            top = yt
            cut = min(qo[0][1], qo[1][1]) <= c["border_px"]
    h = yb - top
    if f.get("group") == "T":
        h *= c["tall_base_share"]
    return max(h, 1.0), bool(cut)


def _below(q, qo):
    """Is part qo below part q: its centre lies beyond q's bottom line, on the side away from q (works on slanted
    side walls, where a lower drawer's top corner can be higher in the photo than the upper drawer's centre)."""
    a, b = q[3].astype(float), q[2].astype(float)
    d = b - a
    side = lambda pt: d[0] * (pt[1] - a[1]) - d[1] * (pt[0] - a[0])  # noqa: E731
    return np.sign(side(qo.mean(0))) != np.sign(side(q.mean(0))) and np.sign(side(qo.mean(0))) != 0


def floor_row(spec, Q, H, c):
    """Parts with nothing below them in their column (any map part counts as 'below')."""
    cand = _parts(spec, Q, c)
    # a floor-standing part reaches below the highest base front top (a tall-row part over an unmapped fridge or
    # an open niche does not stand on the floor)
    btops = [float(min(Q[f["id"]][0][1], Q[f["id"]][1][1])) for f in cand if f.get("group") == "B"]
    ymin = min(btops) if btops else -np.inf
    rows = []
    for f in cand:
        q = Q[f["id"]]
        if float(max(q[2][1], q[3][1])) <= ymin:
            continue
        below = False
        for o in spec["fronts"]:
            if o["id"] == f["id"] or o["id"] not in Q:
                continue
            qo = Q[o["id"]]
            if _xov(q, qo) >= 0.5 and _below(q, qo):
                below = True
                break
        if below:
            continue
        h, cut = _column_height(f, q, cand, Q, H, c)
        rows.append({"f": f, "q": q, "h": h, "cut": cut})
    good = [r["h"] for r in rows if not r["cut"] and r["f"].get("group") != "T"]
    med = float(np.median(good)) if good else None
    for r in rows:
        if med and r["f"].get("group") != "T" and r["h"] > c["tall_factor"] * med:
            r["h"] *= c["tall_base_share"]          # a tall unit labelled as base row: base-height equivalent
            r["tall_by_height"] = True
        if r["cut"] and med:
            r["h"] = max(r["h"], med)
    if c.get("tall_by_neighbour"):
        _tall_by_neighbour(rows, c)
    return rows


def _tall_by_neighbour(rows, c):
    """T9j (owner T9i crop 10, bs07 old): a tall unit labelled base row that the photo-wide median misses (the near
    tall unit and the corner towers lift the median). Two floor-row fronts that touch (a bottom corner of one within
    join_gap_frac x column height of the other's) stand at the same depth, so their column heights compare directly: a column > tall_factor
    x its touching neighbour's is a tall unit; a front touching a tall unit with a column of about its height
    (within tall_factor) is one too. Base-height equivalent as for the median test."""
    raw = [r["h"] / (c["tall_base_share"] if r.get("tall_by_height") or r["f"].get("group") == "T" else 1.0)
           for r in rows]
    tall = [bool(r.get("tall_by_height") or r["f"].get("group") == "T") for r in rows]

    def touch(a, b):
        tol = max(c["join_tol_min_px"], c["join_gap_frac"] * min(raw[a], raw[b]))
        qa, qb = rows[a]["q"], rows[b]["q"]
        return min(np.linalg.norm(qa[2] - qb[3]), np.linalg.norm(qa[3] - qb[2])) <= tol

    fr = [i for i, r in enumerate(rows) if r["f"].get("type", "front") == "front" and not r["cut"]]
    changed = True
    while changed:
        changed = False
        for i in fr:
            if tall[i]:
                continue
            for j in fr:
                if j == i or not touch(i, j):
                    continue
                if (not tall[j] and raw[i] > c["tall_factor"] * raw[j]) or \
                        (tall[j] and raw[i] * c["tall_factor"] >= raw[j]):
                    tall[i], changed = True, True
                    rows[i]["h"] = raw[i] * c["tall_base_share"]
                    rows[i]["tall_by_neighbour"] = rows[j]["f"]["id"]
                    break


def build_runs(rows, c):
    """Chain floor-row parts into straight, touching runs (left to right). T9g rule 1: an appliance (dishwasher)
    ends the run and stands on its own (appliance_breaks_run)."""
    mem = [r for r in rows if r["f"].get("kind") != "panel"]
    mem.sort(key=lambda r: float(r["q"][3][0] + r["q"][2][0]) / 2)
    # floor-standing parts: bottom clearly lower than both neighbours' line -> not members (break the run)
    runs, cur = [], []
    brk = c.get("appliance_breaks_run") and c.get("geometry") == "T9e"
    for r in mem:
        if not cur:
            cur = [r]
            continue
        last = cur[-1]
        if brk and (r["f"].get("type") in c["standalone_types"]) != (last["f"].get("type") in c["standalone_types"]):
            runs.append(cur)
            cur = [r]
            continue
        a, b = last["q"][3], last["q"][2]
        u = (b - a) / max(np.hypot(*(b - a)), 1e-6)
        v2 = r["q"][2] - r["q"][3]
        ang = np.degrees(np.arccos(np.clip(abs(u @ v2) / max(np.hypot(*v2), 1e-6), -1, 1)))
        nrm = np.array([-u[1], u[0]])
        h = min(last["h"], r["h"])
        dist = abs((r["q"][3] - a) @ nrm)
        gap = (r["q"][3] - b) @ u
        tol = max(c["join_tol_min_px"], c["join_tol_frac"] * h)
        if ang <= c["join_deg"] and dist <= tol and gap <= c["join_gap_frac"] * h and gap >= -0.5 * h:
            cur.append(r)
        else:
            runs.append(cur)
            cur = [r]
    if cur:
        runs.append(cur)
    # drop members that stand lower than the run (a floor-standing appliance inside a chain is caught by dist;
    # a run of one floor-standing part is judged by the photo like any other)
    return runs


def _occ_mask(spec, shape):
    occ = spec.get("occluders") or []
    if not occ:
        return None
    m = np.zeros(shape[:2], np.uint8)
    for o in occ:
        try:
            cv2.fillPoly(m, [np.round(np.asarray(o, float)).astype(np.int32)], 1)
        except Exception:
            continue
    return m


def _run_vp(run, W, H):
    cen, sc = np.array([W / 2, H / 2]), float(np.hypot(W, H))
    ul = []
    for r in run:
        q = r["q"]
        for a, b in ((q[0], q[1]), (q[3], q[2])):
            if np.hypot(*(b - a)) > 10:
                ul.append(V.unit_line(a, b, cen, sc))
    if len(ul) < 2:
        return None, cen, sc
    return V.fit_vp(ul), cen, sc


def realign_top(run, Lw, occ, c):
    """T9h (owner: never drop a skewed plinth - re-align it): the run's map bottom line shows no edge, so the real
    plinth top (door bottom) is searched in the photo: straight lines whose ends move up to realign_share x column
    height from the map line, scored by the seam response; among lines within realign_keep of the best, the
    one nearest the map line. Returns (p, q) or None."""
    pts = np.vstack([np.vstack([r["q"][3], r["q"][2]]) for r in run]).astype(float)
    p0, q0 = run[0]["q"][3].astype(float), run[-1]["q"][2].astype(float)
    m = pts.mean(0)
    _, _, Vt = np.linalg.svd(pts - m)
    u = Vt[0] if Vt[0][0] >= 0 else -Vt[0]
    p = m + ((p0 - m) @ u) * u
    q = m + ((q0 - m) @ u) * u
    hm = (run[0]["h"] + run[-1]["h"]) / 2
    w = c["realign_share"] * hm
    R, offs, ts = seam_response(Lw, p, q, w + 2, occ)
    g = np.arange(-w, w + 1e-9, 1.0)
    g0, g1 = np.meshgrid(g, g, indexing="ij")
    e0, e1 = g0.ravel(), g1.ravel()
    sc = _path_scores(R, offs, e0, e1, ts)
    if not np.isfinite(sc).any():
        return None
    best = float(np.nanmax(sc))
    if best < c["line_guard"]:
        return None
    ok = np.where(sc >= c["realign_keep"] * best)[0]
    k = ok[np.argmin(np.abs(e0[ok] + e1[ok]) / 2)]   # the strong edge nearest the map line
    near = np.where((np.abs(e0 - e0[k]) <= 4) & (np.abs(e1 - e1[k]) <= 4) & np.isfinite(sc))[0]
    k = near[np.argmax(sc[near])]                    # the best line of that edge
    nrm = np.array([-u[1], u[0]])
    return p + e0[k] * nrm, q + e1[k] * nrm


def search_floor(run, Lw, occ, W, H, c, lab=None, top=None):
    """Find the floor line under one run. Returns a dict (accepted or not, with evidence).
    T9e (c["geometry"] == "T9e" and lab given): the top follows the real door bottom (trace_top, never up into the
    door), heights from ratio_min_t9e, the floor seam by a two-region split of the colour (_select_t9e)."""
    pts = np.vstack([np.vstack([r["q"][3], r["q"][2]]) for r in run]).astype(float)
    p0, q0 = run[0]["q"][3].astype(float), run[-1]["q"][2].astype(float)
    # top line T: total least squares through the bottom corners, ends = projections of the run's ends
    m = pts.mean(0)
    _, _, Vt = np.linalg.svd(pts - m)
    u = Vt[0] if Vt[0][0] >= 0 else -Vt[0]
    p = m + ((p0 - m) @ u) * u
    q = m + ((q0 - m) @ u) * u
    if top is not None:                              # T9h: a re-aligned top line (realign_top)
        p, q = np.asarray(top[0], float), np.asarray(top[1], float)
        u = (q - p) / max(np.hypot(*(q - p)), 1e-9)
    L = float(np.hypot(*(q - p)))
    rep = {"parts": [r["f"]["id"] for r in run], "top": [p.round(1).tolist(), q.round(1).tolist()],
           "length_px": round(L, 1), "accepted": False}
    if L < c["min_len_px"]:
        rep["reason"] = "run too short"
        return rep
    if np.degrees(np.arctan2(abs(u[1]), abs(u[0]))) > c["max_tilt_deg"]:
        rep["reason"] = "bottom edge too steep"
        return rep
    nrm = np.array([-u[1], u[0]])                   # seam_response's normal; u points right -> nrm points down
    hp, hq = run[0]["h"], run[-1]["h"]
    hm = (hp + hq) / 2
    t9e = c["geometry"] == "T9e" and lab is not None
    rmin = c["ratio_min_t9e"] if t9e else c["ratio_min"]
    if t9e:
        p, q, sh = trace_top(Lw, p, q, nrm, hm, occ, c)
        rep["top"] = [p.round(1).tolist(), q.round(1).tolist()]
        rep["top_shift_px"] = sh
    vp, cen, sc = _run_vp(run, W, H)
    mid = (p + q) / 2
    os_ = np.arange(np.floor(max(rmin * hm, c["min_plinth_px"] if t9e else 0)), np.ceil(c["ratio_max"] * hm) + 1e-9, 1.0)
    e0, e1, oi = [], [], []
    for io, o in enumerate(os_):
        mo = mid + o * nrm
        if vp is not None:
            d = vp[:2] - vp[2] * ((mo - cen) / sc)
            if np.hypot(*d) < 1e-9:
                d = u.copy()
        else:
            d = u.copy()
        d = d / np.hypot(*d)
        if d @ u < 0:
            d = -d
        A = np.array([d, -nrm]).T
        try:
            sp = np.linalg.solve(A, p - mo)[1]
            sq = np.linalg.solve(A, q - mo)[1]
        except np.linalg.LinAlgError:
            continue
        for dt in np.arange(-c["tilt_px"], c["tilt_px"] + 1e-9, 1.0):
            e0.append(sp - dt / 2)
            e1.append(sq + dt / 2)
            oi.append(io)
    e0, e1, oi = np.array(e0), np.array(e1), np.array(oi)
    tl = c["tilt_px"]
    keep = ((e0 >= rmin * hp - tl) & (e0 <= c["ratio_max"] * hp + tl)
            & (e1 >= rmin * hq - tl) & (e1 <= c["ratio_max"] * hq + tl))
    if not keep.any():
        rep["reason"] = "no candidate in the height range"
        return rep
    e0, e1, oi = e0[keep], e1[keep], oi[keep]
    # the photo frame: samples outside the photo give no response (like occluders); a candidate floor line is
    # judged on its part inside the photo, which must be >= min_visible_share of the run
    half = float(np.ceil(max(np.abs(e0).max(), np.abs(e1).max()))) + 2
    R, offs, ts = seam_response(Lw, p, q, half, occ)
    bd = c["border_px"]
    P = p[None, None] + ts[:, None, None] * (q - p)[None, None] + offs[None, :, None] * nrm[None, None]
    R = R.copy()
    R[(P[..., 0] < bd) | (P[..., 0] > W - 1 - bd) | (P[..., 1] < bd) | (P[..., 1] > H - 1 - bd)] = np.nan
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    o_all = e0[:, None] + (e1 - e0)[:, None] * tt[None]
    j_all = np.clip(np.rint((o_all - offs[0]) / (offs[1] - offs[0])).astype(int), 0, len(offs) - 1)
    inside = np.isfinite(R[np.arange(len(ts))[None], j_all]).mean(1)
    sc_ = _path_scores(R, offs, e0, e1, ts)
    sc_[inside < c["min_visible_share"]] = np.nan
    f0, f1 = e0, e1
    rep["visible_share"] = round(float(inside.max()), 2)
    if not np.isfinite(sc_).any():
        rep["reason"] = "floor band outside the photo or hidden"
        return rep
    best = float(np.nanmax(sc_))
    base = float(np.nanmedian(sc_))

    def stats(k):
        o = f0[k] + (f1[k] - f0[k]) * tt
        j = np.clip(np.rint((o - offs[0]) / (offs[1] - offs[0])).astype(int), 0, len(offs) - 1)
        vals = R[np.arange(len(ts)), j]
        vis = np.isfinite(vals)
        sup = float((vals[vis] >= c["min_resp"]).mean()) if vis.any() else 0.0
        ch = float(sc_[k])
        why = []
        if not np.isfinite(ch) or ch < c["min_resp"]:
            why.append("no line")
        if not np.isfinite(ch) or ch < c["prominence"] * base:
            why.append("not prominent")
        if vis.mean() < c["visible"]:
            why.append("hidden")
        elif sup < c["support"]:
            why.append("weak support")
        return why, ch, sup, float(vis.mean())

    if c["geometry"] == "T9e" and lab is not None:
        return _select_t9e(rep, run, p, q, u, nrm, hm, e0, e1, oi, sc_, base, best, R, offs, ts, lab, occ, W, H, c)
    # score per height (best tilt); peaks from the run's bottom downward: the FIRST peak that passes is the floor
    # (line_fit F2: a stronger edge further down - a tile joint, a mat, a table edge - must not win)
    ks = {}
    for k in range(len(sc_)):
        if np.isfinite(sc_[k]) and (oi[k] not in ks or sc_[k] > sc_[ks[oi[k]]]):
            ks[oi[k]] = k
    levels = sorted(ks)
    s_o = np.array([sc_[ks[i]] for i in levels])
    pick, first_why = None, None
    for n_, i in enumerate(levels):
        lo_ = s_o[max(0, n_ - 2):n_]
        hi_ = s_o[n_ + 1:n_ + 3]
        if (lo_.size and s_o[n_] < lo_.max()) or (hi_.size and s_o[n_] < hi_.max()):
            continue
        why, ch, sup, vis = stats(ks[i])
        if not why:
            pick = ks[i]
            break
        if first_why is None and s_o[n_] >= c["min_resp"]:
            first_why = why
    if pick is None:
        k = int(np.nanargmax(sc_))
        why, ch, sup, vis = stats(k)
    else:
        k, why = pick, []
        _, ch, sup, vis = stats(k)
    rep.update({"floor": [(p + e0[k] * nrm).round(1).tolist(), (q + e1[k] * nrm).round(1).tolist()],
                "height_px": [round(float(e0[k]), 1), round(float(e1[k]), 1)],
                "height_ratio": round(float((e0[k] + e1[k]) / 2 / hm), 3),
                "resp": round(ch, 2), "resp_best": round(best, 2), "band_median": round(base, 2),
                "prominence": round(ch / max(base, 1e-6), 2), "support": round(sup, 2),
                "visible": round(vis, 2), "vp": vp is not None})
    if why:
        rep["reason"] = ", ".join(why)
        return rep
    rep["accepted"] = True
    return rep


# ---------------------------------------------------------------- T9e geometry (owner review of the T9 sheets)
def _lab(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)


_CH = {"lab": None, "ch": None}   # T9i: the Lab channels split once per image (the same values, much faster)


def _sample_lab(lab, pts):
    x = np.clip(pts[..., 0], 0, lab.shape[1] - 1).astype(np.float32)
    y = np.clip(pts[..., 1], 0, lab.shape[0] - 1).astype(np.float32)
    if _CH["lab"] is not lab:
        _CH["lab"], _CH["ch"] = lab, [np.ascontiguousarray(lab[..., i]) for i in range(3)]
    return np.stack([cv2.remap(ch, x, y, cv2.INTER_LINEAR) for ch in _CH["ch"]], -1)


def _inside(pts, W, H, bd):
    return (pts[..., 0] >= bd) & (pts[..., 0] <= W - 1 - bd) & (pts[..., 1] >= bd) & (pts[..., 1] <= H - 1 - bd)


def trace_top(Lw, p, q, nrm, hm, occ, c):
    """Owner point 3 (top edge must not rise into the door): move the plinth's top line DOWN onto the real door bottom
    edge when the photo shows it clearly below the map's line (within top_share x column height, >= top_min_px).
    Never moves it up. Returns (p, q, [shift at p, shift at q])."""
    w = max(c["top_min_px"], c["top_share"] * hm)
    R, offs, ts = seam_response(Lw, p, q, w + 2, occ)
    g = np.arange(0.0, w + 1e-9, 0.5)
    d0, d1 = np.meshgrid(g, g, indexing="ij")
    d0, d1 = d0.ravel(), d1.ravel()
    ok = np.abs(d0 - d1) <= c["tilt_px"]
    d0, d1 = d0[ok], d1[ok]
    sc = _path_scores(R, offs, d0, d1, ts)
    if not np.isfinite(sc).any():
        return p, q, [0.0, 0.0]
    k = int(np.nanargmax(sc))
    s0 = float(sc[0]) if np.isfinite(sc[0]) else 0.0          # (0, 0) = the map's own line
    if sc[k] >= c["min_resp"] and sc[k] >= c["top_gain"] * max(s0, 1e-6) and (d0[k] > 0 or d1[k] > 0):
        return p + d0[k] * nrm, q + d1[k] * nrm, [float(d0[k]), float(d1[k])]
    return p, q, [0.0, 0.0]


def _judge(R, offs, ts, e0, e1, base, c):
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    o = e0 + (e1 - e0) * tt
    j = np.clip(np.rint((o - offs[0]) / (offs[1] - offs[0])).astype(int), 0, len(offs) - 1)
    vals = R[np.arange(len(ts)), j]
    vis = np.isfinite(vals)
    sup = float((vals[vis] >= c["min_resp"]).mean()) if vis.any() else 0.0
    ch = float(np.nanmedian(vals)) if vis.any() else float("nan")
    why = []
    if not np.isfinite(ch) or ch < c["min_resp"]:
        why.append("no line")
    if not np.isfinite(ch) or ch < c["prominence"] * base:
        why.append("not prominent")
    if vis.mean() < c["visible"]:
        why.append("hidden")
    elif sup < c["support"]:
        why.append("weak support")
    return why, ch, sup, float(vis.mean())


def _path_pts(p, q, nrm, ts, e0, e1, o_extra):
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    o = e0 + (e1 - e0) * tt
    return p[None] + ts[:, None] * (q - p)[None] + (o + o_extra)[:, None] * nrm[None]


def _region(lab, p, q, nrm, ts, e0, e1, o_from, o_to, W, H, c, occ):
    """Median Lab of the rows between offsets e(t)+o_from and e(t)+o_to (photo frame and occluders left out)."""
    vals = []
    for o in np.arange(o_from, o_to + 1e-9, 1.0):
        P = _path_pts(p, q, nrm, ts, e0, e1, o)
        ok = _inside(P, W, H, c["border_px"])
        if occ is not None:
            xi = np.clip(np.rint(P[:, 0]).astype(int), 0, W - 1)
            yi = np.clip(np.rint(P[:, 1]).astype(int), 0, H - 1)
            ok &= occ[yi, xi] == 0
        if ok.any():
            vals.append(_sample_lab(lab, P[ok][None])[0])
    if not vals:
        return None
    return np.median(np.vstack(vals), 0)


def _parallel(n0, n1, r_exp, c):
    """Owner rule 4 (T9f): top and bottom stay parallel as far as perspective allows - the plinth's height at its end
    over its height at its start stays within parallel_tol of the run's own perspective ratio (column heights)."""
    tol = c.get("parallel_tol")
    if not tol or r_exp is None:
        return np.ones(np.shape(n0), bool)
    n0, n1 = np.maximum(n0, 1e-6), np.maximum(n1, 1e-6)
    r = (n1 / n0) / r_exp
    return (r <= tol) & (r >= 1.0 / tol)


def _trace_fit(R, offs, ts, f0, f1, base, c, r_exp=None):
    """Owner point 8 (follow the floor line's angle): along the run, the strongest edge within +-trace_share x the plinth
    height of the chosen line, per column; a straight line through those points (least squares, points > 2 px off
    dropped, twice). Kept only if >= trace_min_cols of the columns found the edge and the new line is still a clear line
    (>= 0.8 x the chosen line's response). Returns (f0, f1, report)."""
    tt = (ts - ts[0]) / max(ts[-1] - ts[0], 1e-9)
    # 1. tilt: the agent's lines (and so the vanishing point) can be off; keep the seam's mean height (+-mid_share x
    #    height) but let the two ends move apart by up to +-tilt_share x height each, best median response wins
    h = max((f0 + f1) / 2, 1.0)
    g = np.arange(-c["tilt_share"] * h, c["tilt_share"] * h + 1e-9, 1.0)
    d0, d1 = np.meshgrid(g, g, indexing="ij")
    d0, d1 = d0.ravel(), d1.ravel()
    ok = (np.abs((d0 + d1) / 2) <= c["mid_share"] * h)
    c0, c1 = f0 + d0[ok], f1 + d1[ok]
    ok2 = (np.minimum(c0, c1) >= max(c["min_plinth_px"], offs[0])) & (np.maximum(c0, c1) <= offs[-1]) \
        & _parallel(c0, c1, r_exp, c)
    tilt = None
    if ok2.any():
        sc2 = _path_scores(R, offs, c0[ok2], c1[ok2], ts)
        s_old = _path_scores(R, offs, np.array([f0]), np.array([f1]), ts)[0]
        if np.isfinite(sc2).any() and np.nanmax(sc2) > s_old:
            kk = int(np.nanargmax(sc2))
            n0, n1 = float(c0[ok2][kk]), float(c1[ok2][kk])
            # never trade a line that passes the visibility tests for one that does not
            if not _judge(R, offs, ts, n0, n1, base, c)[0] or _judge(R, offs, ts, f0, f1, base, c)[0]:
                tilt = [round(n0 - f0, 1), round(n1 - f1, 1)]
                f0, f1 = n0, n1
    o_line = f0 + (f1 - f0) * tt
    w = max(c["tilt_px"] + 1, c["trace_share"] * (f0 + f1) / 2)
    pts_t, pts_o = [], []
    for i_, o_ in enumerate(o_line):
        m = np.abs(offs - o_) <= w
        r = R[i_, m]
        if not np.isfinite(r).any() or np.nanmax(r) < c["min_resp"]:
            continue
        pts_t.append(tt[i_])
        pts_o.append(offs[m][int(np.nanargmax(r))])
    out = {"cols": len(pts_t), "of": len(ts), "tilt_moved_px": tilt}
    if len(pts_t) < max(4, c["trace_min_cols"] * len(ts)):
        out["used"] = False
        return f0, f1, out
    T, O = np.array(pts_t), np.array(pts_o)
    keep = np.ones(len(T), bool)
    for _ in range(3):
        A = np.vstack([np.ones(keep.sum()), T[keep]]).T
        a, b = np.linalg.lstsq(A, O[keep], rcond=None)[0]
        res = np.abs(O - (a + b * T))
        keep = res <= 2.0
        if keep.sum() < max(4, c["trace_min_cols"] * len(ts)):
            out["used"] = False
            return f0, f1, out
    n0, n1 = float(a), float(a + b)
    s_old = _path_scores(R, offs, np.array([f0]), np.array([f1]), ts)[0]
    s_new = _path_scores(R, offs, np.array([n0]), np.array([n1]), ts)[0]
    if not np.isfinite(s_new) or s_new < 0.8 * s_old or min(n0, n1) < c["min_plinth_px"] \
            or (not _parallel(n0, n1, r_exp, c) and _parallel(f0, f1, r_exp, c)) \
            or (_judge(R, offs, ts, n0, n1, base, c)[0] and not _judge(R, offs, ts, f0, f1, base, c)[0]):
        out["used"] = False
        return f0, f1, out
    out.update({"used": True, "moved_px": [round(n0 - f0, 1), round(n1 - f1, 1)]})
    return n0, n1, out


def _floor_joints_end_at(lab, p, q, nrm, ts, k0, k1, j0, j1, W, H, c, occ):
    """T9q r3 (ruler-app T-142, owner's high-angle demo): do the floor's tile joints run on up through the band between
    edge k and the lower edge j and end at k? Then that band is floor (in the cabinet's shadow) and k is the plinth-
    floor edge, not shading on the plinth - even when plinth and tiles share one colour cast, which the colour test
    of shadow_over cannot tell apart (high-angle photo: plinth Lab a/b 134/142, tiles 135/146).
    The band is resampled along edge k (row r = px below k, column = px along the run). A joint is a thin line
    >= jt_dl darker than its row (local mean over jt_hp_px), leaning up to jt_shear px per px off the normal. Joints
    are found under j (rows dmax+2 .. dmax+max(8, dmax/2)); one counts when its line, carried up at the same lean,
    is still >= jt_keep x as dark in the band (rows 3 .. dmin-3), still a line (>= jt_dl) through the lower edge
    itself (rows j-2 .. j+2: the joint passes under the shadow's end) and fades in the plinth's upper half (offsets
    cp_skip .. half of k's depth: <= jt_end x its darkness in the band). A shadow on the plinth (hp08, own_hob_low)
    has no tile joints in the band; a plinth board seam runs on into the plinth. True when >= jt_min joints count.
    Plinth boards with seams of their own (hp08, hp1509: the seams show in the lit lower part only, the shadow under
    the doors hides them above) can pass this test, so add_plinths (pass 2) also asks the photo's other plinths.
    Returns (bool, report)."""
    Ln = float(np.hypot(*(q - p)))
    n = max(int(Ln * (ts[-1] - ts[0])), 8)
    tq = np.linspace(ts[0], ts[-1], n)
    tt = (tq - tq[0]) / max(tq[-1] - tq[0], 1e-9)
    ek = k0 + (k1 - k0) * tt
    dj = (j0 + (j1 - j0) * tt) - ek
    dmin, dmax = float(dj.min()), float(dj.max())
    if dmin - 6.0 < 2.0 or float(ek.max()) * 0.5 < c["cp_skip_px"] + 2.0:
        return False, {"skipped": "band too thin"}
    r = np.arange(np.floor(c["cp_skip_px"] - float(ek.max())), dmax + max(8.0, 0.5 * dmax) + 1e-9, 1.0)
    rr, oo = r[:, None], ek[None, :] + r[:, None]           # px below k, px below the top line
    djc = dj[None, :]
    band = {"A": (oo >= c["cp_skip_px"]) & (oo <= np.maximum(c["cp_skip_px"] + 2.0, 0.5 * ek[None, :])),
            "B": (rr >= 3.0) & (rr <= djc - 3.0),
            "J": (rr >= djc - 2.0) & (rr <= djc + 2.0),
            "C": (rr >= djc + 2.0) & (rr <= djc + np.maximum(8.0, 0.5 * djc))}
    P = (p[None, None] + tq[None, :, None] * (q - p)[None, None]
         + (ek[None, :, None] + r[:, None, None]) * nrm[None, None])
    v = _sample_lab(lab, P.astype(np.float32))[..., 0].astype(np.float32)
    ok = _inside(P, W, H, c["border_px"]) & (oo >= c["cp_skip_px"])
    if occ is not None:
        xi = np.clip(np.rint(P[..., 0]).astype(int), 0, W - 1)
        yi = np.clip(np.rint(P[..., 1]).astype(int), 0, H - 1)
        ok &= occ[yi, xi] == 0
    m = ok.astype(np.float32)
    k_ = (int(c["jt_hp_px"]) | 1, 1)
    mean = cv2.blur(v * m, k_) / np.maximum(cv2.blur(m, k_), 1e-6)
    d = np.where(ok, np.maximum(0.0, mean - v), 0.0).astype(np.float32)
    r_ref = float(np.mean(r[band["C"].any(1)]))
    xs = np.arange(n, dtype=np.float32)
    my = np.repeat(np.arange(len(r), dtype=np.float32)[:, None], n, 1)
    shears = np.arange(-c["jt_shear"], c["jt_shear"] + 1e-9, 0.1)
    R = {b: np.full((len(shears), n), np.nan) for b in band}
    for i_s, sh in enumerate(shears):
        mx = (xs[None, :] + sh * (r[:, None] - r_ref)).astype(np.float32)
        for b, Mb in band.items():
            Mb = Mb.astype(np.float32)
            Vb = Mb * m
            want = cv2.remap(Mb, mx, my, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0).sum(0)
            got = cv2.remap(Vb, mx, my, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            dsum = (cv2.remap(d * Vb, mx, my, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)).sum(0)
            cnt = got.sum(0)
            R[b][i_s] = np.where((cnt >= 2) & (cnt >= 0.5 * want), dsum / np.maximum(cnt, 1), np.nan)
    rc = np.nanmax(np.where(np.isfinite(R["C"]), R["C"], -1.0), 0)
    w_ = int(c["jt_nms_px"])
    joints, found = [], 0
    for x in range(n):
        if rc[x] < c["jt_dl"] or rc[x] < rc[max(0, x - w_):x + w_ + 1].max():
            continue
        found += 1
        # one straight line through both bands: of the leans that still fit the joint under j (>= 0.7 x its best
        # darkness there), the one darkest in the band; the plinth's upper half is read on that same line
        best = None
        for i_s in np.where(R["C"][:, x] >= 0.7 * rc[x])[0]:
            rb = R["B"][i_s, max(0, x - 1):x + 2]
            ra = R["A"][i_s, max(0, x - 1):x + 2]
            rj = R["J"][i_s, max(0, x - 1):x + 2]
            if np.isfinite(rb).any() and np.isfinite(ra).any() and np.isfinite(rj).any() \
                    and (best is None or np.nanmax(rb) > best[0]):
                best = (float(np.nanmax(rb)), float(np.nanmax(ra)), float(np.nanmax(rj)))
        if best is None:
            continue
        rb, ra, rj = best
        if rb >= c["jt_keep"] * rc[x] and rj >= c["jt_dl"] and ra <= c["jt_end"] * rb:
            joints.append([x, round(float(rc[x]), 1), round(rb, 1), round(ra, 1), round(rj, 1)])
    out = {"under_j": found, "end_at_k": len(joints), "joints": joints[:8]}
    return len(joints) >= c["jt_min"], out


def _select_t9e(rep, run, p, q, u, nrm, hm, e0, e1, oi, sc_, base, best, R, offs, ts, lab, occ, W, H, c):
    """Owner point 2 (the bottom edge lies on the plinth-floor seam, not down in the tiles, not halfway up).
    Candidate floor lines are the TRUE local peaks of the seam response over the heights (a peak at the end of the
    height range is not an edge: T9 took the range floor on hp08 / hp03, halfway up the plinth). From the top, the
    first peak that passes the visibility tests is the floor (T9: a tile joint, mat or table edge further down must not
    win) - unless a passing edge further down is >= shade_ratio x stronger AND steps the same way (darker -> lighter
    or lighter -> darker): then the first edge is shading inside the plinth (the shadow under the doors, hp08: L 70
    -> 88 -> 130) and the stronger edge is the floor. A mat or table edge steps back the other way (floor lighter
    than the plinth, mat darker). The two ends are then re-fitted to the photo (owner point 8: the floor line's angle)."""
    ks = {}
    for k in range(len(sc_)):
        if np.isfinite(sc_[k]) and (oi[k] not in ks or sc_[k] > sc_[ks[oi[k]]]):
            ks[oi[k]] = k
    levels = sorted(ks)
    if not levels:
        rep["reason"] = "floor band outside the photo or hidden"
        return rep
    s_o = np.array([sc_[ks[i]] for i in levels])
    peaks = []
    for n_, i in enumerate(levels):
        if n_ < 1 or n_ > len(levels) - 2:
            continue
        lo_ = s_o[max(0, n_ - 2):n_]
        hi_ = s_o[n_ + 1:n_ + 3]
        if s_o[n_] < lo_.max() or s_o[n_] < hi_.max():
            continue
        why, ch, sup, vis = _judge(R, offs, ts, float(e0[ks[i]]), float(e1[ks[i]]), base, c)
        if not why:
            peaks.append(ks[i])

    def step(k):
        a = _region(lab, p, q, nrm, ts, e0[k], e1[k], -4, -1, W, H, c, occ)
        b = _region(lab, p, q, nrm, ts, e0[k], e1[k], 1, 4, W, H, c, occ)
        return 0.0 if a is None or b is None else float(b[0] - a[0])

    def shadow_over(k, j):
        """Is edge k shading on the plinth itself, with the plinth going on down to edge j? The rows above k (A) are
        the darkest of the three - the shadow under the doors - and the same material as the rows between k and j
        (B: a / b within shade_chroma, L higher by >= shade_dl), and B differs from the rows under j (C, dE >=
        shade_de), so j is a real change of surface: hp08 (A L 60-70, B 85-100, C 108-130), own_hob_low (A 60, B 86,
        C floor). Not skipped: a plinth over a lighter floor with a tile joint further down (B and C both floor,
        bs05), a dark mat below (A is not the darkest: tests/test_plinth.py), or a dark joint line at k (sh08)."""
        ek, ej = (e0[k] + e1[k]) / 2, (e0[j] + e1[j]) / 2
        A = _region(lab, p, q, nrm, ts, np.float64(0), np.float64(0), c["cp_skip_px"], max(c["cp_skip_px"], ek - 2),
                    W, H, c, occ)
        B = _region(lab, p, q, nrm, ts, e0[k], e1[k], 2, max(2.0, ej - ek - 2), W, H, c, occ)
        Cc = _region(lab, p, q, nrm, ts, e0[j], e1[j], 2, max(4.0, 0.5 * (ej - ek)), W, H, c, occ)
        if A is None or B is None or Cc is None:
            return False
        # a dark line AT the edge (the shadow gap of a plinth-floor joint, sh08) is a seam, never shading
        mid = [_region(lab, p, q, nrm, ts, e0[k], e1[k], o, o, W, H, c, occ) for o in (-2, -1, 0, 1, 2)]
        na = _region(lab, p, q, nrm, ts, e0[k], e1[k], -7, -4, W, H, c, occ)
        nb = _region(lab, p, q, nrm, ts, e0[k], e1[k], 4, 7, W, H, c, occ)
        if na is not None and nb is not None and all(m is not None for m in mid):
            if min(m[0] for m in mid) <= min(na[0], nb[0]) - c["shade_dl"]:
                return False
        return bool(B[0] - A[0] >= c["shade_dl"] and Cc[0] - A[0] >= c["shade_dl"]
                    and np.linalg.norm(A[1:] - B[1:]) <= c["shade_chroma"]
                    and np.linalg.norm(B - Cc) >= c["shade_de"])

    def dark_gap(a0, a1):
        """A thin dark line at the edge: its darkest row (within +-1 px) below both sides (3-6 px away) by shade_dl."""
        a0, a1 = np.float64(a0), np.float64(a1)
        mid = [_region(lab, p, q, nrm, ts, a0, a1, o, o, W, H, c, occ) for o in (-1, 0, 1)]
        na = _region(lab, p, q, nrm, ts, a0, a1, -6, -3, W, H, c, occ)
        nb = _region(lab, p, q, nrm, ts, a0, a1, 3, 6, W, H, c, occ)
        if na is None or nb is None or any(m is None for m in mid):
            return False
        return bool(min(m[0] for m in mid) <= min(na[0], nb[0]) - c["shade_dl"])

    jt_hit = [False]

    def gap_depth(a0, a1):
        """dark_gap's measure: how much the darkest row (within +-1 px) lies below both sides (3-6 px away)."""
        a0, a1 = np.float64(a0), np.float64(a1)
        mid = [_region(lab, p, q, nrm, ts, a0, a1, o, o, W, H, c, occ) for o in (-1, 0, 1)]
        na = _region(lab, p, q, nrm, ts, a0, a1, -6, -3, W, H, c, occ)
        nb = _region(lab, p, q, nrm, ts, a0, a1, 3, 6, W, H, c, occ)
        if na is None or nb is None or any(m is None for m in mid):
            return -1.0
        return float(min(na[0], nb[0]) - min(m[0] for m in mid))

    def joints_end(k, j):
        """T9q r3 (floor_joints): the floor's tile joints end at edge k - it is the plinth-floor edge, never shading."""
        if not c.get("floor_joints") or not c.get("_jt_others"):
            return False
        yes, info = _floor_joints_end_at(lab, p, q, nrm, ts, float(e0[k]), float(e1[k]), float(e0[j]), float(e1[j]),
                                         W, H, c, occ)
        # the run's other plinths (pass 1 of add_plinths): the plinth is one height in mm, so its depth over the column
        # height is about the same on every run - edge k must be nearer their median ratio than edge j
        med = float(np.median(c["_jt_others"]))
        rk, rj = (e0[k] + e1[k]) / 2 / hm, (e0[j] + e1[j]) / 2 / hm
        info["others_ratio"] = round(med, 3)
        info["ratio_k_j"] = [round(float(rk), 3), round(float(rj), 3)]
        yes = bool(yes and abs(np.log(max(rk, 1e-6) / med)) < abs(np.log(max(rj, 1e-6) / med)))
        jt_hit[0] = jt_hit[0] or yes
        rep.setdefault("floor_joints", []).append(dict(info, edge_px=round(float((e0[k] + e1[k]) / 2), 1),
                                                       lower_px=round(float((e0[j] + e1[j]) / 2), 1), kept=yes))
        return yes

    rep["edges_px"] = [round(float((e0[x] + e1[x]) / 2), 1) for x in peaks]
    if peaks:
        k = peaks[0]
        shaded = []
        while True:
            later = sorted([x for x in peaks if (e0[x] + e1[x]) > (e0[k] + e1[k])], key=lambda x: e0[x] + e1[x])
            if not later:
                break
            j = max(later, key=lambda x: sc_[x])
            if sc_[j] >= c["shade_ratio"] * sc_[k] and step(j) * step(k) > 0:
                if not joints_end(k, j):
                    shaded.append(round(float((e0[k] + e1[k]) / 2), 1))
                    k = j
                    continue
                break
            nxt = next((x for x in later if shadow_over(k, x)), None)
            if nxt is not None:
                if not joints_end(k, nxt):
                    shaded.append(round(float((e0[k] + e1[k]) / 2), 1))
                    k = nxt
                    continue
            break
        rep["shading_edges_skipped_px"] = shaded
    else:
        k = int(np.nanargmax(sc_))
    f0, f1 = float(e0[k]), float(e1[k])
    if peaks:
        r_exp = float(run[-1]["h"]) / max(float(run[0]["h"]), 1e-6)
        f0, f1, rep["angle_fit"] = _trace_fit(R, offs, ts, f0, f1, base, c, r_exp)
        if c.get("seam_gap_keep") and not dark_gap(f0, f1):
            # T9j (owner T9i crop 7): the plinth's lower edge is the thin dark plinth-floor gap; an edge found a few
            # px under it is the end of the shadow on the floor - move up, parallel, to the nearest gap above
            em_ = (f0 + f1) / 2
            for dd in np.arange(-2.0, -max(4.0, c["seam_gap_up"] * em_) - 1e-9, -1.0):
                if min(f0, f1) + dd < c["min_plinth_px"]:
                    break
                if dark_gap(f0 + dd, f1 + dd) and not _judge(R, offs, ts, f0 + dd, f1 + dd, base, c)[0]:
                    rep["seam_gap_up_px"] = float(dd)
                    f0, f1 = f0 + dd, f1 + dd
                    break
        if jt_hit[0] and not dark_gap(f0, f1):
            # T9q r3c (ruler-app T-142 owner's eye: light patches at the plinth's foot): the tile joints showed the band
            # under the kept edge is floor - and they show it up to the plinth's own thin dark gap with the floor, which
            # can lie above the edge search's range (ratio_min_t9e) and above seam_gap_keep's reach: the darkest such
            # gap above the edge (each end on its own, perspective kept: _parallel), dark_gap's test (shade_dl) and
            # _judge unchanged. Only recorded here (rep["joint_gap"]["line"]): the ends, corners and top snap are
            # still found on the edge; _joint_gap_bottoms moves the finished bottom line up onto it, as floor_clamp
            best_g = None
            lo = max(c["min_plinth_px"], c["cp_skip_px"] + 4.0)
            for a0 in np.arange(lo, f0 - 2.0 + 1e-9, 1.0):
                for a1 in np.arange(lo, f1 - 2.0 + 1e-9, 1.0):
                    if not _parallel(a0, a1, r_exp, c) or abs((a1 - a0) - (f1 - f0)) > 2 * c["tilt_px"] + 1e-9:
                        continue
                    dg = gap_depth(a0, a1)
                    if dg >= c["shade_dl"] and (best_g is None or dg > best_g[0]) \
                            and not _judge(R, offs, ts, a0, a1, base, c)[0]:
                        best_g = (dg, float(a0), float(a1))
            if best_g is not None:
                rep["joint_gap"] = {"from_px": [round(f0, 1), round(f1, 1)], "to_px": [best_g[1], best_g[2]],
                                    "depth_L": round(best_g[0], 1),
                                    "line": [(p + best_g[1] * nrm).round(2).tolist(), (q + best_g[2] * nrm).round(2).tolist()]}
    why, ch, sup, vis = _judge(R, offs, ts, f0, f1, base, c)
    em = (f0 + f1) / 2
    mu_p = _region(lab, p, q, nrm, ts, np.float64(0), np.float64(0), c["cp_skip_px"],
                   max(c["cp_skip_px"], em - 2), W, H, c, occ)
    mu_f = _region(lab, p, q, nrm, ts, f0, f1, 2, max(c["cp_floor_min_px"], c["cp_floor_share"] * em), W, H, c, occ)
    rep.update({"floor": [(p + f0 * nrm).round(1).tolist(), (q + f1 * nrm).round(1).tolist()],
                "height_px": [round(f0, 1), round(f1, 1)],
                "height_ratio": round(em / hm, 3),
                "resp": round(ch, 2), "resp_best": round(best, 2), "band_median": round(base, 2),
                "prominence": round(ch / max(base, 1e-6), 2), "support": round(sup, 2),
                "visible": round(vis, 2), "hm": round(hm, 1),
                "lab_plinth": None if mu_p is None else mu_p.round(1).tolist(),
                "lab_floor": None if mu_f is None else mu_f.round(1).tolist()})
    if why:
        rep["reason"] = ", ".join(why)
        return rep
    if c.get("line_guard"):
        g = np.arange(-3.0, 3.0 + 1e-9, 1.0)
        g0, g1 = np.meshgrid(g, g, indexing="ij")
        top_r = _path_scores(R, offs, g0.ravel(), g1.ravel(), ts)
        top_r = float(np.nanmax(top_r)) if np.isfinite(top_r).any() else 0.0
        rep["top_resp"] = round(top_r, 2)
        if top_r < c["line_guard"] and ch < c["line_guard"]:
            rep["reason"] = "wrong map line: the run's bottom line shows no edge and the floor line is weak"
            return rep
    rep["accepted"] = True
    return rep


def _seg_x(a, b, c_, d):
    """Intersection of the infinite lines a-b and c-d, or None."""
    A = np.array([b - a, c_ - d]).T
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    t = np.linalg.solve(A, c_ - a)
    return a + t[0] * (b - a)


class _Pl:
    """One plinth being finished: top line T0-T1 and floor line F0-F1, ends as parameters s on the top line."""

    def __init__(self, r, hm):
        self.r = r
        self.T0, self.T1 = (np.array(x, float) for x in r["top"])
        self.F0, self.F1 = (np.array(x, float) for x in r["floor"])
        self.L = float(np.hypot(*(self.T1 - self.T0)))
        self.u = (self.T1 - self.T0) / max(self.L, 1e-9)
        self.s = [0.0, self.L]
        self.s_map = [0.0, self.L]                       # the run's own ends (before the photo walk)
        self.s_line = [0.0, self.L]                      # T9m: the ends a merge draws its line through
        self.hm = hm
        self.mu_p = np.array(r.get("lab_plinth") or [np.nan] * 3, float)
        self.mu_f = np.array(r.get("lab_floor") or [np.nan] * 3, float)
        self.ends = [{"action": "kept"}, {"action": "kept"}]
        self.corner = [None, None]

    def top(self, s):
        return self.T0 + s * self.u

    def retop(self, A, B):
        """New top line through A (the start end) and B (the end end); the floor keeps its two end points."""
        f0, f1 = self.floor(self.s[0]), self.floor(self.s[1])
        self.T0, self.T1 = np.array(A, float), np.array(B, float)
        self.L = float(np.hypot(*(self.T1 - self.T0)))
        self.u = (self.T1 - self.T0) / max(self.L, 1e-9)
        self.F0, self.F1 = f0, f1
        self.s_map = [0.0, self.L]
        self.s = [0.0, self.L]

    def floor(self, s):
        return self.F0 + (s / max(self.L, 1e-9)) * (self.F1 - self.F0)


def _band_colour(lab, pl, s, W, H, c):
    t, f = pl.top(s), pl.floor(s)
    pts = np.array([t + a * (f - t) for a in (0.3, 0.45, 0.6, 0.75)])
    if not _inside(pts, W, H, c["border_px"]).all():
        return None
    return np.median(_sample_lab(lab, pts[None])[0], 0)


def _plinth_under_appliance(lab, parts, a, gap, W, H, c):
    """T9h (owner answers on the T9g crops): two runs split by an appliance are ONE plinth unless the band under the
    appliance is a real void or opening - dark (L below both the plinth's and the floor's by >= void_open_dl, or
    void_open_share x the plinth's L) on >= void_open_min of the samples. A colour change (a kick panel of another
    shade, tiles) does not split."""
    if not c.get("appliance_breaks_run") or not np.isfinite(a.mu_p).all() or gap > c["bridge_max_share"] * a.hm:
        return False
    ss = a.s[1] + np.arange(c["end_step_px"], gap, c["end_step_px"])
    if len(ss) < 3:
        return False
    sm = float(ss[len(ss) // 2])
    st = _stopper(parts, a, sm)
    if st is not None and not st[1]:
        return False                     # a floor-standing appliance (cooker, fridge) still ends the plinth
    above = False                        # a built-in appliance in the map spans the gap, just above the plinth
    for fid, typ, kind, q in parts:
        if typ != "appliance":
            continue
        bm = (q[2] + q[3]) / 2
        if a.s[1] < (bm - a.T0) @ a.u < a.s[1] + gap and abs(float(np.linalg.norm(bm - a.top(sm)))) <= 0.5 * a.hm:
            above = True
    if not above:
        return False
    ref_l = float(min(a.mu_p[0], a.mu_f[0])) if np.isfinite(a.mu_f).all() else float(a.mu_p[0])
    dl = max(c["void_open_dl"], c["void_open_share"] * float(a.mu_p[0]))
    dark = []
    for x in ss:
        col = _band_colour(lab, a, float(x), W, H, c)
        if col is None:
            return False
        dark.append(float(col[0]) <= ref_l - dl)
    return float(np.mean(dark)) < c["void_open_min"]


def _stopper(parts, pl, s, bridge=True):
    """A map part over the plinth band at s: (id, passable) or None. Panels never stop a plinth (it runs under /
    behind them, owner point 4). A part whose bottom stays above the floor line - a built-in dishwasher whose door
    reaches into the band - is passed: the plinth runs on behind it (owner points 6, 7). A part down to the floor
    (a free-standing cooker, a fridge, a tall unit) stops it, as does a plinth already in the map."""
    t, f = pl.top(s), pl.floor(s)
    for fid, typ, kind, q in parts:
        if kind == "panel":
            continue
        qq = q.astype(np.float32)
        if not any(cv2.pointPolygonTest(qq, (float(m[0]), float(m[1])), False) >= 0
                   for m in (t + 0.15 * (f - t), t + 0.5 * (f - t))):
            continue
        if typ == "plinth":
            return fid, False
        bot = _y_at(q[3], q[2], float(f[0]))
        if not bridge and typ in ("appliance",):
            return fid, False
        return fid, bool(bot < f[1] - 0.3 * max(f[1] - t[1], 1.0))
    return None


class _LocalLook:
    """T9m (T-097, own_hob_low): the outward walk's test with the colours at this end instead of the run's medians.
    The light can change steadily along a run (own_hob_low: the plinth band goes from L 40 to L 88 along PL1 and the
    bay past it), so the run's median plinth colour can sit > end_de from the plinth at the far end. Reference: the
    nearest stretch inside the end that the run's own colours call plinth, followed step by step to the end and on
    (median of the last end_local_keep accepted steps). Floor: the floor directly under the band at the same step. 'plinth' needs dE to
    the reference <= end_de, nearer the reference than the floor under it, and the floor seam (as T9l); 'floor': the
    band nearer the floor under it, within max(end_de, half the local contrast). end_de, the seam, end_reach and
    end_gap_steps are unchanged."""

    def __init__(self, lab, pl, side, seam, run_wide, ref, floor_at, lim_f, keep, W, H, c):
        self.lab, self.pl, self.seam, self.run_wide, self.W, self.H, self.c = lab, pl, seam, run_wide, W, H, c
        self.hist, self.keep, self.floor_at, self.lim_f = [ref], keep, floor_at, lim_f

    def follow(self, s):
        """One step inside the run: the band within end_de of the followed colour and nearer it than the floor."""
        col = _band_colour(self.lab, self.pl, s, self.W, self.H, self.c)
        fl = self.floor_at(s)
        if col is None or fl is None:
            return False
        ref = np.median(np.array(self.hist[-self.keep:]), 0)
        dp = np.linalg.norm(col - ref)
        if dp <= self.c["end_de"] and dp < np.linalg.norm(col - fl):
            self.hist.append(col)
            return True
        return False

    def __call__(self, s):
        col = _band_colour(self.lab, self.pl, s, self.W, self.H, self.c)
        fl = self.floor_at(s)
        if col is None or fl is None:
            return None
        ref = np.median(np.array(self.hist[-self.keep:]), 0)
        dp, df = np.linalg.norm(col - ref), np.linalg.norm(col - fl)
        if dp < df and dp <= self.c["end_de"] and self.seam(s):
            self.hist.append(col)
            return "plinth"
        if df < dp and df <= self.lim_f:
            return "floor"
        return "other"


def _local_look(lab, pl, side, seam, run_wide, W, H, c):
    """The T9m look for one end, or None (too little band inside the end, or plinth and floor too close there)."""
    sgn = -1.0 if side == 0 else 1.0
    s_end = pl.s[side]
    step = c["end_step_px"]
    L = pl.s[1] - pl.s[0]
    span = min(c["end_local_len"] * pl.hm, 0.5 * L)
    if span < 4 * step:
        return None
    nrm = np.array([-pl.u[1], pl.u[0]])
    if nrm @ (pl.floor(s_end) - pl.top(s_end)) < 0:
        nrm = -nrm                                   # towards the floor

    def floor_at(s):
        f = pl.floor(s)
        pts = np.array([f + k * nrm for k in c["end_local_floor_px"]])
        if not _inside(pts, W, H, c["border_px"]).all():
            return None
        return np.median(_sample_lab(lab, pts[None])[0], 0)

    # the start: the stretch nearest the end that the run's own colours still call plinth (3 steps in a row, within
    # half the run) - so the reference is the plinth, never an object in front of the end (hp15 old: a dress)
    ks = np.arange(0.0, 0.5 * L, step)
    run, s_ok = [], None
    for k in ks:
        x = float(s_end - sgn * k)
        if run_wide(x) == "plinth":
            run.append(x)
            if len(run) == 3:
                s_ok = run[0]
                break
        else:
            run = []
    if s_ok is None:
        return None
    bs = [b for b in (_band_colour(lab, pl, x, W, H, c) for x in run) if b is not None]
    fs = [f for f in (floor_at(x) for x in run) if f is not None]
    if len(bs) < 3 or len(fs) < 3:
        return None
    ref, flo = np.median(np.array(bs), 0), np.median(np.array(fs), 0)
    contrast = float(np.linalg.norm(ref - flo))
    if not contrast >= c["end_min_contrast"]:
        return None
    lk = _LocalLook(lab, pl, side, seam, run_wide, ref, floor_at, max(c["end_de"], 0.5 * contrast),
                    c["end_local_keep"], W, H, c)
    # follow the plinth from there to the end (under the run's own fronts: colour only, no seam test); a break
    # (more than end_gap_steps steps off the followed colour) -> no local look, T9l behaviour
    miss = 0
    for x in np.arange(s_ok, s_end, sgn * step)[1:]:
        if lk.follow(float(x)):
            miss = 0
        else:
            miss += 1
            if miss > c["end_gap_steps"]:
                return None
    return lk


def _walk(lab, parts, pl, side, W, H, c):
    """Find one end (side 0 = start, 1 = end) from the photo: extend outward while the band keeps the plinth's colour
    (through panels and built-in appliances), trim inward while it shows floor (owner points 4, 5: reach the corner,
    do not overshoot the cabinet end)."""
    sgn = -1.0 if side == 0 else 1.0
    s_end = pl.s[side]
    step = c["end_step_px"]
    contrast = float(np.linalg.norm(pl.mu_p - pl.mu_f))
    if not contrast >= c["end_min_contrast"]:
        return s_end, {"action": "kept", "why": "plinth and floor colours too close (dE %.1f)" % contrast}

    lim_p = c["end_de"]
    lim_f = max(c["end_de"], 0.5 * contrast)
    nrm = np.array([-pl.u[1], pl.u[0]])

    def seam(s):
        f = pl.floor(s)
        a = _sample_lab(lab, np.array([[f - k * nrm for k in (2, 3, 4)]]))[0][:, 0]
        b = _sample_lab(lab, np.array([[f + k * nrm for k in (2, 3, 4)]]))[0][:, 0]
        return abs(float(np.median(b) - np.median(a))) >= c["min_resp"]

    def look(s):
        """'plinth' / 'floor' / 'other' (neither: a dark corner, a wall, an object) / None (outside the photo).
        'plinth' needs the plinth's own colour (dE <= end_de) AND the floor seam under it."""
        col = _band_colour(lab, pl, s, W, H, c)
        if col is None:
            return None
        dp, df = np.linalg.norm(col - pl.mu_p), np.linalg.norm(col - pl.mu_f)
        if dp < df and dp <= lim_p and seam(s):
            return "plinth"
        if df < dp and df <= lim_f:
            return "floor"
        return "other"

    local = _local_look(lab, pl, side, seam, look, W, H, c) if c.get("end_local_colour") else None
    if local is not None:
        look = local                                 # T9m: the outward walk judges by the colours at this end

    # outward: while the band keeps the plinth's colour (or passes behind a built-in appliance)
    reach = c["end_reach"] * pl.hm
    last, miss, bridged, s, free_from = s_end, 0, [], s_end, s_end
    while abs(s - free_from) < reach:
        s += sgn * step
        st = _stopper(parts, pl, s, c.get("walk_bridges_appliance") or not c.get("appliance_breaks_run"))
        if st is not None:
            if st[1]:
                if st[0] not in bridged:
                    bridged.append(st[0])
                last, miss, free_from = s, 0, s
                continue
            break
        lk = look(s)
        if lk is None:
            break
        if lk == "plinth":
            last, miss = s, 0
        else:
            miss += 1
            if miss > c["end_gap_steps"]:
                break
    if abs(last - s_end) > 2 * step:
        ext = {"action": "extended", "px": round(abs(last - s_end), 1), "bridged": bridged}
        if local is not None:
            ext["local_colour"] = True
            # the merge of two runs draws its line through the walked ends; it keeps the T9l end here, so a walk
            # that went on round a corner along the other plinth's band does not tilt that line (hp08: the
            # corner joint moved 7 px off the seam)
            ext["_s_line"] = float(_walk(lab, parts, pl, side, W, H, dict(c, end_local_colour=False))[0])
        return last, ext
    if local is not None:
        look = local.run_wide                        # the inward trim keeps the run's own colours (T9l)
    # inward: trim only where the band clearly shows FLOOR (the plinth ends before the cabinet end); the photo frame,
    # a dark corner or an object is no reason to trim
    lim = c["end_trim"] * pl.hm
    s, n_floor = s_end, 0
    while abs(s - s_end) < lim:
        if look(s) != "floor":
            break
        n_floor += 1
        s -= sgn * step
    if n_floor >= 2 and abs(s - s_end) > 2 * step:
        return s, {"action": "trimmed", "px": round(abs(s - s_end), 1)}
    return s_end, {"action": "kept"}


def _ph(pl, s):
    return float(np.linalg.norm(pl.floor(s) - pl.top(s)))


def _verticals(spec, Q, c):
    """Cabinet / tower side lines of the map (T9f rule 1): (top point, bottom point, unit direction downward) of every
    left and right edge of a non-plinth part that stands within vert_max_lean_deg of the image vertical."""
    out = []
    for f in spec["fronts"]:
        if f.get("type") == "plinth" or f["id"] not in Q:
            continue
        q = np.asarray(Q[f["id"]], float)
        for a, b in ((q[0], q[3]), (q[1], q[2])):
            d = b - a
            if d[1] < 0:
                a, b, d = b, a, -d
            n = float(np.hypot(*d))
            if n < 8 or np.degrees(np.arctan2(abs(d[0]), d[1])) > c["vert_max_lean_deg"]:
                continue
            out.append((a, b, d / n))
    return out


def _vertical_line(verts, anchor, pl, s, snap, c):
    """The end / joint line through anchor (T9f rule 1): the direction of the nearest cabinet side line that ends at
    the plinth (within vert_reach x column height; else the image vertical); the line moves onto that cabinet line
    when it lies within snap px at the anchor's height. Returns (point, unit direction, snapped id or None)."""
    y = float(anchor[1])
    reach = c["vert_reach"] * pl.hm
    top_y = float(pl.top(s)[1])
    best = None
    for a, b, d in verts:
        if not (b[1] >= top_y - 0.3 * pl.hm and a[1] <= top_y):    # the line comes down to the plinth's top
            continue
        x = float(b[0] + (y - b[1]) * d[0] / d[1])
        dx = abs(x - float(anchor[0]))
        if dx <= reach and (best is None or dx < best[0]):
            best = (dx, x, d)
    if best is None:
        return np.array(anchor, float), np.array([0.0, 1.0]), False
    if best[0] <= snap:
        return np.array([best[1], y]), best[2], True
    return np.array(anchor, float), best[2], False


def _s_on_top(pl, p, d):
    """Parameter s where the plinth's top line meets the line p + t d."""
    x = _seg_x(pl.T0, pl.T1, p, p + d)
    return None if x is None else float((x - pl.T0) @ pl.u)


def _void_trim(lab, pl, side, W, H, c):
    """Owner rule 2 (T9g): the plinth ends where its colour stops - from the end inward, while the band is a dark void
    or shadow (a carcass gap, the dark behind a panel or a fridge housing: L far below the plinth's, dE >= end_de),
    the end moves in, up to end_trim x column height, and only if the plinth's colour comes back."""
    if not np.isfinite(pl.mu_p).all():
        return None
    sgn = -1.0 if side == 0 else 1.0
    step = c["end_step_px"]
    dl = max(c["void_dl"], c["void_share"] * float(pl.mu_p[0]))
    s0 = pl.s[side]
    s, n = s0, 0
    while abs(s - s0) < min(c["end_trim"] * pl.hm, 0.5 * (pl.s[1] - pl.s[0])):
        col = _band_colour(lab, pl, s, W, H, c)
        if col is None:
            return None
        if not (float(pl.mu_p[0] - col[0]) >= dl and np.linalg.norm(col - pl.mu_p) >= c["end_de"]):
            break
        n += 1
        s -= sgn * step
    else:
        return None
    if n < c["void_min_steps"]:
        return None
    return s, {"action": "void", "px": round(abs(s - s0), 1)}


def _open_trim(lab, pl, side, W, H, c):
    """Owner rule 1 (T9g): an open cabinet / void above the end (the door strip just above the plinth is not the
    doors' colour - dark interior, shelves, bottles - while the band itself may still look like plinth). From the end
    inward: the zone of non-door strip that starts within open_gap x plinth height of the end, with gaps up to that
    size, at least open_len x plinth height long, within front_max_share of the plinth -> the plinth ends after it."""
    sgn = -1.0 if side == 0 else 1.0
    step = c["end_step_px"]
    L = pl.s[1] - pl.s[0]
    if L < 4 * step or not c.get("open_de"):
        return None

    def door(s):
        t, f = pl.top(s), pl.floor(s)
        h = np.linalg.norm(f - t)
        d = (f - t) / max(h, 1e-9)
        pts = np.array([t - k * h * d for k in (1.0, 1.5, 2.0)])
        if not _inside(pts, W, H, c["border_px"]).all():
            return None
        return np.median(_sample_lab(lab, pts[None])[0], 0)

    ds = [door(x) for x in np.linspace(pl.s[0] + 0.25 * L, pl.s[1] - 0.25 * L, 9)]
    ds = [x for x in ds if x is not None]
    if len(ds) < 3:
        return None
    mu_d = np.median(np.array(ds), 0)
    s0 = pl.s[side]
    ph = _ph(pl, s0)
    gap, first, last = c["open_gap"] * ph, None, None
    dark = []
    s = s0
    while abs(s - s0) < c["front_max_share"] * L:
        dc = door(s)
        if dc is None:
            return None
        k = abs(s - s0)
        dark.append((k, float(mu_d[0] - dc[0])))
        if np.linalg.norm(dc - mu_d) > c["open_de"]:
            if first is None:
                if k > gap:
                    return None
                first = k
            last = k
        elif (k - (last if last is not None else 0.0)) > gap:
            break
        s -= sgn * step
    else:
        return None
    if first is None or last - first < c["open_len"] * ph:
        return None
    zone = [dl for k, dl in dark if first <= k <= last]
    dark_share = float(np.mean([dl >= c["open_dark_dl"] for dl in zone]))
    if dark_share < c["open_dark_share"] or float(np.percentile(zone, 75)) < c["open_p75_dl"]:
        return None                       # the inside of an open cabinet is DARK; a different door colour is not
    s_new = s0 - sgn * (last + step)
    if c.get("open_bay_band") and np.isfinite(pl.mu_p).all() and np.isfinite(pl.mu_f).all():
        good = n_ = 0                     # D-245: the band under the open zone - plinth there -> it continues
        for k in np.arange(first, last + step / 2, step):
            col = _band_colour(lab, pl, float(s0 - sgn * k), W, H, c)
            if col is None:
                continue
            n_ += 1
            good += np.linalg.norm(col - pl.mu_p) < np.linalg.norm(col - pl.mu_f)
        if n_ >= 3 and good >= c["corner_bay_share"] * n_:
            pl.ends[side] = dict(pl.ends[side], open_bay={"from_px": round(float(first), 1),
                                                          "to_px": round(float(last + step), 1)})
            return None
    return s_new, {"action": "open_cabinet", "px": round(last + step, 1)}


def _front_trim(lab, pl, side, W, H, c):
    """Object in front (owner rule 3, a refrigerator): from the end inward, the band shows neither the plinth's colour
    AND the door strip just above the plinth shows neither the doors' colour, AND both show the same colour (one
    object, not shading) -> something stands in front of both;
    the plinth stops where the plinth's colour comes back. Needs >= front_min_steps of it at the end and the plinth's
    colour back within front_max_share of the plinth; otherwise the end stays."""
    sgn = -1.0 if side == 0 else 1.0
    step = c["end_step_px"]
    L = pl.s[1] - pl.s[0]
    if L < 4 * step or not np.isfinite(pl.mu_p).all():
        return None

    def door(s):
        t, f = pl.top(s), pl.floor(s)
        d = (f - t) / max(np.linalg.norm(f - t), 1e-9)
        h = np.linalg.norm(f - t)
        pts = np.array([t - k * h * d for k in (1.0, 1.5, 2.0)])
        if not _inside(pts, W, H, c["border_px"]).all():
            return None
        return np.median(_sample_lab(lab, pts[None])[0], 0)

    ss = np.linspace(pl.s[0] + 0.25 * L, pl.s[1] - 0.25 * L, 9)
    ds = [door(x) for x in ss]
    ds = [x for x in ds if x is not None]
    if len(ds) < 3:
        return None
    mu_d = np.median(np.array(ds), 0)
    lim = c["end_de"]
    s, n = pl.s[side], 0
    while abs(s - pl.s[side]) < c["front_max_share"] * L:
        col, dc = _band_colour(lab, pl, s, W, H, c), door(s)
        if col is None or dc is None:
            return None
        if np.linalg.norm(col - pl.mu_p) <= lim or np.linalg.norm(dc - mu_d) <= lim \
                or np.linalg.norm(col - dc) > lim:              # one object covers both: the same colour in both
            break
        n += 1
        s -= sgn * step
    else:
        return None
    if n < c["front_min_steps"]:
        return None
    return s, {"action": "object_in_front", "px": round(abs(s - pl.s[side]), 1)}


def _quad_of(pl):
    return np.array([pl.top(pl.s[0]), pl.top(pl.s[1]), pl.floor(pl.s[1]), pl.floor(pl.s[0])], np.float32)


def _crossing_trim(pls, c):
    """Owner rule 3: a plinth never runs past where a crossing plinth begins - an end whose band lies inside another
    plinth (not its corner partner) is pulled back to that plinth's edge. Shorter plinths first."""
    step = c["end_step_px"]
    for a in sorted(pls, key=lambda p: p.s[1] - p.s[0]):
        for side in (0, 1):
            if a.corner[side] is not None:
                continue
            sgn = -1.0 if side == 0 else 1.0
            for b in pls:
                if b is a:
                    continue
                qb = _quad_of(b)

                def inside(s):
                    m = a.top(s) + 0.5 * (a.floor(s) - a.top(s))
                    return cv2.pointPolygonTest(qb, (float(m[0]), float(m[1])), False) >= 0

                s0 = a.s[side]
                s = s0
                while inside(s) and abs(s - s0) < 0.5 * (a.s[1] - a.s[0]):
                    s -= sgn * step
                if abs(s - s0) > step and not inside(s):
                    a.s[side] = s
                    a.ends[side] = dict(a.ends[side], action="crossing", px=round(abs(s - s0), 1), by=b.r["parts"][0])


def _hidden_between(parts, pl, s_from, s_to, step):
    """Rule 3 clarified: is the band between s_from and s_to hidden behind a map part hanging over it (a cabinet or
    appliance in front, not a side panel)?"""
    if abs(s_to - s_from) < step:
        return False
    ss = np.arange(s_from, s_to, step if s_to > s_from else -step)
    hid = 0
    for s in ss:
        st = _stopper(parts, pl, float(s), bridge=False)
        if st is not None and st[0] not in pl.r.get("parts", []):
            hid += 1
    return hid >= 2 and hid >= 0.5 * len(ss)          # most of the way, not a touch at the joint


def _near_end(pl, sx):
    d = [min(abs(sx - pl.s[i]), abs(sx - pl.s_map[i])) for i in (0, 1)]
    return 0 if d[0] < d[1] else 1


def _why(c, a, b, *msg):
    """Debug trace of the corner search (only when the caller passes c["_trace"] = [])."""
    if isinstance(c.get("_trace"), list):
        c["_trace"].append((a.r["parts"], b.r["parts"]) + tuple(np.round(m, 1).tolist() if hasattr(m, "__len__") and not
                                                                isinstance(m, str) else m for m in msg))


def _below_fronts(pt, d, parts):
    """Move a joint's top point down along d (the joint line) out of any map part it lies inside (a drawer or panel
    in front covers the plinth there)."""
    pt = np.array(pt, float)
    for _ in range(3):
        moved = False
        for fid, typ, kind, q in parts:
            if typ == "plinth":
                continue
            qq = q.astype(np.float32)
            if cv2.pointPolygonTest(qq, (float(pt[0]), float(pt[1])), True) >= 0.5:
                bx = _seg_x(q[3], q[2], pt, pt + d)
                if bx is not None and (bx - pt) @ d > 0:
                    pt, moved = np.array(bx, float), True
        if not moved:
            break
    return pt


def _bay_to_corner(pl, ix, sx, parts, lab, W, H, c, other=None):
    """T9k: the band from end ix out to the corner crossing sx shows a plinth (an open bay: no map part in front but
    the other plinth's own fronts at the corner; the band nearer the plinth's colour than the floor's - shade under the
    bay darkens it, and the extended straight floor line drifts too far off the photo's seam for a seam test) on >=
    corner_bay_share of the samples, within corner_bay_reach."""
    sg = 1 if ix == 1 else -1
    far = (sx - pl.s[ix]) * sg
    if lab is None or not 0 < far <= c["corner_bay_reach"] * pl.hm or not np.isfinite(pl.mu_p).all():
        return False
    ss = pl.s[ix] + sg * np.arange(c["end_step_px"], far, c["end_step_px"])
    if len(ss) < 3:
        return False
    mine = set(other.r["parts"]) if other is not None else set()
    own = [x for x in parts if x[0] not in mine] if parts is not None else None
    good = 0
    for x in ss:
        if own is not None and _stopper(own, pl, float(x)) is not None:
            return False
        col = _band_colour(lab, pl, float(x), W, H, c)
        if col is None or not np.isfinite(pl.mu_f).all():
            return False
        good += np.linalg.norm(col - pl.mu_p) < np.linalg.norm(col - pl.mu_f)
    return good >= c["corner_bay_share"] * len(ss)


def _bay_floor(lab, pl, ix, sx, W, H, c):
    """T9k: the photo's floor seam under the bay, between the bay plinth's end and the corner crossing sx - a line
    fitted to the strongest plinth-to-floor step within +-corner_bay_search x column height of the plinth's own (far
    fitted, extended) floor line. Returns two points of that line, or None when the seam is not found on most
    samples."""
    sg = 1 if ix == 1 else -1
    far = (sx - pl.s[ix]) * sg
    ss = pl.s[ix] + sg * np.arange(0.0, far, c["end_step_px"])
    nrm = np.array([-pl.u[1], pl.u[0]])
    sgn = 1.0 if float(pl.mu_f[0]) >= float(pl.mu_p[0]) else -1.0     # floor lighter than the plinth: L rises
    span = max(3, int(round(c["corner_bay_search"] * pl.hm)))
    offs = np.arange(-span, span + 1, 1.0)
    keep = []
    for x in ss:
        f = pl.floor(float(x))
        best = None
        for o in offs:
            q = f + o * nrm
            pts = np.array([[q - k * nrm for k in (2, 3, 4)] + [q + k * nrm for k in (2, 3, 4)]])
            if not _inside(pts[0], W, H, c["border_px"]).all():
                continue
            v = _sample_lab(lab, pts)[0][:, 0]
            r = sgn * float(np.median(v[3:]) - np.median(v[:3]))
            if r >= c["min_resp"] and (best is None or r > best[0]):
                best = (r, o)
        if best is not None:
            keep.append((float(x), best[1]))
    if len(keep) < max(3, 0.6 * len(ss)):
        return None
    k = np.array(keep)
    m, b0 = np.polyfit(k[:, 0], k[:, 1], 1)
    res = np.abs(k[:, 1] - (m * k[:, 0] + b0))
    k = k[res <= max(2.0, float(np.median(res)) * 2)]                 # one refit without the outliers
    if len(k) < 3:
        return None
    m, b0 = np.polyfit(k[:, 0], k[:, 1], 1)
    s0, s1 = float(k[0, 0]), float(k[-1, 0])
    return pl.floor(s0) + (m * s0 + b0) * nrm, pl.floor(s1) + (m * s1 + b0) * nrm


def _end_colour_trim(pls, lab, W, H, c):
    """T9l (T-083, owner T9j crop 6, own_075348 left end): an end against something standing on the floor (end rules'
    end_type appliance / object) moves in, parallel to its end line, to the plinth's own edge: per row, where the
    lightness crosses halfway between the band 1.5 px outside the line and the plinth further in (a blurred edge whose
    middle is on the line gives ~0) - only when those two differ by >= end_de, and never out. Median over rows; up to
    end_colour_trim_max x plinth height. Open (set back), wall, corner and door ends keep their own rules."""
    skip = ("corner", "object_in_front", "bay_split")
    for pl in pls:
        el = getattr(pl, "end_line", None)
        if el is None:
            continue
        for side in (0, 1):
            if el[side] is None or pl.corner[side] is not None or pl.ends[side].get("action") in skip \
                    or pl.ends[side].get("end_type") not in c["end_colour_trim_types"]:
                continue
            p, d = el[side]
            sg = 1.0 if side == 1 else -1.0
            ph = _ph(pl, pl.s[side])
            mx = c["end_colour_trim_max"] * ph
            offs, seams = [], []
            for fr in np.linspace(0.2, 0.8, 7):
                a0 = pl.top(pl.s[side] - 20 * sg) + fr * (pl.floor(pl.s[side] - 20 * sg) - pl.top(pl.s[side] - 20 * sg))
                a1 = pl.top(pl.s[side] + 20 * sg) + fr * (pl.floor(pl.s[side] + 20 * sg) - pl.top(pl.s[side] + 20 * sg))
                e = _seg_x(a0, a1, p, p + d)
                if e is None:
                    continue
                v = (a1 - a0) / max(np.linalg.norm(a1 - a0), 1e-9)          # along the row, outward
                ks = np.arange(-1.5, mx + (3.25 if c.get("end_seam") else 0.25), 0.25)   # + the seam's far side
                pts = np.array([[e - k * v for k in ks] + [e - 0.3 * ph * v]])
                if not _inside(pts[0], W, H, c["border_px"]).all():
                    continue
                col = _sample_lab(lab, pts)[0]
                ref, col = col[-1], col[:-1]
                if c.get("end_seam"):
                    Lr = col[:, 0].astype(float)
                    for i in range(4, len(ks) - 4):                  # 0.25 px steps: sides 1-3 px away
                        if ks[i] < 0 or ks[i] > mx or Lr[i] > Lr[i - 1] or Lr[i] > Lr[i + 1]:
                            continue
                        if Lr[max(0, i - 12):i - 3].max() - Lr[i] >= c["end_de"] \
                                and Lr[i + 4:i + 13].max() - Lr[i] >= c["end_de"]:
                            seams.append(float(ks[i]))
                            break
                if np.linalg.norm(col[0] - ref) < c["end_de"]:
                    offs.append(0.0)                         # no edge at the line: the band there is the plinth
                    continue
                half = 0.5 * (float(col[0][0]) + float(ref[0]))
                sgn_l = 1.0 if ref[0] >= col[0][0] else -1.0
                past = np.nonzero((sgn_l * (col[:, 0] - half) >= 0) & (ks <= mx + 0.25))[0]
                if len(past):
                    offs.append(max(0.0, float(ks[past[0]])))
            seam = float(np.median(seams)) if c.get("end_seam") and len(seams) >= 0.6 * 7 else None
            if len(offs) < 4 and seam is None:
                continue
            off = float(np.median(offs)) if len(offs) >= 4 else 0.0
            if seam is not None:                             # the seam, unless the colour edge lies further in (a dark
                off = max(off, seam)                         # gap's own middle is outside the plinth: own_075332)
            if off < 0.75:
                continue
            p2 = p - sg * off * pl.u                         # in along the plinth (the rows run along it)
            s2 = _s_on_top(pl, p2, d)
            if s2 is None or (s2 - pl.s[1 - side]) * sg <= 4 * c["end_step_px"]:
                continue
            pl.s[side] = s2
            el[side] = (p2, d)
            pl.ends[side] = dict(pl.ends[side], colour_trim_px=round(off, 1))


def _seam_line(lab, pl, ss, line, sgn, span, W, H, c):
    """T9k r3: a straight line on the photo's strongest step (sgn: +1 L rises across the line in the normal
    direction, -1 falls, 0 either) within +-span px of pl's line ("top" / "floor") at the samples ss, fitted with
    one outlier pass. Returns (offset at s = a + b s) as (a, b), or None when found on < 60 % of the samples."""
    nrm = np.array([-pl.u[1], pl.u[0]])
    offs = np.arange(-span, span + 0.5, 0.5)
    keep = []
    for x in ss:
        f = (pl.top if line == "top" else pl.floor)(float(x))
        best = None
        for o in offs:
            q = f + o * nrm
            pts = np.array([[q - k * nrm for k in (1.5, 2.5, 3.5)] + [q + k * nrm for k in (1.5, 2.5, 3.5)]])
            if not _inside(pts[0], W, H, c["border_px"]).all():
                continue
            v = _sample_lab(lab, pts)[0][:, 0]
            d = float(np.median(v[3:]) - np.median(v[:3]))
            r = abs(d) if sgn == 0 else sgn * d
            if r >= c["min_resp"] and (best is None or r > best[0]):
                best = (r, o)
        if best is not None:
            keep.append((float(x), best[1]))
    if len(keep) < max(3, 0.6 * len(ss)):
        return None
    k = np.array(keep)
    m, b0 = np.polyfit(k[:, 0], k[:, 1], 1)
    res = np.abs(k[:, 1] - (m * k[:, 0] + b0))
    k = k[res <= max(2.0, float(np.median(res)) * 2)]
    if len(k) < 3:
        return None
    m, b0 = np.polyfit(k[:, 0], k[:, 1], 1)
    return float(b0), float(m)


def _bay_split(pls, verts, lab, W, H, c):
    """T9k r3 (owner's eye on the T9k r2 crop 2, sh08 old PL3): a plinth that reached its corner across an open bay
    keeps its far-fitted lines only where it was fitted. Over the bay (corner -> its own map end) its top and floor
    are fitted to the photo's band edges; when they lie > corner_bay_split_px off the extended lines at the corner,
    the bay part becomes its own plinth, joined to the rest on the vertical line at the map end. The corner joint
    stays."""
    for pl in list(pls):
        ix = getattr(pl, "bay_side", None)
        if ix is None or pl.end_line[ix] is None:
            continue
        sg = 1 if ix == 1 else -1
        s_c, s_m = pl.s[ix], float((pl.bay_end - pl.T0) @ pl.u)
        if (s_c - s_m) * sg < c["corner_bay_min_len"] * pl.hm:
            continue
        step = c["end_step_px"]
        ss = np.arange(min(s_c, s_m) + 2 * step, max(s_c, s_m) - step, step)   # off the joint's other plinth
        span = max(3.0, c["corner_bay_search_fit"] * pl.hm)
        sgn_f = 1.0 if float(pl.mu_f[0]) >= float(pl.mu_p[0]) else -1.0
        if (np.array([-pl.u[1], pl.u[0]]) @ (pl.floor(s_c) - pl.top(s_c))) < 0:
            sgn_f = -sgn_f                                # the normal points up, away from the floor
        lt = _seam_line(lab, pl, ss, "top", 0, span, W, H, c)
        lf = _seam_line(lab, pl, ss, "floor", sgn_f, span, W, H, c)
        if lt is None or lf is None:
            pl.ends[ix] = dict(pl.ends[ix], bay_fit="no edge")
            continue
        off_c = max(abs(lt[0] + lt[1] * s_c), abs(lf[0] + lf[1] * s_c))
        pl.ends[ix] = dict(pl.ends[ix], bay_fit_off_px=round(off_c, 1))
        if off_c <= c["corner_bay_split_px"]:
            continue
        nrm = np.array([-pl.u[1], pl.u[0]])
        t_at = lambda x: pl.top(x) + (lt[0] + lt[1] * x) * nrm          # noqa: E731
        f_at = lambda x: pl.floor(x) + (lf[0] + lf[1] * x) * nrm        # noqa: E731
        p, d, snapped = _vertical_line(verts, pl.floor(s_m), pl, s_m, c["snap_kept"] * _ph(pl, s_m), c)
        r = dict(pl.r)
        a_, b_ = (s_c, s_m) if ix == 0 else (s_m, s_c)
        r["top"], r["floor"] = [t_at(a_).tolist(), t_at(b_).tolist()], [f_at(a_).tolist(), f_at(b_).tolist()]
        bp = _Pl(r, pl.hm)
        bp.mu_p, bp.mu_f = pl.mu_p, pl.mu_f
        sb = _s_on_top(bp, p, d)
        sr = _s_on_top(pl, p, d)
        sc = _s_on_top(bp, *pl.end_line[ix])
        if sb is None or sr is None or sc is None:
            continue
        key = p.copy()
        joint = (p, d, key)
        bp.s = [sc, sb] if ix == 0 else [sb, sc]
        bp.s_map = list(bp.s)
        bp.corner = [pl.corner[ix], joint] if ix == 0 else [joint, pl.corner[ix]]
        bp.end_line = [pl.end_line[ix], (p, d)] if ix == 0 else [(p, d), pl.end_line[ix]]
        split = {"action": "bay_split", "snapped": snapped, "bay_fit_off_px": round(off_c, 1)}
        bp.ends = [pl.ends[ix], split] if ix == 0 else [split, pl.ends[ix]]
        bp.corner_top = None
        pl.s[ix] = sr
        pl.corner[ix], pl.end_line[ix], pl.ends[ix] = joint, (p, d), dict(split)
        pl.bay_side = None
        pls.append(bp)


def _corners_t9f(pls, verts, c, parts=None, lab=None, W=0, H=0):
    """Owner rule 2: two plinths at an angle (any angle - kitchens are not always square) meet in ONE vertical joint at
    the point where the floor line turns from one into the other (the crossing of their floor lines, moved onto the
    cabinet line there when one is within snap_corner x plinth height). Each keeps its own top and floor line."""
    for i, a in enumerate(pls):
        for b in pls[i + 1:]:
            ang = np.degrees(np.arccos(np.clip(abs(a.u @ b.u), -1, 1)))
            if ang <= c["join_deg"]:
                continue
            xb = _seg_x(a.F0, a.F1, b.F0, b.F1)
            if xb is None:
                _why(c, a, b, 'parallel floor lines')
                continue
            sa, sb_ = float((xb - a.T0) @ a.u), float((xb - b.T0) @ b.u)
            # the end nearest the crossing, by the walked end OR the map end: a walk can run far along the other
            # plinth's band (same colour), which must not flip the end that meets the corner (T9g, hp08 t7)
            ia, ib = _near_end(a, sa), _near_end(b, sb_)
            if a.corner[ia] is not None or b.corner[ib] is not None:
                _why(c, a, b, 'end already a corner')
                continue
            open_a, open_b = (a.ends[ia].get("action") == "open_cabinet", b.ends[ib].get("action") == "open_cabinet")
            if open_a and open_b or (open_a or open_b) and not c.get("corner_past_open"):
                _why(c, a, b, 'open cabinet')
                continue                             # rule 1: never across an open cabinet / void to a corner
            ra, rb = c["corner_reach"] * a.hm, c["corner_reach"] * b.hm
            # the crossing lies outside (or just inside) both ends, within reach of each - the end after the photo walk
            # or the run's own end (a walk can run on along the other plinth's band, which has the same colour)
            ok_r, bay = True, None
            for pl, sx, ix, rr in ((a, sa, ia, ra), (b, sb_, ib, rb)):
                sg = 1 if ix == 1 else -1
                inside = max(c["corner_in_share"] * rr, c.get("corner_in_len", 0.0) * (pl.s[1] - pl.s[0]))
                if not any(-inside <= (sx - e) * sg <= rr for e in (pl.s[ix], pl.s_map[ix])):
                    if bay is None and c.get("corner_bay") and _bay_to_corner(pl, ix, sx, parts, lab, W, H, c,
                                                                              b if pl is a else a):
                        bay = (pl, ix, sx)           # T9k: across an open bay (one plinth only)
                        bay_end = pl.floor(pl.s_map[ix])     # its own map end (a joint retop resets s_map)
                    else:
                        ok_r = False
            if ok_r and bay is not None:             # the corner where the photo's floor seam under the bay meets
                bf = _bay_floor(lab, *bay, W, H, c)  # the other plinth's floor line - not the far-fitted line's
                o = b if bay[0] is a else a          # extension (owner eye on T9k crops 1, 2: sh08 old)
                xb2 = None if bf is None else _seg_x(bf[0], bf[1], o.F0, o.F1)
                if xb2 is None:
                    ok_r = False
                else:
                    xb = xb2
                    sa, sb_ = float((xb - a.T0) @ a.u), float((xb - b.T0) @ b.u)
            if not ok_r:
                _why(c, a, b, 'crossing out of reach', sa, sb_, a.s, a.s_map, b.s, b.s_map, ia, ib)
                continue
            ph = (_ph(a, a.s[ia]) + _ph(b, b.s[ib])) / 2
            p, d, snapped = _vertical_line(verts, xb, a, a.s[ia], c["snap_corner"] * ph, c)
            na, nb = _s_on_top(a, p, d), _s_on_top(b, p, d)
            if na is None or nb is None:
                _why(c, a, b, 'no joint line')
                continue
            ok = True
            for pl, s_new in ((a, na), (b, nb)):           # joint height: top line down to the floor crossing
                h = float(np.linalg.norm(pl.top(s_new) - (p + ((xb - p) @ d) * d)))
                if not (c["corner_min_h"] * ph <= h <= c["corner_max_h"] * ph) or pl.top(s_new)[1] >= xb[1]:
                    ok = False
            if not ok:
                _why(c, a, b, 'joint height')
                continue
            if (na - a.s[1 - ia]) * (1 if ia == 1 else -1) <= 0 or (nb - b.s[1 - ib]) * (1 if ib == 1 else -1) <= 0:
                _why(c, a, b, 'joint beyond other end')
                continue                             # the joint would lie beyond a plinth's other end
            # rule 3 clarified: a plinth hidden near the corner is not extended into the hidden area; the visible one
            # still ends on the shared corner line
            hid_a = parts is not None and (na - a.s[ia]) * (1 if ia == 1 else -1) > 0 \
                and _hidden_between(parts, a, a.s[ia], na, c["end_step_px"])
            hid_b = parts is not None and (nb - b.s[ib]) * (1 if ib == 1 else -1) > 0 \
                and _hidden_between(parts, b, b.s[ib], nb, c["end_step_px"])
            if open_a or open_b:                     # T9i: the other plinth still reaches the corner (owner T9h
                hid_a, hid_b = open_a, open_b        # crop 2); the one under the open cabinet keeps its end
            if hid_a and hid_b:
                continue
            j = (p, d, xb)
            if hid_a or hid_b:
                vis, iv, ns = (b, ib, nb) if hid_a else (a, ia, na)
                hid, ih = (a, ia) if hid_a else (b, ib)
                vis.s[iv] = ns
                vis.corner[iv] = j
                vis.ends[iv] = dict(vis.ends[iv], action="corner", snapped=snapped)
                hid.ends[ih] = dict(hid.ends[ih], hidden_to_corner=True)
                continue
            a.s[ia], b.s[ib] = na, nb
            if c.get("shared_joint"):                # rule 3: one joint, top AND bottom shared
                ta, tb = a.top(na), b.top(nb)
                tj = p + (((ta + tb) / 2 - p) @ d) * d
                if c.get("occlusion_trim") and parts is not None:
                    tj = _below_fronts(tj, d, parts)  # T9i (owner T9h crop 9): fronts in front hide the plinth
                if max(np.linalg.norm(ta - tj), np.linalg.norm(tb - tj)) <= c["joint_max_tilt"] * ph:
                    for pl, ix in ((a, ia), (b, ib)):
                        far = pl.top(pl.s[1 - ix])
                        pl.retop(tj, far) if ix == 0 else pl.retop(far, tj)
            j = (p, d, xb)
            a.corner[ia] = b.corner[ib] = j
            a.ends[ia] = dict(a.ends[ia], action="corner", snapped=snapped)
            b.ends[ib] = dict(b.ends[ib], action="corner", snapped=snapped)
            if bay is not None:
                bay[0].bay_side, bay[0].bay_end = bay[1], bay_end     # T9k r3: refitted over the bay (_bay_split)


def _vertical_ends(pls, verts, c):
    """Owner rule 1: every free short end is a vertical line (the nearest cabinet / tower side line's direction, on
    that line when close: snap_kept x plinth height for a map end, snap_photo for an end found in the photo)."""
    for pl in pls:
        pl.end_line = [None, None]
        for side in (0, 1):
            if pl.corner[side] is not None:
                p, d, _ = pl.corner[side]
                pl.end_line[side] = (p, d)
                continue
            if getattr(pl, "fixed_end", None) and pl.fixed_end[side] is not None:
                pl.end_line[side] = pl.fixed_end[side]           # T9j: the edge of a door ajar in front
                continue
            s = pl.s[side]
            act = pl.ends[side].get("action", "kept")
            snap = (c["snap_kept"] if act == "kept" else c["snap_photo"]) * _ph(pl, s)
            if pl.ends[side].get("end_type") in ("appliance", "wall", "set_back", "object"):
                snap = 0.0                           # T9i: the end rule placed it; only the side's direction is used
            if pl.ends[side].get("run_on"):
                snap = 0.0                           # T9q r4: run on to the frame / visible end, never back to a side
            anchor = pl.top(s)
            p, d, snapped = _vertical_line(verts, anchor, pl, s, snap, c)
            s_new = _s_on_top(pl, p, d)
            if s_new is None:
                continue
            other = pl.s[1 - side]
            if (s_new - other) * (1 if side == 1 else -1) < 4 * c["end_step_px"]:
                continue
            pl.s[side] = s_new
            pl.end_line[side] = (p, d)
            if snapped:
                pl.ends[side] = dict(pl.ends[side], snapped=True)


def _top_drop(lab, pl, side, d, W, H, c):
    """How far (px, along d, downward) the photo's plinth top lies below pl's top point at that end. The colour just
    above the top point (2-4 px up, 2-6 px inside the end) is what stands over the plinth there (a door, a drawer, a
    corner post) - and must match the run's own front a little further in. The band below the top point keeps that colour (dE < end_de) down to a SHARP step (>= corner_top_de
    within 1.5 px) and stays off it for >= 2 px: the plinth top is at that step. A slow change (shade on the plinth,
    light fall-off) is no edge. 0.0 = the colour changes at once (the top point is on the edge) or no sharp step
    within corner_top_max x the plinth height."""
    tp = pl.top(pl.s[side])
    inward = pl.u if side == 0 else -pl.u
    mx = c["corner_top_max"] * _ph(pl, pl.s[side])
    offs = np.arange(-4.0, mx + 2.0 + 1e-9, 0.5)
    P = tp[None, None] + offs[:, None, None] * d[None, None] + np.array([2.0, 4.0, 6.0])[None, :, None] * inward
    if mx < 1.0 or not _inside(P.reshape(-1, 2), W, H, c["border_px"]).all():
        return 0.0
    col = np.median(_sample_lab(lab, P), axis=1)
    above = np.median(col[(offs >= -4.0) & (offs <= -2.0)], axis=0)
    # what stands over the top point must look like the run's own front just above its top line, further in (a
    # panel or cabinet side in front of the end - hp04 t7 - is not the door / post over the plinth)
    ph = _ph(pl, pl.s[side])
    F = tp[None] + np.array([-3.0, -2.0])[:, None, None] * d[None, None] \
        + np.linspace(0.5 * ph, 1.0 * ph, 5)[None, :, None] * inward[None, None]
    if not _inside(F.reshape(-1, 2), W, H, c["border_px"]).all():
        return 0.0
    front = np.median(_sample_lab(lab, F).reshape(-1, 3), axis=0)
    if np.linalg.norm(above - front) >= c["end_de"]:
        return 0.0
    off_door = np.linalg.norm(col - above, axis=1) >= c["end_de"]
    i0 = int(np.searchsorted(offs, 0.0))
    run = 4                                                  # 2 px at 0.5 px steps
    for i in range(i0, len(offs) - run + 1):
        if off_door[i:i + run].all():
            drop = max(0.0, float(offs[i] - 0.5))
            sharp = float(np.linalg.norm(col[min(i + 2, len(offs) - 1)] - col[max(i - 2, 0)]))
            if drop > mx or sharp < c["corner_top_de"]:
                return 0.0
            return drop
    return 0.0


def _corner_top(pls, lab, W, H, c):
    """T9k (owner T9j crops 4, 8: at the corner the plinth reaches up into the door / post): at a corner joint each
    plinth's top point moves DOWN along the joint line onto the photo's plinth top (a sharp colour step just inside
    its end), up to corner_top_max x the plinth height; never up. The two plinths keep the shared floor crossing;
    their top points follow each one's own photo edge (rule 3's shared top point stays where the photo shows no
    sharp step). Object ends (crop 3, bs06) are not moved: there the plinth's shaded corner and the panel above
    differ too little for a sure edge. The far end of each top line stays."""
    for pl in pls:
        pl.corner_top = [None, None]
    for pl in pls:
        for side in (0, 1):
            j = pl.corner[side]
            if j is None:
                continue
            el = (getattr(pl, "end_line", None) or [None, None])[side]
            d = np.asarray(j[1] if j is not None else (el[1] if el is not None else (-pl.u[1], pl.u[0])), float)
            d = d / max(np.hypot(*d), 1e-9)
            if d[1] < 0:
                d = -d
            drop = _top_drop(lab, pl, side, d, W, H, c)
            if drop < 1.0:
                continue
            tp = pl.top(pl.s[side]) + drop * d
            far = pl.top(pl.s[1 - side])
            pl.retop(tp, far) if side == 0 else pl.retop(far, tp)
            pl.corner_top[side] = round(drop, 1)


def _strip_col(lab, pl, s, o1, o2, W, H, c):
    """Median Lab of the door strip just above the plinth top at s (o1..o2 px up, along the image vertical)."""
    t = pl.top(s)
    pts = np.array([t - np.array([0.0, o]) for o in np.linspace(o1, o2, 5)])
    if not _inside(pts, W, H, c["border_px"]).all():
        return None
    return np.median(_sample_lab(lab, pts[None])[0], 0)


def _band_cap(lab, pl, s, W, H, c):
    """Band colour for the end rules: the top of the plinth band, at most end_band_cap x column height deep (a floor
    line found too low - a tile joint - must not put the samples on the floor)."""
    t, f = pl.top(s), pl.floor(s)
    h = float(np.linalg.norm(f - t))
    d = (f - t) / max(h, 1e-9)
    h = min(h, c["end_band_cap"] * pl.hm)
    pts = np.array([t + a * h * d for a in (0.3, 0.45, 0.6, 0.75)])
    if not _inside(pts, W, H, c["border_px"]).all():
        return None
    return np.median(_sample_lab(lab, pts[None])[0], 0)


def _end_part_beyond(parts, pl, s, side, o):
    """A map part (not of this run) at the strip or band point just beyond the end: (id, type or "panel") or None."""
    own = set(pl.r.get("parts", []))
    t, f = pl.top(s), pl.floor(s)
    for m in (t - np.array([0.0, o]), t + 0.5 * (f - t)):
        for fid, typ, kind, q in parts:
            if fid in own or typ == "plinth":
                continue
            if kind == "panel":
                typ = "panel"
            if cv2.pointPolygonTest(q.astype(np.float32), (float(m[0]), float(m[1])), False) >= 0:
                return fid, typ
    return None


def _reach_object(lab, pl, s_e, sgn, mu_p, W, H, c):
    """T9j: from the cabinet side s_e outward, the band keeps the plinth's colour just inside the side (median of
    reach_win px, dE <= end_de) for >= end_side_min x column height, then turns off it for good (setback_out x plinth
    height, >= 6 px) into one object down to the floor (the door strip above and the band there within
    end_one_object_de, not the floor's colour). Returns the s where the object starts, or None."""
    step = 1.0
    hm = pl.hm
    o1, o2 = c["end_strip"][0] * hm, c["end_strip"][1] * hm
    reach = c["end_reach"] * hm
    ph = min(_ph(pl, s_e), c["end_band_cap"] * hm)
    k_out = max(6, int(round(c["setback_out"] * ph)))
    win = c["reach_win"]
    xs = np.arange(0.0, reach + k_out + win, step)
    cols = [_band_cap(lab, pl, float(s_e + sgn * x), W, H, c) for x in xs]
    def med(i):
        w = [cols[j] for j in range(max(0, i - win // 2), min(len(cols), i + win // 2 + 1)) if cols[j] is not None]
        return np.median(np.array(w), 0) if len(w) >= max(2, win // 2) else None
    M = [med(i) for i in range(len(cols))]
    lim = c["end_de"]
    near = [b for b in (_band_cap(lab, pl, float(s_e - sgn * x), W, H, c) for x in range(2, 11)) if b is not None]
    if len(near) < 5:
        return None
    mu_p = np.median(np.array(near), 0)              # the plinth just inside the cabinet side
    i = 0
    while i < len(M) and M[i] is not None and np.linalg.norm(M[i] - mu_p) <= lim and xs[i] <= reach:
        i += 1
    if xs[min(i, len(xs) - 1)] < c["end_side_min"] * hm or i + k_out >= len(M):
        return None
    out = M[i + win // 2 + 1:i + win // 2 + 1 + k_out]
    if len(out) < k_out or any(x is None or np.linalg.norm(x - mu_p) <= lim for x in out):
        return None
    s_o = float(s_e + sgn * xs[i])
    sx = [_strip_col(lab, pl, float(s_o + sgn * x), o1, o2, W, H, c) for x in np.linspace(win, win + k_out, 5)]
    if any(x is None for x in sx):
        return None
    ms, mb = np.median(np.array(sx), 0), np.median(np.array(out), 0)
    if np.linalg.norm(ms - mb) > c["end_one_object_de"]:
        return None
    if np.isfinite(pl.mu_f).all() and np.linalg.norm(mb - pl.mu_f) <= lim:
        return None
    return s_o


def _on_frame(q, W, H, bd):
    """T9q r3: the part's bottom edge (corners 3, 2) lies on one edge of the photo frame (within bd + 1 px)."""
    a, b = q[3], q[2]
    lim = bd + 1.0
    return bool((a[1] >= H - 1 - lim and b[1] >= H - 1 - lim) or (a[0] <= lim and b[0] <= lim)
                or (a[0] >= W - 1 - lim and b[0] >= W - 1 - lim))


def _border_run_on(lab, parts, pl, side, s_e, nb, mu_p, W, H, c):
    """T9q r4 (ruler-app T-143): the front nb beyond this end is a floor-row front of the run's rows cut by the photo
    edge (its bottom edge on the frame). The plinth runs on outward along its own top and floor lines under that front
    while the visible part of the band (the end rules' band samples that lie inside the photo) keeps the plinth's
    colour (within end_de of the plinth just inside this end); it ends where its top line leaves the photo, at the
    front's far side, at a floor-standing appliance of the map (never inside it), or - when the band turns off the
    plinth's colour for setback_out x plinth height (>= 6 px) - at that visible end. Returns (s, info) or None."""
    q_nb = next((q for fid, typ, kind, q in parts if fid == nb[0]), None)
    if q_nb is None or nb[1] in c["standalone_types"] or nb[1] in ("panel", "plinth") \
            or not _on_frame(q_nb, W, H, c["border_px"]):
        return None
    sgn = -1.0 if side == 0 else 1.0
    far = max(float((x - pl.T0) @ pl.u) * sgn for x in q_nb)          # the front's far side along the top line
    others = [x for x in parts if x[0] != nb[0]]                       # the cut front itself stands over the band
    step = c["end_step_px"]
    hm = pl.hm
    k_out = max(6, int(round(c["setback_out"] * min(_ph(pl, s_e), c["end_band_cap"] * hm))))
    s, off, seen, why = s_e, 0, 0, "frame"
    while True:
        s_n = s + sgn * step
        t = pl.top(s_n)
        if not (0.0 <= t[0] <= W - 1 and 0.0 <= t[1] <= H - 1):
            s = s_n
            break                                                      # the top line leaves the photo
        if s_n * sgn > far:
            why = "front's far side"
            break
        st = _stopper(others, pl, s_n, bridge=True)
        if st is not None and not st[1] and st[0] not in pl.r.get("parts", []):
            why = "appliance %s" % st[0]
            break
        f = pl.floor(s_n)
        h = float(np.linalg.norm(f - t))
        d = (f - t) / max(h, 1e-9)
        h = min(h, c["end_band_cap"] * hm)
        pts = np.array([t + a * h * d for a in (0.3, 0.45, 0.6, 0.75)])
        ok = _inside(pts, W, H, c["border_px"])
        if ok.any():
            col = np.median(_sample_lab(lab, pts[ok][None])[0], 0)
            seen += 1
            if np.linalg.norm(col - mu_p) > c["end_de"]:
                off += 1
                if off >= k_out:
                    s = s_n - sgn * step * (off - 1)
                    why = "visible end"
                    break
            else:
                off = 0
        s = s_n
    run = float((s - s_e) * sgn)
    if run < 2 * step or (why == "frame" and seen < 3):
        return None
    return float(s), {"run_on": why, "run_on_px": round(run, 1), "beyond": "front %s cut by the photo edge" % nb[0]}


def _end_rules(pls, parts, verts, lab, W, H, c):
    """T9i (owner review INTEG 2026-12-21, rules 1-6). Every free end (not a corner, not already ended by an object in
    front, an open cabinet or a crossing plinth):
    1. guide: the end as found so far (the end front above it, after the photo walk);
    2. a floor-standing appliance of the map is a hard stop: the end never lies inside it;
    3. the cabinet side in the photo: from inside the run outward along the door strip just above the plinth, the
       first place the strip leaves the doors' colour (contrast either way) and stays off it for end_out_min x column
       height, within end_guide_reach of the guide; none found -> the guide;
    4. end type: beyond that side a map part (appliance, tall unit) or one object down to the floor (strip and band
       the same colour, neither plinth nor floor) -> FLUSH with the cabinet side; the photo frame -> unchanged;
       otherwise open space -> SET BACK: the visible plinth end (band contrast either way, inner side the plinth's
       colour) within setback_max x plinth height, else setback_default x plinth height.
    Brightness is never the test for where the run ends."""
    step = c["end_step_px"]
    lim = c["end_de"]
    for pl in pls:
        for side in (0, 1):
            e = pl.ends[side]
            if pl.corner[side] is not None or e.get("hidden_to_corner") \
                    or e.get("action") in ("object_in_front", "open_cabinet", "crossing", "void"):
                continue
            sgn = -1.0 if side == 0 else 1.0
            L = pl.s[1] - pl.s[0]
            s_g = pl.s[side]
            if e.get("action") == "trimmed":             # rule 4: a trim by the floor's colour is no end - the guide
                s_g = pl.s_map[side]                     # is the end front's own side
            info = {"guide_s": round(float(s_g), 1)}
            # 2. hard stop: never inside a floor-standing appliance / unit of the map
            s = s_g
            while abs(s - s_g) < 0.5 * L:
                st = _stopper(parts, pl, s, bridge=True)
                if st is None or st[1] or st[0] in pl.r.get("parts", []):
                    break
                s -= sgn * step
            if abs(s - s_g) > step:
                info["stop_in"] = round(float(abs(s - s_g)), 1)
                s_g = s
            hm = pl.hm
            o1, o2 = c["end_strip"][0] * hm, c["end_strip"][1] * hm
            R = c["end_guide_reach"] * hm
            n_out = max(3, int(round(c["end_out_min"] * hm)))
            if _band_cap(lab, pl, s_g, W, H, c) is None or _strip_col(lab, pl, s_g, o1, o2, W, H, c) is None:
                pl.ends[side] = dict(e, end_type="frame", **info)
                continue
            # door colour: the strip inside the run, beyond the search window
            lo_, hi_ = min(pl.s[0], s_g), max(pl.s[1], s_g)      # T9j fix: a trimmed end's guide lies outside pl.s
            ins = [s_g - sgn * x for x in np.linspace(R + 2, R + 0.15 * hm, 8) if lo_ < s_g - sgn * x < hi_]
            ds = [d for d in (_strip_col(lab, pl, x, o1, o2, W, H, c) for x in ins) if d is not None]
            s_e, found = s_g, False
            bs = [b for b in (_band_cap(lab, pl, x, W, H, c) for x in ins) if b is not None]
            mu_p = np.median(np.array(bs), 0) if len(bs) >= 3 else pl.mu_p      # the plinth's colour near this end
            if len(ds) >= 3:
                mu_d = np.median(np.array(ds), 0)
                ss = s_g + sgn * np.arange(-R - 4, R + n_out + 2, 1.0)      # inside -> outside
                om = 0.5 * (o1 + o2)
                hits = []
                for oa, ob in ((o1, om), (om, o2)):      # a cabinet side is a line through both halves of the strip
                    cols = [_strip_col(lab, pl, float(x), oa, ob, W, H, c) for x in ss]
                    best = None
                    for i in range(4, len(ss) - n_out):
                        if abs(ss[i] - s_g) > R:
                            continue
                        inn, out = cols[i - 4:i], cols[i:i + n_out]
                        if any(x is None for x in inn + out):
                            continue
                        mi = np.median(np.array(inn), 0)
                        if np.linalg.norm(mi - mu_d) > lim:              # the inner side is the doors' colour
                            continue
                        if any(np.linalg.norm(x - mi) <= lim for x in out):   # off it all the way out (no groove)
                            continue
                        k = float(np.linalg.norm(np.median(np.array(out[:4]), 0) - mi))
                        if k >= c["end_side_de"] and (best is None or k > best[0] + 1e-6 or
                                                      (abs(k - best[0]) < 1e-6 and
                                                       abs(ss[i] - s_g) < abs(best[1] - s_g))):
                            best = (k, float(ss[i] - sgn * 0.5))
                    hits.append(best)
                if all(h is not None for h in hits) and abs(hits[0][1] - hits[1][1]) <= 3.0:
                    s_e, found = 0.5 * (hits[0][1] + hits[1][1]), True
            if found and abs(s_e - s_g) < c["end_side_min"] * hm:
                s_e, found = s_g, False                  # a few px: the map's side line is as good (door gaps)
            if not found and e.get("action", "kept") in ("kept", "trimmed"):   # map side: onto the cabinet line
                p_, d_, snapped_ = _vertical_line(verts, pl.top(s_g), pl, s_g, c["snap_kept"] * _ph(pl, s_g), c)
                s_v = _s_on_top(pl, p_, d_) if snapped_ else None
                if s_v is not None and abs(s_v - s_g) < 0.5 * L:
                    s_e = s_v
            info["side"] = "photo" if found else "map"
            info["side_px"] = round(float((s_e - pl.s[side]) * sgn), 1)
            ph = min(_ph(pl, s_e), c["end_band_cap"] * pl.hm)       # a floor line found too low must not scale it
            # 4. end type
            o_mid = 0.5 * (o1 + o2)
            nb = _end_part_beyond(parts, pl, s_e + sgn * max(3.0, 0.5 * n_out), side, o_mid)
            etype = None
            if nb is not None and c.get("border_run_on"):
                ro = _border_run_on(lab, parts, pl, side, s_e, nb, mu_p, W, H, c)
                if ro is not None and (ro[0] - pl.s[1 - side]) * sgn >= 4 * step:
                    info.update(ro[1])
                    pl.s[side] = ro[0]
                    pl.ends[side] = dict(e, end_type="frame", **info)
                    continue
            if nb is not None:
                # a side / end panel right beyond the end is the cabinet's own outer side: the run ends in the open
                # (hp15, owner rule 3); a front, unit or appliance of the map stands there: flush (rules 2, 8)
                etype = None if nb[1] == "panel" else "appliance"
                info["beyond"] = "%s %s" % (nb[1], nb[0])
            else:
                outs = [s_e + sgn * x for x in np.linspace(3, max(4, n_out), 5)]
                cs = [_strip_col(lab, pl, x, o1, o2, W, H, c) for x in outs]
                cb = [_band_cap(lab, pl, x, W, H, c) for x in outs]
                if any(x is None for x in cs + cb):
                    etype = "frame"
                else:
                    ms, mb = np.median(np.array(cs), 0), np.median(np.array(cb), 0)
                    d_sb = float(np.linalg.norm(ms - mb))
                    d_p = float(np.linalg.norm(mb - mu_p))
                    d_f = float(np.linalg.norm(mb - pl.mu_f)) if np.isfinite(pl.mu_f).all() else 99.0
                    info["beyond_de"] = {"strip_band": round(d_sb, 1), "band_plinth": round(d_p, 1),
                                         "band_floor": round(d_f, 1)}
                    if d_f > lim and d_p > lim:          # something stands there, down to the floor
                        if d_sb <= c["end_one_object_de"]:
                            etype = "appliance"          # one object in strip and band (fridge, cooker)
                            info["beyond"] = "object down to the floor"
                        else:
                            etype = "wall"               # wall above, skirting below
                            info["beyond"] = "wall"
            if etype == "frame":
                pl.ends[side] = dict(e, end_type="frame", **info)
                continue
            if etype is None and nb is None and c.get("reach_object"):
                # T9j (owner T9i crop 4, bs06 old): the plinth runs on past the cabinet side, in its own colour, up
                # to an object standing on the floor (a tall unit's side panel): that is the corner - flush with it
                s_o = _reach_object(lab, pl, s_e, sgn, mu_p, W, H, c)
                nb_o = None
                if s_o is not None and c.get("appliance_door_end"):
                    for k_ in range(2, max(3, n_out) + 1):      # just past the object's start (end_out_min)
                        nb_o = _end_part_beyond(parts, pl, s_o + sgn * float(k_), side, o_mid)
                        if nb_o is not None:
                            break
                if nb_o is not None and nb_o[1] == "appliance":
                    # T9q (T-132 A, CTO rule): the object reached is an appliance of the map (a dishwasher seen
                    # frontally, the band dark up to it): the appliance end rule below, never past the door's edge
                    etype, nb = "appliance", nb_o
                    info["beyond"] = "appliance %s past the cabinet side" % nb_o[0]
                elif s_o is not None:
                    info["reached_object_px"] = round(float((s_o - s_e) * sgn), 1)
                    info["beyond"] = "object down to the floor past the cabinet side"
                    if (s_o - pl.s[1 - side]) * sgn >= 4 * step:
                        pl.s[side] = float(s_o)
                        pl.ends[side] = dict(e, end_type="object", setback_px=0.0, **info)
                    continue
            # the visible plinth end in the band (contrast either way): the plinth's colour inside, off it for the
            # whole outer stretch (a thin joint between two boards is never an end)
            smax = c["setback_max"] * _ph(pl, s_e)
            k_out = max(6, int(round(c["setback_out"] * ph)))
            cand = s_e - sgn * np.arange(-2.0 - k_out, smax + 1, 1.0)
            cols = [_band_cap(lab, pl, float(x), W, H, c) for x in cand]
            best = None
            for i in range(3, len(cand) - 3):
                if any(cols[j] is None for j in range(i - 3, i + 4)):
                    continue
                out_c = np.median(np.array(cols[i - 3:i]), 0)          # outer side (towards the cabinet side)
                in_c = np.median(np.array(cols[i + 1:i + 4]), 0)       # inner side
                if np.linalg.norm(in_c - mu_p) > lim or np.linalg.norm(out_c - mu_p) <= lim:
                    continue
                far = [cols[j] for j in range(max(0, i - k_out), i)]
                if len(far) < k_out or any(x is None or np.linalg.norm(x - mu_p) <= lim for x in far):
                    continue
                k = float(np.linalg.norm(in_c - out_c))
                if k >= c["setback_de"] and (best is None or k > best[0]):
                    best = (k, float(cand[i]))
            vis = None if best is None else best[1]
            vis_in = None if vis is None else float((s_e - vis) * sgn)       # > 0: inside the cabinet side
            if etype is None:
                etype = "set_back"
                if vis_in is not None and vis_in >= 0.5 * c["setback_default"] * ph:
                    s_new = vis                          # rule 3: an open end is never flush with the cabinet side
                    info["setback"] = "photo"
                else:
                    s_new = s_e - sgn * c["setback_default"] * ph
                    info["setback"] = "default %.2f x plinth height" % c["setback_default"]
            elif etype == "appliance":
                s_new = s_e
                if c.get("appliance_door_end"):
                    # T9q (ruler-app T-132 A, CTO rule): the plinth ends at the cabinet side where the photo shows it
                    # (the visible plinth end, inside the end found so far); where it does not (a frontal view, the
                    # band dark up to the appliance) it ends under the end door's outer edge, never beyond it
                    s_d = _door_edge_s(parts, pl, side)
                    if vis_in is not None and vis_in > 0.5:
                        s_new = vis
                        info["appliance_end"] = "photo"
                    elif s_d is not None:
                        s_new = s_d if (s_e - s_d) * sgn > 0 else s_e
                        info["appliance_end"] = "door edge"
                    if s_d is not None and (s_new - s_d) * sgn > 0:
                        s_new = s_d                      # never beyond the door's outer edge
                if c.get("side_strip"):
                    ss_ = _side_strip(lab, pl, s_new, s_e, sgn, mu_p, W, H, c)
                    if ss_ is not None:
                        info["side_strip"] = ss_[1]
                        s_new = ss_[0]
                        info["appliance_end"] = "side strip"
            else:
                gap = c["wall_gap"] * ph
                if c.get("wall_recess"):
                    rec = _wall_recess_px(pl, s_e, sgn, _ph(pl, s_e), W, H, c)   # the plinth's own height
                    info["wall_recess_px"] = round(rec, 1)
                    gap += rec
                s_new = s_e - sgn * gap
                info["wall_gap_px"] = round(float(c["wall_gap"] * ph), 1)
            info["setback_px"] = round(float((s_e - s_new) * sgn), 1)
            if (s_new - pl.s[1 - side]) * sgn < 4 * step:
                continue
            pl.s[side] = float(s_new)
            pl.ends[side] = dict(e, end_type=etype, **info)


def _full_col(lab, pl, s, W, H, c):
    """T9q r5: Lab at 9 heights (0.1 .. 0.9) from the plinth's top line to its floor line at s, or None."""
    t, f = pl.top(s), pl.floor(s)
    pts = np.array([t + a * (f - t) for a in np.linspace(0.1, 0.9, 9)])
    if not _inside(pts, W, H, c["border_px"]).all():
        return None
    return _sample_lab(lab, pts[None])[0]


def _side_strip(lab, pl, s_from, s_e, sgn, mu_p, W, H, c):
    """T9q r5 (ruler-app T-138, verified own_075418: the plinth ends at the cabinet's light side, 21 px before the
    dishwasher). Between a plinth's end and an appliance the cabinet's own side can show as a strip down to the floor.
    The plinth is shaded towards it, so the strip can have the plinth's lit colour (within end_de of mu_p) and the
    visible-end search takes it for plinth. From the end found so far (s_from) inward, up to setback_max x plinth
    height from the cabinet side s_e, the strip's inner edge is the edge k (band colours 1-3 px either side) where:
    - the strip: every band sample from k out to s_from (2 px margins) is >= setback_de off the plinth beside k, with
      no 1 px jump >= setback_de along it (one object, its own shading allowed), for at least setback_out x plinth
      height (>= 6 px);
    - full height: at every one of 9 heights of the plinth the strip's median is >= setback_de off the plinth's
      median beside k (a vertical edge down to the floor, not a reflection or an appliance foot);
    - the plinth: setback_out x plinth height inside k (3 px left out next to k: blur or a thin joint line) stays
      within end_de of its median (the colour beside k), and from there inward the band is followed step by step (no 1 px jump >= setback_de) until it is within end_de of mu_p - the
      plinth in shade, not a new object.
    The strongest such step (setback_de at least) wins; the end is where the band's L* crosses halfway between plinth
    and strip next to k. Returns (s, info) or None. Thresholds: setback_de, end_de, setback_out, setback_max."""
    ph = _ph(pl, s_e)
    k_out = max(6, int(round(c["setback_out"] * ph)))
    span = c["setback_max"] * ph - abs(s_e - s_from)
    reach = int(round(span + c["end_guide_reach"] * pl.hm + 0.15 * pl.hm))   # the plinth followed back to mu_p
    if span < k_out + 4:
        return None
    ss = s_from - sgn * np.arange(0.0, reach + 1, 1.0)                      # outside -> inside
    B = [_band_cap(lab, pl, float(x), W, H, c) for x in ss]
    lim, de = c["end_de"], c["setback_de"]
    best = None
    g = 3                                            # px next to the edge left out: blur, a thin joint line
    for j in range(k_out + 3, int(span) + 1):
        i0, i1 = j + 1 + g, j + 1 + g + k_out        # the plinth beside the edge
        if i1 >= len(ss) or any(B[i] is None for i in range(j - 3, i1)):
            continue
        out_c = np.median(np.array(B[j - 3:j]), 0)
        in_c = np.median(np.array(B[i0:i1]), 0)
        k = float(np.linalg.norm(in_c - out_c))
        if k < de or (best is not None and k <= best[0]):
            continue
        strip = B[2:j - 1]
        if len(strip) < k_out or any(x is None or np.linalg.norm(x - in_c) < de for x in strip):
            continue
        if any(np.linalg.norm(strip[i] - strip[i - 1]) >= de for i in range(1, len(strip))):
            continue                                 # one object: no 1 px jump >= setback_de along the strip
        if any(np.linalg.norm(B[i] - in_c) > lim for i in range(i0, i1)):
            continue
        ok = False                                   # followed step by step back to the plinth's colour
        for i in range(i0, len(ss)):
            if B[i] is None or np.linalg.norm(B[i] - B[i - 1]) >= de:
                break
            if np.linalg.norm(B[i] - mu_p) <= lim:
                ok = True
                break
        if not ok:
            continue
        cs = [_full_col(lab, pl, float(x), W, H, c) for x in ss[2:j - 1]]
        ci = [_full_col(lab, pl, float(x), W, H, c) for x in ss[i0:i1]]
        if any(x is None for x in cs + ci):
            continue
        dh = np.linalg.norm(np.median(np.array(cs), 0) - np.median(np.array(ci), 0), axis=1)
        if (dh < de).any():
            continue
        best = (k, j, float(np.median([x[0] for x in strip])), float(in_c[0]), float(dh.min()))
    if best is None:
        return None
    k, j, l_s, l_p, dmin = best
    mid = 0.5 * (l_s + l_p)
    s_end = float(ss[j])
    for i in range(j - 3, j + 4):                    # outside -> inside: the first crossing of the middle level
        a_, b_ = B[i][0], B[i + 1][0]
        if (a_ - mid) * (b_ - mid) <= 0 and a_ != b_:
            s_end = float(ss[i] - sgn * (a_ - mid) / (a_ - b_))
            break
    return s_end, {"step_de": round(k, 1), "min_height_de": round(dmin, 1), "strip_px": round(float(abs(s_from - s_end)), 1)}


def _door_edge_s(parts, pl, side):
    """T9q: s on the plinth's top line of the run's end front's outer side (the outermost of the run's own parts at
    this end), or None."""
    own = set(pl.r.get("parts", []))
    best = None
    for fid, typ, kind, q in parts:
        if fid not in own:
            continue
        a, b = (q[1], q[2]) if side == 1 else (q[0], q[3])
        x = _seg_x(np.asarray(a, float), np.asarray(b, float), pl.T0, pl.T1)
        if x is None:
            continue
        s_ = float(np.dot(x - pl.T0, pl.u))
        if best is None or (s_ > best if side == 1 else s_ < best):
            best = s_
    return best


def _wall_recess_px(pl, s_e, sgn, ph, W, H, c):
    """T9q (ruler-app T-132 A, owner's Formex demo point 2: "the plinth runs into the wall at the right end"): how far
    a recessed plinth's end at a wall lies inside the cabinet side line s_e, seen from the camera (px along the top
    line, >= 0). The cabinet side is in the door plane (depth Z); the plinth stands recess_ratio x its own height
    further back, at the wall (depth Z + r). A point further back moves toward the depth vanishing point, the
    principal point for fronts seen straight on: p' = p + (c - p) * r / (Z + r). The plinth seen in the photo is the
    recessed one, so Z + r = f h / ph and r / (Z + r) = recess_ratio * ph / f, with f from recess_focal_35mm (phone
    main camera) on the photo's diagonal. Only the part of (c - p) pointing into the run counts: with the principal
    point beyond this end (camera level with or past the wall) the end stays at the skirting gap. Capped at
    setback_max x ph."""
    f = c["recess_focal_35mm"] / 43.27 * float(np.hypot(W, H))
    k = c["recess_ratio"] * ph / max(f, 1e-6)
    cpt = np.array([(W - 1) / 2.0, (H - 1) / 2.0])
    inward = float(np.dot(cpt - pl.top(s_e), pl.u)) * (-sgn)     # > 0: the principal point lies inside the run
    return float(min(max(0.0, k * inward), c["setback_max"] * ph))


def _ajar_end(lab, parts, ajar, pl, side, W, H, c):
    """T9j (owner T9i crop 7, own_075348): a door of the run standing ajar hangs in front of the plinth - the plinth
    behind it (and any corner hidden there) is not visible and is never painted over the door. Along each row of the
    band, from inside the run outward, the first place the band takes the open door's colour (the door strip just above
    the plinth inside its quad, dE <= end_de) and keeps it for door_min_steps is the door's edge; a straight line
    through those points (the door's bottom edge seen from the side) is the plinth's end line.
    Returns (s on the top line, (point, direction)) or None."""
    own = [x for x in parts if x[0] in pl.r.get("parts", []) and x[0] in ajar]
    step = c["end_step_px"]
    sgn = -1.0 if side == 0 else 1.0
    for fid, typ, kind, q in own:
        bl, br = (q[3], q[2])
        sa, sb = sorted(float((x - pl.T0) @ pl.u) for x in (bl, br))
        if not (sa - step <= pl.s[side] <= sb + step or (side == 1 and sb >= pl.s[1] - step)
                or (side == 0 and sa <= pl.s[0] + step)):
            continue
        hm = pl.hm
        o1, o2 = c["end_strip"][0] * hm, c["end_strip"][1] * hm
        mid = 0.5 * (sa + sb)
        ds = [_strip_col(lab, pl, float(x), o1, o2, W, H, c) for x in np.linspace(sa + 0.2 * (sb - sa),
                                                                                  sb - 0.2 * (sb - sa), 7)]
        ds = [d for d in ds if d is not None]
        if len(ds) < 3:
            continue
        mu_d = np.median(np.array(ds), 0)
        s_in = (sa if side == 1 else sb) - sgn * 0.25 * (sb - sa)      # start inside the run, before the door
        ss = np.arange(0.0, abs(pl.s[side] - s_in) + 0.5 * (sb - sa), 1.0)
        pts = []
        for fr in np.linspace(0.15, 0.85, 8):
            row = []
            for x in ss:
                s_ = s_in + sgn * x
                t, f = pl.top(s_), pl.floor(s_)
                pt = t + fr * (f - t)
                if not _inside(pt[None], W, H, c["border_px"]).all():
                    row.append(None)
                    continue
                row.append((pt, _sample_lab(lab, pt[None, None])[0, 0]))
            n_in = c["door_min_steps"]
            ref = [r_[1] for r_ in row[:5] if r_ is not None]
            mu_r = np.median(np.array(ref), 0) if c.get("ajar_nearest") and len(ref) >= 3 else None

            def door(col):
                if mu_r is None:
                    return np.linalg.norm(col - mu_d) <= c["end_de"]
                dp = np.linalg.norm(col - mu_r)
                return dp >= c["end_de"] and np.linalg.norm(col - mu_d) < dp
            for i in range(len(row) - n_in):
                if any(r_ is None for r_ in row[i:i + n_in]):
                    continue
                if all(door(r_[1]) for r_ in row[i:i + n_in]):
                    if i > 0 and row[i - 1] is not None and not door(row[i - 1][1]):
                        pts.append(row[i][0])
                    break
        if len(pts) < 5:
            continue
        P = np.array(pts)
        A = np.vstack([P[:, 1], np.ones(len(P))]).T                   # x = a y + b (the door edge, near upright)
        a, b = np.linalg.lstsq(A, P[:, 0], rcond=None)[0]
        res = np.abs(P[:, 0] - (a * P[:, 1] + b))
        if np.median(res) > 2.0:
            continue
        d = np.array([a, 1.0]) / np.hypot(a, 1.0)
        p0 = np.array([a * P[:, 1].mean() + b, P[:, 1].mean()])
        s_new = _s_on_top(pl, p0, d)
        if s_new is None or (s_new - pl.s[1 - side]) * sgn <= 4 * step:
            continue
        if (s_new - pl.s[side]) * sgn > step:                            # the door edge lies beyond the end: no cut
            continue
        return s_new, (p0, d), fid
    return None


def _ajar_door_ends(pls, parts, ajar, lab, W, H, c):
    for pl in pls:
        pl.fixed_end = [None, None]
        for side in (0, 1):
            r = _ajar_end(lab, parts, ajar, pl, side, W, H, c)
            if r is None:
                continue
            s_new, line, fid = r
            pl.ends[side] = dict(pl.ends[side], action="object_in_front", end_type="door_in_front",
                                 door=fid, px=round(float(abs(s_new - pl.s[side])), 1))
            pl.s[side] = float(s_new)
            pl.fixed_end[side] = line


def _line_bay(pls, parts, verts, lab, W, H, c):
    """T9m line bay; T9p r5 (T-113 follow-up, owner point 3, own_075318: "the plinth should continue under the three
    open shelves"): with bay_floor, a plinth whose floor line lies below the floor line found in the photo
    (floor_seam, as the T9o clamp - own_075318 PL1 was 41-52 px deep in the floor's shadow) is judged with that floor
    line here, for the same-line test and the band colours; the floor lines are put back afterwards (the clamp moves
    them for good later). All the T9m tests stay: no map part on the band (an appliance, a door: no bay), plinth colour
    across the gap, within corner_bay_reach."""
    if not c.get("bay_floor"):
        return _line_bay_t9m(pls, parts, verts, lab, W, H, c)
    saved = [(pl, pl.F0.copy(), pl.F1.copy()) for pl in pls]
    moved = set()
    for pl in pls:
        q = _quad_of(pl).astype(float)
        fs = floor_seam(lab, q, c, W, H)
        if not fs["found"]:
            continue
        tl, tr, br, bl = q
        s0, s1 = min(fs["s"][0], 1.0), min(fs["s"][1], 1.0)
        if max((1 - s0) * np.hypot(*(bl - tl)), (1 - s1) * np.hypot(*(br - tr))) <= max(c["floor_min_move"],
                                                                                       0.08 * fs["h_px"]):
            continue
        A, B = tl + s0 * (bl - tl), tr + s1 * (br - tr)
        a0, a1 = pl.s
        if a1 - a0 < 1.0:
            continue
        pl.F0 = A + (0.0 - a0) / (a1 - a0) * (B - A)
        pl.F1 = A + (pl.L - a0) / (a1 - a0) * (B - A)
        moved.add(id(pl))
    try:
        _line_bay_t9m(pls, parts, verts, lab, W, H, c)
    finally:
        for pl, f0, f1 in saved:
            if pl in pls:
                pl.F0, pl.F1 = f0, f1
    for pl in pls:
        for e in pl.ends:
            if e.get("action") == "line_bay" and id(pl) in moved:
                e["bay_floor"] = True


def _line_bay_t9m(pls, parts, verts, lab, W, H, c):
    """T9m (T-097, own_hob_low PL1 / PL2): two plinths on one straight line with an open bay between them (no map
    part on the band there, so neither run covers it and the corner bay rule never meets them - their lines do not
    cross). The band across the gap is the plinth (nearer one of the two plinths' own colours at the gap than the floor
    directly under it, and within end_de of it) on >= corner_bay_share of the samples, within corner_bay_reach x column height: the first plinth
    goes on to the second one's walked end and they meet in one vertical joint there (each keeps its own lines).
    Same-line tests as the merge (join_deg, join_tol); no seam test (the far-fitted floor line drifts off the photo's
    seam across a long gap, as in _bay_to_corner)."""
    step = c["end_step_px"]
    for a in pls:
        for b in pls:
            if a is b or a.corner[1] is not None or b.corner[0] is not None:
                continue
            if np.degrees(np.arccos(np.clip(abs(a.u @ b.u), -1, 1))) > c["join_deg"]:
                continue
            if not (np.isfinite(a.mu_p).all() and np.isfinite(b.mu_p).all()):
                continue
            # a trim by the floor's colour is no end (end rules, rule 4): the gap starts at that end's map side
            a1 = a.s_map[1] if a.ends[1].get("action") == "trimmed" else a.s[1]
            b0 = b.s_map[0] if b.ends[0].get("action") == "trimmed" else b.s[0]
            ea, sb = a.top(a1), b.top(b0)
            gap = float((sb - ea) @ a.u)
            nrm = np.array([-a.u[1], a.u[0]])
            tol = max(c["join_tol_min_px"], c["join_tol_frac"] * a.hm)
            if not (2 * step < gap <= c["corner_bay_reach"] * a.hm) or abs((sb - ea) @ nrm) > tol \
                    or abs((b.floor(b0) - a.floor(a1)) @ nrm) > 2 * tol:
                continue
            if nrm @ (a.floor(a1) - a.top(a1)) < 0:
                nrm = -nrm                           # towards the floor
            span_a = min(c["end_local_len"] * a.hm, 0.5 * (a1 - a.s[0]))
            span_b = min(c["end_local_len"] * b.hm, 0.5 * (b.s[1] - b0))
            ra = [x for x in (_band_colour(lab, a, float(a1 - k), W, H, c)
                              for k in np.arange(step, span_a + step / 2, step)) if x is not None]
            rb = [x for x in (_band_colour(lab, b, float(b0 + k), W, H, c)
                              for k in np.arange(step, span_b + step / 2, step)) if x is not None]
            if len(ra) < 3 or len(rb) < 3:
                continue
            refs = (np.median(np.array(ra), 0), np.median(np.array(rb), 0))
            s_b = float((sb - a.T0) @ a.u)
            ss = np.arange(a1 + step, s_b - step / 2, step)
            if len(ss) < 3:
                continue
            good, n_, ok = 0, 0, True
            for x in ss:
                st = _stopper(parts, a, float(x), True)
                if st is not None:
                    ok = False                       # a map part stands on the band: not an open bay
                    break
                col = _band_colour(lab, a, float(x), W, H, c)
                f = a.floor(float(x))
                pts = np.array([f + k * nrm for k in c["end_local_floor_px"]])
                if col is None or not _inside(pts, W, H, c["border_px"]).all():
                    ok = False
                    break
                fl = np.median(_sample_lab(lab, pts[None])[0], 0)
                n_ += 1
                dp = min(np.linalg.norm(col - r) for r in refs)
                good += dp <= c["end_de"] and dp < np.linalg.norm(col - fl)
            if not ok or good < c["corner_bay_share"] * n_:
                continue
            # the joint: a dark seam across the band between the second plinth's walked end and its map end (+-
            # end_local_len / 3 x column height; the boards' joint, as end_seam: >= end_de darker than both sides
            # 4-12 px away, the deepest), else that end
            w = c["end_local_len"] / 3 * b.hm
            lo, hi = min(b0, b.s_map[0]) - w, max(b0, b.s_map[0]) + w     # its walk may have passed a thin joint
            xs = np.arange(lo - 12, hi + 12.5, 1.0)          # +- 12 px for the seam test's sides
            Ls = [_band_colour(lab, b, float(x), W, H, c) for x in xs]
            seam_x, best = None, 0.0
            for i in range(12, len(xs) - 12):
                if any(Ls[j] is None for j in range(i - 12, i + 13)):
                    continue
                li = float(Ls[i][0])
                k = min(max(float(Ls[j][0]) for j in range(i - 12, i - 3)),
                        max(float(Ls[j][0]) for j in range(i + 4, i + 13))) - li
                if k >= c["end_de"] and k > best:
                    seam_x, best = float(xs[i]), k
            if seam_x is not None:
                b0, sb = seam_x, b.top(seam_x)
            p, d, snapped = _vertical_line(verts, sb, b, b0, 0.0 if seam_x is not None
                                           else c["snap_photo"] * _ph(b, b0), c)
            s_a = _s_on_top(a, p, d)
            s_b2 = _s_on_top(b, p, d)
            if s_a is None or s_b2 is None:
                continue
            joint = (p, d, p.copy())
            info = {"action": "line_bay", "px": round(gap, 1), "share": round(good / n_, 2),
                    "joint": "seam" if seam_x is not None else ("cabinet line" if snapped else "end")}
            a.s[1], b.s[0] = float(s_a), float(s_b2)
            a.corner[1], b.corner[0] = joint, joint
            a.ends[1], b.ends[0] = dict(info, to="next"), dict(info, to="previous")


def _panel_corner(pls, parts, lab, W, H, c):
    """T9n (T-104, D-266, owner on own_hob_low W1: "it should reach the corner"): an end whose photo walk went on under
    a side panel of the map (kind "panel") that stands on the run's line - both bottom corners within join_tol of the
    plinth's top line, its bottom edge within join_deg of it, its inner side at the run's own end - runs on to the
    panel's outer side: under an end panel the plinth reaches the corner. Not when, between the walked end and that
    side, the band shows floor (the run's colours, more than end_gap_steps steps in a row), is nearer the floor's
    colour than the plinth's on more than 1 - corner_bay_share of the steps (shade towards the corner may darken it,
    as on own_hob_low), or another map part stands on the band; the photo frame ends it at the last step inside. The end rules after it still place the end there."""
    step = c["end_step_px"]
    for pl in pls:
        if not (np.isfinite(pl.mu_p).all() and np.isfinite(pl.mu_f).all()):
            continue
        nrm = np.array([-pl.u[1], pl.u[0]])
        tol = max(c["join_tol_min_px"], c["join_tol_frac"] * pl.hm)
        contrast = float(np.linalg.norm(pl.mu_p - pl.mu_f))
        lim_f = max(c["end_de"], 0.5 * contrast)
        own = set(pl.r.get("parts", []))
        for side in (0, 1):
            e = pl.ends[side]
            if e.get("action") != "extended":
                continue
            sgn = -1.0 if side == 0 else 1.0
            s_w, s_m = pl.s[side], pl.s_map[side]
            best = None
            for fid, typ, kind, q in parts:
                if kind != "panel" or fid in own or typ == "plinth":
                    continue
                bl, br = q[3], q[2]
                if any(abs(float((p - pl.T0) @ nrm)) > tol for p in (bl, br)):
                    continue
                ang = np.degrees(np.arccos(np.clip(abs((br - bl) @ pl.u) / max(np.hypot(*(br - bl)), 1e-9), -1, 1)))
                if ang > c["join_deg"]:
                    continue
                sa, sb = float((bl - pl.T0) @ pl.u), float((br - pl.T0) @ pl.u)
                s_in, s_out = (sa, sb) if (sb - sa) * sgn > 0 else (sb, sa)
                if abs(s_in - s_m) > tol or (s_w - s_in) * sgn <= 0 or (s_out - s_w) * sgn <= 2 * step:
                    continue
                best = (fid, s_out)
            if best is None:
                continue
            fid, s_out = best
            last, n_floor, ok, near = s_w, 0, True, []
            for x in np.arange(s_w + sgn * step, s_out + sgn * 1e-6, sgn * step):
                x = float(x)
                st = _stopper(parts, pl, x, True)
                if st is not None:
                    ok = False
                    break
                col = _band_colour(lab, pl, x, W, H, c)
                if col is None:
                    break                                # the photo frame: up to the last step inside
                dp, df = np.linalg.norm(col - pl.mu_p), np.linalg.norm(col - pl.mu_f)
                near.append(dp < df)
                if df < dp and df <= lim_f:
                    n_floor += 1
                    if n_floor > c["end_gap_steps"]:
                        ok = False
                        break
                    continue
                n_floor = 0
                last = x
            if not ok or (near and float(np.mean(near)) < c["corner_bay_share"]):
                continue                                 # the band there is not the plinth's (nearer the floor)
            if abs(s_out - last) <= step:
                last = s_out
            if (last - s_w) * sgn <= step:
                continue
            pl.ends[side] = dict(e, panel_corner=fid, px=round(float(e.get("px", 0.0) + abs(last - s_w)), 1))
            pl.s[side] = float(last)


def _part_bottom_at(q, x):
    """y of a part's bottom edge (q[3]-q[2]) at image column x, or None outside its span."""
    a, b = q[3], q[2]
    lo, hi = min(a[0], b[0]), max(a[0], b[0])
    if not lo - 1e-6 <= x <= hi + 1e-6 or abs(b[0] - a[0]) < 1e-9:
        return None
    return float(_y_at(a, b, x))


def _top_below_parts(pls, parts, c):
    """T9n (T-104, D-266, owner on own_hob_low W1: "its upper line is creeping into the panel-door"): the plinth's top
    line never rises above the bottom line of a front or panel of the map that stands on it (bottom edge along the
    top line within join_deg, both bottom corners within join_tol of it; appliances excluded: a built-in
    dishwasher's door may reach into the band). Checked at each end (its column and up to 4 px inside): an end
    point more than top_below_tol px inside such a part moves down along its end line onto that part's bottom line.
    Only the ends move - a kink between two parts' bottom lines (own_075318 S0) is the map's, not the plinth's, and
    tilting the whole line for it put the other end off the photo's edge. Never up; the floor line is not moved."""
    tol = c["top_below_tol"]
    for pl in pls:
        own_ph = max(_ph(pl, pl.s[0]), _ph(pl, pl.s[1]), 1.0)
        a, b = pl.top(pl.s[0]), pl.top(pl.s[1])
        if abs(b[0] - a[0]) < 1.0:
            continue
        # only the parts standing on this plinth: bottom edge along its top line (join_deg) with both bottom corners
        # within join_tol of it - a part on another wall or a neighbour's slanted side never pushes the line down
        nrm = np.array([-pl.u[1], pl.u[0]])
        lt = max(c["join_tol_min_px"], c["join_tol_frac"] * pl.hm)
        on = []
        for fid, typ, kind, q in parts:
            if typ in ("plinth", "appliance"):
                continue
            e = q[2] - q[3]
            ang = np.degrees(np.arccos(np.clip(abs(e @ pl.u) / max(np.hypot(*e), 1e-9), -1, 1)))
            if ang <= c["join_deg"] and all(abs(float((p - pl.T0) @ nrm)) <= lt for p in (q[2], q[3])):
                on.append((fid, typ, kind, q))
        sx = 1.0 if b[0] > a[0] else -1.0

        def need_at(x):
            t = (x - a[0]) / (b[0] - a[0])
            ty = float(a[1] + t * (b[1] - a[1]))
            need = 0.0
            for fid, typ, kind, q in on:
                yb = _part_bottom_at(q, x)
                if yb is None or not (ty - 0.5 * own_ph <= yb <= ty + 0.5 * own_ph):
                    continue
                if float(np.mean(q[:, 1])) >= yb - 1e-6:               # the part must stand above its bottom
                    continue
                need = max(need, yb - ty)
            return need
        # at each end (its own column and up to 4 px inside): how far the top point lies inside a part above it
        best = tuple(max(need_at(float(p[0] + k * sg)) for k in (0.0, 1.0, 2.0, 4.0))
                     for p, sg in ((a, sx), (b, -sx)))
        best = tuple(y if y > tol else 0.0 for y in best)
        if best == (0.0, 0.0):
            continue
        el = getattr(pl, "end_line", None) or [None, None]
        pts = []
        for side, (p, dy) in enumerate(((a, best[0]), (b, best[1]))):
            d = np.asarray(el[side][1], float) if el[side] is not None else np.array([0.0, 1.0])
            d = d / max(np.hypot(*d), 1e-9)
            if d[1] < 0:
                d = -d
            pts.append(p + (dy / max(d[1], 0.2)) * d)
        pl.retop(pts[0], pts[1])
        pl.top_down = [round(float(best[0]), 1), round(float(best[1]), 1)]


def finish_t9e(spec, accepted, lab, W, H, c):
    """Ends (photo), merges across built-in appliances, corners. accepted: list of (search report, hm)."""
    Q = _quads(spec)
    parts = [(f["id"], f.get("type", "front"), f.get("kind"), np.asarray(Q[f["id"]], float))
             for f in spec["fronts"] if f["id"] in Q]
    pls = [_Pl(r, hm) for r, hm in accepted]
    for pl in pls:
        for side in (0, 1):
            pl.s[side], pl.ends[side] = _walk(lab, parts, pl, side, W, H, c)
            pl.s_line[side] = pl.ends[side].pop("_s_line", pl.s[side])     # T9m: the T9l end, for the merge line
            if c["vertical_ends"]:
                ft = _front_trim(lab, pl, side, W, H, c)
                if ft is not None:
                    pl.s[side], pl.ends[side] = ft
                vt = _void_trim(lab, pl, side, W, H, c) if c.get("void_dl") else None
                if vt is not None:
                    pl.s[side], pl.ends[side] = vt
                ot = _open_trim(lab, pl, side, W, H, c) if pl.corner[side] is None else None
                if ot is not None:
                    pl.s[side], pl.ends[side] = ot
    # merge colinear neighbours that now touch or overlap (one plinth under a run broken by a built-in appliance)
    merged = True
    while merged:
        merged = False
        for a in pls:
            for b in pls:
                if a is b:
                    continue
                ang = np.degrees(np.arccos(np.clip(abs(a.u @ b.u), -1, 1)))
                if ang > c["join_deg"]:
                    continue
                ea, sb = a.top(a.s[1]), b.top(b.s[0])
                gap = (sb - ea) @ a.u
                nrm = np.array([-a.u[1], a.u[0]])
                tol = max(c["join_tol_min_px"], c["join_tol_frac"] * a.hm)
                fa, fb = a.floor(a.s[1]), b.floor(b.s[0])
                ahead = (sb - a.top(a.s[0])) @ a.u > 0 and (b.top(b.s[1]) - ea) @ a.u > 0
                bridge = ahead and gap > c["end_step_px"] * 2 and abs((sb - ea) @ nrm) <= tol \
                    and abs((fb - fa) @ nrm) <= 2 * tol and _plinth_under_appliance(lab, parts, a, gap, W, H, c)
                if ahead and (gap <= c["end_step_px"] * 2 or bridge) and abs((sb - ea) @ nrm) <= tol \
                        and abs((fb - fa) @ nrm) <= 2 * tol:
                    la, lb = a.s_line, b.s_line                  # T9m: the walk the run's colours support
                    pts_t = np.array([a.top(la[0]), a.top(la[1]), b.top(lb[0]), b.top(lb[1])])
                    pts_f = np.array([a.floor(la[0]), a.floor(la[1]), b.floor(lb[0]), b.floor(lb[1])])
                    r = dict(a.r)
                    r["parts"] = a.r["parts"] + b.r["parts"]
                    r["top"] = [pts_t[0].tolist(), pts_t[3].tolist()]
                    r["floor"] = [pts_f[0].tolist(), pts_f[3].tolist()]
                    m = _Pl(r, (a.hm + b.hm) / 2)
                    m.ends = [a.ends[0], b.ends[1]]
                    if la != a.s or lb != b.s:                  # T9m: the line as T9l; the ends where the walks went
                        m.s = [float((a.top(a.s[0]) - m.T0) @ m.u), float((b.top(b.s[1]) - m.T0) @ m.u)]
                    m.merged = getattr(a, "merged", [a.r.get("id_run", "")]) + [b.r.get("id_run", "")]
                    pls = [x for x in pls if x is not a and x is not b] + [m]
                    merged = True
                    break
            if merged:
                break
    if c.get("panel_corner"):
        _panel_corner(pls, parts, lab, W, H, c)
    if c["vertical_ends"]:
        verts = _verticals(spec, Q, c)
        if c.get("line_bay"):
            _line_bay(pls, parts, verts, lab, W, H, c)
        if c.get("ajar_door_ends"):
            _ajar_door_ends(pls, parts, {f["id"] for f in spec["fronts"] if f.get("state") == "ajar"}, lab, W, H, c)
        _corners_t9f(pls, verts, c, parts, lab, W, H)
        _crossing_trim(pls, c)
        if c.get("end_rules"):
            _end_rules(pls, parts, verts, lab, W, H, c)
        _vertical_ends(pls, verts, c)
        if c.get("corner_top"):
            _corner_top(pls, lab, W, H, c)
        if c.get("end_colour_trim"):
            _end_colour_trim(pls, lab, W, H, c)
        if c.get("corner_bay"):
            _bay_split(pls, verts, lab, W, H, c)
        if c.get("top_below_parts"):
            _top_below_parts(pls, parts, c)
        return pls
    # corners (owner point 5): two plinths at an angle whose ends lie near the crossing of their floor lines meet there
    for i, a in enumerate(pls):
        for b in pls[i + 1:]:
            ang = np.degrees(np.arccos(np.clip(abs(a.u @ b.u), -1, 1)))
            if ang <= c["join_deg"]:
                continue
            xb = _seg_x(a.F0, a.F1, b.F0, b.F1)
            xt = _seg_x(a.T0, a.T1, b.T0, b.T1)
            if xb is None or xt is None:
                continue
            sa, sb_ = float((xt - a.T0) @ a.u), float((xt - b.T0) @ b.u)
            # the end nearest the crossing, by the walked end OR the map end: a walk can run far along the other
            # plinth's band (same colour), which must not flip the end that meets the corner (T9g, hp08 t7)
            ia, ib = _near_end(a, sa), _near_end(b, sb_)
            ra = c["corner_reach"] * a.hm
            rb = c["corner_reach"] * b.hm
            # the corner must lie outside (or just inside) both plinths' ends, within reach of each
            out_a = (sa - a.s[ia]) * (1 if ia == 1 else -1)
            out_b = (sb_ - b.s[ib]) * (1 if ib == 1 else -1)
            seam = xb - xt
            hmean = (np.linalg.norm(a.floor(sa) - a.top(sa)) + np.linalg.norm(b.floor(sb_) - b.top(sb_))) / 2
            upright = np.degrees(np.arctan2(abs(seam[0]), abs(seam[1]))) <= c["corner_max_lean_deg"]
            sized = 0.4 * hmean <= np.linalg.norm(seam) <= 2.5 * hmean
            if upright and sized and -c["corner_in_share"] * ra <= out_a <= ra \
                    and -c["corner_in_share"] * rb <= out_b <= rb:
                a.s[ia], b.s[ib] = sa, sb_
                a.corner[ia] = b.corner[ib] = (xt, xb)
                a.ends[ia] = dict(a.ends[ia], action="corner")
                b.ends[ib] = dict(b.ends[ib], action="corner")
    return pls


def _convex(lines, sides):
    from engine.harness import quads
    try:
        q = quads({"lines": lines, "fronts": [{"id": "x", "sides": sides}]})["x"]
    except Exception:
        return False
    def cross(u_, v_):
        return float(u_[0] * v_[1] - u_[1] * v_[0])
    cr = [cross(q[(i + 1) % 4] - q[i], q[(i + 2) % 4] - q[(i + 1) % 4]) for i in range(4)]
    return all(x > 0 for x in cr) or all(x < 0 for x in cr)


def _line_through(a, b, ext=1.0):
    d = b - a
    if np.hypot(*d) < 4:
        n = d / max(np.hypot(*d), 1e-9)
        b = a + 6 * n
        d = b - a
    return [(a - ext * d).round(2).tolist(), (b + ext * d).round(2).tolist()]


def _top_score(Lw, occ, p, q, c, w=3.0):
    """The door-bottom edge's response along the line p-q (best of +-3 px at each end), as search_floor's top_resp;
    samples outside the photo (border_px) give none, and a line less than min_visible_share inside scores 0."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    R, offs, ts = seam_response(Lw, p, q, 5.0, occ)
    H, W = Lw.shape[:2]
    bd = c["border_px"]
    nrm = np.array([-(q - p)[1], (q - p)[0]]) / max(np.hypot(*(q - p)), 1e-9)
    P = p[None, None] + ts[:, None, None] * (q - p)[None, None] + offs[None, :, None] * nrm[None, None]
    out = (P[..., 0] < bd) | (P[..., 0] > W - 1 - bd) | (P[..., 1] < bd) | (P[..., 1] > H - 1 - bd)
    if (~out[:, len(offs) // 2]).mean() < c["min_visible_share"]:
        return 0.0
    R = R.copy()
    R[out] = np.nan
    g = np.arange(-3.0, 3.0 + 1e-9, 1.0)
    g0, g1 = np.meshgrid(g, g, indexing="ij")
    sc = _path_scores(R, offs, g0.ravel(), g1.ravel(), ts)
    return float(np.nanmax(sc)) if np.isfinite(sc).any() else 0.0


def _on_line(a, b, x):
    """The point of the line a-b at photo column x (plinth tops are far from vertical: max_tilt_deg)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if abs(b[0] - a[0]) < 1e-6:
        return None
    return np.array([x, a[1] + (x - a[0]) * (b[1] - a[1]) / (b[0] - a[0])])


def _wall_line(accepted, Lw, occ, W, H, c, lab):
    """T9k (owner T9j crop 10, sh08 old): the map's bottom lines of one straight wall can be broken pieces, so a run
    sits on a line that is off (its plinth then runs across the floor). Each run is checked against its accepted
    neighbours on the same wall (top lines within wall_line_deg, ends within wall_line_reach x column height): the
    neighbour's top line, carried over this run's stretch, replaces this run's when the photo's door-bottom edge
    follows it better there (>= wall_line_gain x this run's own line and >= line_guard). The floor is then searched
    again under the new top. A run whose own line is the better one keeps it (a bent photo keeps its pieces)."""
    out = []
    tops = [(np.asarray(r["top"][0], float), np.asarray(r["top"][1], float)) for _, r in accepted]
    own = [_top_score(Lw, occ, p, q, c) for p, q in tops]
    for i, (run, r) in enumerate(accepted):
        p, q = tops[i]
        u = (q - p) / max(np.hypot(*(q - p)), 1e-9)
        best = None
        for j, (p2, q2) in enumerate(tops):
            if j == i:
                continue
            u2 = (q2 - p2) / max(np.hypot(*(q2 - p2)), 1e-9)
            ang = np.degrees(np.arccos(np.clip(abs(u @ u2), -1, 1)))
            reach = c["wall_line_reach"] * max(r.get("hm", 0.0), accepted[j][1].get("hm", 0.0))
            gap = min(np.hypot(*(a - b)) for a in (p, q) for b in (p2, q2))
            if ang > c["wall_line_deg"] or gap > reach:
                continue
            a, b = _on_line(p2, q2, p[0]), _on_line(p2, q2, q[0])
            if a is None or b is None:
                continue
            if max(abs(a[1] - p[1]), abs(b[1] - q[1])) < 2.0:
                continue                                 # already the same line
            sc = _top_score(Lw, occ, a, b, c)
            if sc >= c["line_guard"] and sc >= c["wall_line_gain"] * max(own[i], 1e-6) \
                    and (best is None or sc > best[0]):
                best = (sc, a, b, accepted[j][1].get("parts"))
        if best is None:
            out.append((run, r))
            continue
        r2 = search_floor(run, Lw, occ, W, H, c, lab, (best[1], best[2]))
        if not r2["accepted"]:
            r["wall_line"] = "kept: no floor line under the neighbour's top"
            out.append((run, r))
            continue
        r2["wall_line"] = {"from": best[3], "top_resp_own": round(own[i], 2), "top_resp_wall": round(best[0], 2),
                           "old_top": r["top"]}
        out.append((run, r2))
    return out


# ---------------------------------------------------------------- T9p r4 (T-113 point 1): top meets the fronts
def _bay_run(new, out, pls, pids):
    """T9p r7 (T-113 follow-up, owner's eye, own_075318 PL1 lit 92 vs 70 beside PL2): a plinth carried across an open
    bay by T9m's line_bay (its end "to next", the joint shared with the next plinth's start) takes the run id of the
    plinth it continues; chains follow to the last plinth. Reports out[i]["run"] where it changed."""
    fr = {f["id"]: f for f in new["fronts"]}
    nxt = {}
    for i, a in enumerate(pls):
        if a.ends[1].get("action") != "line_bay" or a.ends[1].get("to") != "next" or a.corner[1] is None:
            continue
        for j, b in enumerate(pls):
            if j != i and b.ends[0].get("action") == "line_bay" and b.corner[0] is a.corner[1]:
                nxt[pids[i]] = pids[j]
                break
    for pid in pids:
        seen, tgt = {pid}, pid
        while tgt in nxt and nxt[tgt] not in seen:
            tgt = nxt[tgt]
            seen.add(tgt)
        if tgt != pid and pid in fr and tgt in fr:
            fr[pid]["run"] = fr[tgt]["run"]
    for o in out:
        if o["id"] in fr and fr[o["id"]].get("run") is not None:
            o["run"] = fr[o["id"]]["run"]


def _top_snap(new, out, c, next_id):
    """T9p r4: each plinth's top line moves onto the bottom line of the map fronts standing on it (type front, not a
    plinth / appliance; bottom edge within join_deg of the top line, both bottom corners within max(join_tol_min_px,
    top_snap_near x plinth height) of it, above it, over the plinth's span). Fronts in a row whose bottoms are one line
    (the same map line, or both corners within top_below_tol + 1 px of the group's line) form one group; with several
    groups the plinth is split at the side line of the first front of each next group (one bottom line, the original
    ends kept). Each piece's top = its group's line. Nothing changes when a piece's end moves more than top_snap_max x
    the plinth height or a piece is shorter than top_snap_min_len. Reports out[i]["top_snap"]; new pieces are appended
    to out with "split_from"."""
    if not c.get("top_snap"):
        return
    from engine.harness import quads
    Q = quads(new)
    fr = {f["id"]: f for f in new["fronts"]}
    parts = [f["id"] for f in new["fronts"] if f.get("type", "front") == "front" and f.get("kind") != "plinth"
             and f["id"] in Q]
    for o in list(out):
        pid = o["id"]
        if pid not in Q:
            continue
        q = np.asarray(Q[pid], float)
        tl, tr, br, bl = q
        ph = 0.5 * (np.hypot(*(bl - tl)) + np.hypot(*(br - tr)))
        L = float(np.hypot(*(tr - tl)))
        if L < 1.0:
            continue
        u = (tr - tl) / L
        nrm = np.array([-u[1], u[0]])
        if nrm[1] < 0:
            nrm = -nrm                                   # pointing down (into the plinth)
        lt = max(c["join_tol_min_px"], c["top_snap_near"] * ph)
        on = []
        for fid in parts:
            pq = np.asarray(Q[fid], float)
            a, b = pq[3], pq[2]
            e = b - a
            if np.hypot(*e) < 1.0:
                continue
            ang = np.degrees(np.arccos(np.clip(abs(e @ u) / np.hypot(*e), -1, 1)))
            if ang > c["join_deg"] or any(abs(float((p - tl) @ nrm)) > lt for p in (a, b)):
                continue
            if float((np.mean(pq, 0) - tl) @ nrm) >= 0:  # the part must stand above the line
                continue
            s0, s1 = sorted((float((a - tl) @ u), float((b - tl) @ u)))
            if min(s1, L) - max(s0, 0.0) < 0.5 * (s1 - s0):
                continue
            on.append((s0, s1, fid, a, b))
        if not on:
            continue
        on.sort()
        groups = []
        for s0, s1, fid, a, b in on:
            if groups:
                g = groups[-1]
                ga, gb = g["line"]
                same = fr[fid]["sides"][2] == g["name"]
                if not same:
                    d = max(abs(_y_at(ga, gb, p[0]) - p[1]) for p in (a, b)) if abs(gb[0] - ga[0]) > 1e-6 else 1e9
                    same = d <= c["top_below_tol"] + 1.0
                if same:
                    g["ids"].append(fid)
                    g["s1"] = max(g["s1"], s1)
                    continue
            nm = fr[fid]["sides"][2]
            groups.append({"ids": [fid], "s0": s0, "s1": s1, "name": nm,
                           "line": tuple(np.asarray(new["lines"][nm], float)), "first": fid})
        # the pieces: boundaries at the side line of each next group's first front
        tname = fr[pid]["sides"][0]
        cuts = []
        for g in groups[1:]:
            fq = np.asarray(Q[g["first"]], float)
            cuts.append((fq[0], fq[3]))                  # its left side (TL -> BL) in photo order
        sides_lr = [fr[pid]["sides"][3], fr[pid]["sides"][1]]
        if tl[0] > tr[0]:
            continue                                     # plinths are stored left -> right; skip anything else
        # end points of each piece on the current top line
        xs = [tl[0]] + [float(_seg_cross(tl, tr, ca, cb)[0][0]) for ca, cb in cuts] + [tr[0]]
        if any(xs[i + 1] - xs[i] < c["top_snap_min_len"] for i in range(len(xs) - 1)):
            o["top_snap"] = {"skipped": "piece shorter than top_snap_min_len"}
            continue
        moves = []
        for i, g in enumerate(groups):
            ga, gb = g["line"]
            for x in (xs[i], xs[i + 1]):
                moves.append(abs(_y_at(ga, gb, x) - _y_at(tl, tr, x)))
        if max(moves) > c["top_snap_max"] * ph:
            o["top_snap"] = {"skipped": f"move {max(moves):.1f} px > top_snap_max x height"}
            continue
        if max(moves) <= 0.5:
            continue
        # write: piece 0 keeps pid, the others get new ids; joints are copies of the fronts' side lines
        bname = fr[pid]["sides"][2]
        right0 = sides_lr[1]
        prev_joint = None
        ids = []
        for i, g in enumerate(groups):
            ga, gb = g["line"]
            if i == 0:
                pc, tn = pid, tname
            else:
                pc = next_id()
                tn = pc + "_t"
            new["lines"][tn] = _line_through(np.asarray(ga), np.asarray(gb), 0.25)
            if i + 1 < len(groups):
                jn = f"{pc}_j"
                ca, cb = cuts[i]
                new["lines"][jn] = _line_through(np.asarray(ca), np.asarray(cb), 0.5)
                rside = jn
            else:
                rside = right0
            lside = sides_lr[0] if i == 0 else prev_joint
            sides = [tn, rside, bname, lside]
            if i == 0:
                fr[pid]["sides"] = sides
            else:
                f0 = fr[pid]
                nf = {k: v for k, v in f0.items() if k not in ("id", "sides")}
                nf.update(id=pc, sides=sides, split_from=pid)        # "run" stays the parent's: one plinth, one light
                new["fronts"].append(nf)
                fr[pc] = nf
                out.append({"id": pc, "parts": list(g["ids"]), "ends": [], "corner": [False, False],
                            "split_from": pid})
            prev_joint = rside
            ids.append(pc)
        o["top_snap"] = {"pieces": ids, "fronts": [g["ids"] for g in groups],
                         "max_move_px": round(float(max(moves)), 1)}


# ---------------------------------------------------------------- T9p r2 (T-113 point 9): corner joint under a part
def _seg_cross(a, b, c_, d):
    """Intersection of the lines a-b and c_-d, with its share t along a-b (None, None for parallel lines)."""
    r, s_ = b - a, d - c_
    den = float(r[0] * s_[1] - r[1] * s_[0])
    if abs(den) < 1e-9:
        return None, None
    t = float(((c_ - a)[0] * s_[1] - (c_ - a)[1] * s_[0]) / den)
    return a + t * r, t


def _corner_part_clip(new, out, c):
    """T9p r2: for each corner joint line shared by two plinths, the map part (type front, not a plinth) that overlaps
    either plinth's quad most (>= half of (0.25 x plinth height)^2 px), with its bottom edge crossing that plinth's top
    line at an angle (> join_deg; a bottom along the top line is top_below_parts' case) within corner_clip_reach x
    the plinth height of the joint and above the plinth: the joint line moves to run from that crossing down to the
    plinths' bottom corner (unchanged). Kept only when both quads stay convex and the joint leans <=
    corner_max_lean_deg. Reports out[i]["corner_clip"]."""
    if not c.get("corner_part_clip"):
        return
    from engine.harness import quads
    Q = quads(new)
    pids = {o["id"] for o in out if o["id"] in Q}
    fr = {f["id"]: f for f in new["fronts"]}
    owners = {}
    for pid in pids:
        sd = fr[pid]["sides"]
        for k in (1, 3):
            owners.setdefault(sd[k], []).append((pid, k))
    parts = [f["id"] for f in new["fronts"] if f.get("type", "front") == "front" and f.get("kind") != "plinth"
             and f["id"] in Q]
    rep_by = {o["id"]: o for o in out}
    for name, own in owners.items():
        if len(own) != 2:
            continue
        best = None
        for pid, k in own:
            q = np.asarray(Q[pid], float)
            tl, tr, br, bl = q
            ph = 0.5 * (np.hypot(*(bl - tl)) + np.hypot(*(br - tr)))
            top_a, top_b = tl, tr
            jt = tl if k == 3 else tr                   # the plinth's top point on the joint
            u = (tr - tl) / max(np.hypot(*(tr - tl)), 1e-9)
            for fid in parts:
                pq = np.asarray(Q[fid], float)
                area, _ = cv2.intersectConvexConvex(pq.astype(np.float32), q.astype(np.float32))
                if area < 0.5 * (0.25 * ph) ** 2:
                    continue
                e = pq[2] - pq[3]
                ang = np.degrees(np.arccos(np.clip(abs(e @ u) / max(np.hypot(*e), 1e-9), -1, 1)))
                if ang <= c["join_deg"]:
                    continue
                J, t = _seg_cross(top_a, top_b, pq[3], pq[2])
                if J is None or not 0.0 <= t <= 1.0:
                    continue
                d = float(np.hypot(*(J - jt)))
                if d > c["corner_clip_reach"] * ph or float(np.mean(pq[:, 1])) >= J[1]:
                    continue
                if best is None or area > best[0]:
                    best = (float(area), pid, k, fid, J, d)
        if best is None:
            continue
        area, pid, k, fid, J, d = best
        q = np.asarray(Q[pid], float)
        Cb = q[3] if k == 3 else q[2]                  # the bottom corner on the joint (stays)
        v = J - Cb
        lean = float(np.degrees(np.arctan2(abs(v[0]), abs(v[1]) + 1e-9)))
        if lean > c["corner_max_lean_deg"]:
            continue
        old = new["lines"][name]
        new["lines"][name] = _line_through(Cb, J, 0.5)
        if not all(_convex(new["lines"], fr[p]["sides"]) for p, _ in own):
            new["lines"][name] = old
            continue
        for p, _ in own:
            rep_by[p]["corner_clip"] = {"part": fid, "overlap_px": round(area, 1), "joint_top": J.round(1).tolist(),
                                        "moved_px": round(d, 1), "lean_deg": round(lean, 1)}


# ---------------------------------------------------------------- T9o (T-113 c): never below the floor line
def floor_seam(lab, quad, c, W, H):
    """The floor line found in the photo under one plinth quad [TL, TR, BR, BL]: per sample column, the plinth colour
    (the band's 10-40 %) and the floor colour (just under the quad's bottom, 0.5 x its height) are compared; the column's
    seam is the highest point from which >= floor_share of the band down to the bottom is nearer the floor colour.
    A line through the column seams (least squares, inliers) is the floor line when >= floor_support of the valid
    columns agree. Returns {"found": bool, "s": (s_left, s_right) as share of the height top->bottom, ...}."""
    q = np.asarray(quad, float)
    tl, tr, br, bl = q
    hgt = 0.5 * (np.hypot(*(bl - tl)) + np.hypot(*(br - tr)))
    out = {"found": False, "h_px": round(float(hgt), 1)}
    if hgt < 6:
        out["reason"] = "plinth too thin"
        return out
    n = int(c["floor_cols"])
    ts = np.linspace(0.05, 0.95, n)
    ss = np.linspace(0.0, 1.5, int(max(30, 1.5 * hgt)) + 1)
    top = tl[None] + ts[:, None] * (tr - tl)[None]
    bot = bl[None] + ts[:, None] * (br - bl)[None]
    P = top[:, None] + ss[None, :, None] * (bot - top)[:, None]
    ok = _inside(P, W, H, 1)
    prof = _sample_lab(lab, P.astype(np.float32))
    cols = []
    for i in range(n):
        if ok[i].mean() < 0.99:
            continue
        pc = np.median(prof[i][(ss >= 0.1) & (ss <= 0.4)], 0)
        fc = np.median(prof[i][(ss >= 1.02) & (ss <= 1.5)], 0)
        if float(np.linalg.norm(pc - fc)) < c["floor_de"]:
            continue
        band = prof[i][ss <= 1.0]
        fl = np.linalg.norm(band - fc, axis=1) < np.linalg.norm(band - pc, axis=1)
        sb = ss[ss <= 1.0]
        k0 = int(np.searchsorted(sb, c["floor_min_h"]))
        seam = None
        for k in range(k0, len(sb)):
            if fl[k] and fl[k:].mean() >= c["floor_share"]:
                seam = float(sb[k])
                break
        if seam is not None and seam < 1.0:
            # the seam must be a real edge, sharper than the one at the current bottom (a plinth lit unevenly, lighter
            # towards the floor, has no edge there: own_hob_low PL2 would be cut in half)
            dl = max(2.0, 0.04 * hgt) / hgt
            def step(sv):
                a_ = np.median(prof[i][(ss >= sv - 2 * dl) & (ss < sv - 0.5 * dl)], 0)
                b_ = np.median(prof[i][(ss > sv + 0.5 * dl) & (ss <= sv + 2 * dl)], 0)
                return float(np.linalg.norm(a_ - b_))
            if step(seam) < max(c["floor_de"], c["floor_edge"] * step(1.0)):
                seam = 1.0
        cols.append((float(ts[i]), 1.0 if seam is None else seam))
    out["cols"] = len(cols)
    if len(cols) < c["floor_min_cols"]:
        out["reason"] = "too few columns with plinth / floor contrast"
        return out
    t_, s_ = np.array(cols).T
    tol = max(c["floor_inlier_px"], 0.08 * hgt) / hgt
    inl = np.ones(len(t_), bool)
    for _ in range(3):
        A = np.vstack([np.ones(inl.sum()), t_[inl]]).T
        a, b = np.linalg.lstsq(A, s_[inl], rcond=None)[0] if inl.sum() >= 2 else (np.median(s_), 0.0)
        res = np.abs(s_ - (a + b * t_))
        new = res <= tol
        if new.sum() < 2 or (new == inl).all():
            inl = new if new.sum() >= 2 else inl
            break
        inl = new
    share = float(inl.mean())
    out["support"] = round(share, 2)
    if share < c["floor_support"]:
        out["reason"] = "column seams do not agree on one line"
        return out
    s0, s1 = a + b * 0.0, a + b * 1.0
    if c.get("floor_gap"):
        hl, hr = max(np.hypot(*(bl - tl)), 1.0), max(np.hypot(*(br - tr)), 1.0)
        if max((1 - min(s0, 1.0)) * hl, (1 - min(s1, 1.0)) * hr) > max(c["floor_min_move"], 0.08 * hgt):
            dd = _floor_gap(lab, q, s0, s1, hgt, c, W, H)
            if dd:
                s0, s1 = s0 + dd / hl, s1 + dd / hr
                out["gap_up_px"] = round(float(dd), 1)
    out.update(found=True, s=(round(float(s0), 4), round(float(s1), 4)),
               line=[(tl + s0 * (bl - tl)).round(1).tolist(), (tr + s1 * (br - tr)).round(1).tolist()])
    return out


def _floor_gap(lab, q, s0, s1, hgt, c, W, H):
    """T9p (point 4): the floor line found by floor_seam at shares s0 / s1 of the quad's left / right sides. If it is
    no thin dark gap, the nearest one above it - shifted parallel along the sides by dd px, up to seam_gap_up x the
    plinth height and never above floor_min_h - whose darkest row (+-1 px) lies below both sides (3-6 px away) by
    shade_dl (T9j's test, medians along the line), and so on >= floor_gap_support of the columns. Returns dd (< 0)
    or None."""
    tl, tr, br, bl = q
    hl, hr = max(np.hypot(*(bl - tl)), 1.0), max(np.hypot(*(br - tr)), 1.0)
    ts = np.linspace(0.05, 0.95, int(c["floor_cols"]) * 2)
    top = tl[None] + ts[:, None] * (tr - tl)[None]
    bot = bl[None] + ts[:, None] * (br - bl)[None]

    def row(o):                                 # L along the line shifted o px (NaN outside the photo)
        sv0, sv1 = s0 + o / hl, s1 + o / hr
        P = top + (sv0 + ts * (sv1 - sv0))[:, None] * (bot - top)
        v = _sample_lab(lab, P[None].astype(np.float32))[0][:, 0].astype(float)
        v[~_inside(P, W, H, c["border_px"])] = np.nan
        return v

    def dark(dd):
        mid = np.array([row(dd + o) for o in (-1, 0, 1)])
        na = np.array([row(dd + o) for o in (-6, -5, -4, -3)])
        nb = np.array([row(dd + o) for o in (3, 4, 5, 6)])
        ok = np.isfinite(mid).all(0) & np.isfinite(na).all(0) & np.isfinite(nb).all(0)
        if ok.mean() < c["visible"]:
            return False
        mid, na, nb = mid[:, ok], na[:, ok], nb[:, ok]
        # along the line (medians, T9j's test) and on enough of its columns (texture or a figure in front gives
        # scattered dark rows: hp15 old PL2)
        line = min(float(np.median(m)) for m in mid) <= min(float(np.median(na)), float(np.median(nb))) - c["shade_dl"]
        cols = mid.min(0) <= np.minimum(np.median(na, 0), np.median(nb, 0)) - c["shade_dl"]
        return bool(line and cols.mean() >= c["floor_gap_support"])

    if dark(0.0):
        return None
    for dd in np.arange(-2.0, -max(4.0, c["seam_gap_up"] * hgt) - 1e-9, -1.0):
        if min(s0 + dd / hl, s1 + dd / hr) < c["floor_min_h"]:
            break
        if dark(dd):
            return float(dd)
    return None


def _split_spans(spec, Q):
    """T9p r6: {parent id: (whole-span quad, [parent + piece ids, left -> right])} for plinths top_snap split. The
    pieces share the parent's bottom line, so the span is TL / BL of the leftmost piece, TR / BR of the rightmost."""
    kids = {}
    for f in spec["fronts"]:
        if f.get("type") == "plinth" and f.get("split_from") and f["id"] in Q:
            kids.setdefault(f["split_from"], []).append(f["id"])
    res = {}
    for pid, ks in kids.items():
        if pid not in Q:
            continue
        ids = sorted([pid] + ks, key=lambda i: float(np.asarray(Q[i], float)[0][0]))
        a, b = np.asarray(Q[ids[0]], float), np.asarray(Q[ids[-1]], float)
        res[pid] = (np.array([a[0], b[1], b[2], a[3]]), ids)
    return res


def floor_paint_px(spec, img, cfg=None):
    """New check (T-113): paint on floor = plinth polygon area below the floor line found in the photo, per plinth
    (px; None where no floor line is found). {plinth id: px or None}. cfg: plinth_rule settings over DEFAULTS (T9p:
    a pack's floor_gap finds the floor line on the thin dark gap; DEFAULTS = the T9o check). T9p r6: a top_snap split
    plinth is one plinth here - measured over its whole span under the parent's id (its pieces share one bottom
    line; a short piece alone takes any band in the plinth for floor)."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    Q = _quads(spec)
    spans = _split_spans(spec, Q)
    lab = _lab(img)
    H, W = img.shape[:2]
    res = {}
    for f in spec["fronts"]:
        if f.get("type") != "plinth" or f["id"] not in Q or f.get("split_from"):
            continue
        q = spans[f["id"]][0] if f["id"] in spans else np.asarray(Q[f["id"]], float)
        fs = floor_seam(lab, q, c, W, H)
        if not fs["found"]:
            res[f["id"]] = None
            continue
        tl, tr, br, bl = q
        s0, s1 = fs["s"]
        a, b = tl + min(s0, 1.0) * (bl - tl), tr + min(s1, 1.0) * (br - tr)
        poly = np.array([a, b, br, bl])
        res[f["id"]] = round(float(abs(cv2.contourArea(poly.astype(np.float32)))), 1)
    return res


def _floor_clamp(new, out, lab, W, H, c):
    """T9o: each plinth's bottom line moves up onto the floor line found in the photo where it lies below it by more
    than floor_min_move (never down; ends, corners and the top line are not touched). Reports per plinth. T9p r6: a
    top_snap split plinth is clamped once, over its whole span (_split_spans), and the shared bottom line is written
    from that; a piece is never clamped on its own (a piece's clamp tilted the shared line from its short span or
    wrote a bottom line no part used)."""
    Q = _quads(new)
    spans = _split_spans(new, Q)
    fr = {f["id"]: f for f in new["fronts"]}
    for o in out:
        pid = o["id"]
        if pid not in Q or o.get("split_from") or fr.get(pid, {}).get("split_from"):
            continue
        q = spans[pid][0] if pid in spans else np.asarray(Q[pid], float)
        fs = floor_seam(lab, q, c, W, H)
        rep = {k: fs[k] for k in ("found", "reason", "support", "cols", "s", "gap_up_px") if k in fs}
        if pid in spans:
            rep["span"] = spans[pid][1]
        if fs["found"]:
            tl, tr, br, bl = q
            s0, s1 = min(fs["s"][0], 1.0), min(fs["s"][1], 1.0)
            gap = max((1 - s0) * np.hypot(*(bl - tl)), (1 - s1) * np.hypot(*(br - tr)))
            if gap > max(c["floor_min_move"], 0.08 * fs["h_px"]):
                a, b = tl + s0 * (bl - tl), tr + s1 * (br - tr)
                bname = fr[pid]["sides"][2] if pid in fr else pid + "_b"
                new["lines"][bname] = _line_through(a, b, 0.25)
                rep["moved_px"] = round(float(gap), 1)
        o["floor_clamp"] = rep



def _joint_gap_bottoms(new, out, accepted, c):
    """T9q r3c (ruler-app T-142, owner's eye): a plinth whose run kept its edge by the floor joints and found the
    plinth's thin dark gap with the floor above it (_select_t9e rep["joint_gap"]) gets its finished bottom line moved
    up onto that gap - after the ends, corners, top snap and floor_clamp, which keep working on the edge, as floor_clamp
    does (a split plinth once over its span; never down; ends, corners and the top line not touched)."""
    Q = _quads(new)
    spans = _split_spans(new, Q)
    fr = {f["id"]: f for f in new["fronts"]}
    for run, r in accepted:
        g = r.get("joint_gap")
        o = next((x for x in out if r["parts"][0] in x["parts"] and not x.get("split_from")), None)
        if not g or o is None or o["id"] not in Q:
            continue
        pid = o["id"]
        q = spans[pid][0] if pid in spans else np.asarray(Q[pid], float)
        tl, tr, br, bl = q
        A, B = (np.asarray(x, float) for x in g["line"])
        pa, pb = _seg_x(tl, bl, A, B), _seg_x(tr, br, A, B)
        if pa is None or pb is None:
            continue
        s0 = float((pa - tl) @ (bl - tl) / max((bl - tl) @ (bl - tl), 1e-9))
        s1 = float((pb - tr) @ (br - tr) / max((br - tr) @ (br - tr), 1e-9))
        if not (0.0 < s0 < 1.0 and 0.0 < s1 < 1.0):
            o["joint_gap"] = {"skipped": "gap not inside the plinth at both ends"}
            continue
        bname = fr[pid]["sides"][2] if pid in fr else pid + "_b"
        new["lines"][bname] = _line_through(pa, pb, 0.25)
        o["joint_gap"] = {"moved_px": round(float(max((1 - s0) * np.hypot(*(bl - tl)), (1 - s1) * np.hypot(*(br - tr)))), 1),
                          "depth_L": g["depth_L"]}


def add_plinths(spec, img, cfg=None):
    """Returns (new_spec, report). spec is not changed. With cfg["enabled"] false: unchanged copy, empty report."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    new = copy.deepcopy(spec)
    rep = {"rule": "plinth_rule", "version": __version__, "geometry": c["geometry"], "runs": []}
    if not c["enabled"]:
        return new, rep
    H, W = img.shape[:2]
    Q = _quads(spec)
    rows = floor_row(spec, Q, H, c)
    runs = build_runs(rows, c)
    Lw = work_image(img, c["image"])
    lab = _lab(img) if c["geometry"] == "T9e" else None
    occ = _occ_mask(spec, img.shape)
    ids = {f["id"] for f in spec["fronts"]}
    accepted = []
    for run in runs:
        if all(x["f"].get("type", "front") in c["standalone_types"] for x in run):
            rep["runs"].append({"parts": [x["f"]["id"] for x in run], "accepted": False,
                                "reason": "appliance on its own (stands on the floor)"})
            continue
        r = search_floor(run, Lw, occ, W, H, c, lab)        # floor_joints asks the other runs: pass 2 below
        if not r["accepted"] and r.get("reason", "").startswith("wrong map line") and c.get("realign"):
            # T9h: never drop it - re-align the top to the photo's door bottom, then find the floor again
            top = realign_top(run, Lw, occ, c)
            c2 = dict(c, line_guard=0)
            r2 = search_floor(run, Lw, occ, W, H, c2, lab, top) if top is not None else None
            if r2 is None or not r2["accepted"]:
                r2 = search_floor(run, Lw, occ, W, H, c2, lab)
                r2["realigned"] = "kept the map line (no door-bottom edge found)"
            else:
                r2["realigned"] = "top re-aligned to the door bottom"
            r2["guard"] = r.get("reason")
            r = r2
        rep["runs"].append(r)
        if r["accepted"]:
            accepted.append((run, r))
    if c.get("floor_joints") and c["geometry"] == "T9e" and len(accepted) > 1:
        # T9q r3 pass 2: a run whose first edge was skipped as shading is searched again, with the depth ratios of the
        # photo's other accepted runs (pass 1) - its edge is kept only when tile joints end at it AND they agree
        out = []
        for i, (run, r) in enumerate(accepted):
            others = [x["height_ratio"] for jx, (_, x) in enumerate(accepted) if jx != i and x.get("height_ratio")]
            if r.get("shading_edges_skipped_px") and not r.get("realigned") and not r.get("wall_line") and others:
                r2 = search_floor(run, Lw, occ, W, H, dict(c, _jt_others=others), lab)
                if r2["accepted"] and any(f.get("kept") for f in r2.get("floor_joints", [])):
                    rep["runs"][rep["runs"].index(r)] = r2
                    r = r2
                elif r2.get("floor_joints"):
                    r["floor_joints"] = r2["floor_joints"]
            out.append((run, r))
        accepted = out
    if c.get("wall_line") and len(accepted) > 1:          # T9k: broken map bottom lines along one wall
        new_acc = _wall_line(accepted, Lw, occ, W, H, c, lab)
        for (_, r_old), (_, r_new) in zip(accepted, new_acc):
            if r_new is not r_old:
                rep["runs"][rep["runs"].index(r_old)] = r_new
        accepted = new_acc
    n = 0

    def next_id():
        nonlocal n
        n += 1
        pid = f"PL{n}"
        while pid in ids or pid + "_t" in new["lines"] or pid + "_b" in new["lines"]:
            n += 1
            pid = f"PL{n}"
        ids.add(pid)
        return pid

    if c["geometry"] != "T9e":
        for run, r in accepted:
            pid = next_id()
            first, last = run[0]["f"], run[-1]["f"]
            bots = {f["sides"][2] for f in (x["f"] for x in run)}
            if len(bots) == 1:
                top = bots.pop()
            else:
                top = pid + "_t"
                new["lines"][top] = r["top"]
            bot = pid + "_b"
            new["lines"][bot] = r["floor"]
            new["fronts"].append({"id": pid, "type": "plinth", "kind": "plinth", "plinth": "auto",
                                  "group": first.get("group", "B"), "run": pid,
                                  "sides": [top, last["sides"][1], bot, first["sides"][3]],
                                  "source": f"plinth_rule {__version__}"})
            r["id"] = pid
        return new, rep
    groups = {r["parts"][0]: run[0]["f"].get("group", "B") for run, r in accepted}
    pls = finish_t9e(spec, [(r, r["hm"]) for run, r in accepted], lab, W, H, c)
    pls.sort(key=lambda pl: float(min(pl.top(pl.s[0])[0], pl.top(pl.s[1])[0])))
    corner_lines = {}
    out = []
    pids = []
    for pl in pls:
        pid = next_id()
        pids.append(pid)
        a, b = pl.top(pl.s[0]), pl.top(pl.s[1])
        fa, fb = pl.floor(pl.s[0]), pl.floor(pl.s[1])
        new["lines"][pid + "_t"] = _line_through(a, b, 0.25)
        new["lines"][pid + "_b"] = _line_through(fa, fb, 0.25)
        sides = []
        el = getattr(pl, "end_line", None)
        for side, (tp, fp) in enumerate(((a, fa), (b, fb))):
            if el is not None and el[side] is not None:          # T9f: vertical end / joint line
                lp, ld = el[side]
                if pl.corner[side] is not None:
                    key = tuple(np.round(pl.corner[side][2], 1))
                    if key not in corner_lines:
                        cname = pid + ("_l" if side == 0 else "_r")
                        corner_lines[key] = cname
                        new["lines"][cname] = _line_through(lp - 0.5 * pl.hm * ld, lp + 0.5 * pl.hm * ld, 0.5)
                    sides.append(corner_lines[key])
                else:
                    cname = pid + ("_l" if side == 0 else "_r")
                    new["lines"][cname] = _line_through(lp - 0.5 * pl.hm * ld, lp + 0.5 * pl.hm * ld, 0.5)
                    sides.append(cname)
                continue
            if pl.corner[side] is not None:
                key = tuple(np.round(pl.corner[side][1], 1))
                if key not in corner_lines:
                    cname = pid + ("_l" if side == 0 else "_r")
                    corner_lines[key] = cname
                    new["lines"][cname] = _line_through(pl.corner[side][0], pl.corner[side][1], 0.5)
                sides.append(corner_lines[key])
            else:
                cname = pid + ("_l" if side == 0 else "_r")
                new["lines"][cname] = _line_through(tp, fp, 0.5)
                sides.append(cname)
        if a[0] > b[0]:                                  # keep [top, right, bottom, left] in the photo
            sides = sides[::-1]
        if not _convex(new["lines"], [pid + "_t", sides[1], pid + "_b", sides[0]]):
            for side, (tp, fp) in enumerate(((a, fa), (b, fb))):     # corner line unusable here: own end lines
                cname = pid + ("_l" if side == 0 else "_r")
                new["lines"][cname] = _line_through(tp, fp, 0.5)
            sides = [pid + "_l", pid + "_r"] if a[0] <= b[0] else [pid + "_r", pid + "_l"]
            pl.corner = [None, None]
            pl.ends = [dict(e, action="kept" if e.get("action") == "corner" else e["action"]) for e in pl.ends]
        new["fronts"].append({"id": pid, "type": "plinth", "kind": "plinth", "plinth": "auto",
                              "group": groups.get(pl.r["parts"][0], "B"), "run": pid,
                              "sides": [pid + "_t", sides[1], pid + "_b", sides[0]],
                              "source": f"plinth_rule {__version__}"})
        out.append({"id": pid, "parts": pl.r["parts"], "ends": pl.ends,
                    "corner": [x is not None for x in pl.corner]})
        if any(x is not None for x in (getattr(pl, "corner_top", None) or [])):
            out[-1]["corner_top"] = pl.corner_top
        if getattr(pl, "top_down", None):
            out[-1]["top_down"] = pl.top_down
    for run, r in accepted:
        r["id"] = next((o["id"] for o in out if r["parts"][0] in o["parts"]), None)
    if c.get("bay_run"):                             # T9p r7: before top_snap, so its pieces keep the joined run
        _bay_run(new, out, pls, pids)
    if c.get("top_snap"):                            # T9p r4 (T-113 point 1)
        _top_snap(new, out, c, next_id)
    if c.get("corner_part_clip"):                    # T9p r2 (T-113 point 9)
        _corner_part_clip(new, out, c)
    if c.get("floor_clamp"):                         # T9o (T-113 c)
        _floor_clamp(new, out, lab, W, H, c)
    if c.get("floor_joints"):                        # T9q r3c (T-142 owner's eye)
        _joint_gap_bottoms(new, out, accepted, c)
    rep["plinths"] = out
    return new, rep
