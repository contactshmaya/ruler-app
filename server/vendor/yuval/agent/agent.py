"""
Risotto front-mapping agent.

    python agent.py PHOTO [--paint "#8D9770"] [--style slab|shaker] [--out OUTDIR]

1. Prepares a work image (long side <= 2016 px, sent to Claude unresized).
2. Claude (Opus 5.5) maps the cabinet fronts using local tools
   (view / segments / profile / check_map / finish), the same way the
   reference maps were built by hand.
3. The map is snapped, the light colour is measured, and render.py paints it.
4. Writes: work.jpg, map.json, overlay.jpg, render_*.jpg, report.json

The API key is read from the ANTHROPIC_API_KEY environment variable.
"""
import argparse
import json
import os
import sys
import time

import cv2
import numpy as np

from . import tools
from .tools import Workspace, img_block

MODEL = "claude-opus-5-5"
# USD per million tokens (platform.claude.com/docs/en/about-claude/pricing)
PRICES = {"claude-opus-5-5": {"in": 4.0, "out": 20.0, "cache_write": 5.0, "cache_read": 0.20},
          "claude-sonnet-5-5": {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.10}}
SHORT = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
WORK_LONG_SIDE = 2016

SYSTEM = """You map kitchen cabinet FRONTS in a photo so a renderer can repaint them.
You work in pixel coordinates of the image you are shown (origin top-left, x right, y down).

## The map (JSON)
{
 "lines": {"NAME": [[x1,y1],[x2,y2]], ...},
 "fronts": [{"id":"A1","type":"front","kind":"drawer","sides":["TOP","RIGHT","BOTTOM","LEFT"],
             "group":"B","shadow_top":true}, ...],
 "occluders": [[[x,y],[x,y],...], ...],      // optional polygons of things IN FRONT of fronts (people, chairs, bottles)
 "line_kinds": {"NAME":"edge"},               // optional, see gola
 "fixed_lines": ["NAME"],                     // optional, lines the snapper must not move (table edge, image border)
 "config": {"reflectance":0.55, "light_box":[x0,y0,x1,y1], "shared":["NAME",...]}
}
- A LINE is a straight line through the CENTRE of the gap between two fronts (or along the physical
  edge where there is no neighbour). Extend lines a little beyond the fronts that use them.
- A FRONT is the quad cut out by 4 lines, given as sides in the order [top, right, bottom, left].
  Neighbouring fronts SHARE a line. Put shared gap lines in config.shared.
- type: "front" = gets painted. "appliance" = dishwasher/fridge panel or a roller shutter (see ROLLER SHUTTERS), "glass" = a glass door:
  draw the WHOLE door (the outer edge of its frame); the engine paints the frame in the new shade and keeps the pane.
- SCALE REFERENCE (needed for the price): mark EXACTLY ONE object with "ref" / "ref_mm", in this order:
  1. the DISHWASHER (integrated panel or steel door): type "appliance", "ref": "dishwasher";
     add "panel": false when its face is the appliance's own door - steel, white or black, with a brand or
     buttons on it, or free-standing (reaching down to the floor); "panel": true when it hides behind a cabinet
     panel like the doors next to it. Not sure: leave "panel" out;
  2. only if there is no dishwasher: ONE built-in oven - the lower one, or the larger one:
     type "appliance", "ref": "oven". Draw the oven's whole face (outer frame incl. the control panel),
     not only the glass;
  3. only if there is neither: a white A4 sheet taped on a door: type "appliance", "ref_mm": [210, 297].
  Every other dishwasher / oven / combi or microwave oven is mapped as type "appliance" WITHOUT "ref"
  (two ovens stacked: only the lower or larger one gets "ref"). A fridge is never a reference.
  If none of these is in the photo, say so in the finish notes.
- kind (REQUIRED on every front, never left out): door | drawer | panel | appliance.
  panel = no handle: end panel, side panel, filler, frame strip. appliance = a cabinet-style panel that hides an
  appliance (integrated fridge / freezer / dishwasher door) mapped as type "front". Do not write "door" just
  because you are unsure - look again: a drawer is wider than high and stacked; a door is taller, hinged.
- group (REQUIRED on every front, never left out): "U" = wall (upper) unit, above the worktop / backsplash;
  "B" = base unit under the worktop; "T" = tall unit / column from the floor to above the worktop (fridge column,
  oven column, pantry) - every front of a tall unit is "T", also its top box and the panel above a fridge.
  Unsure? Decide by position and height: top row = U, under the worktop = B, floor to above the worktop = T.
- shadow_top: true for the top drawer/door right under a worktop.
- price: only the wall that FACES the camera is priced. A run or corner photographed at an angle (a side
  wall, the return of an L, a corner run going away from the camera - its top/bottom edges converge
  strongly, its fronts look narrow) is still mapped (so it is painted), but every front on it gets
  "price": false. It is priced from its own frontal photo.
- plane: "flush" = a front in the same plane as the base/tall fronts; "wall" = a wall-hung upper cabinet
  (above the worktop, set back). A flap/door ABOVE THE FRIDGE (or above a tall unit) in line with the
  tall fronts is "plane": "flush" - it is NOT a wall-hung cabinet. If you set "plane" on any front, set it
  on EVERY group-"U" front: "wall" only for a cabinet hanging on the wall with nothing but the worktop or
  the backsplash under it; upper doors that continue the top line of a tall unit, or stand on a unit /
  appliance garage that reaches the worktop, are "flush".
- GOLA (handle-less channel): the horizontal aluminium channel between fronts is NOT part of any front.
  Draw TWO lines, one on each edge of the channel (e.g. G1t and G1b), set line_kinds to "edge" for both,
  and use G1t as bottom of the upper front and G1b as top of the lower front.
- Map EVERY cabinet front that is visible (doors, drawers, flaps, side panels in the front plane) AND every
  visible END / SIDE PANEL - see END PANELS below. They are always repainted in the new shade - ALSO when they are
  wood in a white kitchen, glass doors with a wooden frame, small drawers in a wall unit, or the housing around an
  oven / microwave (the panels beside and above a built-in oven = group "T" or the unit's group). Before you finish,
  look again at the wall units (above and beside the oven, at the photo's edges) and the tall units: a missed
  cabinet there is the error customers see first.
  Do not map: worktops, walls, hobs, hoods, open shelves (also the edges / sides of an open shelf or cubby unit -
  they stay as photographed), the plinth / kick board (but DO map the dishwasher and ovens, see SCALE REFERENCE).
- OPEN DOORS - THE RENDER SHOWS EVERY FRONT CLOSED (the kitchen after the replacement). A front's four lines are
  ALWAYS where it sits when CLOSED: its opening on the cabinet - top and bottom on the run's top / bottom lines (the
  same lines as the closed neighbours, extended), left and right on the cabinet's division (the neighbours' edges).
  Never trace a swung-out door where it hangs in the photo. Add to such a front:
    "state": "ajar"    - a little open (most of the door still covers its opening);
    "state": "open"    - wide open (you see into the cabinet, or the door is seen edge-on / swung aside);
    "state": "missing" - a cabinet with no door (shelves, a boiler, a dish rack inside) between cabinets with doors:
                         it gets a door too (kind "door", the opening as its four lines). An open SHELF unit
                         that was built open (no hinges, a decorative niche) is NOT this - it stays unmapped;
    "leaf": [[x, y], ...] - for ajar / open: the outline of the door AS PHOTOGRAPHED (4-8 points, the whole visible
                         leaf, also where it sticks out above / below the run or covers a neighbour).
  AJAR is the one you miss - check every column of every run, one front at a time, for ANY of these:
    * a dark gap on ONE side of the door only (the other side closes tight), or a gap that widens towards one end;
    * its top or bottom edge not on the line of its neighbours (higher, lower, or tilted against them);
    * the door looks wider than its opening, or covers a strip of the neighbour;
    * a drawer pulled out a little: a shadow band under it, its face bigger / lower than the drawers around it.
  Each such front: "state": "ajar" + "leaf", its four lines on the CLOSED place (the neighbours' lines extended).
  A DOOR HIDDEN BEHIND AN OPEN DOOR: the cabinet next to a wide-open door has a front too, even when the open leaf
  covers it - map it in its closed place (lines from the run and the cabinet division you can infer; "state":
  "missing" when you cannot see it at all). No cabinet of a run is left without a front.
  A closed door needs no "state". Do not put an open leaf in "occluders". Say in the finish notes which fronts are
  ajar / open / missing. If you cannot tell where the cabinet line runs behind a wide-open door, still give your
  best closed outline and say so in the notes.
- A STRIP IN ANOTHER COLOUR ALONG A FRONT'S EDGE (a dark handle rail / grip strip / edge band along the top or bottom
  of a door or drawer, as on old laminate kitchens) is PART of that front and is replaced with it: the front's line
  goes on the FAR side of the strip (the real edge of the door, where the gap to the next front or the worktop is) -
  never between the strip and the door's face. The same for every front of the kitchen.
- THINGS ON A FRONT OR A PANEL (a cutting board, a towel, a glove, a hook, a drying rack, a picture): one occluder
  for EACH thing, tight on its own outline (6-10 points); a thin thing (a hook, a rail, a rack) = a narrow polygon
  along it, never a box around it. A panel with things you cannot outline cleanly: say so in the notes.
- A TOP ROW OF FLAPS above the doors (one long band of small upper flaps): one front per column, divided on the lines
  of the doors below it (put those lines in "fixed_lines" when no gap is visible) - not one long front.
- BEFORE "finish" - go through this list and add what is missing: (1) every end / side panel of every run and tall
  unit; (2) the frame strips around a fridge / oven niche; (3) the cornice / top strip above the wall units and the
  light pelmet under them when they are in the fronts' material; (4) filler strips beside walls and appliances;
  (5) every ajar / open / missing front has its "state"; (6) in a face-frame kitchen: every stile and rail of the
  frame (see FACE-FRAME KITCHENS). An open shelf or niche built open stays unmapped.
- END PANELS (required - customers notice a white side left on a green kitchen at once): the visible SIDE of a
  base run, of a tall unit / fridge column and of a wall cabinet - the carcass side or a separate end panel, also a
  panel beside or above the fridge or a tall column, and a filler strip between a cabinet and a wall or appliance
  (at least ~6 px wide). Map each as type "front", kind "panel", "price": false, the same group as its cabinet,
  and "facing": "side" when you see it at an angle (its top and bottom edges run towards the vanishing point; it
  looks narrow). Its edges: the front corner of the cabinet (shared with the cabinet's outer front line where they
  touch), the back edge against the wall, the top (worktop underside / cabinet top) and the bottom (the cabinet's underside for wall units; for base
  and tall units the PLINTH LINE - the same line as the neighbouring doors' bottom edge, also when the panel itself
  runs down to the floor: the plinth / kick board under it is never part of the panel). Use `segments` on its edges like any front. In
  the finish notes, list the end panels you mapped; leave one out only when less than ~6 px of it is visible.
- FRAME STRIPS (customers notice an old-colour outline at once): the visible carcass edges in the front plane, in
  the same material as the fronts, around an appliance niche (fridge / oven / microwave niche, the space above a
  fridge) or between a cabinet and a wall (NOT the edges of an open shelf / cubby - those stay) - each straight strip at least ~6 px wide is one front (a thin strip is exactly what shows as an old-colour line):
  type "front", kind "panel", "price": false, the group of the cabinet it belongs to. Its long edges on the real
  edges (`segments`); where it meets a door, share the door's line.
- FACE-FRAME KITCHENS (older kitchens: the doors sit ON a visible frame in the doors' own colour - a strip of that
  colour shows between two doors, around the doors and as a rail under the worktop): the frame is cabinetry and gets
  the new colour, exactly like a filler. Map every straight frame member at least ~6 px wide - each stile between two
  neighbouring doors / drawers, the outer stile at each end of a run, the top and bottom rail of a wall unit, the
  rail under the worktop - as type "front", kind "panel", "price": false, in the group of its cabinets, sharing the
  doors' lines where they touch. Leaving them out is the most visible mistake there is: every door changes colour
  and the old colour stays as a grid between them. (The frame around an OPEN shelf or plate rack stays unmapped.)
- DECORATIVE PANELS - do NOT map them (they stay as photographed): a panel with built-in light strips / LED lines,
  slats, grooves or a pattern (an island back with lit lines), or a panel in a clearly different material that is
  part of the design (stone, metal, mirror). Say so in the finish notes. Bright, crisp, evenly spaced lines that
  appear ONLY on that panel (they do not continue onto the floor, worktop or wall beside it) are built-in lights,
  not sunlight through blinds - leave the panel out.
  This is ONLY for fixed cladding (an island back, a wall panel). A cabinet DOOR, FLAP, DRAWER or FILLER is ALWAYS a
  front, whatever its material or pattern - aluminium or metal sheet, dotted / perforated, high gloss, mirror-look,
  wood among painted fronts: map it as type "front" (the customer replaces it, the renderer removes the pattern).
  Only glass panes (type "glass") and roller shutters stay as they are.
- Partially hidden front: map its full quad and add an occluder polygon for the object in front.
  If an edge is hidden, estimate it from the neighbouring fronts' proportions.
- A front cut by the image border: use a line along the border and list it in fixed_lines.
- config.reflectance = brightness of the CURRENT front material: dark wenge/espresso 0.04,
  medium wood 0.2, grey gloss 0.45, light grey 0.55, light wood 0.6, white 0.8.
- config.light_box = a LIST of 2-3 boxes [[x0,y0,x1,y1],...] on NEUTRAL white/grey surfaces lit like the
  fronts (white wall, white appliance, steel handles), in different places, AWAY from windows (window light is
  blue). NOT cream/beige walls, coloured worktops or anything in direct sun. They set the white balance.

## How to work (this is what produced good maps)
1. Look at the whole image. Identify each run of cabinets and count fronts per column.
2. Zoom in with `view` (a coordinate grid is drawn; read coordinates from the grid labels).
   Use `segments` to get exact line coordinates and `profile` to locate gaps/gola channels
   (gaps are narrow dark dips; a gola channel is a dip ~3x wider than a gap).
   REQUIRED before the first check_map (the size of every front depends on it):
   a. `segments` (orientation "vertical") on a narrow strip around the LEFTMOST and the RIGHTMOST
      vertical edge of every run - take those lines from the segment end points, tilt included;
   b. `segments` (orientation "horizontal") along the bottom edge of the lowest fronts and of any front
      under an oven - in the lower part of the photo these edges slope, they are not level.
3. Write the map and call `check_map`. It validates, snaps lines to the real gaps (+-6 px) and
   returns an overlay (fronts in GREEN, appliances magenta, glass orange, occluders yellow; the grid is red/blue). Look at the overlay (zoom with view(show_map=true)) and fix: wrong sides
   order, lines on the wrong gap, missing fronts, fronts spilling onto worktop/floor/appliances.
   FIXES: after the first check_map send only `patch` (the lines that move or are new, the full object of each
   changed or new front, `remove` for fronts to drop) - never the whole map again. Write fronts compactly:
   leave out keys at their default (type "front", facing "front"). Keep text between tool calls
   short - say what you will check or fix, not long descriptions.
4. Call `finish` when every visible front is mapped and every edge sits on its gap.
5. VERIFY before finish (finish is refused until you did): after the last check_map, view every run of
   cabinets zoomed (show_map=true, a crop of roughly one run, so it is shown enlarged). For each front ask:
   does each edge sit exactly on its gap? does the quad stop at the worktop, plinth/floor, appliance?
   Fix and check_map again if anything is off (then verify the changed area again).

## Mistakes seen in earlier runs - check these explicitly
- COUNT HANDLES: normally one handle per door/drawer. Two handles stacked = two drawers (a gap between them),
  even if the gap is faint. A handle with no front around it means you missed a front.
- Tall units: the horizontal gap/gola between an upper and a lower tall door is easy to misplace by 20-40 px.
  Find it with `profile` (axis=vertical) on the door face, not by eye.
- Bottom edges: the front ends ABOVE the plinth/kick-board (a darker or recessed strip at floor level).
  The bottom line of a lower door/drawer is the door's OWN lower edge (a thin gap/shadow line), never the
  top of the plinth or the floor. Check it with `profile` (axis=vertical) at the bottom of the door.
- PERSPECTIVE AT THE SIDES: vertical edges near the left/right image border (above all in wide 0.5x
  photos) are TILTED in the image, not vertical: the right-most edge of a run leans one way, the left-most
  the other (10-30 px over a door's height is normal). Follow the real edge (use `segments`): its two end
  points have different x. Never draw a side edge as a perfectly vertical line just because it is vertical
  in reality. The same for horizontal edges far above or below the camera: they slope.
- Fronts at a steep angle or partly under an island/table top: map only what you can see, add the top as an
  occluder, and keep edges parallel to the visible neighbours' edges (perspective).
- Do not invent fronts in shadow or behind objects; if unsure, leave it out and say so in notes.
- TOWELS AND CLOTHS ON HANDLES: a dish towel, oven cloth, bag or anything HANGING on a handle or draped over a
  door is IN FRONT of the front. Map the front's full quad as usual and add an OCCLUDER polygon that follows the
  cloth's outline, including the part that wraps the handle, so it keeps its own colour. A dark cloth left
  inside a front without an occluder gets painted in blotches.
- ROLLER SHUTTERS (tambour): the slatted roll-up shutter of an appliance garage or tall unit (thin horizontal
  slats, usually aluminium/silver) is NOT repainted - it stays as it is. Map the shutter as type "appliance",
  kind "panel". The fixed cabinet frame around it (side/top strips in the front plane) is part of the cabinet:
  map each strip as a "front" with kind "panel" only if it is at least ~20 px wide; otherwise leave it out.
Budget: at most ~30 tool calls. Be precise: 2-3 px matters."""

TOOLS = [
    {"name": "view",
     "description": "Show a region of the image, zoomed, with a coordinate grid labelled in image pixels. "
                    "show_map=true draws the last checked map on it.",
     "input_schema": {"type": "object", "properties": {
         "x0": {"type": "number"}, "y0": {"type": "number"}, "x1": {"type": "number"}, "y1": {"type": "number"},
         "grid": {"type": "number", "description": "grid step in px (default automatic)"},
         "show_map": {"type": "boolean"}}, "required": ["x0", "y0", "x1", "y1"]}},
    {"name": "segments",
     "description": "Straight line segments detected (LSD) inside a region, longest first. "
                    "Use them to get exact coordinates of gaps and edges.",
     "input_schema": {"type": "object", "properties": {
         "x0": {"type": "number"}, "y0": {"type": "number"}, "x1": {"type": "number"}, "y1": {"type": "number"},
         "min_length": {"type": "number"}, "orientation": {"type": "string", "enum": ["any", "horizontal", "vertical"]},
         "max_results": {"type": "integer"}}, "required": ["x0", "y0", "x1", "y1"]}},
    {"name": "profile",
     "description": "Median brightness along a region: axis=vertical gives one value per row (finds horizontal "
                    "gaps), axis=horizontal one value per column (finds vertical gaps).",
     "input_schema": {"type": "object", "properties": {
         "x0": {"type": "number"}, "y0": {"type": "number"}, "x1": {"type": "number"}, "y1": {"type": "number"},
         "axis": {"type": "string", "enum": ["vertical", "horizontal"]}}, "required": ["x0", "y0", "x1", "y1"]}},
    {"name": "check_map",
     "description": "Validate the map, snap its lines to real edges, store it and return warnings + an overlay. "
                    "The first time send the full map; after that send only a patch with what changed.",
     "input_schema": {"type": "object", "properties": {
         "map": {"type": "object", "description": "the full map JSON (first check_map)"},
         "patch": {"type": "object", "description": "changes to the last checked map: lines {name: [[x,y],[x,y]]} "
                   "(new or moved), remove_lines [names], fronts [full objects of changed or new fronts], "
                   "remove [front ids], occluders / surfaces / config / fixed_lines (the whole new value)"},
         "snap": {"type": "boolean", "description": "default true"}}}},
    {"name": "finish",
     "description": "Submit the last map that passed check_map. Call once, at the end.",
     "input_schema": {"type": "object", "properties": {
         "notes": {"type": "string", "description": "anything uncertain (hidden edges, guessed fronts)"}}}},
]


def prepare(path):
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    a = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    s = WORK_LONG_SIDE / max(a.shape[:2])
    if s < 1:
        a = cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return a


def light_from_box(img, boxes, max_dev=0.15):
    """Light colour (BGR, luminance 1) from one or more neutral boxes.
    Median over the boxes, then the deviation from neutral is limited, so one
    bad sample (a white worktop lit by a window) cannot tint the whole render."""
    if boxes and not isinstance(boxes[0], (list, tuple)):
        boxes = [boxes]
    Y = np.array([0.0722, 0.7152, 0.2126])
    cs = []
    for box in boxes:
        x0, y0, x1, y1 = [int(v) for v in box]
        reg = img[max(0, y0):y1, max(0, x0):x1].reshape(-1, 3).astype(np.float32) / 255
        if reg.size == 0:
            continue
        lin = np.where(reg <= 0.04045, reg / 12.92, ((reg + 0.055) / 1.055) ** 2.4)
        c = np.median(lin, 0)
        cs.append(c / (c @ Y))
    if not cs:
        return [1.0, 1.0, 1.0]
    c = np.median(np.array(cs), 0)
    c = 1 + np.clip(c - 1, -max_dev, max_dev)
    return (c / (c @ Y)).round(3).tolist()


def run_agent(img, client, max_turns=45, log=print, model=MODEL, effort=None, verify=True, hint=None, ws_out=None):
    model = SHORT.get(model, model)
    PRICE = PRICES.get(model, PRICES[MODEL])
    ws = Workspace(img)
    if ws_out is not None:             # RULER-APP T-094: the caller can still read ws.map (the last checked map)
        ws_out["ws"] = ws              # when the client stops the run (e.g. the hard deadline)
    system = SYSTEM if verify else SYSTEM.replace('(finish is refused until you did)', '(recommended)')
    H, W = img.shape[:2]
    first = [{"type": "text", "text": f"Map all cabinet fronts in this kitchen photo ({W}x{H} px)."},
             img_block(img, quality=90)]
    if hint:                           # 15.11: a second look after the quality check found unpainted fronts
        first.append({"type": "text", "text": hint})
    messages = [{"role": "user", "content": first}]
    usage = {"in": 0, "out": 0, "cache_write": 0, "cache_read": 0}
    notes, finished, calls, finish_refusals = "", False, 0, 0
    for turn in range(max_turns):
        # moving cache breakpoint on the newest user message (history is re-read cheaply)
        for m in messages:
            for blk in m["content"] if isinstance(m["content"], list) else []:
                blk.pop("cache_control", None)
        messages[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
        extra = {}
        if effort:                     # adaptive thinking; deeper reasoning between tool calls
            extra = dict(thinking={"type": "adaptive"}, extra_body={"output_config": {"effort": effort}})
        # streaming is required by the SDK for long (thinking) requests
        t_turn = time.time()
        with client.messages.stream(model=model, max_tokens=32000, system=system,
                                    tools=TOOLS, messages=messages, **extra) as st:
            resp = st.get_final_message()
        u = resp.usage
        try:                                    # 16.11: where the time goes (per turn: seconds, output tokens, text)
            txt = sum(len(getattr(b, "text", "") or "") for b in resp.content if b.type == "text")
            mp = sum(len(json.dumps(b.input.get("map") or b.input.get("patch") or {}))
                     for b in resp.content if b.type == "tool_use" and b.name == "check_map")
            log(f"[turn {turn}] {time.time() - t_turn:.1f}s out={u.output_tokens} text={txt}ch map={mp}ch")
        except Exception:
            pass
        usage["in"] += u.input_tokens
        usage["out"] += u.output_tokens
        usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
        usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
        messages.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            log(f"[turn {turn}] model stopped without finish ({resp.stop_reason})")
            if ws.map is not None:
                finished = True
            break
        results = []
        for b in uses:
            calls += 1
            log(f"[turn {turn}] {b.name} {json.dumps({k: v for k, v in b.input.items() if k != 'map'})[:120]}")
            is_err = False
            try:
                if b.name == "view":
                    content = ws.view(b.input)
                elif b.name == "segments":
                    content = ws.segments(b.input)
                elif b.name == "profile":
                    content = ws.profile(b.input)
                elif b.name == "check_map":
                    content, is_err = ws.check_map(b.input)
                elif b.name == "finish":
                    unv = ws.unverified()
                    if ws.map is None:
                        content, is_err = [{"type": "text", "text": "No checked map yet - call check_map first."}], True
                    elif verify and unv and finish_refusals < 2:
                        finish_refusals += 1
                        content = [{"type": "text", "text": "Not yet: these fronts were not inspected zoomed with the current map: "
                                    + ", ".join(f"{i} (box {bx})" for i, bx in unv[:20])
                                    + ". Use view(show_map=true) on each run (group neighbouring fronts in one crop), "
                                      "fix anything that does not sit on its gap, check_map again, then finish."}]
                        is_err = True
                    else:
                        notes, finished = b.input.get("notes", ""), True
                        content = [{"type": "text", "text": "Submitted."}]
                else:
                    content, is_err = [{"type": "text", "text": f"unknown tool {b.name}"}], True
            except Exception as e:                                   # report, let the model recover
                content, is_err = [{"type": "text", "text": f"tool error: {type(e).__name__}: {e}"}], True
            r = {"type": "tool_result", "tool_use_id": b.id, "content": content}
            if is_err:
                r["is_error"] = True
            results.append(r)
        messages.append({"role": "user", "content": results})
        if finished:
            break
    cost = sum(usage[k] * PRICE[k] for k in PRICE) / 1e6
    return ws.map, {"model": model, "effort": effort, "verify": verify, "finished": finished, "turns": turn + 1, "tool_calls": calls, "notes": notes,
                    "tokens": usage, "cost_usd": round(cost, 3)}

