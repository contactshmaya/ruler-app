"""
שלב 1-2 (11.11.2026, מנוע 1): new map elements, all optional - a map without them renders byte-identical to v8:
    "facing": "side" on a front (end panel / filler / niche side): its own light, outside the even-light plane, the
        light field and the neighbour check.
    "type": "strip" (in "fronts" with 4 sides, or in "surfaces" as {"poly", "holes"}): face frames, gola channels,
        cornices, fillers, undersides - the new colour on the photo's own luminance / the old finish's reflectance
        (nearest fronts' exposure unless "group" or "reflectance" is given).  "finish": "keep" = metal (a gold /
        aluminium handle profile, a knob): kept exactly as photographed, like an occluder.
    "type": "plinth", "plinth": "keep" | "auto" | "white" | "black" | "silver": never the front colour; "auto" keeps
        a neutral plinth and replaces a coloured one (C*ab >= 12) by white / brushed aluminium / black by the shade.
    config "seams": px - gaps between neighbouring fronts of a group are filled with the photo's shading.
    config / front "handle_metal": "colour" - brass / gold handles matted by colour (not faded by brightness).
    extra_mask(shape, spec) - what the new elements may change (export_web's before/after mask).
v7 (8.11.2026, כיול 2 - צבע מושלם): the client's own kitchen, in a clean, faithful colour.
    Same geometry, same light, "before" untouched (outside the fronts the photo is returned pixel for pixel).
    See claude-handoff\\כיול-2-2026-11-08.md.  config "calib": "v5" (or "v4") = the previous engine,
    unchanged (render_v5_backup.py).

What v7 changes against v5 (measured on the bench, כיול 2):
  1. Light colour: from the worktop edge and the room's own whites (bright near-neutral surfaces outside
     the fronts), not from the metal handles (they mirror the old wood) and not from the agent's light_box
     (in a cool-white photo it tinted every colour blue).  A mild cast is kept as it is, a strong one
     (yellow spots at night) is softened, and the deviation is scaled, never clipped per channel (v5 turned
     cream pink).  No state between renders (v5 carried the light of the previous render in a global, so
     the same kitchen got a different light in every shade).
  2. No flare desaturation (v5 desat 0.18 made every colour dull); a front in shade keeps part of its chroma.
  3. Exposure: the v5 estimate (operator reflectance + worktop edge) with guards from the photo itself:
     glossy dark uppers capped against the base run, a floor (on a dark old kitchen a white front is never
     darker than the room's whites allow) and a ceiling (a light colour never brighter than the room's own
     whites - light grey burnt to white on Shemesh's bright uppers).
  4. The photo's own shading on the new fronts: real cast shadows (handles, objects, the worktop) are kept
     where the old surface was plain enough to read them, the old texture (wood grain, knots) is not.
  5. Handles are matted, not cut out: the anti-aliased rim and the door seen through a bar handle get the
     new colour (no white halo, no ring of old wood).  The synthetic handle shadow only where the real one
     cannot be read (dark old fronts).
  6. Clean joints: every front gets a crisp gap line and a soft edge, instead of the textured strip of the old
     gap (dotted lines on wenge).  A faint highlight on the top edge.
  7. A matte sheen where the old fronts showed windows or lamps, and the photo's own grain (noise) on the new
     fronts, so they read as a photograph, not a flat fill.
  8. Neighbouring fronts get an even light (old veneer varied door to door; that is not light).
  9. The work that does not depend on the colour is done once per photo and style (cache): 18 renders of a
     photo cost about the time of 3-4 in v5.

Physical model, per pixel, in linear light (as v5):
    new = paint_reflectance x light_colour x irradiance x shading (x shaker profile) + sheen
Handles, occluders and everything outside the fronts are kept as photographed.
"""
import hashlib
import os
import json
import sys
from collections import OrderedDict

import cv2
import numpy as np
from geom import load, fill, inset, handle_mask

DEFAULT_CALIB = "v7"
YW = np.array([0.0722, 0.7152, 0.2126], np.float32)        # luminance weights, BGR

# v7 defaults (map "config" can override any of them, e.g. "shadow_chroma": 0.3)
V7 = dict(
    tint_keep=6.0,         # light colour: a cast up to this (b* of a white) is kept as it is ...
    tint_slope=0.55,       # ... above it only this share of the rest (strong evening casts: the fronts stay
                           #     in the photo's light, a white still reads white)
    tint_max=0.45,         # largest deviation of the light colour per channel (scaled, hue kept)
    desat=0.0,             # v5 had 0.18
    chroma_gain=1.0,       # extra chroma of the paint (OKLab)
    shadow_chroma=0.25,    # keep part of the chroma a colour has in full light, in the shade
    interreflect=0.15,     # light reflected between the fronts
    shoulder=0.84,         # luminance where the highlight roll-off starts
    handle_shadow=0.26,    # depth of the synthetic shadow under a handle (dark old fronts only; v5 0.45)
    white_floor=0.5,       # light on a group >= this share of the room's white light (dark old fronts)
    white_floor_rho=0.25,  # the floor works fully when the old fronts are darker than ~0.10, off above this
    white_ceiling=1.1,     # light on a group <= this share of the room's white light
    room_white_reflectance=0.85,
    upper_max_ratio=1.6,   # glossy dark uppers: light on a group <= this x the base run
    counter_reflectance=0.78,
    anchor_weight=0.7,
    even_light=1.0,        # level of each front = the smooth (planar) light of its run (v8: 1.0 - one base colour
                           #     for all fronts of a finish; the old "level_blend" of v4/v5 maps is ignored)
    slope_max=0.35,        # largest change of that light across the whole photo (ln units, ~ x1.4)
    field_sigma=0.07,      # the photo's light inside the run: a continuous field, blurred over the whole run
                           #     (share of the photo's size), each old front first divided by its own level
    field_clip=0.07,       # ... and kept within +-7% (a gentle field - never a front against its neighbour)
    shadow_top_depth=0.35, # the shadow under the worktop: a band of at most this share of the front's height ...
    shadow_top_min=0.55,   # ... never darker than this
    uniform_dL=2.0,        # neighbouring fronts (same group) after painting: dL* <= this ...
    uniform_dE=1.5,        # ... and dE(76) <= this; above it the engine corrects the fronts and re-checks
    group_even=0.5,        # 14.11 (מטבח שמעיה): every front within dE this of its group's median, on the final image
    group_even_L=0.3,      # ... front-facing fronts also within this dL* (side panels keep their own light, not their hue)
    light_flatten=0.25,    # 14.11: the slow light inside a group moves this far from the median (1 = as photographed)
    light_flatten_sigma=0.02,  # ... above this scale (x image width)
    shadow_transfer=1.0,   # real cast shadows from the photo (scaled by how plain the old surface is)
    plain_tex=0.02,        # old surface counts as plain up to this fine texture (robust std of the detail) ...
    plain_aniso=1.5,       # ... and when its detail is not oriented (wood grain is)
    edge_gap=0.42,         # darkness of the joint line (shared sides); outer sides get a softer line
    edge_highlight=0.035,  # faint light on the top edge
    sheen=0.07,            # matte sheen where the old surface reflected windows / lamps
    grain=0.6,             # the photo's own noise on the new fronts (1 = the amount measured outside the fronts)
)


# שלב 1-2 (11.11): new map elements - side panels ("facing": "side"), strips (face frames, gola channels, fillers,
# cornices, gaps), plinths ("type": "plinth") and automatic seams ("config": {"seams": px}).  Kept OUT of V7 on purpose:
# V7 is part of the cache key and of the grain seed, and a map without the new elements must render byte-identical.
X_DEFAULTS = dict(
    strip_smooth=1.0,      # px: the photo's luminance on a strip, blurred this much (after a 3x3 median: grain out)
    plinth_smooth=2.0,     # px: the same on a plinth (soft shading, floor reflections kept)
    plinth_chroma=12.0,    # "auto": an old plinth with C*ab >= this (pink, wood, a coloured finish) is replaced;
                           #   a neutral one (white, black, grey, aluminium) is left exactly as it is
    plinth_white_L=88.0,   # "auto" material by the new front colour: L* >= this -> white ...
    plinth_black_L=45.0,   # ... L* < this -> black, between -> silver (brushed aluminium)
    plinth_brush=0.035,    # silver: depth of the brushed streaks (multiplicative, along the plinth)
)
PLINTH_HEX = {"white": "#ECECE9", "black": "#202020", "silver": "#B4B7BA"}


def to_lin(x):
    x = x.astype(np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def to_srgb(x):
    x = np.clip(x, 0, 1)
    return (np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055) * 255)


def hex_lin(h):
    h = h.lstrip("#")
    return to_lin(np.array([[[int(h[i:i + 2], 16) for i in (4, 2, 0)]]], np.uint8))[0, 0]


# ---- colour appearance helpers ----------------------------------------------------------
_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005]], np.float32)
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660]], np.float32)
_M1i = np.linalg.inv(_M1).astype(np.float32)
_M2i = np.linalg.inv(_M2).astype(np.float32)


def lin_bgr_to_oklab(c):
    rgb = c[..., ::-1]
    lms = np.cbrt(np.maximum(rgb @ _M1.T, 0))
    return lms @ _M2.T


def oklab_to_lin_bgr(lab):
    lms = lab @ _M2i.T
    rgb = (lms ** 3) @ _M1i.T
    return rgb[..., ::-1]


DEBUG = {}


# ---- entry point ------------------------------------------------------------------------
# מנוע 1 (13.11, משוב שמעיה + החלטת יובל 13:39): חזית בגוון/חומר שונה מובהקות מרוב החזיתות (דלת עץ בפינה של
# מטבח לבן) נשארת מקורית – ההדמיה לא צובעת אותה.  פנלים/דפנות בגוון החזיתות – ממשיכים להיצבע כרגיל.
# זיהוי: חציון Lab במרכז כל חזית (60%) מול החציון המשוקלל של כל החזיתות; a* (חום/ירוק) לא זז הרבה עם האור,
# ולכן: רק במטבח ניטרלי (לבן/אפור/שמנת, |a*| של הרוב עד 4) – חזית חמה ממנו ב־6 a* ויותר (עץ).  חזית כהה בלבד
# לא נחשבת חריגה (צל, או מטבח-H: וונגה מתחת ללבן שצריך להחליף).  רק מיעוט (עד 30% משטח החזיתות).
# במפה: config "keep_original": ["B1", ...] (ידני, גובר) / "keep_outliers": false (כיבוי).
KEEP_DA, KEEP_NEUTRAL_A, KEEP_SHARE = 6.0, 4.0, 0.30


# 14.11 (יובל 10:20, גובר על 13.11): ברירת המחדל – גם חזית כזו נצבעת בגוון שנבחר ("דלת אחת בצבע הישן נראית כמו
# תקלה").  הזיהוי נשאר (differing_fronts) – הדף מקבל original_differs ויכול להציע "השאר מקורי".  חזרה להתנהגות של
# 13.11: KEEP_OUTLIERS = True, או במפה config "keep_outliers": true.
KEEP_OUTLIERS = False


def outlier_fronts(img, spec):
    """fronts the engine leaves as photographed: a manual list in the map, or (only when switched on) the outliers"""
    cfg = spec.get("config", {}) or {}
    clut = cluttered_panels(img, spec)                          # 18.11: a panel with things hanging on it
    if isinstance(cfg.get("keep_original"), list):
        return sorted(set(str(x) for x in cfg["keep_original"]) | set(clut))
    if cfg.get("keep_outliers", KEEP_OUTLIERS):
        return sorted(set(differing_fronts(img, spec)) | set(clut))
    if clut:
        return clut
    # 15.11 (יובל 07:45 – "צריך לשים לב שהוא לא מפספס דבר כזה", שמעיה s2): every existing front is painted, wood and
    # glass-door frames too (split_glass_frames) - the "wood unit with vitrines" exception of 14.11 is gone.  What
    # stays as photographed: an open shelf (kind "shelf"), the glass pane, appliances, and "keep" from the client.
    return []


def differing_fronts(img, spec):
    """fronts in a clearly different colour / material from the rest (a wood door in a white kitchen)"""
    lab = None
    rows = []
    for f in spec.get("fronts", []) or []:
        if f.get("type", "front") != "front" or f.get("virtual") or f.get("quad") is None:
            continue
        q = np.asarray(f["quad"], np.float32)
        area = float(abs(cv2.contourArea(q)))
        if area < 200:
            continue
        if lab is None:
            lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
            lab[..., 0] *= 100.0 / 255.0
            lab[..., 1:] -= 128.0
            occ = np.zeros(img.shape[:2], np.uint8)          # chairs, tables, people: not the front's colour
            for p_ in spec.get("occluders") or []:
                try:
                    cv2.fillPoly(occ, [np.round(np.asarray(p_, np.float32)).astype(np.int32)], 1)
                except Exception:
                    pass
        c = q.mean(0)
        m = np.zeros(img.shape[:2], np.uint8)
        cv2.fillPoly(m, [np.round(c + (q - c) * 0.6).astype(np.int32)], 1)
        n0 = int(m.sum())
        m = m & (1 - occ)
        if m.sum() < 30 or m.sum() < 0.4 * n0:                  # mostly hidden: not judged (שמעיה s1 B14, behind the table)
            continue
        rows.append((f["id"], area, np.median(lab[m > 0], axis=0)))
    if len(rows) < 3:
        return []
    w = np.array([r[1] for r in rows])
    def wmed(v):
        o = np.argsort(v)
        cw = np.cumsum(w[o])
        return float(v[o][np.searchsorted(cw, cw[-1] / 2.0)])
    ref_L, ref_a = wmed(np.array([r[2][0] for r in rows])), wmed(np.array([r[2][1] for r in rows]))
    if abs(ref_a) > KEEP_NEUTRAL_A:            # the kitchen itself is wood / coloured: a* moves with the light - no
        return []
    out = [r[0] for r in rows if (r[2][1] - ref_a) >= KEEP_DA]     # warm (wood) fronts in a neutral kitchen
    share = sum(r[1] for r in rows if r[0] in out) / max(1.0, float(w.sum()))
    return out if out and share <= KEEP_SHARE else []


def _keep_original(img, spec):
    """the outliers become photographed strips (like a "keep" strip) – before anything else sees the map"""
    ids = set(outlier_fronts(img, spec))
    if not ids:
        return spec
    spec = dict(spec)
    spec["fronts"] = [dict(f, type="strip", finish="keep", keep_original=True) if f.get("id") in ids else f
                      for f in spec.get("fronts", [])]
    return spec


# ---- עץ וזכוכית (מנוע 1, 13.11 – מסירת מנוע 2: tiles.wal_616w_library / wood_board / glass_layers2) ----------
# עץ: גוון ממוצע + מרקם יחסי ("לוח" 0.9x2.6 מ' ב־0.8 פיקסל למ"מ, materials/<code>/rel.npy); כל חזית – חיתוך אחר
# מהלוח (לפי המזהה); סיבים אנכיים בדלתות, אופקיים במגירות.  זכוכית: חלבית אטומה (לא רואים פנים) עם פרופיל
# אלומיניום דק והחזר רך של החדר – רק בארונות קיר (U); כל השאר נשאר כמו בצילום.
WOODS = {"WAL": dict(hex="#8A6C59", name="אגוז", abet="ABET 616W"),
         "OAK": dict(hex="#BC9466", name="אלון בהיר", abet=None),   # מנוע 7: אלון דבש (יובל 20.11 18:57); היה #C4A37C
         "OAK_LIGHT": dict(hex="#CFBBA4", name="אלון טבעי בהיר", abet=None)}   # מנוע 21 (תור 1005): מט, סיב עדין, בלי ורוד/צהוב
WOOD_BOARD_MM = (900.0, 2600.0)
WOOD_PPMM = 1.6
WOOD_GLOSS = 0.05
# מנוע 7 (20.11, בקרה 2 §1): "אלון בהיר – הסיבים כמעט לא נראים" – the board's detail x this (the mean stays).
WOOD_GRAIN_GAIN = {"OAK": 1.3, "WAL": 1.0, "OAK_LIGHT": 1.4}
GLASS_CODE = "GLASS"
GLASS_MILK = "#F0EEE8"
GLASS_FRAME = dict(hex="#C2C5C8", mm=18.0)        # אלומיניום כסוף דק ("glass-alu" של מנוע 2, ציון 4)
GLASS_REFLECT = 0.32
GLASS_GROUPS = ("U",)
_WOOD_REL = {}


def _material_root():
    import _assets                                             # RULER-APP: assets outside git (RENDER_ASSETS_DIR)
    return os.path.join(_assets.root(), "materials")


def _wood_rel(code):
    """the board (materials/<code>/board.jpg, sRGB, 1.6 px/mm, made by מנוע 2) relative to the shade's hex"""
    if code not in _WOOD_REL:
        # 14.11: cv2.imread fails on a Windows path with Hebrew letters (returns None) - read the bytes and decode
        b = cv2.imdecode(np.fromfile(os.path.join(_material_root(), code, "board.jpg"), np.uint8), cv2.IMREAD_COLOR)
        if b is None:
            raise FileNotFoundError(f"materials/{code}/board.jpg")
        rel = (to_lin(b.astype(np.float32)) / hex_lin(WOODS[code]["hex"])[None, None, :]).astype(np.float32)
        g = float(WOOD_GRAIN_GAIN.get(code, 1.0))
        if g != 1.0:                                            # מנוע 7 (20.11, בקרה 2 §1): the grain, not the shade
            mu = rel.reshape(-1, 3).mean(0)[None, None, :]      # (the board's mean stays = target_lab)
            rel = np.clip(mu + g * (rel - mu), 0.2, 3.0).astype(np.float32)
        _WOOD_REL[code] = rel
    return _WOOD_REL[code]


def front_ppmm(recs):
    """px per mm of each front, from the cabinet column it sits in (= SHAKER_COL_MM) - as shaker_frames"""
    out = {}
    items = []
    for r in recs:
        q = np.asarray(r["q"], float)
        h = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
        items.append((r["f"]["id"], r["f"].get("group"), r["f"].get("kind"), q, h))
    for fid, g, kind, q, h in items:
        x0, x1 = q[:, 0].min(), q[:, 0].max()
        me = (q[:, 1].min(), q[:, 1].max())
        ys = []
        for fid2, g2, k2, q2, h2 in items:
            if fid2 == fid or g2 != g or k2 == "panel":
                continue
            ox = min(x1, q2[:, 0].max()) - max(x0, q2[:, 0].min())
            if ox >= 0.5 * min(x1 - x0, q2[:, 0].max() - q2[:, 0].min()):
                ys.append((q2[:, 1].min(), q2[:, 1].max()))
        col = [me]
        for a, b in sorted(ys, key=lambda t: abs((t[0] + t[1]) / 2 - (me[0] + me[1]) / 2)):
            c0, c1 = min(c[0] for c in col), max(c[1] for c in col)
            if a <= c1 + 0.08 * (c1 - c0) and b >= c0 - 0.08 * (c1 - c0):
                col.append((a, b))
        Hc = max(c[1] for c in col) - min(c[0] for c in col)
        if kind != "drawer":
            Hc = min(Hc, 1.6 * max(h, 1))
        out[fid] = max(Hc / SHAKER_COL_MM, 0.05)
    return out


def _door_space(r):
    """(w, h, H) - the front's own pixel grid and the homography to its window"""
    x0, y0, x1, y1 = r["win"]
    fq = inset(r["q"], 1.0)
    w = int(round(np.linalg.norm(fq[1] - fq[0]) + np.linalg.norm(fq[2] - fq[3])) / 2)
    h = int(round(np.linalg.norm(fq[3] - fq[0]) + np.linalg.norm(fq[2] - fq[1])) / 2)
    return w, h, door_warp(fq - [x0, y0], (max(w, 2), max(h, 2)), None)


# מנוע 26 (תור 1755/1758, יובל 22.11 17:49 "כן"): כיוון הסיב לפי מקום החזית, לא לפי סוג.  שורת הבסיס – הכול לרוחב
# (מגירות, דלתות, מדיח, כיור) והסיב ממשיך בין חזיתות סמוכות (חיתוך אחד מהלוח לפי המיקום בשורה); גבוהים (T, או דלת
# בשורת הבסיס שגובהה > WOOD_TALL_MM) – לאורך; עליונים: קלפות (flap_ids) לרוחב, דלתות לאורך; מגירה תמיד לרוחב; פנל –
# לאורך (קלפה = דלת עליונה/מעל גבוה שרוחבה >= FLAP_RATIO x גובהה).  False = כמו קודם (דלת לאורך, מגירה לרוחב) – אותם בייטים.  export_web מדליק מ־switches.json WOOD_GRAIN_RULE.
WOOD_GRAIN_RULE = False
WOOD_TALL_MM = 1000.0
# מנוע 26 (תור 1025, מומחה פורמקס): שייקר בעץ = MDF אחד עטוף ביריעה – סיב אחד על כל הדלת (גם המסגרת והחריץ; זה
# כבר מה שקורה: שכבת העץ על כל החלון, הצל של השייקר מתחת).  מגירה נמוכה מ־197 מ״מ – חלקה (כך פורמקס מייצרים).
WOOD_SHAKER_SLAB_DRAWER_MM = 197.0


def _front_h_mm(r, ppmm_of):
    q = np.asarray(r["q"], float)
    return 0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / max(ppmm_of.get(r["f"]["id"], 0.4), 1e-3)


def _grain_plan(recs, ppmm_of):
    """מנוע 26: {front id: ("h" | "v", (ox_mm, oy_mm) or None)} – None = חיתוך לפי המזהה כמו קודם"""
    plan, rows = {}, {}
    for r in recs:
        f = r["f"]
        g0 = str(f.get("_group_label") or f.get("group") or r.get("g") or "B")[:1].upper()
        kind = f.get("kind")
        q = np.asarray(r["q"], float)
        ppmm = max(ppmm_of.get(f["id"], 0.4), 1e-3)
        h_px = 0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1]))
        w_px = 0.5 * (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3]))
        h_mm = h_px / ppmm
        if kind == "panel":
            d = "v"
        elif kind == "drawer":
            d = "h"
        elif g0 in ("U", "T"):                                   # קלפה (רחבה מגובהה, גם מעל מקרר בקבוצת T) – לרוחב
            flap = str(f.get("id", "")).upper().startswith("FLAP") or bool(f.get("flap"))   # שם במפה (חתוכה בצילום)
            d = "h" if (flap or w_px >= FLAP_RATIO * max(h_px, 1.0)) else "v"
        else:
            d = "v" if (kind == "door" and h_mm > WOOD_TALL_MM) else "h"
        plan[f["id"]] = [d, None]
        if d == "h" and g0 in ("B", "T") and kind != "panel":    # בסיס (ומגירות בגבוה): לוח אחד לכל השורה
            rows.setdefault(g0, []).append((f["id"], q, ppmm))
    for g0, items in rows.items():
        ppm = float(np.median([p for _, _, p in items]))
        X0 = min(q[:, 0].min() for _, q, _ in items)
        Y0 = min(q[:, 1].min() for _, q, _ in items)
        for fid, q, _ in items:
            plan[fid][1] = ((q[:, 0].min() - X0) / ppm, (q[:, 1].min() - Y0) / ppm)
    return {k: tuple(v) for k, v in plan.items()}


def _wood_layer(code, r, ppmm, grain=None):
    """the wood's relative texture (H x W x 3, ~1) in the front's window.  grain (מנוע 26) = ("h"|"v", offset|None)"""
    x0, y0, x1, y1 = r["win"]
    w, h, Hm = _door_space(r)
    if w < 4 or h < 4:
        return None
    rel = _wood_rel(code)
    bw, bh = WOOD_BOARD_MM
    if grain is not None:
        if grain[0] == "h":
            rel = np.ascontiguousarray(np.rot90(rel))
            bw, bh = bh, bw
        w_mm, h_mm = w / ppmm, h / ppmm
        sc = WOOD_PPMM
        if grain[1] is not None:                                # המשך סיב: המקום בשורה, עם גלישה בסוף הלוח
            ox, oy = grain[1]
        else:
            hh = int(hashlib.md5(str(r["f"]["id"]).encode()).hexdigest()[:8], 16) % 10007
            ox = (hh * 37 % 1000) / 1000.0 * max(bw - min(w_mm, bw), 0)
            oy = (hh * 91 % 1000) / 1000.0 * max(bh - min(h_mm, bh), 0)
        rows = (np.arange(int(oy * sc), int((oy + min(h_mm, bh)) * sc) + 1) % rel.shape[0])
        cols = (np.arange(int(ox * sc), int((ox + min(w_mm, bw)) * sc) + 1) % rel.shape[1])
        crop = rel[rows][:, cols]
        patch = cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA if crop.shape[1] > w else cv2.INTER_CUBIC)
        return np.dstack([cv2.warpPerspective(np.ascontiguousarray(patch[..., i]), Hm, (x1 - x0, y1 - y0),
                                              flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                          for i in range(3)]).astype(np.float32)
    if r["f"].get("kind") == "drawer":                          # מגירה: סיבים אופקיים
        rel = np.ascontiguousarray(np.rot90(rel))
        bw, bh = bh, bw
    w_mm, h_mm = w / ppmm, h / ppmm
    need_w, need_h = min(w_mm, bw), min(h_mm, bh)
    hh = int(hashlib.md5(str(r["f"]["id"]).encode()).hexdigest()[:8], 16) % 10007
    ox = (hh * 37 % 1000) / 1000.0 * max(bw - need_w, 0)
    oy = (hh * 91 % 1000) / 1000.0 * max(bh - need_h, 0)
    sc = WOOD_PPMM
    crop = rel[int(oy * sc):int((oy + need_h) * sc) + 1, int(ox * sc):int((ox + need_w) * sc) + 1]
    patch = cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA if crop.shape[1] > w else cv2.INTER_CUBIC)
    return np.dstack([cv2.warpPerspective(np.ascontiguousarray(patch[..., i]), Hm, (x1 - x0, y1 - y0),
                                          flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                      for i in range(3)]).astype(np.float32)


def _glass_layers(r, ppmm):
    """milk glass in the front's window: albedo (frame / glass), shade, frame alpha"""
    x0, y0, x1, y1 = r["win"]
    w, h, Hm = _door_space(r)
    if w < 4 or h < 4:
        return None
    w_mm, h_mm = w / ppmm, h / ppmm
    u = (np.arange(w, dtype=np.float32) + 0.5) / ppmm
    v = (np.arange(h, dtype=np.float32) + 0.5) / ppmm
    uu, vv = np.meshgrid(u, v)
    d = np.minimum(np.minimum(uu, w_mm - uu), np.minimum(vv, h_mm - vv))
    fr = GLASS_FRAME["mm"]
    fa = np.clip((fr - d) * ppmm + 0.5, 0, 1).astype(np.float32)
    shade = (0.97 + 0.06 * vv / h_mm).astype(np.float32)        # צבועה מאחור: כמעט אחידה, מעט יותר אור למטה
    rim = 0.25 * np.exp(-((d - fr + 0.8) / 0.7) ** 2) - 0.25 * np.exp(-((d - 0.6) / 0.5) ** 2)
    shade = np.where(fa > 0.5, 1.0 + rim, shade * (1 - 0.18 * np.exp(-(d - fr) / 4.0))).astype(np.float32)
    wsz = (x1 - x0, y1 - y0)
    warp = lambda m, bv: cv2.warpPerspective(np.ascontiguousarray(m), Hm, wsz, flags=cv2.INTER_LINEAR, borderValue=bv)
    return dict(shade=warp(shade, 1.0), frame_a=warp(fa, 0.0))


def _room_reflection(prep, win):
    """the room in polished glass: the photo mirrored and softened - light and colour, no details (מנוע 2)"""
    if "_refl" not in prep:
        lin = prep["lin"]
        H, W = lin.shape[:2]
        sm = cv2.resize(lin, (max(8, W // 2), max(8, H // 2)), interpolation=cv2.INTER_AREA)
        sm = cv2.GaussianBlur(sm[:, ::-1], (0, 0), 0.9)
        prep["_refl"] = cv2.resize(sm, (W, H), interpolation=cv2.INTER_LINEAR)
    x0, y0, x1, y1 = win
    return prep["_refl"][y0:y1, x0:x1]


def _glass_spec(spec):
    """זכוכית רק בארונות קיר: כל חזית אחרת נשארת כמו בצילום (strip / keep, כמו "השאר מקורי")"""
    s = dict(spec)
    out = []
    for f in spec.get("fronts", []):
        t = f.get("type", "front")
        wall = str(f.get("group", ""))[:1] in GLASS_GROUPS and f.get("kind") != "panel"
        if wall and t == "glass":                               # ויטרינה קיימת בעליונים: מקבלת את הזכוכית החדשה
            out.append(dict(f, type="front", price=False, was_glass=True))    # (בלי הבלגן שבפנים – מנוע 2, 14:30)
        elif t == "front" and not wall:
            out.append(dict(f, type="strip", finish="keep"))
        else:
            out.append(f)
    s["fronts"] = out
    return s


def render(img, spec, paint_hex, style="slab", counter_hex=None, handles=None, wood_layer=False):
    """handles (stage 3): None / "keep" = the client's handles, as before (byte-identical); "bar" = new thin matte
    bars (black on light colours, nickel on dark); "none" = clean fronts without handles; "integrated" = a routed
    finger pull; "auto" = default_handles(spec, img).  Without the argument, map config "handles" is used."""
    spec = _keep_original(img, spec)
    if SEAM_REFINE:                                             # 14.11: the line between two fronts onto the real gap
        from geom import refine_seams
        spec = refine_seams(spec, img)
    if EDGE_SNAP > 0:                                           # 14.11: outer edges that stop 1-2 px short
        from geom import snap_edges
        spec = snap_edges(spec, img, EDGE_SNAP)
    cfg = spec.get("config", {}) or {}
    calib = cfg.get("calib", DEFAULT_CALIB)
    hmode = handles if handles is not None else cfg.get("handles")
    if hmode in (None, ""):                                     # מנוע 1 (13.11): the default is no longer "keep"
        hmode = DEFAULT_HANDLES
    if hmode == "auto":
        hmode = default_handles(spec, img)
    if hmode in (None, "", "keep"):
        hmode = None
    elif hmode not in HANDLE_MODES:
        raise ValueError("handles: %r (keep / bar / none / integrated / auto)" % (hmode,))
    if calib in ("v5", "v4"):                                   # the previous engine, as it was
        import render_v5_backup as _v5
        return _v5.render(img, spec, paint_hex, style, counter_hex)
    gloss = 0.1
    mat = None
    if paint_hex in WOODS:                                      # עץ: הגוון + מרקם הלוח
        mat, paint_hex, gloss = ("wood", paint_hex), WOODS[paint_hex]["hex"], WOOD_GLOSS
    elif paint_hex == GLASS_CODE:                               # זכוכית חלבית – רק עליונים
        spec = _glass_spec(spec)
        mat, paint_hex = ("glass", None), GLASS_MILK
    if not paint_hex.startswith("#"):                           # shade code from the library
        from colorlib import resolve
        paint_hex, e = resolve(paint_hex)
        if e and e.get("gloss") is not None:
            gloss = float(e["gloss"])
    prep = _prepared(img, spec, style) if hmode is None else _prepared(img, spec, style, hmode)
    rep = {"want_wood": True} if wood_layer else {}
    res = _paint(prep, img, paint_hex, style, gloss, rep, mat=mat)
    global LAST_BAR
    LAST_BAR = _bar_layers(prep, img.shape) if hmode == "bar" else None
    spec["_calib"] = dict(prep["info"], uniform=rep.get("uniform"))
    if rep.get("plinth"):
        spec["_calib"]["plinth"] = rep["plinth"]
    if hmode is not None:
        spec["_calib"]["handles"] = rep.get("handles", dict(mode=hmode))
    if wood_layer:                                              # מנוע 7: (render, the wood's relative layer or None)
        return res, rep.get("wood_layer")
    return res


def _bar_layers(prep, shape):
    """מנוע 8: the bars of the last _paint as full-size layers {A, C, M} (see LAST_BAR), or None."""
    H_, W_ = shape[:2]
    A = np.zeros((H_, W_), np.float32)
    C = np.zeros((H_, W_, 3), np.float32)
    M = np.ones((H_, W_), np.float32)
    n = 0
    for r in prep["recs"]:
        hb = r.get("hbar")
        if hb is None or hb.get("bc") is None:
            continue
        x0, y0, x1, y1 = r["win"]
        a = hb["a"]
        A[y0:y1, x0:x1] = np.maximum(A[y0:y1, x0:x1], a)
        C[y0:y1, x0:x1] = np.where(a[..., None] > 0, to_srgb(hb["bc"]), C[y0:y1, x0:x1])
        mu = np.where(r["a"] > 0.5, hb["mult"], 1.0)
        M[y0:y1, x0:x1] = np.minimum(M[y0:y1, x0:x1], mu)
        n += 1
    return dict(A=A, C=C, M=M) if n else None


def draw_bars(final, layers):
    """מנוע 8: put the bars (LAST_BAR) over a finished render of the same photo, any size: the shadow first (as a
    multiplier on the light: sRGB ** 2.2), then the bar itself."""
    if not layers:
        return final
    h, w = final.shape[:2]
    rs = lambda x, it: x if x.shape[:2] == (h, w) else cv2.resize(x, (w, h), interpolation=it)
    A = rs(layers["A"], cv2.INTER_AREA)[..., None]
    C = rs(layers["C"], cv2.INTER_AREA)
    M = rs(layers["M"], cv2.INTER_AREA)[..., None]
    f = final.astype(np.float32)
    f = f * np.power(np.clip(M, 0, 1), 1 / 2.2)
    f = f * (1 - A) + C * A
    return np.clip(f + 0.5, 0, 255).astype(np.uint8)


# ---- cache: everything that does not depend on the colour --------------------------------
_CACHE = OrderedDict()
_CACHE_MAX = 3


def _spec_key(spec):
    keep = {k: v for k, v in spec.items() if not str(k).startswith("_")}
    fr = []
    for f in keep.get("fronts", []):
        fr.append({k: v for k, v in f.items() if k != "quad" and not str(k).startswith("_")})
    keep["fronts"] = fr
    return json.dumps(keep, sort_keys=True, default=str)


def _prepared(img, spec, style, hmode=None):
    h = hashlib.blake2b(digest_size=16)
    h.update(repr(img.shape).encode())
    h.update(np.ascontiguousarray(img).data)
    h.update(_spec_key(spec).encode())
    h.update(json.dumps(V7, sort_keys=True).encode())
    base_key = seed_key = h.hexdigest()
    if hmode is not None:                                       # stage 3: another base, the same grain (seed)
        base_key = seed_key + ":handles:" + hmode
    key = (base_key, style)
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    base = None
    for (bk, st), v in _CACHE.items():                          # same photo, other style: reuse the base
        if bk == base_key:
            base = v["base"]
            break
    if base is None:
        base = _prepare_base(img, spec, base_key) if hmode is None else _prepare_base(img, spec, seed_key, hmode)
    prep = _prepare_style(base, style)
    _CACHE[key] = prep
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return prep


# ---- small geometry helpers (same pixels as geom.fill, on a window) ----------------------
def _fill_win(polys, x0, y0, w, h, s=4):
    m = np.zeros((h * s, w * s), np.uint8)
    for p in polys:
        q = (np.asarray(p, float) - [x0, y0])
        cv2.fillPoly(m, [(q * s).astype(np.int32)], 255, cv2.LINE_AA)
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA)


def _bbox(q, shape, pad_lo=4, pad_hi=5):
    x0, y0 = np.floor(np.asarray(q).min(0)).astype(int) - pad_lo
    x1, y1 = np.ceil(np.asarray(q).max(0)).astype(int) + pad_hi
    return max(x0, 0), max(y0, 0), min(x1, shape[1]), min(y1, shape[0])


def _handle_mask_win(img, q, kind, occ_bool, margin=48):
    """geom.handle_mask on a window around the front (identical result, a fraction of the time)."""
    x0, y0, x1, y1 = _bbox(q, img.shape, margin, margin)
    sub = img[y0:y1, x0:x1]
    exc = occ_bool[y0:y1, x0:x1]
    hm = handle_mask(sub, q - [x0, y0], kind, exc)
    out = np.zeros(img.shape[:2], bool)
    out[y0:y1, x0:x1] = hm > 0
    return out


RELIABLE_ONLY = True     # 18.11 (בקרה 1, יובל: "אחרי מושלם"): the new front's light comes only from the old front's own
                         # plain surface.  A handle strip in another colour, peeled edges, stickers, the inside of a
                         # cabinet behind an open door - none of it is the room's light; it stayed in the new colour as
                         # grey "ghost" lines (אלנה).  Such pixels are treated like an old handle: left out of the
                         # front's level and field, and the shading there comes from the face around them.
RELIABLE_MAX_SHARE = 0.4  # more of the face than this differs = a patterned / unknown front: nothing is masked


def _unreliable(lab_w, face, hm, min_dc=12.0, dark=90.0, share_only=False):
    """lab_w: the front's window, 8-bit-scale CIELAB float32.  Pixels of the face whose colour is not the face's own:
    chroma far from its median (a strip, wood trim, damage, a sticker), or much darker than it (not a soft shadow).
    Brighter pixels (reflections of lamps / windows) are left to the sheen.  bool mask, a little grown."""
    base = face & ~hm
    n = int(base.sum())
    if n < 400:
        return 0.0 if share_only else np.zeros(face.shape, bool)
    v = lab_w[base]
    med = np.median(v, axis=0)
    dc = np.hypot(lab_w[..., 1] - med[1], lab_w[..., 2] - med[2])
    dL = lab_w[..., 0] - med[0]
    mad_c = 1.4826 * float(np.median(dc[base]))
    mad_L = 1.4826 * float(np.median(np.abs(dL[base])))
    chroma = float(np.hypot(med[1] - 128.0, med[2] - 128.0))
    thr_c = max(min_dc, 0.6 * chroma, 0.0 if share_only else 4.0 * mad_c)   # (a panel's clutter widens its own spread)
    if share_only:                                              # things have a colour of their own; dark holes of a
        bad = face & (dc > thr_c) & (dL < 15.0)                 # perforated panel (מטבח-N) are its pattern, not things
    else:
        bad = face & (((dc > thr_c) & (dL < 15.0)) | (dL < -max(dark, 5.0 * mad_L)))
    bad = cv2.morphologyEx(bad.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    k, cc, st, _ = cv2.connectedComponentsWithStats(bad)
    amin = max(30.0, 0.0015 * n)
    keep = np.zeros(k, bool)
    keep[1:] = st[1:, 4] >= amin
    if share_only:                                              # things on the face, not a trim strip across it
        ys, xs = np.nonzero(face)
        fw, fh = float(xs.max() - xs.min() + 1), float(ys.max() - ys.min() + 1)
        if n / max(fw, fh) < 50.0:                              # a sliver of a panel: its edges, not things on it
            return 0.0
        keep[1:] &= (st[1:, 2] < 0.8 * fw) & (st[1:, 3] < 0.8 * fh) & (st[1:, 4] >= 150)
        return float(keep[cc].sum()) / n
    bad = keep[cc]
    if not bad.any() or bad.sum() > RELIABLE_MAX_SHARE * n:
        return np.zeros(face.shape, bool)
    return cv2.dilate(bad.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))) > 0


OCC_TIGHTEN = True       # 18.11 (בקרה 1: "הילות סביב מגבות, כפפה, קרש חיתוך"): an occluder is traced as a rough box
                         # around a thing on a front - the old front inside the box stayed in its old colour, a halo.
                         # Inside an occluder, what has the front's own old colour is front (painted); the thing stays.


def _tighten_occluders(img, occ, fq, polys):
    """occ (float mask of the real occluders) with the front's own old colour cut out of the occluders that HANG ON a
    front (at least 70 % of the traced outline lies on one front - a towel, a glove, a board, a picture).  Things
    standing before the cabinets (a table, a chair, a person - they reach beyond the front) are never touched, nor
    an occluder with nothing of another colour in it, nor one that hides half the front."""
    lab = None
    out = occ.copy()
    H, W = img.shape[:2]
    for p_ in polys:
        try:
            pp = np.asarray(p_, np.float32).reshape(-1, 2)
        except Exception:
            continue
        if len(pp) < 3:
            continue
        bx0, by0 = np.floor(pp.min(0)).astype(int)
        bx1, by1 = np.ceil(pp.max(0)).astype(int) + 1
        bx0, by0, bx1, by1 = max(0, bx0), max(0, by0), min(W, bx1), min(H, by1)
        if bx1 - bx0 < 4 or by1 - by0 < 4:
            continue
        om = _fill_win([pp], bx0, by0, bx1 - bx0, by1 - by0) > 127
        area = float(om.sum())
        if area < 30:
            continue
        home, best = None, 0.0
        for fid, q in fq.items():
            fmw = _fill_win([q], bx0, by0, bx1 - bx0, by1 - by0) > 127
            ov = float((om & fmw).sum())
            if ov > best:
                home, best = fid, ov
        if home is None or best < 0.7 * area:
            continue
        q = fq[home]
        x0, y0, x1, y1 = _bbox(q, img.shape)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        if lab is None:
            lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
        inside = _fill_win([inset(q, 3)], x0, y0, x1 - x0, y1 - y0) > 127
        o = _fill_win([pp - [x0, y0] + [x0, y0]], x0, y0, x1 - x0, y1 - y0) > 127
        allo = occ[y0:y1, x0:x1] > 0.5
        clean = inside & ~(cv2.dilate(allo.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0)
        oin = inside & o
        if clean.sum() < 400 or oin.sum() < 30 or oin.sum() > 0.5 * inside.sum():
            continue
        w = lab[y0:y1, x0:x1]
        med = np.median(w[clean], axis=0)
        dc = np.hypot(w[..., 1] - med[1], w[..., 2] - med[2])
        dL = w[..., 0] - med[0]
        mad_c = 1.4826 * float(np.median(dc[clean]))
        mad_L = 1.4826 * float(np.median(np.abs(dL[clean])))
        thr_c = max(8.0, 3.0 * mad_c)
        same = oin & (dc <= thr_c) & (dL > -max(45.0, 4.0 * mad_L)) & (dL < max(25.0, 4.0 * mad_L))
        same = cv2.morphologyEx(same.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)) > 0
        thing = oin & ~same
        if same.sum() < 30 or thing.sum() < 0.3 * oin.sum():    # mostly the front's colour (a white box on white doors): left whole
            continue
        thing = cv2.dilate(thing.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))) > 0
        sub = out[y0:y1, x0:x1]
        sub[oin & ~thing] = 0.0
    return out


PANEL_CLUTTER = 0.03     # 18.11 (בקרה 1, אלנה 1: קרש חיתוך, פומפייה ותחתית נמחקו): a side / end panel with things
                         # hanging on it (this share of its face in another colour) and no traced occluder for them
                         # is left as photographed - painting it would erase them.  0 = off


RULER_KEEP_YIELDS = True  # RULER-APP (T-084, h09): Yuval's original: False (no such rule)


def _keep_yields(occ, extras, real_occ, fq, shape):
    """RULER-APP (T-084, h09 D1): a front left as photographed (`_keep_original`: a cluttered panel or an outlier,
    turned into a "keep" strip) is an occluder for every front; where its quad overlaps a painted front's quad (a map
    line a few px off) the painted front lost its corner to the old photo. Here those overlap pixels go back to the
    painted front: they leave `occ` unless a real occluder (traced, or another kept element) covers them too."""
    kp = [e["poly"] for e in extras
          if e["type"] == "strip" and e.get("finish") == "keep" and e.get("keep_original")
          and any(e["poly"] is p for p in real_occ)]
    if not kp:
        return occ
    other = [p for p in real_occ if not any(p is k for k in kp)]
    sel = (_poly_full(kp, shape) > 0.5) & (_poly_full(list(fq.values()), shape) > 0.5)
    if other:
        sel &= ~(_poly_full(other, shape) > 0.5)
    if not sel.any():
        return occ
    occ = occ.copy()
    occ[sel] = 0.0
    return occ


def cluttered_panels(img, spec):
    """ids of panels (kind "panel") that carry untraced objects.  A panel whose objects the map traced as occluders
    is painted around them as always."""
    if PANEL_CLUTTER <= 0:
        return []
    out, lab, occ = [], None, None
    for f in spec.get("fronts", []) or []:
        if f.get("type", "front") != "front" or f.get("kind") != "panel" or f.get("virtual") or f.get("quad") is None:
            continue
        if f.get("clutter") is False:                            # the map says: clean, paint it
            continue
        if lab is None:
            lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
            occ = np.zeros(img.shape[:2], np.uint8)
            for p_ in spec.get("occluders") or []:
                try:
                    cv2.fillPoly(occ, [np.round(np.asarray(p_, np.float32).reshape(-1, 2)).astype(np.int32)], 1)
                except Exception:
                    pass
        q = np.asarray(f["quad"], float)
        x0, y0, x1, y1 = _bbox(q, img.shape)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        face = (_fill_win([inset(q, 4)], x0, y0, x1 - x0, y1 - y0) > 127) & (occ[y0:y1, x0:x1] == 0)
        sh = _unreliable(lab[y0:y1, x0:x1], face, np.zeros(face.shape, bool), share_only=True)
        if sh >= PANEL_CLUTTER:
            out.append(f["id"])
    return out


def _poly_full(polys, shape):
    """Union mask (0..1) of polygons on the full image, computed only inside their bounding box."""
    if not polys:
        return np.zeros(shape[:2], np.float32)
    allp = np.concatenate([np.asarray(p, float).reshape(-1, 2) for p in polys])
    x0, y0, x1, y1 = _bbox(allp, shape, 2, 3)
    out = np.zeros(shape[:2], np.float32)
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = _fill_win(polys, x0, y0, x1 - x0, y1 - y0).astype(np.float32) / 255
    return out


def _nblur(v, m, s):
    """Normalised Gaussian blur of v over the mask m (m float 0..1)."""
    num = cv2.GaussianBlur(v * m, (0, 0), s)
    den = cv2.GaussianBlur(m, (0, 0), s)
    return num / np.maximum(den, 1e-6), den


# ---- light: the room's own whites ---------------------------------------------------------
def room_white(lin, Y, fronts_mask, occ):
    """Light colour and white level of the room, from its bright near-neutral surfaces outside the fronts
    (walls, ceiling, worktop, splashback).  Returns (chroma BGR / Y, Y of the room's whites, n) or None."""
    H, W = Y.shape
    step = 2 if H * W > 1.5e6 else 1
    l, y = lin[::step, ::step], Y[::step, ::step]
    m = (fronts_mask[::step, ::step] < 0.01) & (occ[::step, ::step] < 0.5)
    mx = l.max(2)
    m &= (mx < 0.90) & (y > 0.02)                                # not clipped (windows, lamps), not black
    if m.sum() < 500:
        return None
    px, yy = l[m], y[m]
    thr = np.percentile(yy, 75)
    sel = yy >= thr
    px, yy = px[sel], yy[sel]
    c = px / yy[:, None]
    med = np.median(c, 0)
    d = np.abs(c - med).max(1)
    keep = d <= np.percentile(d, 50)
    if keep.sum() < 200:
        return None
    cm = np.median(c[keep], 0)
    cm = cm / float(cm @ YW)
    wl = float(np.percentile(yy[keep], 90))
    return cm.astype(np.float32), wl, int(keep.sum())


def counter_anchor(img, lin, Y, fronts, occ):
    """(as v5) Exposure + light colour from the front edge of the worktop, in a thin strip just above the
    top edge of the top-row base fronts.  None when the strip is not a light, near-neutral surface."""
    base = [f for f in fronts if f.get("group", "U" if f["id"][0] == "U" else "B") == "B"
            and f.get("kind") != "panel"]
    tops = []
    for f in base:
        q = np.asarray(f["quad"], float)
        x0, x1, ytop = q[:, 0].min(), q[:, 0].max(), q[:2, 1].mean()
        h = q[:, 1].max() - q[:, 1].min()
        above = False
        for o in base:
            if o is f:
                continue
            p = np.asarray(o["quad"], float)
            ov = min(x1, p[:, 0].max()) - max(x0, p[:, 0].min())
            if ov > 0.3 * (x1 - x0) and p[2:, 1].mean() <= ytop + 0.1 * h and p[2:, 1].mean() > ytop - 1.5 * h:
                above = True
                break
        if not above or f.get("anchor_top"):
            tops.append(f)
    if not tops:
        return None
    polys = []
    for f in tops:
        q = np.asarray(f["quad"], float)
        tl, tr = q[0], q[1]
        h = 0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1]))
        d0, d1 = 3.0, 3.0 + max(6.0, 0.06 * h)
        a = tl + (tr - tl) * 0.1
        b = tl + (tr - tl) * 0.9
        polys.append(np.array([a - [0, d1], b - [0, d1], b - [0, d0], a - [0, d0]]))
    m = (_poly_full(polys, img.shape) > 127 / 255) & (occ < 0.5)
    DEBUG["tops"] = [f["id"] for f in tops]
    DEBUG["npx"] = int(m.sum())
    if m.sum() < 80:
        return None
    px = lin[m]
    y = Y[m]
    sat = (px.max(1) - px.min(1)) / (px.max(1) + 1e-6)
    keep = (np.abs(sat - np.median(sat)) < 0.12) & (y >= np.percentile(y, 30)) & (y <= np.percentile(y, 97))
    if keep.sum() < 50:
        return None
    c = np.median(px[keep], 0)
    yE = float(c @ YW)
    chroma = c / max(yE, 1e-6)
    L = 116 * np.cbrt(yE) - 16
    DEBUG["edge_L"] = round(float(L), 1)
    if L < 45:
        return None
    return yE, chroma.astype(np.float32), int(keep.sum())


LIGHT_DISAGREE = 5.0      # b*-like tint gap (white under each light) above which the more neutral source wins


def _tint(c):
    c = np.asarray(c, np.float32)
    c = c / float(c @ YW)
    lab = lin_bgr_to_oklab((0.8 * c)[None, None, :])[0, 0]
    return float(np.hypot(lab[1], lab[2])) * 400.0


LOCUS_RATIO = 0.25        # 14.11: real room light sits on the warm-cool line: red/green tint up to 0.25 x its yellow
LOCUS_KEEP = 0.3          # ... a magenta / green tint beyond that is cut to this share (pink whites, יובל 14.11)
LOCUS_COOL = 0.5          # ... and a cool (bluish) light keeps half its tint (the eye adapts to daylight)


def on_locus(c, ratio=LOCUS_RATIO, keep=LOCUS_KEEP):
    """14.11: the light colour pulled onto the warm-cool (Planckian-like) line.  A worktop or wall measured as white
    can be pinkish or greenish; real light almost never is - so the red/green part beyond `ratio` x the yellow part
    is cut to `keep`.  Warm and cool light stay as they are."""
    c = np.asarray(c, np.float32)
    c = c / float(c @ YW)
    lab = lin_bgr_to_oklab((0.8 * c)[None, None, :])[0, 0]
    a, b = float(lab[1]), float(lab[2])
    hi, lo = ratio * max(b, 0.0), -0.2 * ratio * abs(b)
    a2 = hi + keep * (a - hi) if a > hi else (lo + keep * (a - lo) if a < lo else a)
    b2 = b * LOCUS_COOL if b < 0 else b                  # a bluish cast reads as "grey / dirty" on a white
    if a2 == a and b2 == b:
        return c
    lab[1], lab[2] = a2, b2
    c = np.maximum(oklab_to_lin_bgr(lab[None, None, :])[0, 0], 1e-4) / 0.8
    return c / float(c @ YW)


def soften_light(c, keep, slope, maxdev):
    """The tint of the light, as the b*-like chroma of a white under it: up to `keep` kept as it is, above it
    only `slope` of the rest.  The deviation from neutral is scaled (hue kept), never clipped per channel."""
    c = np.asarray(c, np.float32)
    c = c / float(c @ YW)
    lab = lin_bgr_to_oklab((0.8 * c)[None, None, :])[0, 0]
    C = float(np.hypot(lab[1], lab[2])) * 400.0          # ~ CIELAB chroma units of a white
    if C > keep:
        f = (keep + slope * (C - keep)) / C
        lab[1:] *= f
        c = np.maximum(oklab_to_lin_bgr(lab[None, None, :])[0, 0], 1e-4) / 0.8
        c = c / float(c @ YW)
    d = c - 1
    m = float(np.abs(d).max())
    if m > maxdev:
        d *= maxdev / m
    c = 1 + d
    return (c / float(c @ YW)).astype(np.float32), round(C, 1)


# ---- the photo's own noise --------------------------------------------------------------------
def photo_noise(gray, fronts_mask, occ):
    """Noise of the photo (std of the fine detail, in 8-bit sRGB units) as a function of brightness, from
    flat areas outside the fronts.  Returns (levels, sigmas)."""
    g = gray.astype(np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), 1.2)
    sm = cv2.GaussianBlur(g, (0, 0), 2.0)
    gx = cv2.Sobel(sm, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(sm, cv2.CV_32F, 0, 1, ksize=3)
    grad = np.hypot(gx, gy)
    out = cv2.dilate((fronts_mask > 0).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    flat = (~out) & (occ < 0.5) & (g > 12) & (g < 245) & (grad < 6)
    levels, sigmas = [], []
    for lo, hi in [(12, 50), (50, 90), (90, 130), (130, 170), (170, 210), (210, 245)]:
        m = flat & (sm >= lo) & (sm < hi)
        if m.sum() > 400:
            v = hp[m]
            s = 1.4826 * float(np.median(np.abs(v - np.median(v))))
            levels.append(0.5 * (lo + hi))
            sigmas.append(s)
    if not levels:
        return np.array([0.0, 255.0]), np.array([1.2, 1.2])
    return np.array(levels), np.array(sigmas)


# ---- shaker ---------------------------------------------------------------------------------
def shaker_shade(w, h, kind, f=None, hl=False, bevel_k=1.0):
    """(as v5) Shading multiplier of a 5-piece shaker door, in door pixel space (w x h).
    f: frame width in px (מנוע 1, 13.11: from the kitchen's scale - shaker_frames); hl=True also returns the
    lit-bevel map (0..1) for the additive sheen that keeps the frame visible on dark colours."""
    S = np.ones((h, w), np.float32)
    if f is None:
        f = int(round(np.clip(0.17 * min(w, h), 7, 24)))
        if kind == "drawer" and min(w, h) < 70:
            f = int(round(np.clip(0.2 * min(w, h), 6, 14)))
    fx, fy = (f, f) if np.isscalar(f) else f                    # (stile, rail) - מנוע 2: מגירה, מסגרת לפי הגובה
    fx, fy = int(round(fx)), int(round(fy))
    b = max(2, int(round(min(min(fx, fy) * 0.22 * bevel_k, 0.4 * min(fx, fy)))))   # מנוע 21: צר = אותו כרסום
    Hl = np.zeros((h, w), np.float32)
    x0, y0, x1, y1 = fx, fy, w - fx, h - fy
    if x1 - x0 < 6 or y1 - y0 < 6:
        return (S, Hl) if hl else S
    S[y0:y1, x0:x1] = 0.965
    for i in range(b):
        t = i / b
        S[y0 + i, x0 + i:x1 - i] = 0.62 + 0.25 * t
        S[y1 - 1 - i, x0 + i:x1 - i] = 1.10 - 0.08 * t
        S[y0 + i:y1 - i, x0 + i] = 0.80 + 0.12 * t
        S[y0 + i:y1 - i, x1 - 1 - i] = 1.04 - 0.05 * t
        Hl[y1 - 1 - i, x0 + i:x1 - i] = 1.0 - 0.6 * t          # the bevel that faces up catches the ceiling
        Hl[y0 + i:y1 - i, x1 - 1 - i] = np.maximum(Hl[y0 + i:y1 - i, x1 - 1 - i], 0.45 - 0.3 * t)
    Hl[0:2, :] = np.maximum(Hl[0:2, :], 0.5)                    # the top edge of the frame
    S[y0, x0:x1] *= 0.85
    S[y0:y1, x0] *= 0.92
    S[0, :] *= 0.92
    S[:, 0] *= 0.95
    S[-1, :] *= 1.03
    S = cv2.GaussianBlur(S, (0, 0), 0.6)
    return (S, cv2.GaussianBlur(Hl, (0, 0), 0.7)) if hl else S


GHOST_K = 0.10
# מנוע 1 + מנוע 2 (13.11, החלטה משותפת): שייקר כמו בייצור.  קנה המידה: גובה עמודת הארון (החזית והמגירות שמעליה/
# מתחתיה בקבוצה) = 720 מ"מ.  דלת: מסגרת 65 מ"מ (דלת צרה מ־208 מ"מ – חלקה).  מגירה: צדדים 65 מ"מ (עד 20% מהרוחב),
# עליון/תחתון 16% מהגובה (22-65 מ"מ); מגירה נמוכה מ־120 מ"מ – חלקה.  (tiles.shaker_frame של מנוע 2, אותם מספרים)
SHAKER_COL_MM = 720.0
SHAKER_SPEC = dict(frame_mm=65.0, drawer_min_mm=22.0, drawer_frac=0.16, slab_below_mm=120.0)
# מנוע 21 (22.11, יובל 21.11 "כן", תור 1000/1005): סגנון שלישי "שייקר צר" – אותו שייקר, מסגרת 45 מ"מ (~2/3 מ־65).
# דלת צרה מ־3.2 x 45 = 144 מ"מ – חלקה (כמו בשייקר); מגירה: צדדים עד 20% מהרוחב, עליון/תחתון 16% מהגובה (18-45 מ"מ).
SHAKER_STYLES = {"shaker": 65.0, "shaker_narrow": 45.0}
SHAKER_SHEEN = 0.035      # additive light on the lit bevel (x the front's light) - it is what shows on dark paint


def shaker_frame_mm(w_mm, h_mm, kind, frame_mm=None):
    F = float(frame_mm or SHAKER_SPEC["frame_mm"])
    if kind == "drawer":
        if h_mm < SHAKER_SPEC["slab_below_mm"]:
            return None
        dmin = SHAKER_SPEC["drawer_min_mm"] * min(1.0, F / SHAKER_SPEC["frame_mm"])
        return float(min(F, 0.2 * w_mm)), float(np.clip(SHAKER_SPEC["drawer_frac"] * h_mm, dmin, F))
    if kind == "panel" or min(w_mm, h_mm) < 3.2 * F:
        return None
    return F, F


def shaker_frames(recs, frame_mm=None):
    """frame (stile, rail) in px of each front's own door space, or None = stays slab.  Scale from the cabinet column
    the front sits in: the fronts of its group stacked above/below it = SHAKER_COL_MM."""
    out = {}
    items = []
    for r in recs:
        q = np.asarray(r["q"], float)
        w = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
        h = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
        items.append((r["f"]["id"], r["f"].get("group"), r["f"].get("kind"), q, w, h))
    for fid, g, kind, q, w, h in items:
        if kind == "panel":
            continue
        x0, x1 = q[:, 0].min(), q[:, 0].max()
        me = (q[:, 1].min(), q[:, 1].max())
        ys = []
        for fid2, g2, k2, q2, w2, h2 in items:
            if fid2 == fid or g2 != g or k2 == "panel":
                continue
            ox = min(x1, q2[:, 0].max()) - max(x0, q2[:, 0].min())
            if ox >= 0.5 * min(x1 - x0, q2[:, 0].max() - q2[:, 0].min()):
                ys.append((q2[:, 1].min(), q2[:, 1].max()))
        col = [me]
        for a, b in sorted(ys, key=lambda t: abs((t[0] + t[1]) / 2 - (me[0] + me[1]) / 2)):
            c0, c1 = min(c[0] for c in col), max(c[1] for c in col)
            if a <= c1 + 0.08 * (c1 - c0) and b >= c0 - 0.08 * (c1 - c0):
                col.append((a, b))
        Hc = max(c[1] for c in col) - min(c[0] for c in col)
        if kind != "drawer":                                    # a tall pantry column is not the base scale
            Hc = min(Hc, 1.6 * max(h, 1))
        ppmm = Hc / SHAKER_COL_MM
        fr = shaker_frame_mm(w / ppmm, h / ppmm, kind if kind in ("drawer", "panel") else "door", frame_mm)
        if fr is None:
            out[fid] = None
        else:
            out[fid] = (max(4.0, fr[0] * ppmm), max(4.0, fr[1] * ppmm))
    return out


def door_warp(quad, shape, img_shape):
    w, h = shape
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    return cv2.getPerspectiveTransform(src, np.float32(quad))


# ---- joints: a clean gap line on every side ------------------------------------------------------
# RULER-APP (T-010 fix4, owner 2026-12-15): no darkening on a front's OUTER sides and no top-edge highlight. Both drew
# a band 1-2 px inside the front's edge that is not in the photo (outer sides x0.71, a light row ~2.4 px in, which
# also showed as a white streak along a bright bevel). Joints between fronts (shared sides) keep their dark line.
RULER_EDGE_OUTER_LINE = False      # Yuval's original: True (outer sides get a softer joint line, depth 0.5*(1+gap))
RULER_EDGE_HIGHLIGHT = False       # Yuval's original: True (faint light on the top edge, cfg edge_highlight)
# RULER-APP (T-128, D-286): a seam whose gap the map measured ("seam_gaps", engine/seam_gap.py; only entries the
# server's allow-list kept reach here) keeps the photo's own gap (cloud/providers.keep_seam_gaps), so its sides get no
# synthetic joint line beside it. Yuval's original: no such map key (every shared side gets the line).
RULER_SEAM_GAP_NO_JOINT = True


def _edge_profile(q, x0, y0, W_, H_, shared_sides, gap, hl):
    """Multiplier from the distance to each side of the quad: a dark joint line at the side itself, a soft
    roll-off over ~2 px, a faint highlight on the top edge."""
    ys, xs = np.mgrid[0:H_, 0:W_].astype(np.float32)
    xs += x0 + 0.5
    ys += y0 + 0.5
    c = q.mean(0)
    prof = np.ones((H_, W_), np.float32)
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        v = b - a
        n = np.array([-v[1], v[0]]) / max(np.linalg.norm(v), 1e-6)
        if np.dot(c - a, n) < 0:
            n = -n
        d = (xs - a[0]) * n[0] + (ys - a[1]) * n[1]           # distance inside the front, px
        if i not in shared_sides and not RULER_EDGE_OUTER_LINE:  # RULER-APP: outer side, no line
            if i == 0 and hl > 0 and RULER_EDGE_HIGHLIGHT:
                prof *= 1 + hl * np.exp(-((d - 2.4) / 0.9) ** 2)
            continue
        depth = gap if i in shared_sides else 0.5 * (1 + gap)   # outer sides: softer line
        p = np.ones_like(d)
        p = np.where(d < 0.7, depth, p)
        r = (d - 0.7) / 1.6
        p = np.where((d >= 0.7) & (d < 2.3), depth + (1 - depth) * np.clip(r, 0, 1) ** 0.8, p)
        if i == 0 and hl > 0 and RULER_EDGE_HIGHLIGHT:          # top edge catches the light (RULER-APP: off)
            p = p * (1 + hl * np.exp(-((d - 2.4) / 0.9) ** 2))
        prof *= p
    return prof


# ---- neighbours: fronts of one group that touch side by side or one above the other --------------
def _neighbour_pairs(items, gap=25.0, share=0.3):
    """items: (id, group, quad).  Two fronts are neighbours when their outlines are within `gap` px on one axis
    and overlap by >= `share` of the smaller one on the other axis."""
    out = []
    for i, (ia, ga, qa) in enumerate(items):
        qa = np.asarray(qa, float)
        for ib, gb, qb in items[i + 1:]:
            if ga != gb:
                continue
            qb = np.asarray(qb, float)
            ax0, ax1, ay0, ay1 = qa[:, 0].min(), qa[:, 0].max(), qa[:, 1].min(), qa[:, 1].max()
            bx0, bx1, by0, by1 = qb[:, 0].min(), qb[:, 0].max(), qb[:, 1].min(), qb[:, 1].max()
            gx = max(ax0 - bx1, bx0 - ax1)
            gy = max(ay0 - by1, by0 - ay1)
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            side = gx < gap and oy >= share * min(ay1 - ay0, by1 - by0)
            stack = gy < gap and ox >= share * min(ax1 - ax0, bx1 - bx0)
            if side or stack:
                out.append((ia, ib))
    return out


# ---- שלב 1-2 (11.11): strips, plinths, seams ------------------------------------------------------------
def _extras(spec):
    """The new map elements, as polygons: entries of "fronts" with "type": "strip" / "plinth" (their quad, from
    four lines like any front) and entries of "surfaces" (a free polygon "poly", optional "holes")."""
    out = []
    for f in spec.get("fronts", []) or []:
        t = f.get("type", "front")
        if t in ("strip", "plinth") and f.get("quad") is not None:
            out.append(dict(f, type=t, poly=np.asarray(f["quad"], float), holes=[]))
    for s_ in spec.get("surfaces", []) or []:
        t = s_.get("type", "strip")
        if t in ("strip", "plinth") and s_.get("poly") is not None and len(s_["poly"]) >= 3:
            out.append(dict(s_, type=t, poly=np.asarray(s_["poly"], float),
                            holes=[np.asarray(h, float) for h in (s_.get("holes") or []) if len(h) >= 3]))
    return out


def extra_mask(shape, spec):
    """Pixels the new elements may change (strips with finish "paint", plinths that are not "keep", automatic
    seams) - for export_web's before/after mask.  None when the map has none of them (old maps: unchanged)."""
    ex = [e for e in _extras(spec) if not (e["type"] == "strip" and e.get("finish") == "keep")
          and not (e["type"] == "plinth" and e.get("plinth", "auto") == "keep")]
    n = int((spec.get("config") or {}).get("seams", 0) or 0)
    if not ex and n <= 0:
        return None
    m = _poly_full([e["poly"] for e in ex], shape) > 0 if ex else np.zeros(shape[:2], bool)
    if n > 0:                                                   # seams lie between fronts, at most n px from them
        fr = [f["quad"] for f in spec["fronts"] if f.get("type", "front") == "front"]
        fm = (_poly_full(fr, shape) > 0).astype(np.uint8)
        k = 2 * int(np.ceil(n / 2.0)) + 3
        m |= cv2.dilate(fm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))) > 0
    return m


def _luma_E(Y, core, a, sm, rho, joint_px=0):
    """the light on a strip / plinth from the photo itself: its own luminance (3x3 median, then a normalised
    blur inside the element), divided by the reflectance of the old finish. joint_px > 0 (RULER-APP, T-113 point 6,
    plinths only): a grey closing along the rows, 2 x joint_px + 1 wide, first - an old board joint or gap (a thin dark
    line across the plinth) takes the light beside it; wider shade and the plinth's ends are kept"""
    y8 = np.clip(to_srgb(Y) + 0.5, 0, 255).astype(np.uint8)
    y8 = cv2.medianBlur(y8, 3)
    if joint_px > 0:
        y8 = cv2.morphologyEx(y8, cv2.MORPH_CLOSE, np.ones((1, 2 * int(joint_px) + 1), np.uint8))
    ym = to_lin(y8).astype(np.float32)
    cm = core.astype(np.float32)
    Ys, den = _nblur(ym, cm, max(sm, 0.3))
    med = float(np.median(ym[core])) if core.any() else float(np.median(ym))
    Ys = np.where(den > 0.05, Ys, med)
    Ys = np.clip(Ys, 0.1 * med, 2.5 * med)
    return (Ys / np.maximum(rho, 1e-3)).astype(np.float32), med


# RULER-APP (T-084 F2, own_hob_low / own_075418): a recoloured plinth (any plinth rule but "keep") is shaded with its
# OWN old reflectance, not the neighbouring fronts'. Yuval's: the fronts' reflectance (`_near_rho`), so a dark wood
# plinth under light drawers got light = its luma / the drawers' reflectance, a fraction of the room's light, and its
# new black (#202020, L* 12.5) came out at L* ~1. False = Yuval's behaviour.
RULER_PLINTH_OWN_SHADE = True

# RULER-APP (T-088, owner D-243 "until then, make it front color"): a plinth with no rule of its own - no "plinth" key,
# or "auto" (what the plinth engine writes; no screen lets the carpenter choose yet) - takes the FRONT colour ("front"),
# shaded from its own old light (RULER_PLINTH_OWN_SHADE). "keep" keeps the photographed plinth; "white" / "black" /
# "silver" are Yuval's fixed materials. Yuval's = "auto" (white / silver / black by the paint, a neutral plinth kept).
RULER_PLINTH_DEFAULT = "front"

# RULER-APP (T-088 r2, owner's eye F1 on f3c2018): the own-shade rule above set the plinth's light to the fronts' level
# (0.88-1.14 of the fronts in the render, 0.06-0.32 in the photos): a recessed kick in shade came out as a glowing
# strip. Its light is now the fronts' light x S, with S = its photographed luminance ratio to the fronts (r) after
# taking out the old material's own darkness: r / RULER_PLINTH_MATERIAL, kept within RULER_PLINTH_SHADE (the kick
# always reads darker than the fronts, never black; r3, the owner's option B: cap 0.5, was 0.72). One photo cannot
# split material from shade; the material ratio is a prior (a kick of another material than the fronts is about this
# much darker on its own). Its light ramp inside stays the photo's. None = the T-084 F2 rule (the fronts' level).
RULER_PLINTH_SHADE = (0.35, 0.5)
RULER_PLINTH_MATERIAL = 0.13

# RULER-APP (T-113 b, owner's Formex demo: light wedges at the plinth's ends under the angled side runs, a graphite
# plinth lighter than the fronts): a plinth is never lighter than the fronts above it; in doubt it sits in shade.
# (1) The fronts above may face sideways (an angled run): the T-088 r2 rule skipped side fronts, so the plinth under
# an angled run fell back to the T-084 F2 level (the fronts' own) and its photo light ramp carried one end up to
# 2.5 x that (own_075318 PL3: E max 2.8 vs fronts 1.13). (2) No front above at all: the fronts' level x the upper
# shade bound (RULER_PLINTH_SHADE[1]). (3) Every pixel's light stays <= the light level of the fronts above (the ramp
# inside included). The shade limits and the material prior are unchanged. False = T-088 r3 behaviour.
RULER_PLINTH_NEVER_LIGHTER = True


# RULER-APP (T-091): the grain (the photo's own noise drawn on a new face) is seeded per element from the photo and
# that element's own id and geometry, so adding, moving or removing one part never re-rolls the grain on the others
# (web010: two plinths added re-rolled every front, p95 4 levels; the editor would flicker on every edit). Yuval's:
# one seed from the photo + the whole map, then + the element's index. False = Yuval's behaviour.
RULER_GRAIN_PER_ELEMENT = True


# RULER-APP (T-092, own_075418 N2): a plinth whose top line sits a few px up into the door above took the door's lit
# bottom rows into its light sample, and the blur carried them into the plinth's top rows: a 2-3 px light band under
# the joint. Pixels in the plinth's top PLINTH_TOP_BAND px that are much brighter than the plinth below (more than
# PLINTH_TOP_BRIGHT x its median) are left out of the sample; the plinth's own light fills them. A plinth whose top
# meets the door (no bright rows) is unchanged. False = Yuval's behaviour.
RULER_PLINTH_TOP_BAND = True
PLINTH_TOP_BAND = 4.0
PLINTH_TOP_BRIGHT = 1.6


# RULER-APP (T-113 point 6, owner on the real render: "the paint lets the original gap between the two plinths show
# through"): a plinth's light is its own photographed luminance, so an old board joint (a thin dark line across the
# kick, own_075318 x ~675) came out as a dark stripe in the new colour. Its light is now taken after a grey closing
# along the rows, PLINTH_JOINT_PX each side: dark lines up to 2 x that wide take the light beside them. False = T-113 b.
RULER_PLINTH_JOINT_FILL = True
PLINTH_JOINT_PX = 6

# RULER-APP (T-113 point 1, Ruler T9p r4): the plinth engine may split one plinth into pieces where the fronts'
# bottoms step (each piece meets its own fronts); the pieces keep one "run" id. A plinth's shade (its own-reflectance
# divisor and the never-lighter cap) is measured once over all pieces of its run, as for one plinth, so the pieces do
# not differ (own_075318: the piece under W1 rendered L 79 against 66 beside it). Plinths alone in their run are
# unchanged. False = each piece on its own (T-113 b).
RULER_PLINTH_RUN_LIGHT = True

# RULER-APP (T-113 follow-up r7b, owner's eye on the synced render, own_075318: the plinth carried through the open
# shelf bay came out 92 vs 70 beside the drawer-run plinth and lighter than the fronts above - the photo's kick in the
# bay is lit more and only the fronts' level capped it): a recoloured plinth's columns with no painted front directly
# above (an open bay) are capped at a level ramped along x between the plinth light on the covered columns at each
# side (median of the nearest BAY_CAP_COLS columns; its own under a door or the next plinth's beyond a joint, any
# plinth in the same row; a plinth with no front above at all gives all its columns), so the bay meets both without a step; one side only -> that side's level. Columns under a
# front, plinths with none uncovered and plinths with no front above at all (T-113 b's rule) are unchanged. (r7 first lit the bay plinth with the next plinth's run; a
# shared divisor made separate boards keep their photo difference, own_hob_low PL1 44 vs PL2 62.) False = r6.
RULER_PLINTH_BAY_CAP = True
BAY_CAP_COLS = 30
# RULER-APP (T-129 r3 follow-up, owner rule D-288 "a plinth is never in front of a front"): a plinth never paints over a
# map part of type "panel" (a side panel) where their quads overlap - the panel stands in front. Fronts (type "front",
# any kind incl. "panel") are drawn after the plinths anyway. Yuval's: only appliances, glass and occluders were kept
# out of a plinth. False = as before.
RULER_PLINTH_UNDER_PANELS = True

# RULER-APP (T-148, owner's high-angle photo, PL4 at (1546, 1467): near-white 194-207 where the photo plinth is 27-68,
# lighter than door B11 above it). A plinth's light is its own photo luminance, and its top line may sit a few px up
# into the door above (here 1-6 px along the run-on part of PL4). T-092 drops the bright rows within PLINTH_TOP_BAND px
# of the "top line" from the light sample, but took as top line the side with the smallest y sum: on a steep plinth
# (PL2-PL4 run at 35 deg) that is the short LEFT END, so the band lay along the end, the door's lit edge along the real
# top stayed in the sample, and the plinth's top rows were lit up to the run's cap (the fronts' level, here 2.2 x the
# plinth's own body light). RULER_PLINTH_TOP_SIDE: the top line is the side that faces up (its outward normal points
# most upwards); a level or gently sloped plinth gets the same side as before. False = T-092's pick.
RULER_PLINTH_TOP_SIDE = True
# RULER_PLINTH_BODY_CAP (backstop, the "never far lighter than its own body" half): no recoloured plinth pixel's light
# is above PLINTH_BODY_BRIGHT x its body light nearby, the median light of its sample pixels over the PLINTH_BODY_COLS
# columns around it (T-092's own "much brighter than the plinth" ratio and the bay cap's window: no new number). A
# plinth lit evenly down its height, and any light ramp along the run, is unchanged. False = as before.
RULER_PLINTH_BODY_CAP = True
PLINTH_BODY_BRIGHT = PLINTH_TOP_BRIGHT
PLINTH_BODY_COLS = BAY_CAP_COLS


def _plinth_body_cap(E, core, sample=None):
    """RULER-APP (T-148): E (a plinth window's light) with every core pixel held to PLINTH_BODY_BRIGHT x the median
    light of the sample pixels (default: core) in the PLINTH_BODY_COLS columns around it. Returns (E, pixels held)."""
    sample = core if sample is None else sample
    n = E.shape[1]
    h = PLINTH_BODY_COLS // 2
    cols = np.where(core.any(0))[0]
    if cols.size == 0 or sample.sum() < 4:
        return E, 0
    cap = np.full(n, np.inf, np.float32)
    for c in cols:
        a, b = max(c - h, 0), min(c + h + 1, n)
        v = E[:, a:b][sample[:, a:b]]
        if v.size:
            cap[c] = PLINTH_BODY_BRIGHT * float(np.median(v))
    over = core & (E > cap[None, :])
    k = int(over.sum())
    if not k:
        return E, 0
    return np.where(over, np.broadcast_to(cap[None, :], E.shape), E).astype(np.float32), k


def _top_side(q):
    """RULER-APP (T-148): index k of the polygon side q[k] -> q[k+1] whose outward normal points most upwards
    (image y down), the longer side on a tie."""
    n = len(q)
    area2 = sum(q[i][0] * q[(i + 1) % n][1] - q[(i + 1) % n][0] * q[i][1] for i in range(n))
    sgn = 1.0 if area2 > 0 else -1.0
    best, key = 0, None
    for i in range(n):
        d = q[(i + 1) % n] - q[i]
        ln = float(np.hypot(*d))
        if ln < 1e-6:
            continue
        ny = -sgn * d[0] / ln                              # outward normal's y (clockwise on screen when area2 > 0)
        kk = (round(ny, 6), -ln)
        if key is None or kk < key:
            best, key = i, kk
    return best


def _plinth_top_sample(Yw, core, poly, x0, y0):
    """core without the plinth's bright top rows (see RULER_PLINTH_TOP_BAND)."""
    q = np.asarray(poly, float)
    n = len(q)
    k = min(range(n), key=lambda i: q[i][1] + q[(i + 1) % n][1])           # the top edge: the highest of the sides
    if RULER_PLINTH_TOP_SIDE:                              # RULER-APP (T-148): the side that faces up
        k = _top_side(q)
    p0, p1 = q[k] - (x0, y0), q[(k + 1) % n] - (x0, y0)
    d = p1 - p0
    ln = float(np.hypot(*d))
    if ln < 1e-6:
        return core
    yy, xx = np.mgrid[0:core.shape[0], 0:core.shape[1]].astype(np.float32)
    dist = np.abs((xx - p0[0]) * d[1] - (yy - p0[1]) * d[0]) / ln
    band = core & (dist <= PLINTH_TOP_BAND)
    rest = core & ~band
    if rest.sum() < 4 or not band.any():
        return core
    lim = PLINTH_TOP_BRIGHT * float(np.median(Yw[rest]))
    out = core & ~(band & (Yw > lim))
    return out if out.sum() >= 4 else core


def _photo_key(img):
    h = hashlib.blake2b(digest_size=8)
    h.update(repr(img.shape).encode())
    h.update(np.ascontiguousarray(img).data)
    return h.hexdigest()


def _grain_seed(photo_key, eid, geom, fallback):
    """the grain seed of one element: photo + its id + its geometry (rounded to 0.01 px); `fallback` (Yuval's
    seed + index) when the switch is off"""
    if not RULER_GRAIN_PER_ELEMENT or photo_key is None:
        return fallback
    g = np.round(np.asarray(geom, float), 2).tolist() if geom is not None else None
    h = hashlib.blake2b(digest_size=8)
    h.update(json.dumps([photo_key, str(eid), g], default=str).encode())
    return int(h.hexdigest()[:8], 16)


def _plinth_own_rho(recs, g, med):
    """the plinth's own old reflectance: its photographed luminance (median, linear) over the light level of the
    painted fronts of its group (their median `Elevel`, i.e. the light they receive); its shading inside stays its
    own (`_luma_E` divides its own luminance by this one number). None when no front of the group has a level."""
    lv = [float(r["Elevel"]) for r in recs if r.get("g") == g and not r.get("side") and r.get("Elevel")]
    if not lv:
        lv = [float(r["Elevel"]) for r in recs if not r.get("side") and r.get("Elevel")]
    if not lv or med <= 0:
        return None
    return float(np.clip(med / max(float(np.median(lv)), 1e-4), 0.01, 0.95))


def _plinth_near(recs, Y, win, med, side_ok=False):
    """RULER-APP (T-088 r2): the painted fronts just above a plinth (their box overlaps it sideways and ends within
    3 plinth heights above its top): (r, level) = the plinth's photographed luminance over theirs (medians, linear) and
    their light level (median `Elevel`). None when no such front has a level."""
    x0, y0, x1, y1 = win
    h = max(y1 - y0, 8)
    H, W = Y.shape[:2]
    sel = []
    for r in recs:
        if (r.get("side") and not side_ok) or not r.get("Elevel"):   # T-113 b: side fronts with side_ok
            continue
        q = np.asarray(r["q"], float)
        qx0, qy0 = q.min(0)
        qx1, qy1 = q.max(0)
        if min(qx1, x1) - max(qx0, x0) < 0.25 * min(qx1 - qx0, x1 - x0) or not (y0 - 3 * h <= qy1 <= y1):
            continue
        sel.append(r)
    if not sel or med <= 0:
        return None
    allq = np.concatenate([np.asarray(r["q"], float) for r in sel])
    X0, Y0, X1, Y1 = _bbox(allq, (H, W), 0, 1)
    m = _fill_win([r["q"] for r in sel], X0, Y0, X1 - X0, Y1 - Y0) > 200
    if m.sum() < 50:
        return None
    yf = float(np.median(Y[Y0:Y1, X0:X1][m]))
    return med / max(yf, 1e-6), float(np.median([float(r["Elevel"]) for r in sel]))


def _plinth_shade(recs, Y, win, g, med):
    """RULER-APP (T-084 F2 / T-088 r2 / T-113 b, moved here unchanged for T-113 point 1): a recoloured plinth's own
    reflectance (the divisor of its photo luminance), the cap on its light (the fronts above) and its report entry,
    from its window and its median luminance."""
    rho_own = _plinth_own_rho(recs, g, med)
    near = _plinth_near(recs, Y, win, med) if RULER_PLINTH_SHADE is not None else None
    why = None
    if near is None and RULER_PLINTH_NEVER_LIGHTER and RULER_PLINTH_SHADE is not None:   # T-113 b
        near = _plinth_near(recs, Y, win, med, side_ok=True)
        why = "side fronts"
        if near is None:                                             # in doubt: in shade
            lv = [float(r["Elevel"]) for r in recs if r.get("Elevel")]
            if lv and med > 0:
                near = (RULER_PLINTH_MATERIAL * RULER_PLINTH_SHADE[1], float(np.median(lv)))
                why = "no front above"
    lev_cap, shade_rep = None, None
    if near is not None:                                             # RULER-APP (T-088 r2)
        r_ph, lev = near
        s_ = float(np.clip(r_ph / RULER_PLINTH_MATERIAL, *RULER_PLINTH_SHADE))
        rho_own = med / max(s_ * lev, 1e-6)
        shade_rep = dict(r=round(r_ph, 3), s=round(s_, 3), **({"by": why} if why else {}))
        lev_cap = lev
        if RULER_PLINTH_NEVER_LIGHTER and why is None:              # T-113 b: side fronts above count too
            n2 = _plinth_near(recs, Y, win, med, side_ok=True)
            if n2 is not None:
                lev_cap = min(lev_cap, n2[1])
    return rho_own, lev_cap, shade_rep


def _front_cols(quads_, core, x0, y0):
    """RULER-APP (T-113 r7b): per column of a plinth window, True where a map front stands directly above (painted or
    kept as photographed; its box spans the column and its bottom lies within 3 plinth heights above the plinth's top
    there, as _plinth_near). quads_: the fronts' quads."""
    n = core.shape[1]
    out = np.zeros(n, bool)
    rows = np.where(core.any(0), core.argmax(0), -1)
    hgt = core.sum(0)
    for q in quads_:
        q = np.asarray(q, float)
        qx0, qy0 = q.min(0)
        qx1, qy1 = q.max(0)
        c0, c1 = max(int(np.ceil(qx0)) - x0, 0), min(int(np.floor(qx1)) - x0 + 1, n)
        for cx in range(c0, c1):
            if rows[cx] < 0:
                continue
            top = y0 + rows[cx]
            if top - 3 * max(int(hgt[cx]), 8) <= qy1 <= top + 0.5 * max(int(hgt[cx]), 8):
                out[cx] = True
    return out


def _plinth_run_shade(img, Y, recs, g, prot, sm, jpx, pieces):
    """RULER-APP (T-113 point 1): _plinth_shade over all pieces of one plinth run - their union window, their union
    outline (minus protected pixels, without each piece's bright top rows) and its median luminance."""
    polys = [p["poly"] for p in pieces]
    x0, y0, x1, y1 = _bbox(np.concatenate([np.asarray(q, float) for q in polys]), img.shape, 2, 3)
    a = _fill_win(polys, x0, y0, x1 - x0, y1 - y0).astype(np.float32) / 255
    a *= 1 - prot[y0:y1, x0:x1]
    core = a > 0.5
    core_e = np.zeros_like(core)
    for q in polys:
        cq = core & (_fill_win([q], x0, y0, x1 - x0, y1 - y0) > 127)
        core_e |= _plinth_top_sample(Y[y0:y1, x0:x1], cq, q, x0, y0) if RULER_PLINTH_TOP_BAND else cq
    if core_e.sum() < 4:
        return None, None, None
    _, med = _luma_E(Y[y0:y1, x0:x1], core_e, a, sm, 1.0, jpx)
    return _plinth_shade(recs, Y, (x0, y0, x1, y1), g, med)


def _plinth_bay_cap(out, quads_, rep):
    """RULER-APP (T-113 r7b): see RULER_PLINTH_BAY_CAP. Changes the recoloured plinths' E in place (bay columns only)."""
    pl = [r for r in out if r.get("mode") is not None]
    prof = []
    for r in pl:
        x0, y0, x1, y1 = r["win"]
        core = r["a"] > 0.5
        cols = _front_cols(quads_, core, x0, y0) & core.any(0)
        src = cols if cols.any() else core.any(0)        # a plinth with no front above: its own light is the side
        ce = np.array([float(np.median(r["E"][core[:, c], c])) if src[c] else np.nan for c in range(core.shape[1])])
        prof.append((r, core, cols, src, ce))
    for r, core, cols, _, _ in prof:
        x0, y0, x1, y1 = r["win"]
        bay = core.any(0) & ~cols
        if not bay.any() or not cols.any():              # a plinth with no front above at all: T-113 b's rule
            continue
        h = max(y1 - y0, 8)
        xs, vs = [], []
        for r2, c2, _, k2, e2 in prof:
            a0, b0, a1, b1 = r2["win"]
            if b1 < y0 - h or b0 > y1 + h or not k2.any():
                continue
            idx = np.where(k2)[0]
            xs.append(idx + a0)
            vs.append(e2[idx])
        if not xs:
            continue
        xs, vs = np.concatenate(xs), np.concatenate(vs)
        o = np.argsort(xs)
        xs, vs = xs[o], vs[o]
        n_ = BAY_CAP_COLS
        for c in np.where(bay)[0]:
            X = x0 + c
            i = int(np.searchsorted(xs, X))
            left = (float(xs[i - 1]), float(np.median(vs[max(0, i - n_):i]))) if i > 0 else None
            right = (float(xs[i]), float(np.median(vs[i:i + n_]))) if i < len(xs) else None
            if left and right:
                t = (X - left[0]) / max(right[0] - left[0], 1.0)
                ref = left[1] + (right[1] - left[1]) * t
            else:
                ref = (left or right)[1]
            col = r["E"][:, c]
            r["E"][:, c] = np.minimum(col, np.float32(ref))
        if isinstance(rep.get(r["id"]), dict):
            rep[r["id"]]["bay_cols"] = int(bay.sum())


def _near_rho(recs, RHO, win, shape, g0, pad=60):
    """per pixel: the reflectance of the old finish of the nearest painted fronts (inverse-square distance weights
    over the groups, in log), and the group that dominates the window"""
    x0, y0, x1, y1 = win
    H, W = shape[:2]
    X0, Y0, X1, Y1 = max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, W), min(y1 + pad, H)
    num = np.zeros((y1 - y0, x1 - x0), np.float32)
    den = np.zeros_like(num)
    best, bw = g0, -1.0
    front = [r for r in recs if not r.get("side")] or recs          # end panels have their own light: not a guide
    for g in sorted({r["g"] for r in front}):
        m = np.zeros((Y1 - Y0, X1 - X0), np.uint8)
        for r in front:
            if r["g"] != g:
                continue
            m = np.maximum(m, (_fill_win([r["q"]], X0, Y0, X1 - X0, Y1 - Y0) > 127).astype(np.uint8))
        if not m.any():
            dist = np.full((y1 - y0, x1 - x0), 1e4, np.float32)
        else:
            dist = cv2.distanceTransform(1 - m, cv2.DIST_L2, 3)[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0]
        w = 1.0 / (dist + 8.0) ** 2
        num += w * np.log(max(RHO.get(g, 0.04), 1e-4))
        den += w
        if float(w.sum()) > bw:
            best, bw = g, float(w.sum())
    return np.exp(num / np.maximum(den, 1e-12)).astype(np.float32), best


def _prepare_extras(img, spec, extras, recs, cfg, Y, lin, occ, RHO, light, info, seed, photo_key=None):
    X = dict(X_DEFAULTS)
    X.update({k: v for k, v in cfg.items() if k in X_DEFAULTS})
    H, W = img.shape[:2]
    app = [f["quad"] for f in spec["fronts"] if f.get("type") in ("appliance", "glass")]
    prot = np.maximum(_poly_full(app, img.shape), occ) if app else occ    # never on an appliance, glass, occluder
    pan = [f["quad"] for f in spec["fronts"] if f.get("type") == "panel" and f.get("quad") is not None] \
        if RULER_PLINTH_UNDER_PANELS else []
    prot_pl = np.maximum(prot, _poly_full(pan, img.shape)) if pan else prot   # D-288: plinths, also never on a panel
    g0 = next(iter(light))
    out, rep = [], {}
    done = np.zeros((H, W), bool)
    run_n, run_shade = {}, {}                                   # RULER-APP (T-113 point 1): pieces per plinth run
    for e in extras:
        if e["type"] == "plinth" and (e.get("run") or e.get("split_from")) is not None:
            k_ = e.get("run") or e.get("split_from")
            run_n[k_] = run_n.get(k_, 0) + 1
    for i, e in enumerate(extras):
        if e["type"] == "strip" and e.get("finish") == "keep":
            continue
        mode = None
        if e["type"] == "plinth":
            mode = str(e.get("plinth", RULER_PLINTH_DEFAULT))   # RULER-APP (T-088): Yuval's default "auto"
            if mode == "auto":
                mode = RULER_PLINTH_DEFAULT
            if mode == "keep":
                rep[e.get("id", "plinth%d" % i)] = "keep"
                continue
        x0, y0, x1, y1 = _bbox(e["poly"], img.shape, 2, 3)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        a = _fill_win([e["poly"]], x0, y0, x1 - x0, y1 - y0).astype(np.float32) / 255
        if e["holes"]:
            a *= 1 - _fill_win(e["holes"], x0, y0, x1 - x0, y1 - y0).astype(np.float32) / 255
        a *= 1 - (prot_pl if e["type"] == "plinth" else prot)[y0:y1, x0:x1]
        core = a > 0.5
        if core.sum() < 4:
            continue
        g = e.get("group", "auto")
        sm = float(e.get("smooth", X["plinth_smooth"] if mode else X["strip_smooth"]))
        if "reflectance" in e:
            rho_px = rho = float(e["reflectance"])
            g = g if g in light else g0
        elif g in light:
            rho_px = rho = float(RHO.get(g, cfg.get("reflectance", 0.04)))
        else:
            # "auto" (default): the old finish of the nearest fronts - a frame next to a dark base door gets the base
            # run's exposure, next to an upper door the uppers' (smooth: no step inside one surface)
            rho_px, g = _near_rho(recs, RHO, (x0, y0, x1, y1), img.shape, g0)
            rho = float(np.exp(np.median(np.log(rho_px[core]))))
        core_e = core                                         # RULER-APP (T-092): the sample without bright top rows
        if RULER_PLINTH_TOP_BAND and mode is not None:
            core_e = _plinth_top_sample(Y[y0:y1, x0:x1], core, e["poly"], x0, y0)
        jpx = PLINTH_JOINT_PX if (RULER_PLINTH_JOINT_FILL and mode is not None) else 0   # T-113 point 6
        E, med = _luma_E(Y[y0:y1, x0:x1], core_e, a, sm, rho_px, jpx)
        shade_rep = None
        if RULER_PLINTH_OWN_SHADE and mode is not None and "reflectance" not in e:   # RULER-APP (T-084 F2)
            rk = e.get("run") or e.get("split_from")
            if RULER_PLINTH_RUN_LIGHT and rk is not None and run_n.get(rk, 0) > 1:   # T-113 point 1: the whole run
                if rk not in run_shade:
                    run_shade[rk] = _plinth_run_shade(img, Y, recs, g, prot_pl, sm, jpx,
                                                      [x for x in extras if x["type"] == "plinth"
                                                       and (x.get("run") or x.get("split_from")) == rk])
                rho_own, lev_cap, shade_rep = run_shade[rk]
                shade_rep = dict(shade_rep, run=str(rk)) if shade_rep is not None else {"run": str(rk)}
            else:
                rho_own, lev_cap, shade_rep = _plinth_shade(recs, Y, (x0, y0, x1, y1), g, med)
            if rho_own is not None:
                rho_px = rho = rho_own
                E, med = _luma_E(Y[y0:y1, x0:x1], core_e, a, sm, rho_own, jpx)
            if RULER_PLINTH_NEVER_LIGHTER and lev_cap is not None:          # T-113 b: never above the fronts' light
                capped = int((E[core] > lev_cap).sum())
                E = np.minimum(E, np.float32(lev_cap)).astype(np.float32)
                if capped and shade_rep is not None:
                    shade_rep["capped_px"] = capped
        if RULER_PLINTH_BODY_CAP and mode is not None:                       # RULER-APP (T-148)
            E, held = _plinth_body_cap(E, core, core_e)
            if held:
                shade_rep = dict(shade_rep or {}, body_capped_px=held)
        rec = dict(id=e.get("id", "x%d" % i), type=e["type"], kind=e.get("kind"), win=(x0, y0, x1, y1), a=a, E=E,
                   rho=rho, g=g, Elevel=float(med / max(rho, 1e-3)), mode=mode)
        if mode is not None:
            px = img[y0:y1, x0:x1][core].astype(np.float32)
            labp = cv2.cvtColor((np.median(px, 0) / 255.0).reshape(1, 1, 3).astype(np.float32), cv2.COLOR_BGR2LAB)[0, 0]
            chroma = float(np.hypot(labp[1], labp[2]))
            rec["old"] = dict(L=round(float(labp[0]), 1), C=round(chroma, 1))
            if mode == "auto" and chroma < X["plinth_chroma"]:
                rep[rec["id"]] = dict(rec["old"], mode="auto->keep")   # neutral plinth: left exactly as it is
                continue
            # brushed aluminium: fine streaks along the plinth (its longest side)
            q = np.asarray(e["poly"], float)
            (_, _), (rw, rh), ang = cv2.minAreaRect(q.astype(np.float32))
            th = np.deg2rad(ang if rw >= rh else ang + 90)
            u = np.array([np.cos(th), np.sin(th)])
            rng = np.random.default_rng(_grain_seed(photo_key, "brush:" + str(e.get("id", i)), e["poly"], seed + 7919 + i))
            n_ = rng.standard_normal((y1 - y0, x1 - x0)).astype(np.float32)
            kl = 31
            ker = np.zeros((kl, kl), np.float32)
            c_ = (kl - 1) / 2
            cv2.line(ker, (int(round(c_ - u[0] * c_)), int(round(c_ - u[1] * c_))),
                     (int(round(c_ + u[0] * c_)), int(round(c_ + u[1] * c_))), 1.0, 1, cv2.LINE_AA)
            ker /= max(ker.sum(), 1e-6)
            br = cv2.filter2D(n_, -1, ker)
            br = br / max(float(br.std()), 1e-6)
            rec["brush"] = (1 + X["plinth_brush"] * np.clip(br, -2.5, 2.5)).astype(np.float32)
            rep[rec["id"]] = dict(rec["old"], mode=mode, **({"shade": shade_rep} if shade_rep else {}))
        rng = np.random.default_rng(_grain_seed(photo_key, "x:" + str(e.get("id", i)), e["poly"], seed + 5003 + i))
        rec["noise"] = cv2.GaussianBlur(rng.standard_normal((y1 - y0, x1 - x0)).astype(np.float32), (0, 0), 0.55)
        done[y0:y1, x0:x1] |= core
        out.append(rec)
    if RULER_PLINTH_BAY_CAP and RULER_PLINTH_OWN_SHADE:              # RULER-APP (T-113 r7b): open-bay columns
        _plinth_bay_cap(out, [f["quad"] for f in spec["fronts"] if f.get("quad") is not None and
                              (f.get("type", "front") == "front" or f.get("keep_original"))], rep)   # kept: still a front
    # automatic seams: pixels between two fronts of one group (at most "seams" px apart) that no element covers -
    # the gap or the narrow strip between them keeps its own light, in the new colour
    n = int(cfg.get("seams", 0) or 0)
    if n > 0:
        r_ = int(np.ceil(n / 2.0))
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r_ + 1, 2 * r_ + 1))
        allf = np.zeros((H, W), np.float32)
        for r in recs:
            x0, y0, x1, y1 = r["win"]
            allf[y0:y1, x0:x1] = np.maximum(allf[y0:y1, x0:x1], r["a"] if "a" in r else 0)
        for g in sorted({r["g"] for r in recs}):
            cnt = np.zeros((H, W), np.uint8)
            for r in recs:
                if r["g"] != g:
                    continue
                x0, y0, x1, y1 = r["win"]
                X0, Y0, X1, Y1 = max(x0 - r_ - 1, 0), max(y0 - r_ - 1, 0), min(x1 + r_ + 1, W), min(y1 + r_ + 1, H)
                m = (_fill_win([r["q"]], X0, Y0, X1 - X0, Y1 - Y0) > 127).astype(np.uint8)
                cnt[Y0:Y1, X0:X1] += cv2.dilate(m, k)
            seam = (cnt >= 2) & (allf < 0.5) & (prot < 0.5) & ~done
            if seam.sum() < 4:
                continue
            ys, xs = np.nonzero(seam)
            x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
            core = seam[y0:y1, x0:x1]
            a = core.astype(np.float32)
            gg = g if g in light else g0
            rho = float(RHO.get(gg, cfg.get("reflectance", 0.04)))
            E, med = _luma_E(Y[y0:y1, x0:x1], core, a, 0.8, rho)
            rng = np.random.default_rng(_grain_seed(photo_key, "seams_" + g, (x0, y0, x1, y1), seed + 6007 + len(out)))
            out.append(dict(id="seams_" + g, type="seam", kind="seam", win=(x0, y0, x1, y1), a=a, E=E, rho=rho, g=gg,
                            Elevel=float(med / max(rho, 1e-3)), mode=None,
                            noise=cv2.GaussianBlur(rng.standard_normal((y1 - y0, x1 - x0)).astype(np.float32), (0, 0), 0.55)))
            rep["seams_" + g] = int(seam.sum())
    info["extras"] = rep
    info["extras_n"] = len(out)
    return out


def plinth_material(paint_lin, mode):
    """the plinth for this front colour: white / black / silver (rule of Yuval, 11.11: light -> white, dark ->
    black, in between -> brushed aluminium)"""
    if mode in PLINTH_HEX:
        return mode
    Lp = float(_lab_of(paint_lin)[0])
    if Lp >= X_DEFAULTS["plinth_white_L"]:
        return "white"
    if Lp < X_DEFAULTS["plinth_black_L"]:
        return "black"
    return "silver"


def _paint_extra(prep, x, paint, gloss, out, grain, report):
    cfg = prep["cfg"]
    x0, y0, x1, y1 = x["win"]
    L = prep["light"][x["g"]]
    base, ES = paint, x["E"]
    if x["mode"] == "front":                                 # RULER-APP (T-088, D-243): the front colour itself
        if report is not None:
            report.setdefault("plinth", {})[x["id"]] = "front"
    elif x["mode"] is not None:
        mat = plinth_material(paint, x["mode"])
        base = hex_lin(PLINTH_HEX[mat]).astype(np.float32)
        if mat == "silver":
            ES = ES * x["brush"]
        if report is not None:
            report.setdefault("plinth", {})[x["id"]] = mat
    zero = np.zeros(ES.shape, np.float32)
    newc = _colour(base, L, x["rho"], ES, zero, x["Elevel"], cfg, gloss)
    a = x["a"][:, :, None]
    reg = out[y0:y1, x0:x1]
    out[y0:y1, x0:x1] = newc * a + reg * (1 - a)
    if cfg["grain"] > 0:
        nl, ns, k_hp = prep["noise"]
        lvl = to_srgb(newc @ YW)
        sig = np.interp(lvl, nl, ns) / max(k_hp, 1e-6) * cfg["grain"]
        gw = grain[y0:y1, x0:x1]
        grain[y0:y1, x0:x1] = gw * (1 - x["a"]) + (x["noise"] * sig) * x["a"]


# ---- שלב 3 (11.11): handles - "keep" (default, as before) | "bar" | "none" | "integrated" --------------------
# render(..., handles=...) or map "config": {"handles": ...}; "auto" = default_handles(spec, img).
# Everything here runs only when a mode other than "keep" is asked for: the default path is untouched.
HANDLE_MODES = ("keep", "bar", "none", "integrated")
# מנוע 8 (20.11, יובל 22:00 "ידית אמיתית בהדמיה"): render(..., handles="bar") leaves here the bars it drew, full size -
# A (alpha), C (the bar's sRGB colour), M (the shadow on the door, a multiplier) - so export_web can put them back
# over a render that later steps (magazine, PHOTO_BASE) made without them.  One process = one job: no sharing.
LAST_BAR = None
# מנוע 9 (20.11, יובל 22:44 "בקלפות אין ידית"): a flap of the wall run (a wide U front with no wall front under it)
# gets no handle - neither a bar (_plan_handles) nor a routed pull (groove_plan).  False = as before (export_web sets
# it from switches.json FLAP_NO_HANDLE).
FLAP_NO_HANDLE = False
# מנוע 10 (20.11, יובל 23:05): one place decides where a handle goes - handle_plan.plan (the rules of "מתכנן ידיות 1",
# the numbers in handles.json).  The bar (_plan_handles) and the routed pull (groove_plan) both read it.  False = as
# before (export_web sets it from switches.json HANDLE_PLAN).  LAST_HANDLE_PLAN = the plan of the last bar render.
HANDLE_PLAN = False
LAST_HANDLE_PLAN = None
FLAP_RATIO = 1.3            # width / height of a flap (מנוע 8 flap_targets: מטבח-H G1-G2, מטבח-H 2 F1, מטבח-E U1)


def flap_ids(spec):
    """מנוע 9: the ids of the flaps of the wall run - a U front (not a panel) with width / height >= FLAP_RATIO and no
    other wall front under it.  Needs the loaded spec (quad).  The test of מנוע 8 (flap_targets.glass_targets)."""
    wall = [f for f in spec.get("fronts", []) if str(f.get("group", ""))[:1] in GLASS_GROUPS
            and f.get("kind") != "panel" and f.get("type", "front") in ("front", "glass") and f.get("quad") is not None]

    def box(f):
        q = np.asarray(f["quad"], np.float32)
        w = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
        h = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
        return float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max()), float(w), float(h)
    bx = {id(f): box(f) for f in wall}
    out = []
    for f in wall:
        x0, y0, x1, y1, w, h = bx[id(f)]
        if h <= 0 or w / h < FLAP_RATIO:
            continue
        below = False
        for g in wall:
            if g is f:
                continue
            gx0, gy0, gx1, gy1, _, _ = bx[id(g)]
            ov = min(x1, gx1) - max(x0, gx0)
            if ov > 0.3 * min(x1 - x0, gx1 - gx0) and y1 - 0.25 * h <= gy0 <= y1 + 0.6 * h:
                below = True
                break
        if not below:
            out.append(f.get("id"))
    return out
# מנוע 1 (13.11, יובל מאשר): until the new handles are at our level, every render is handleless by default - clean
# fronts, the old handles and their shadows removed.  "keep" (the client's handles, the render until 12.11) only when
# asked: render(..., handles="keep") or map config "handles": "keep".  "auto" = the old heuristic default_handles.
DEFAULT_HANDLES = "none"
DOT_PATTERN = True       # 15.11 (יובל 21:52, המטבח של מטבח-E): the dot pattern of an old front (aluminium flaps with
                         # pressed dots) stayed as faint grey dots in the render - a repeated small-spot pattern is
                         # old texture, not the photo's shading


def _dots_out(ratio, door, min_spots=25):
    """The old front's dot pattern out of the shading ratio (H x W, ~1).  Small spots that differ from their
    surroundings (|ratio - 1| > 4 %, area 3 .. (2.5 % of the short side)^2 px) are counted inside the door; with at
    least `min_spots` of them it is a pattern, and a grey opening + closing a little larger than the spots removes
    them (bright dot and its dark rim).  Fewer spots (a knot, a real small shadow): the ratio stays as it is - a front
    without such a pattern renders byte-identical."""
    dm = door > 0
    H_, W_ = ratio.shape[:2]
    if dm.sum() < 400:
        return ratio
    amax = (0.025 * min(H_, W_)) ** 2
    found, sizes = 0, []
    for m in ((ratio > 1.04) & dm, (ratio < 0.96) & dm):
        n, _, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
        if n <= 1:
            continue
        a = st[1:, cv2.CC_STAT_AREA]
        w = st[1:, cv2.CC_STAT_WIDTH]
        h = st[1:, cv2.CC_STAT_HEIGHT]
        ok = (a >= 3) & (a <= amax) & (np.maximum(w, h) <= 3 * np.maximum(np.minimum(w, h), 1))
        found += int(ok.sum())
        sizes += list(np.maximum(w, h)[ok])
    if found < min_spots:
        return ratio
    k = int(np.clip(2 * np.median(sizes) + 1, 5, 25)) | 1
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    r = np.clip(ratio, 0, 4).astype(np.float32)
    r = cv2.morphologyEx(cv2.morphologyEx(r, cv2.MORPH_OPEN, se), cv2.MORPH_CLOSE, se)
    return np.where(dm, r, ratio).astype(ratio.dtype)


SEAM_REFINE = True       # 14.11 (יובל, הפינה של שמעיה): geom.refine_seams - a line between two fronts goes onto the real gap
EDGE_SNAP = 2.5          # 14.11 (מטבח שמעיה): geom.snap_edges - a front edge that stops 1-2 px short moves out, px (0 = off)
PROFILE_KINDS = ("profile", "gola", "j", "channel", "handle_profile")   # a strip of these kinds = a pull in the carcass
H_DEFAULTS = dict(
    bar_dark_L=50.0,       # paint L* >= this -> matte black bar; below -> brushed nickel (AC18 92 / P622 87 / AC02 58 /
                           #   P624 54 -> black; AC14 39 / P625 27 -> nickel)
    bar_len_min=160.0, bar_len_max=320.0,   # mm
    bar_fixed=208.0,       # mm (מנוע 8, מחקר ידיות 1: תושבת אחת 192 מ"מ לכל המוטות – 391 / H3018): every bar the same
                           #   length (192 between the holes + the ends); 0 = by the front's size (160-320) as before
    bar_w=12.0,            # mm: the bar's face (a thin 12 x 10 bar)
    bar_d=10.0,            # mm: its depth
    bar_gap=24.0,          # mm: door to the back of the bar (the posts)
    bar_edge=36.0,         # mm: opening edge of a door to the bar's axis
    bar_end=60.0,          # mm: top edge (base door) / bottom edge (wall door) to the bar's end
    drawer_top=60.0,       # mm: top edge of a drawer to the bar's axis (at most half the drawer: then centred)
    waist=1000.0,          # mm above the floor: the bar of a tall door is centred here
    base_h=720.0,          # mm: a base column (worktop to plinth) - the scale of the photo
    plinth_h=100.0,        # mm
    door_w=450.0,          # mm: a door's width when the photo has no base run (scale fallback)
    shadow=0.34,           # depth of the soft shadow the bar casts on the door
    halo=0.12,             # ... and of the soft occlusion right behind the bar
    ao=0.32,               # depth of the contact shadow at the posts
    groove_w=18.0,         # mm: integrated pull - the dark recess along the edge ...
    groove_depth=0.72,     # ... its darkest point (multiplier 1 - this) ...
    lip_w=2.5, lip_gain=0.22,   # ... and the light lip at the edge itself
)
_ALB = {"black": np.array([0.034, 0.035, 0.037], np.float32),      # matte black powder coat (linear BGR)
        "nickel": np.array([0.55, 0.565, 0.57], np.float32)}      # brushed nickel / satin stainless (it mirrors the
                                                                   # bright room: more than a grey paint of its tone)


def _erf(x):
    """numpy erf (Abramowitz-Stegun 7.1.26, |err| < 1.5e-7) - no scipy on the client's machine"""
    s = np.sign(x)
    a = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * a)
    y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-a * a)
    return s * y


def _soft_box(x, a, b, s):
    """a box [a, b] blurred by a Gaussian of sigma s (mm)"""
    k = 1.0 / (np.sqrt(2.0) * max(s, 1e-3))
    return 0.5 * (_erf((x - a) * k) - _erf((x - b) * k))


def _home_front(poly, fq):
    """the front whose quad holds the centroid of a polygon (None: outside every front)"""
    c = np.asarray(poly, np.float32).reshape(-1, 2).mean(0)
    for fid, q in fq.items():
        if cv2.pointPolygonTest(q.astype(np.float32).reshape(-1, 1, 2), (float(c[0]), float(c[1])), False) >= 0:
            return fid
    return None


def _eligible(f):
    """a front that opens (gets a handle): door / drawer, painted, not an end panel"""
    return (f.get("type", "front") == "front" and f.get("kind") in ("door", "drawer") and f.get("facing") != "side"
            and f.get("handle_bar", True) is not False)


def default_handles(spec, img):
    """Default handle option of a photo (stage 3).  Heuristics, in order:
      1. map config "handles_default" (operator) wins;
      2. the map has a pull in the carcass: a strip / surface of kind profile / gola / j / channel (stage 1-2 element,
         e.g. 13:51 GP0-GP3 - the gold J profiles) -> "none";
      3. the share of opening fronts (door / drawer, not side panels, not virtual) that have a handle: a strip of kind
         "handle" (knob / pull traced by the operator), a small occluder traced inside the front, or geom.handle_mask
         (as the engine detects them; fronts with "handles": false are counted only by the first two).
         share >= 0.25 -> "keep" (the client's handles stay, today's render); below -> "none" (handleless fronts:
         tip-on / push, or a profile the map does not name)."""
    cfg = spec.get("config", {}) or {}
    if cfg.get("handles_default") in HANDLE_MODES:
        return cfg["handles_default"]
    if DEFAULT_HANDLES in HANDLE_MODES:                         # 13.11: one default for every lead (see above)
        return DEFAULT_HANDLES
    ex = _extras(spec)
    if any(e["type"] == "strip" and str(e.get("kind", "")).lower() in PROFILE_KINDS for e in ex):
        return "none"
    fronts = [f for f in spec["fronts"] if _eligible(f) and not f.get("virtual")]
    if not fronts:
        return "keep"
    fq = {f["id"]: np.asarray(f["quad"], float) for f in fronts}
    has = set()
    for e in ex:
        if e["type"] == "strip" and e.get("kind") == "handle":
            h = _home_front(e["poly"], fq)
            if h:
                has.add(h)
    polys = []
    for o in spec.get("occluders", []) or []:
        p = np.asarray(o, np.float32).reshape(-1, 2)
        if len(p) < 3:
            continue
        polys.append(p)
        h = _home_front(p, fq)
        if h:
            (_, _), (rw, rh), _ = cv2.minAreaRect(p)
            fa = abs(float(cv2.contourArea(fq[h].astype(np.float32))))
            if abs(float(cv2.contourArea(p))) < max(0.03 * fa, min(0.10 * fa, 3000.0)) and min(rw, rh) < 60:
                has.add(h)
    polys += [e["poly"] for e in ex if e["type"] == "strip" and e.get("finish") == "keep"]
    occ_b = (_poly_full(polys, img.shape) > 0.5) if polys else np.zeros(img.shape[:2], bool)
    for f in fronts:
        if f["id"] in has or f.get("handles", True) is False:
            continue
        if _handle_mask_win(img, fq[f["id"]], f["kind"], occ_b).any():
            has.add(f["id"])
    return "keep" if len(has) >= 0.25 * len(fronts) else "none"


def _edge_y(q, x, top=True):
    a, b = (q[0], q[1]) if top else (q[3], q[2])
    if abs(b[0] - a[0]) < 1e-6:
        return float(min(a[1], b[1]) if top else max(a[1], b[1]))
    return float(a[1] + (x - a[0]) * (b[1] - a[1]) / (b[0] - a[0]))


def _dims(q):
    return (0.5 * (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])),
            0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])))


def _photo_scale(recs, spec, H):
    """px per mm around every front: a base column (top of the highest to the bottom of the lowest base front
    under one x) is base_h mm.  Tall columns (> 1.35 x the median) are not a scale.  Uppers / tall fronts take
    the nearest base column; a photo without a base run: a door is door_w mm wide.  Also the floor line under every
    base column (its lowest front + the plinth), for the waist of tall doors."""
    base = [r for r in recs if r["g"] == "B" and not r.get("side") and not r["virt"] and r["f"].get("kind") != "panel"]
    cols = []
    for r in base:
        x = r["cx"]
        mem = [s for s in base if s["q"][:, 0].min() <= x <= s["q"][:, 0].max()]
        top = min(_edge_y(s["q"], x, True) for s in mem)
        bot = max(_edge_y(s["q"], x, False) for s in mem)
        cols.append((x, bot - top, bot))
    good = []
    if cols:
        med = float(np.median([c[1] for c in cols]))
        good = [c for c in cols if c[1] <= 1.35 * med]
    if good:
        def ppm_at(x):
            d = np.array([abs(c[0] - x) for c in good])
            w = 1.0 / (d + 30.0) ** 2
            return float(np.exp(np.sum(w * np.log([c[1] / H["base_h"] for c in good])) / w.sum()))
    else:
        ws = [_dims(r["q"])[0] for r in recs if r["f"].get("kind") == "door" and not r.get("side")]
        p0 = (float(np.median(ws)) if ws else 300.0) / H["door_w"]

        def ppm_at(x):
            return p0

    def floor_at(x):
        if not cols:
            return None
        c = min(cols, key=lambda c: abs(c[0] - x))
        return c[2] + H["plinth_h"] * ppm_at(x)
    return ppm_at, floor_at


def _vertical(recs, K):
    """the photo's vertical direction (camera axes): the common vanishing point of the fronts' side lines
    (least squares over all fronts - one bad side does not tilt a bar)"""
    Ls = []
    for r in recs:
        q = r["q"]
        for a, b in ((q[0], q[3]), (q[1], q[2])):
            l = np.cross([a[0], a[1], 1.0], [b[0], b[1], 1.0])
            n = np.linalg.norm(l[:2])
            if n > 1e-6 and np.linalg.norm(b - a) > 15:
                Ls.append(l / n * np.sqrt(np.linalg.norm(b - a)))
    if len(Ls) < 2:
        return np.array([0.0, 1.0, 0.0])
    _, _, Vt = np.linalg.svd(np.array(Ls))
    vp = Vt[-1]
    d = np.linalg.inv(K) @ vp
    d /= np.linalg.norm(d)
    if d[1] < 0:
        d = -d
    return d


def _pose(q, K, vdir, ppm):
    """the front's plane, robust to a clipped or skewed quad: the vertical (vdir) and the 3D direction of the top edge
    (the edge's back-projected plane, at right angles to the vertical; the bottom edge joins in when it agrees within
    8 deg).  Depth from the scale (Z = f / ppm at the top-left corner).  Returns r1 (along the width), r2 (down),
    r3 (normal, towards the camera), t (top-left corner, mm) and the extents (width, left / right height) in mm."""
    Ki = np.linalg.inv(K)
    d2 = vdir

    def along(a, b):
        l = np.cross([a[0], a[1], 1.0], [b[0], b[1], 1.0])
        m = K.T @ l
        d = np.cross(m, d2)
        d /= max(np.linalg.norm(d), 1e-12)
        p0, p1 = Ki @ [a[0], a[1], 1.0], Ki @ [b[0], b[1], 1.0]
        if np.dot(d, p1 / p1[2] - p0 / p0[2]) < 0:
            d = -d
        return d
    d1 = along(q[0], q[1])
    d1b = along(q[3], q[2])
    if np.dot(d1, d1b) > np.cos(np.deg2rad(8)):
        d1 = d1 + d1b
        d1 -= np.dot(d1, d2) * d2
        d1 /= np.linalg.norm(d1)
    n = np.cross(d1, d2)
    n /= np.linalg.norm(n)
    w0 = Ki @ [q[0][0], q[0][1], 1.0]
    t = w0 / w0[2] * (K[0, 0] / ppm)
    if np.dot(n, t) > 0:
        n = -n

    def hit(p):
        w = Ki @ [p[0], p[1], 1.0]
        P = w * (np.dot(n, t) / np.dot(n, w))
        return np.dot(P - t, d1), np.dot(P - t, d2)
    c = [hit(p) for p in q]
    Wmm = max(c[1][0] - c[0][0], c[2][0] - c[3][0])
    return d1, d2, n, t, (Wmm, c[3][1] - c[0][1], c[2][1] - c[1][1], c)


def _proj(K, P):
    p = (K @ np.asarray(P, np.float64).T).T
    return p[:, :2] / p[:, 2:3]


def _plane_uv(K, r1, r2, r3, t, z, xs, ys):
    """image pixels -> (u, v) mm on the plane z mm in front of the door"""
    M = K @ np.c_[r1, r2, t + z * r3]
    Mi = np.linalg.inv(M)
    d = Mi[2, 0] * xs + Mi[2, 1] * ys + Mi[2, 2]
    return (Mi[0, 0] * xs + Mi[0, 1] * ys + Mi[0, 2]) / d, (Mi[1, 0] * xs + Mi[1, 1] * ys + Mi[1, 2]) / d


def _door_sides(recs, img_w):
    """opening side of doors without an old handle: a run of doors (same group, sharing a vertical line) is paired
    left to right and every pair opens from its middle; a door left over opens away from its neighbour; a lone door
    towards the middle of the photo"""
    doors = {r["f"]["id"]: r for r in recs if _eligible(r["f"]) and r["f"]["kind"] == "door"}
    right = {}
    for a in doors.values():
        for b in doors.values():
            if a is b or a["g"] != b["g"] or a["f"]["sides"][1] != b["f"]["sides"][3]:
                continue
            ya0, ya1 = a["q"][:, 1].min(), a["q"][:, 1].max()
            yb0, yb1 = b["q"][:, 1].min(), b["q"][:, 1].max()
            if min(ya1, yb1) - max(ya0, yb0) > 0.5 * min(ya1 - ya0, yb1 - yb0):
                right[a["f"]["id"]] = b["f"]["id"]
    has_left = set(right.values())
    side = {}
    for k in doors:
        if k in has_left:
            continue
        chain = [k]
        while chain[-1] in right and right[chain[-1]] not in chain:
            chain.append(right[chain[-1]])
        for i in range(0, len(chain) - 1, 2):
            side[chain[i]], side[chain[i + 1]] = "R", "L"
        if len(chain) % 2:
            last = chain[-1]
            if len(chain) > 1:
                side[last] = "R"                                    # its neighbour is on the left
            else:
                side[last] = "R" if doors[last]["cx"] < img_w / 2 else "L"
    return side


def _raster_bar(K, r1, r2, r3, t, u0, u1, v0, v1, horiz, H, win, seed):
    """the bar (a box on two posts) in the front's window, anti-aliased (x4): alpha and the shading factor of each
    material (relative to the door's own light at that place)"""
    x0, y0, x1, y1 = win
    z0, z1 = H["bar_gap"], H["bar_gap"] + H["bar_d"]
    pw = H["bar_w"]
    ov = max(12.0, 0.08 * max(u1 - u0, v1 - v0))                # the bar runs a little past its posts (T-bar)
    if horiz:
        vc = 0.5 * (v0 + v1)
        posts = [(u0 + ov, u0 + ov + pw, vc - 0.4 * pw, vc + 0.4 * pw), (u1 - ov - pw, u1 - ov, vc - 0.4 * pw, vc + 0.4 * pw)]
    else:
        uc = 0.5 * (u0 + u1)
        posts = [(uc - 0.4 * pw, uc + 0.4 * pw, v0 + ov, v0 + ov + pw), (uc - 0.4 * pw, uc + 0.4 * pw, v1 - ov - pw, v1 - ov)]

    def corners(ua, ub, va, vb, za, zb):
        P = []
        for z in (za, zb):
            for (u, v) in ((ua, va), (ub, va), (ub, vb), (ua, vb)):
                P.append(u * r1 + v * r2 + z * r3 + t)
        return np.array(P)
    boxes = [corners(*p, 0.0, z0) for p in posts] + [corners(u0, u1, v0, v1, z0, z1)]
    allp = np.vstack([_proj(K, b) for b in boxes])
    bx0, by0 = np.floor(allp.min(0)).astype(int) - 2
    bx1, by1 = np.ceil(allp.max(0)).astype(int) + 3
    bx0, by0, bx1, by1 = max(bx0, x0), max(by0, y0), min(bx1, x1), min(by1, y1)
    if bx1 - bx0 < 2 or by1 - by0 < 2:
        return None
    S = 4
    hs, ws = (by1 - by0) * S, (bx1 - bx0) * S
    A = np.zeros((hs, ws), np.float32)
    CB = np.zeros((hs, ws), np.float32)
    CN = np.zeros((hs, ws), np.float32)
    up = -r2 / np.linalg.norm(r2)
    # faces of a box: (corner indices, normal in door axes); corners 0-3 at the back (z = za), 4-7 at the front
    faces = [((4, 5, 6, 7), "front"), ((0, 1, 5, 4), "top"), ((3, 2, 6, 7), "bottom"), ((0, 3, 7, 4), "left"),
             ((1, 2, 6, 5), "right")]
    nrm = {"front": r3, "top": -r2, "bottom": r2, "left": -r1, "right": r1}
    # shading of a face relative to the door (light from above and in front): black matte, brushed nickel
    fb = {"front": 1.0, "top": 1.3, "bottom": 0.5, "left": 0.72, "right": 0.72}
    fn = {"front": 1.0, "top": 1.9, "bottom": 0.38, "left": 0.7, "right": 0.7}

    def draw(pts, vb, vn):
        nonlocal A, CB, CN
        p = np.round((pts - [bx0, by0]) * S * 16).astype(np.int32)
        m = np.zeros((hs, ws), np.uint8)
        cv2.fillConvexPoly(m, cv2.convexHull(p), 255, cv2.LINE_AA, 4)
        a = m.astype(np.float32) / 255
        CB = CB * (1 - a) + vb * a
        CN = CN * (1 - a) + vn * a
        A = A * (1 - a) + a
    for bi, B in enumerate(boxes):
        P2 = _proj(K, B)
        cen = B.mean(0)
        is_bar = bi == len(boxes) - 1
        order = sorted(faces, key=lambda fc: -np.linalg.norm(B[list(fc[0])].mean(0)))   # far faces first
        for idx, name in order:
            n = nrm[name] / np.linalg.norm(nrm[name])
            fc = B[list(idx)].mean(0)
            if np.dot(n, fc) >= 0:                              # facing away from the camera
                continue
            if name == "front" and not is_bar:                  # a post's front is under the bar
                continue
            if name == "front":
                continue                                        # drawn with its own shading below
            k = 0.82 if not is_bar else 1.0                     # posts: a little in the bar's shade
            draw(P2[list(idx)], fb[name] * k, fn[name] * k)
    # the bar's front face: per pixel (u, v) on its plane - rounded edges, brushed streaks, a soft gradient
    yy, xx = np.mgrid[0:hs, 0:ws].astype(np.float64)
    xs = bx0 + (xx + 0.5) / S
    ys = by0 + (yy + 0.5) / S
    u, v = _plane_uv(K, r1, r2, r3, t, z1, xs, ys)
    inside = (u >= u0) & (u <= u1) & (v >= v0) & (v <= v1)
    P2 = _proj(K, boxes[-1])
    m = np.zeros((hs, ws), np.uint8)
    cv2.fillConvexPoly(m, np.round((P2[[4, 5, 6, 7]] - [bx0, by0]) * S * 16).astype(np.int32), 255, cv2.LINE_AA, 4)
    a = m.astype(np.float32) / 255
    if horiz:
        w = np.clip((v - v0) / max(v1 - v0, 1e-3), 0, 1)        # 0 at the top edge
        L_ = np.clip((u - u0) / max(u1 - u0, 1e-3), 0, 1)
    else:
        w = np.clip((u - u0) / max(u1 - u0, 1e-3), 0, 1)
        L_ = np.clip((v - v0) / max(v1 - v0, 1e-3), 0, 1)
    edge = np.minimum(w, 1 - w)
    roll = 1 - 0.22 * np.clip(1 - edge / 0.16, 0, 1) ** 2      # rounded long edges roll off
    if horiz:
        hl = np.exp(-((w - 0.1) / 0.07) ** 2)                   # the top edge catches the light
        grad = 1.06 - 0.12 * w
    else:
        hl = 0.55 * np.exp(-((w - 0.22) / 0.08) ** 2)           # a vertical highlight off the axis
        grad = 1.05 - 0.10 * L_
    rng = np.random.default_rng(seed)
    nb = np.interp(w * 64, np.arange(65), rng.standard_normal(65))      # brushed: streaks along the length
    nb = 0.6 * nb + 0.4 * np.interp(w * 160, np.arange(161), rng.standard_normal(161))
    env = np.interp(L_ * 3, np.arange(4), 1 + 0.07 * rng.standard_normal(4))   # broad reflections along the bar
    low = 1 - 0.35 * np.clip((w - 0.78) / 0.22, 0, 1) if horiz else 1.0   # the lower edge turns to the dark floor
    vb = (grad * roll + 1.9 * hl).astype(np.float32)                      # black: a faint grey sheen on the edge
    vn = (grad * roll * low * env * (1 + 0.045 * nb) + 1.3 * hl).astype(np.float32)
    a = np.where(inside | (a > 0), a, 0).astype(np.float32)
    CB = CB * (1 - a) + vb * a
    CN = CN * (1 - a) + vn * a
    A = A * (1 - a) + a
    # down to pixels (premultiplied), a touch of the camera's softness
    sz = (bx1 - bx0, by1 - by0)
    A1 = cv2.resize(A, sz, interpolation=cv2.INTER_AREA)
    B1 = cv2.resize(CB, sz, interpolation=cv2.INTER_AREA)
    N1 = cv2.resize(CN, sz, interpolation=cv2.INTER_AREA)
    A1, B1, N1 = (cv2.GaussianBlur(x, (0, 0), 0.45) for x in (A1, B1, N1))
    Wn, Hn = x1 - x0, y1 - y0
    out = {k: np.zeros((Hn, Wn), np.float32) for k in ("a", "fb", "fn")}
    sl = (slice(by0 - y0, by1 - y0), slice(bx0 - x0, bx1 - x0))
    out["a"][sl] = np.clip(A1, 0, 1)
    out["fb"][sl] = B1 / np.maximum(A1, 1e-4)
    out["fn"][sl] = N1 / np.maximum(A1, 1e-4)
    return out, posts


def _plan_handles(img, spec, recs, cfg, hmode, info):
    """bar: a new thin bar on every opening front, its soft shadow in the front's light (E) and its layers (r["hbar"]);
    integrated: a routed finger pull along the top edge (base / tall / drawers) or the bottom edge (wall doors), in E.
    Placement (Yuval, stage 3): drawers - horizontal, centred, near the top; base doors - vertical near the top of the
    opening side; wall doors - vertical near the bottom of the opening side; tall doors - vertical at the waist.
    Length 160-320 mm by the front's size, the same along a row (fronts on the same top and bottom lines)."""
    H = dict(H_DEFAULTS)
    H.update({k: v for k, v in cfg.items() if k in H_DEFAULTS})
    Hi, Wi = img.shape[:2]
    f35 = float(((cfg.get("camera") or {}).get("f35")) or 26.0)
    fpx = f35 / 36.0 * max(Hi, Wi)
    K = np.array([[fpx, 0, Wi / 2.0], [0, fpx, Hi / 2.0], [0, 0, 1]], np.float64)
    ppm_at, floor_at = _photo_scale(recs, spec, H)
    sides = _door_sides(recs, Wi)
    vdir = _vertical([r for r in recs if not r["virt"]], K)
    Lmin, Lmax = H["bar_len_min"], H["bar_len_max"]
    flaps = set(flap_ids(spec)) if FLAP_NO_HANDLE else set()    # מנוע 9: no handle on a flap
    if flaps:
        info["flaps_no_handle"] = sorted(flaps, key=str)
    use_plan = bool(HANDLE_PLAN)                                # מנוע 10: the planner decides (flaps included)
    if use_plan:
        import handle_plan as _hp
        flaps = set()
        mnt = _hp.handle().get("mount") or {}
        PP = _hp.params()
        H.update(bar_fixed=float(mnt.get("len_mm", H["bar_fixed"])), bar_w=float(mnt.get("bar_w_mm", H["bar_w"])),
                 bar_d=float(mnt.get("bar_d_mm", H["bar_d"])), bar_gap=float(mnt.get("gap_mm", H["bar_gap"])))
    old_side = {}
    geo = {}
    for ri, r in enumerate(recs):                               # pass 1: the plane, the size and the role of every front
        f = r["f"]
        if use_plan:                                            # every front the planner may give a handle to
            if (f.get("type", "front") != "front" or f.get("kind") not in ("door", "drawer", "panel")
                    or f.get("facing") == "side" or f.get("handle_bar", True) is False or r.get("side")):
                continue
        elif not _eligible(f) or r.get("side") or f.get("id") in flaps:
            continue
        q = r["q"]
        ppm = ppm_at(r["cx"])
        _, _, _, _, (Wm, Hl, Hr, _) = _pose(q, K, vdir, ppm)
        # a plausible front: the scale of the nearest base column may belong to another wall (an L kitchen) - a door
        # is 250-620 mm wide, a drawer 300-1200, nothing taller than 2500 (the mm sizes scale with 1 / ppm)
        lo, hi = (300.0, 1200.0) if f["kind"] == "drawer" or (use_plan and f["kind"] == "panel") else (250.0, 620.0)
        k_ = float(np.clip(Wm, lo, hi) / max(Wm, 1e-6))
        if max(Hl, Hr) * k_ > 2500:
            k_ = 2500.0 / max(Hl, Hr)
        ppm = ppm / k_
        r1, r2, r3, t, (_, _, _, c) = _pose(q, K, vdir, ppm)
        uL, uR = max(c[0][0], c[3][0]), min(c[1][0], c[2][0])
        Wmm = uR - uL
        um = 0.5 * (uL + uR)
        vt_ = c[0][1] + (um - c[0][0]) * (c[1][1] - c[0][1]) / max(c[1][0] - c[0][0], 1e-6)
        vb_ = c[3][1] + (um - c[3][0]) * (c[2][1] - c[3][1]) / max(c[2][0] - c[3][0], 1e-6)
        Hmm = float(vb_ - vt_)
        if Wmm < 60 or Hmm < 60:
            continue
        if use_plan and f["kind"] == "door":                    # the side of the old handle in the photo
            hm0 = r.get("hm")
            if hm0 is not None and hm0.any():
                ys_, xs_ = np.nonzero(hm0)
                uo_, vo_ = _plane_uv(K, r1, r2, r3, t, 0.0, xs_ + r["win"][0] + 0.5, ys_ + r["win"][1] + 0.5)
                uo = float(np.median(uo_))
                # מנוע 15: the old handle now decides the side (כללים v2, step 1) - only a compact one counts: a long
                # horizontal bar, a shaker frame's shadow or a dark edge in the mask say nothing about the hinge
                su_ = float(np.percentile(uo_, 95) - np.percentile(uo_, 5))
                sv_ = float(np.percentile(vo_, 95) - np.percentile(vo_, 5))
                if (uo < uL + 0.4 * Wmm or uo > uL + 0.6 * Wmm) and su_ <= PP.get("old_handle_max_w_frac", 0.35) * Wmm \
                        and sv_ <= PP.get("old_handle_max_h_frac", 0.45) * Hmm:
                    old_side[f["id"]] = "L" if uo < uL + 0.4 * Wmm else "R"
        if f["kind"] == "drawer":
            role = "drawer"
        elif r["g"] == "U":
            role = "wall"
        elif use_plan and f["kind"] == "panel":
            role = "drawer"
        else:
            fl = floor_at(r["cx"])
            if fl is None:
                role = "base"
            else:
                top_mm = (fl - _edge_y(q, r["cx"], True)) / ppm
                bot_mm = (fl - _edge_y(q, r["cx"], False)) / ppm
                if Hmm > 900 and bot_mm < H["waist"] < top_mm:
                    role = "tall"
                elif bot_mm > H["waist"] - 100:
                    role = "wall"                               # the upper door of a tall unit
                else:
                    role = "base"
        if role == "drawer":
            L = min(float(np.clip(0.45 * Wmm, Lmin, Lmax)), 0.7 * Wmm)
        else:
            L = Lmax if role == "tall" else float(np.clip(0.3 * Hmm, Lmin, Lmax))
        geo[f["id"]] = dict(ri=ri, ppm=ppm, pose=(r1, r2, r3, t), c=c, uL=uL, uR=uR, Wmm=Wmm, Hmm=Hmm, role=role, L=L, k=k_,
                            row=(r["g"], role, f["sides"][0], f["sides"][2],
                                 int(round(np.log(Wmm) / 0.18)) if role == "drawer" else 0))   # drawers: similar width
    rows = {}
    for k, g_ in geo.items():
        rows.setdefault(g_["row"], []).append(g_["L"])
    HP = None
    if use_plan:                                                # מנוע 10: the one plan (decisions on the raw mm sizes)
        global LAST_HANDLE_PLAN
        par = {k: k for k in geo}                               # fronts side by side with one shared edge of the same
                                                                # height are one row: one scale for the row (an oblique
        def _root(k):                                           # wall / a far column gets a wrong scale from the base run)
            while par[k] != k:
                k = par[k]
            return k
        for ka, ga in geo.items():
            ra = recs[ga["ri"]]
            for kb, gb in geo.items():
                rb = recs[gb["ri"]]
                if ka == kb or ra["g"] != rb["g"] or ra["f"]["kind"] != rb["f"]["kind"]:
                    continue
                same_lines = ra["f"]["sides"][0] == rb["f"]["sides"][0] and ra["f"]["sides"][2] == rb["f"]["sides"][2]
                ea = float(np.linalg.norm(np.asarray(ra["q"][1], np.float64) - np.asarray(ra["q"][2], np.float64)))
                eb = float(np.linalg.norm(np.asarray(rb["q"][0], np.float64) - np.asarray(rb["q"][3], np.float64)))
                touch = (ra["f"]["sides"][1] == rb["f"]["sides"][3] and abs(ea - eb) <= 0.08 * max(ea, eb)
                         and abs(float(ra["q"][1][1]) - float(rb["q"][0][1])) <= 0.08 * max(ea, eb))
                if same_lines or touch:
                    par[_root(ka)] = _root(kb)
        rws = {}
        for k in geo:
            rws.setdefault(_root(k), []).append(k)
        for ids in rws.values():
            if len(ids) < 2:
                continue
            hmed = float(np.median([geo[k]["Hmm"] / geo[k]["k"] for k in ids]))
            for k in ids:
                g_ = geo[k]
                s_ = hmed / max(g_["Hmm"] / g_["k"], 1e-6)
                if abs(s_ - 1) < 0.08:
                    continue
                ppm = g_["ppm"] * g_["k"] / s_
                r1, r2, r3, t, (_, _, _, c) = _pose(recs[g_["ri"]]["q"], K, vdir, ppm)
                uL, uR = max(c[0][0], c[3][0]), min(c[1][0], c[2][0])
                um = 0.5 * (uL + uR)
                vt_ = c[0][1] + (um - c[0][0]) * (c[1][1] - c[0][1]) / max(c[1][0] - c[0][0], 1e-6)
                vb_ = c[3][1] + (um - c[3][0]) * (c[2][1] - c[3][1]) / max(c[2][0] - c[3][0], 1e-6)
                g_.update(ppm=ppm, pose=(r1, r2, r3, t), c=c, uL=uL, uR=uR, Wmm=uR - uL, Hmm=float(vb_ - vt_), k=1.0,
                          row_scale=round(s_, 3))
        floor_mm = {}                                           # מנוע 15 (כללים v2): how high a door starts above the floor -
        for k, g_ in geo.items():                               # the bar of a tall door is centred 1000 mm above the floor
            r_ = recs[g_["ri"]]
            fl = floor_at(r_["cx"]) if r_["f"].get("kind") == "door" else None
            if fl is not None:
                floor_mm[k] = float((fl - _edge_y(r_["q"], r_["cx"], False)) / g_["ppm"])
        HP = _hp.plan(spec.get("fronts", []), {k: (g_["Wmm"] / g_["k"], g_["Hmm"] / g_["k"]) for k, g_ in geo.items()},
                      Wi, old_side, PP, floor_mm)
        LAST_HANDLE_PLAN = HP
        info["handle_plan"] = HP
    plan = {}
    for fid, g_ in geo.items():                                 # pass 2: the handle itself
        r = recs[g_["ri"]]
        f = r["f"]
        x0, y0, x1, y1 = r["win"]
        r1, r2, r3, t = g_["pose"]
        c, uL, uR, Wmm, Hmm, role, ppm = g_["c"], g_["uL"], g_["uR"], g_["Wmm"], g_["Hmm"], g_["role"], g_["ppm"]
        q = r["q"]

        def vtop(uu):
            return c[0][1] + (uu - c[0][0]) * (c[1][1] - c[0][1]) / max(c[1][0] - c[0][0], 1e-6)

        def vbot(uu):
            return c[3][1] + (uu - c[3][0]) * (c[2][1] - c[3][1]) / max(c[2][0] - c[3][0], 1e-6)
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
        u, v = _plane_uv(K, r1, r2, r3, t, 0.0, xx + 0.5, yy + 0.5)
        if hmode == "integrated":
            # מנוע 3 (שלב 2, 14.11): the routed pull is drawn after the catalogue colour (groove_plan / draw_grooves),
            # so it reads the same on a flat catalogue front.  Here nothing changes: the render = "none".
            continue
        hp = HP.get(fid) if use_plan else None
        if use_plan:
            if not hp or hp.get("handle") != "bar":
                continue
            L = float(hp.get("len_mm") or H["bar_fixed"])       # מנוע 15: the planner sets the length (292 on a wide drawer)
            bars = []
            if hp["orient"] == "h":
                horiz, sd = True, None
                if uR - uL < L + 2 * PP["min_margin_mm"]:
                    continue
                for uf in hp["us"]:
                    um = uL + uf * Wmm
                    vc = vtop(um) + min(float(hp["line_mm"]), 0.5 * Hmm)
                    bars.append((um - 0.5 * L, um + 0.5 * L, vc - 0.5 * H["bar_w"], vc + 0.5 * H["bar_w"]))
            else:
                horiz, sd = False, hp["side"]
                e_ = min(float(PP["door_bar_center_from_side_mm"]), 0.22 * Wmm)
                uc = 0.5 * (uL + uR) if sd == "C" else uL + e_ if sd == "L" else uR - e_
                vt, vb = float(vtop(uc)), float(vbot(uc))
                if vb - vt < L + 2 * PP["min_margin_mm"]:
                    continue
                if hp["line_from"] == "top":
                    v0 = vt + float(hp["line_mm"])
                elif hp["line_from"] == "bottom":
                    v0 = vb - float(hp["line_mm"]) - L
                else:                                           # tall: the centre above the door's bottom edge
                    v0 = vb - float(hp["line_mm"]) - 0.5 * L
                v0 = float(np.clip(v0, vt + PP["min_margin_mm"], vb - PP["min_margin_mm"] - L))
                bars.append((uc - 0.5 * H["bar_w"], uc + 0.5 * H["bar_w"], v0, v0 + L))
            role = hp["role"]
        else:
            L = float(np.median(rows[g_["row"]]))
            if H.get("bar_fixed"):                                  # מנוע 8: one hole spacing for the whole kitchen
                L = float(H["bar_fixed"])
            if role == "drawer":
                L = min(L, 0.7 * Wmm)
                um = 0.5 * (uL + uR)
                vc = vtop(um) + min(H["drawer_top"], 0.5 * Hmm)
                u0, u1 = um - 0.5 * L, um + 0.5 * L
                v0, v1 = vc - 0.5 * H["bar_w"], vc + 0.5 * H["bar_w"]
                horiz, sd = True, None
            else:
                sd = None
                hm0 = r.get("hm")
                if hm0 is not None and hm0.any():                    # the old handle's side
                    ys_, xs_ = np.nonzero(hm0)
                    uo = float(np.median(u[ys_, xs_]))
                    sd = "L" if uo < uL + 0.4 * Wmm else "R" if uo > uL + 0.6 * Wmm else None
                sd = sd or sides.get(fid, "R")
                e_ = min(H["bar_edge"], 0.22 * Wmm)
                uc = uL + e_ if sd == "L" else uR - e_
                u0, u1 = uc - 0.5 * H["bar_w"], uc + 0.5 * H["bar_w"]
                vt, vb = float(vtop(uc)), float(vbot(uc))
                Hs = vb - vt
                L = min(L, 0.6 * Hs)
                if role == "wall":
                    v1 = vb - min(H["bar_end"], 0.15 * Hs)
                    v0 = v1 - L
                elif role == "base":
                    v0 = vt + min(H["bar_end"], 0.15 * Hs)
                    v1 = v0 + L
                else:                                               # tall: centred at the waist
                    fl = floor_at(r["cx"])
                    vc = vt + (fl - H["waist"] * ppm - _edge_y(q, r["cx"], True)) / ppm
                    vc = float(np.clip(vc, vt + 0.5 * L + 40, vb - 0.5 * L - 40))
                    v0, v1 = vc - 0.5 * L, vc + 0.5 * L
                horiz = False
            bars = [(u0, u1, v0, v1)]
        lay, posts, mult = None, [], None
        for bi, (u0, u1, v0, v1) in enumerate(bars):            # מנוע 10: one bar, or two on a wide drawer
            res = None
            for _ in range(5):                                  # inside the front: a bar near an oblique edge would
                res = _raster_bar(K, r1, r2, r3, t, u0, u1, v0, v1, horiz, H, r["win"], 9173 + g_["ri"] + 131 * bi)   # be cut: move it in
                if res is None or horiz:
                    break
                tot = float(res[0]["a"].sum())
                if tot <= 0 or float((res[0]["a"] * r["a"]).sum()) >= 0.985 * tot:
                    break
                step = 8.0 if sd == "L" else -8.0
                u0, u1 = u0 + step, u1 + step
            if res is None:
                continue
            lay_i, posts_i = res
            # the shadow on the door: the bar's footprint pushed down by the light from above, soft; contact at the posts
            zc = H["bar_gap"] + 0.5 * H["bar_d"]
            s_ = 0.42 * zc
            sh = _soft_box(u, u0 - 1, u1 + 1, s_) * _soft_box(v, v0 - 1 + 0.75 * zc, v1 - 1 + 0.75 * zc, s_)
            ao = np.zeros_like(sh)
            for (pu0, pu1, pv0, pv1) in posts_i:
                ao = np.maximum(ao, _soft_box(u, pu0 - 1, pu1 + 1, 2.2) * _soft_box(v, pv0 - 0.5, pv1 + 2.5, 2.2))
            halo = _soft_box(u, u0, u1, 0.35 * H["bar_gap"]) * _soft_box(v, v0, v1, 0.35 * H["bar_gap"])
            mult_i = np.clip(1 - H["shadow"] * sh - H["ao"] * ao - H["halo"] * halo, 0.35, 1).astype(np.float32)
            if lay is None:
                lay, mult = lay_i, mult_i
            else:
                top = lay_i["a"] > lay["a"]
                lay = {k_: (np.where(top if np.ndim(lay[k_]) == 2 else top[..., None], lay_i[k_], lay[k_])
                            if isinstance(lay[k_], np.ndarray) and np.ndim(lay[k_]) >= 2 else lay[k_]) for k_ in lay}
                mult = (mult * mult_i).astype(np.float32)
            posts = posts + list(posts_i)
        if lay is None:
            continue
        under = lay["a"] > 0.5
        E0 = r["E"]
        Eb = float(np.median(E0[under])) if under.sum() >= 3 else float(np.median(E0[r["a"] > 0.5]))
        r["E"] = (E0 * mult).astype(np.float32)
        r["hbar"] = dict(a=(lay["a"] * r["a"]).astype(np.float32), fb=lay["fb"], fn=lay["fn"], Eb=Eb,
                         mult=mult)                             # מנוע 8: the shadow, for the overlay (LAST_BAR)
        r["hmask"] = r["hmask"] | (lay["a"] > 0.02) | (mult < 0.97)
        plan[fid] = dict(role=role, side=sd, horizontal=horiz, length_mm=round(L), px_per_mm=round(ppm, 3),
                         size_mm=[round(Wmm), round(Hmm)])
        if hp:
            plan[fid].update(n=len(bars), how=hp.get("how"), line_mm=hp.get("line_mm"), line_from=hp.get("line_from"))
    info["handles_plan"] = plan
    return plan


# ---- preparation (no colour) ------------------------------------------------------------------
def _prepare_base(img, spec, key, hmode=None):
    cfg = dict(V7)
    cfg.update({k: v for k, v in (spec.get("config", {}) or {}).items()})
    lin = to_lin(img).astype(np.float32)
    Y = lin @ YW
    fronts = [f for f in spec["fronts"] if f.get("type", "front") == "front"]
    # occluders: things in front of the fronts are never painted.  A small, elongated occluder that lies inside
    # one front is a handle the operator traced by hand: it is matted like a detected handle (otherwise its
    # traced outline keeps a rim of the old finish around the metal).
    real_occ, h_occ = [], {}
    fq = {f["id"]: np.asarray(f["quad"], float) for f in fronts}
    for o in spec.get("occluders", []) or []:
        p = np.asarray(o, np.float32).reshape(-1, 2)
        home = None
        if len(p) >= 3:
            area = abs(float(cv2.contourArea(p)))
            (_, _), (rw, rh), _ = cv2.minAreaRect(p)
            Lo, To = max(rw, rh), max(min(rw, rh), 1.0)
            for fid, q in fq.items():
                qi = inset(q, 2).astype(np.float32).reshape(-1, 1, 2)
                if all(cv2.pointPolygonTest(qi, (float(x), float(y)), False) >= 0 for x, y in p):
                    fa = abs(float(cv2.contourArea(q.astype(np.float32))))
                    if area < max(0.03 * fa, min(0.10 * fa, 3000.0)) and (Lo / To > 2.2 or Lo < 45) and To < 60:
                        home = fid
                    break
        if home is None:
            real_occ.append(o)
        else:
            h_occ.setdefault(home, []).append(p)
    extras = _extras(spec)
    for e in extras:                                            # metal profiles (gold / aluminium gola lips): kept as
        if e["type"] == "strip" and e.get("finish") == "keep":  # photographed, like an occluder
            if hmode and e.get("kind") == "handle":             # stage 3: a traced knob / pull goes with the front
                home = _home_front(e["poly"], fq)
                if home is not None:
                    h_occ.setdefault(home, []).append(np.asarray(e["poly"], np.float32).reshape(-1, 2))
                    continue
            real_occ.append(e["poly"])
    occ = _poly_full(real_occ, img.shape) if real_occ else np.zeros(img.shape[:2], np.float32)
    if OCC_TIGHTEN and hmode and real_occ:
        occ = _tighten_occluders(img, occ, fq, real_occ)
    if RULER_KEEP_YIELDS and real_occ and fq:                   # RULER-APP (T-084): a front kept as photographed
        occ = _keep_yields(occ, extras, real_occ, fq, img.shape)    # never takes a painted front's own pixels
    occ_b = occ > 0.5
    grp = {f["id"]: f.get("group", "U" if f["id"][0] == "U" else "B") for f in fronts}
    virt = {f["id"] for f in fronts if f.get("virtual")}       # a missing door, drawn new (no photo inside)
    groups = {}
    for f in fronts:
        if f["id"] not in virt:
            groups.setdefault(grp[f["id"]], []).append(f["id"])
    if not groups:
        groups = {"B": []}
    for k in virt:
        if grp[k] not in groups:
            grp[k] = next(iter(groups))
    allq = [f["quad"] for f in fronts]
    fronts_mask = _poly_full(allq, img.shape)
    info = {"calib": "v7", "anchor": None, "handle_occluders": sum(len(v) for v in h_occ.values())}

    # 1. every front: masks on its window, diffuse level
    recs = []
    stats = {}
    LAB8 = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32) if (RELIABLE_ONLY and hmode) else None
    unrel = {}
    # 18.11: the leaf of an open door hides other fronts - there the photo shows that leaf, not the front's light
    leaf_of = {}
    if hmode:
        for lf in spec.get("_leaves") or []:
            lm = _poly_full([np.asarray(lf["poly"], np.float32)], img.shape) > 0.5
            leaf_of[lf["id"]] = cv2.dilate(lm.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    for f in fronts:
        q = np.asarray(f["quad"], float)
        x0, y0, x1, y1 = _bbox(q, img.shape)
        W_, H_ = x1 - x0, y1 - y0
        outer = _fill_win([q], x0, y0, W_, H_).astype(np.float32) / 255
        face = (_fill_win([inset(q, 3)], x0, y0, W_, H_) > 127) & ~occ_b[y0:y1, x0:x1]
        if f["id"] in virt:
            hm = np.zeros((H_, W_), bool)
        elif f.get("handles", True) and f.get("kind") != "panel":
            hm = _handle_mask_win(img, q, f["kind"], occ_b)[y0:y1, x0:x1]
        else:
            hm = np.zeros((H_, W_), bool)
        if f["id"] in h_occ and f["id"] not in virt:
            ho = _fill_win(h_occ[f["id"]], x0, y0, W_, H_) > 64
            hm = hm | (cv2.dilate(ho.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) > 0)
        if hmode and hm.any():                                  # stage 3: the old handle and its shadow come off
            # מנוע 1 (13.11, ידיות): the soft cast shadow of a pull reaches ~3% of the front around it (more in a
            # big photo) - a fixed 7 px left a grey "ghost" where the old handle was (kitchen-E 1512x2016).  Grow with
            # the front, and push down (the light comes from above).
            kk = int(max(7, round(0.035 * min(W_, H_)))) | 1
            hm = cv2.dilate(hm.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kk, kk))) > 0
            dn = max(3, kk // 2)
            hm = hm | (cv2.warpAffine(hm.astype(np.uint8), np.float32([[1, 0, 0], [0, 1, dn]]), (W_, H_)) > 0)
        for lid, lm in leaf_of.items():
            if lid != f["id"] and f["id"] not in virt:
                hm = hm | (lm[y0:y1, x0:x1] & (outer > 0.5))
        if LAB8 is not None and f["id"] not in virt and not f.get("keep_pattern"):
            um = _unreliable(LAB8[y0:y1, x0:x1], face, hm)
            if um.any():
                unrel[f["id"]] = round(float(um.sum()) / max(1.0, float(face.sum())), 3)
                hm = hm | (um & (outer > 0.5))
        sub = Y[y0:y1, x0:x1]
        vals = sub[face & ~hm]
        if vals.size < 20:
            vals = sub[outer > 0.5]
        stats[f["id"]] = float(np.median(vals)) if vals.size else float(np.median(sub))
        c = q.mean(0)
        rec = dict(f=f, q=q, win=(x0, y0, x1, y1), outer=outer, face=face, hm=hm, g=grp[f["id"]],
                   cx=float(c[0]), cy=float(c[1]), virt=f["id"] in virt)
        if f.get("facing") == "side":                           # an end panel seen from the side: its own light
            rec["side"] = True
        recs.append(rec)

    # 2. light colour: worktop edge + the room's whites; the agent's light_box only when nothing else
    rw = room_white(lin, Y, fronts_mask, occ)
    info["room"] = None if rw is None else dict(chroma=[round(float(x), 3) for x in rw[0]],
                                                Y=round(rw[1], 3), n=rw[2])
    anc = None if cfg.get("anchor") == "off" else counter_anchor(img, lin, Y, fronts, occ)
    light = {}
    if "light" in cfg and cfg.get("light_lock"):
        light = {k: np.array(v, np.float32) for k, v in cfg["light"].items()}
        info["light_source"] = "map (light_lock)"
    else:
        cands = []
        if anc is not None:
            cands.append(("worktop", anc[1]))
        if rw is not None:
            cands.append(("room", rw[0]))
        if not cands and "light" in cfg:
            v = list(cfg["light"].values())
            cands.append(("light_box", np.mean(np.array(v, np.float32), 0)))
        if cands:
            cs = np.array([c / float(np.asarray(c) @ YW) for _, c in cands], np.float32)
            c = np.median(cs, 0) if len(cs) > 2 else cs.mean(0)
            info["light_source"] = "+".join(n for n, _ in cands)
            if len(cands) == 2 and LIGHT_DISAGREE > 0:
                # מנוע 1 (13.11, מנוע 2 מצא: שמנת "נשרפת" לאפרסק בעליונים של מטבח-E): שיש בצבע בז' נמדד כ"לבן" וחימם את
                # כל האור, בעוד הקירות/התקרה ניטרליים.  כשהשניים לא מסכימים – לוקחים את הניטרלי מביניהם.
                tints = [_tint(x) for x in cs]
                if abs(tints[0] - tints[1]) > LIGHT_DISAGREE:
                    k = int(np.argmin(tints))
                    c = cs[k]
                    info["light_source"] = cands[k][0] + " (the other disagreed: %.1f vs %.1f)" % tuple(tints)
        else:
            c = np.ones(3, np.float32)
            info["light_source"] = "neutral"
        for g_ in groups:
            light[g_] = np.asarray(c, np.float32)
    for g_ in groups:
        if g_ not in light:
            light[g_] = np.ones(3, np.float32)
        if not cfg.get("light_lock"):
            light[g_] = on_locus(light[g_])
            light[g_], info["tint_" + g_] = soften_light(light[g_], cfg["tint_keep"], cfg["tint_slope"], cfg["tint_max"])

    # 3. exposure: reflectance of the old fronts per group (operator value, worktop edge), then the guards
    wood = cfg.get("reflectance", 0.04)
    RHO = {g_: cfg.get("reflectance_" + g_, wood) for g_ in groups}

    def p80_of(r):
        x0, y0, x1, y1 = r["win"]
        m = r["face"] & ~r["hm"]
        if m.sum() <= 20:
            return None
        return float(np.percentile(Y[y0:y1, x0:x1][m], 80))

    def lin_med(r):
        x0, y0, x1, y1 = r["win"]
        m = r["face"] & ~r["hm"]
        return np.median(lin[y0:y1, x0:x1][m], 0) if m.sum() > 20 else None

    if anc is not None and not cfg.get("reflectance_lock"):
        yE, chroma, n = anc
        E_edge = yE / cfg["counter_reflectance"]
        same = False
        for g_, ks in groups.items():
            if "reflectance_" + g_ in cfg:
                continue
            p80 = [p for p in (p80_of(r) for r in recs if r["g"] == g_ and not r["virt"]) if p is not None]
            if not p80:
                continue
            rr = float(np.median(p80) / (0.92 * E_edge))
            if g_ != "B" and "B" in groups:
                cb = [c for c in (lin_med(r) for r in recs if r["g"] == "B" and not r["virt"]) if c is not None]
                cu = [c for c in (lin_med(r) for r in recs if r["g"] == g_ and not r["virt"]) if c is not None]
                if cb and cu:
                    cb, cu = np.median(cb, 0), np.median(cu, 0)
                    cb, cu = cb / (cb @ YW), cu / (cu @ YW)
                    if np.abs(cb - cu).max() < 0.15:
                        same = True
                        continue
            if rr > 0.8:
                info["anchor_rejected"] = "rho %.2f" % rr
                continue
            w = cfg["anchor_weight"]
            RHO[g_] = float(np.clip(np.exp(w * np.log(max(rr, 1e-3)) + (1 - w) * np.log(RHO[g_])), 0.012, 0.92))
        if same and "B" in RHO:
            for g_ in groups:
                if g_ != "B" and "reflectance_" + g_ not in cfg:
                    RHO[g_] = RHO["B"]
        info["anchor"] = dict(Y=round(yE, 3), E=round(E_edge, 3), n=n)
    # reference panels (operator, optional): "ref_panels": [{"id": "DW", "reflectance": 0.45}] or [{"quad": ...}]
    refs = cfg.get("ref_panels") or []
    if refs:
        Es = []
        byid = {f["id"]: f for f in spec["fronts"]}
        for rp in refs:
            q = rp.get("quad")
            if q is None and rp.get("id") in byid:
                q = byid[rp["id"]].get("quad")
            if q is None:
                continue
            q = np.asarray(q, float)
            m = (_poly_full([inset(q, 6)], img.shape) > 0.5) & (occ < 0.5)
            if m.sum() < 50:
                continue
            Es.append(float(np.median(Y[m])) / float(rp.get("reflectance", 0.5)))
        if Es:
            E_ref = float(np.exp(np.mean(np.log(Es))))
            info["ref_panels"] = dict(E=round(E_ref, 3), n=len(Es))
            for g_, ks in groups.items():
                if "reflectance_" + g_ in cfg:
                    continue
                r_ref = float(np.clip(np.median([stats[k] for k in ks]) / E_ref, 0.012, 0.92))
                RHO[g_] = float(np.exp(0.5 * np.log(RHO[g_]) + 0.5 * np.log(r_ref))) if info.get("anchor") else r_ref
    # glossy dark fronts mirror the ceiling: cap the light on a group against the base run
    if "B" in groups and len(groups["B"]) >= 2 and RHO["B"] < 0.15:
        EB = np.median([stats[k] for k in groups["B"]]) / RHO["B"]
        for g_ in groups:
            if g_ == "B" or "reflectance_" + g_ in cfg:
                continue
            Eg = np.median([stats[k] for k in groups[g_]]) / RHO[g_]
            if Eg > cfg["upper_max_ratio"] * EB and RHO[g_] < 0.3:      # dark glossy uppers only
                RHO[g_] = float(np.clip(np.median([stats[k] for k in groups[g_]]) / (cfg["upper_max_ratio"] * EB), 0.012, 0.92))
                info["capped_" + g_] = round(float(Eg / EB), 2)
    # floor and ceiling from the room's own whites, on the level the fronts are actually rendered at
    # (median of the old front / reflectance; the lit parts get up to ~10% more)
    if rw is not None:
        E_room = rw[1] / cfg["room_white_reflectance"]
        for g_, ks in groups.items():
            Dm = float(np.median([stats[k] for k in ks]))
            rho = RHO[g_]
            E_lvl = Dm / rho
            info["E_rel_" + g_] = round(E_lvl / E_room, 2)
            wgt = float(np.clip((cfg["white_floor_rho"] - rho) / max(cfg["white_floor_rho"] - 0.10, 1e-3), 0, 1))
            floor = cfg["white_floor"] * E_room
            if wgt > 0 and E_lvl < floor:
                E_new = float(np.exp(wgt * np.log(floor) + (1 - wgt) * np.log(E_lvl)))
                RHO[g_] = float(np.clip(Dm / E_new, 0.005, 0.95))
                info["floor_" + g_] = round(E_new / E_lvl, 2)
                E_lvl = E_new
            ceil = cfg["white_ceiling"] * E_room
            if E_lvl > ceil and not cfg.get("reflectance_lock"):
                RHO[g_] = float(np.clip(Dm / ceil, 0.005, 0.95))
                info["ceiling_" + g_] = round(ceil / E_lvl, 2)
    info["rho"] = {k: round(v, 4) for k, v in RHO.items()}
    info["light"] = {k: [round(float(x), 3) for x in v] for k, v in light.items()}

    # 4. even light between neighbouring fronts: a smooth (planar) light per run
    D_used, plane, lvl_plane = {}, {}, {}
    for g_, ks in groups.items():
        rs = [r for r in recs if r["g"] == g_ and not r["virt"] and not r.get("side")]
        for r in recs:                                          # end panels: their own level (another plane)
            if r["g"] == g_ and r.get("side") and not r["virt"]:
                D_used[r["f"]["id"]] = float(stats[r["f"]["id"]])
        if not rs:
            continue
        d = np.array([np.log(max(stats[r["f"]["id"]], 1e-5)) for r in rs])
        if len(rs) >= 3:                                        # the light of the run as a plane (for virtual fronts)
            A3 = np.c_[np.ones(len(rs)), [r["cx"] for r in rs], [r["cy"] for r in rs]]
            c3, *_ = np.linalg.lstsq(A3, d, rcond=None)
            res3 = d - A3 @ c3
            keep3 = np.abs(res3) <= max(2.5 * 1.4826 * np.median(np.abs(res3)), 0.05)
            if keep3.sum() >= 3:
                c3, *_ = np.linalg.lstsq(A3[keep3], d[keep3], rcond=None)
            plane[g_] = (float(c3[0]), float(np.clip(c3[1], -2e-3, 2e-3)), float(np.clip(c3[2], -2e-3, 2e-3)))
        else:
            plane[g_] = (float(np.median(d)), 0.0, 0.0)
        # v8 (9.11, manager 6): one base colour for every front of a finish.  The level of a front is the
        # smooth light of its run (a plane along the wall, its slope limited), not the old front's own level
        # (reflections, a glossy old finish, a shadow on one door made neighbours differ)
        w_even = float(cfg["even_light"])
        Sz = float(max(img.shape[:2]))
        cxs, cys = np.array([r["cx"] for r in rs]), np.array([r["cy"] for r in rs])
        if len(rs) >= 4 and w_even > 0:
            A = np.c_[np.ones(len(rs)), cxs / Sz, cys / Sz]
            wts = np.ones(len(rs))
            for _ in range(3):                                  # robust (reweighted) plane fit
                coef, *_ = np.linalg.lstsq(A * wts[:, None], d * wts, rcond=None)
                res = d - A @ coef
                s = 1.4826 * np.median(np.abs(res)) + 1e-3
                wts = 1 / np.maximum(1, np.abs(res) / (1.5 * s))
            sl = np.array(coef[1:], float)
            nrm = float(np.hypot(*sl))
            if nrm > cfg["slope_max"]:                          # a gentle light along the wall, never steep
                sl *= cfg["slope_max"] / nrm
            c0 = float(np.sum(wts * (d - sl[0] * cxs / Sz - sl[1] * cys / Sz)) / np.sum(wts))
            lvl_plane[g_] = (c0, float(sl[0] / Sz), float(sl[1] / Sz))
        elif len(rs) >= 2 and w_even > 0:
            lvl_plane[g_] = (float(np.median(d)), 0.0, 0.0)
        else:
            lvl_plane[g_] = None
        if lvl_plane[g_] is None:
            fit, w_even = d, 0
        else:
            c0, c1, c2 = lvl_plane[g_]
            fit = c0 + c1 * cxs + c2 * cys
        for r, di, fi in zip(rs, d, fit):
            D_used[r["f"]["id"]] = float(np.exp((1 - w_even) * di + w_even * fi))
    for r in recs:
        if r["virt"]:
            c0, c1, c2 = plane.get(r["g"], (np.log(0.2), 0.0, 0.0))
            D_v = float(np.exp(c0 + c1 * r["cx"] + c2 * r["cy"]))
            # the same run (doors and drawers on the same top or bottom line) knows the light of this wall
            # best: a corner joins two walls in one group, and their light differs. Interpolate between the
            # nearest fronts of the run (inverse distance), never extrapolate past them.
            tb = {r["f"]["sides"][0], r["f"]["sides"][2]}
            run = [q for q in recs if not q["virt"] and q["g"] == r["g"] and q["f"]["id"] in D_used
                   and q["f"].get("kind") != "panel" and {q["f"]["sides"][0], q["f"]["sides"][2]} & tb]
            if len(run) >= 2:
                dist = np.array([np.hypot(q["cx"] - r["cx"], q["cy"] - r["cy"]) for q in run]) + 1.0
                w_ = 1.0 / dist ** 2
                D_v = float(np.exp(np.sum(w_ * np.log([D_used[q["f"]["id"]] for q in run])) / w_.sum()))
                info.setdefault("virtual_run", {})[r["f"]["id"]] = sorted(q["f"]["id"] for q in run)
            D_used[r["f"]["id"]] = D_v
            r["plane"] = (c1, c2)
    info["virtual"] = sorted(virt)
    if unrel:
        info["unreliable"] = unrel

    # 5. the photo's noise, the sheen and the shading of every front (no colour)
    gray = to_srgb(Y).astype(np.float32)
    nl, ns = photo_noise(gray, fronts_mask, occ)
    info["noise"] = {"levels": [round(float(x)) for x in nl], "sigma": [round(float(x), 2) for x in ns]}
    shared = set(cfg.get("shared", ["G1N", "G1L", "G1M", "G1R", "G2M", "G2R", "VC1", "VC2", "VNL", "VDWL", "VDWR",
                                    "VU1T", "VU1B", "VU2T", "VU2B", "VU3T", "VU3B", "G1C", "G2C"]))
    # a side is a joint when another painted front uses the same line (or the operator listed it)
    side_count = {}
    for f in fronts:
        for s_ in f["sides"]:
            side_count[s_] = side_count.get(s_, 0) + 1
    if RULER_SEAM_GAP_NO_JOINT:                                  # RULER-APP (T-128): the photo's gap is the joint
        for s_ in {g.get("line") for g in spec.get("seam_gaps") or [] if isinstance(g, dict)}:
            side_count.pop(s_, None)
            shared.discard(s_)
    cap = {g: 1.3 * np.median([stats[k] for k in ks]) if ks else 1.0 for g, ks in groups.items()}
    e5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    seed = int(key[:8], 16)
    pkey = _photo_key(img) if RULER_GRAIN_PER_ELEMENT else None   # RULER-APP (T-091)
    # v8: the photo's light inside a run - one continuous field over all its fronts.  Every old front is first
    # divided by its own level (so no front differs from its neighbour), then blurred across the run (joints
    # included) and kept gentle.
    Hi, Wi = img.shape[:2]
    sgF = cfg["field_sigma"] * max(Hi, Wi)
    ds = max(1, int(sgF / 6))
    field = {}
    for g_ in groups:
        num = np.zeros((Hi, Wi), np.float32)
        den = np.zeros((Hi, Wi), np.float32)
        for r in recs:
            if r["g"] != g_ or r["virt"] or r.get("side"):
                continue
            x0, y0, x1, y1 = r["win"]
            hz = r["hm"]
            if hmode and hz.any():                               # שמעיה 13.11: the old pull's shadow is not light
                kz = int(max(9.0, GHOST_K * min(x1 - x0, y1 - y0)))
                hz = cv2.dilate(hz.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * kz + 1,) * 2))
                hz = np.maximum(hz, cv2.warpAffine(hz, np.float32([[1, 0, 0], [0, 1, kz]]), (x1 - x0, y1 - y0))) > 0
            dm = (r["face"] & ~hz).astype(np.float32)
            rat = np.clip(Y[y0:y1, x0:x1] / max(stats[r["f"]["id"]], 1e-6), 0, 1.6)
            num[y0:y1, x0:x1] += rat * dm
            den[y0:y1, x0:x1] += dm
        sz = (max(1, Wi // ds), max(1, Hi // ds))
        nb = cv2.GaussianBlur(cv2.resize(num, sz, interpolation=cv2.INTER_AREA), (0, 0), sgF / ds)
        db = cv2.GaussianBlur(cv2.resize(den, sz, interpolation=cv2.INTER_AREA), (0, 0), sgF / ds)
        Gs = np.where(db > 1e-3, nb / np.maximum(db, 1e-6), 1.0)
        Gs = np.clip(Gs, 1 - cfg["field_clip"], 1 + cfg["field_clip"]).astype(np.float32)
        field[g_] = cv2.resize(Gs, (Wi, Hi), interpolation=cv2.INTER_LINEAR)

    def _wall_light(r, x0, y0, x1, y1):
        """the light across one front: the run's plane (continuous over the joints) x the gentle field"""
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        lp = lvl_plane.get(r["g"])
        if lp is None:
            pl = np.ones((y1 - y0, x1 - x0), np.float32)
        else:
            pl = np.exp(lp[1] * (xx - r["cx"]) + lp[2] * (yy - r["cy"])).astype(np.float32)
        return pl * field.get(r["g"], np.ones((Hi, Wi), np.float32))[y0:y1, x0:x1]
    for ri, r in enumerate(recs):
        f, q = r["f"], r["q"]
        x0, y0, x1, y1 = r["win"]
        W_, H_ = x1 - x0, y1 - y0
        face, hm, g, outer = r["face"], r["hm"], r["g"], r["outer"]
        D = D_used[f["id"]] if r["virt"] else min(D_used[f["id"]], cap[g])
        sub = Y[y0:y1, x0:x1]
        door = (face & ~hm).astype(np.float32)
        if r["virt"]:
            # a new door where none is: the light of the neighbours (their plane across the run), clean joints,
            # the photo's grain - nothing from the opening (shelves, bottles, the dark inside)
            if lvl_plane.get(g) is not None:
                grad = _wall_light(r, x0, y0, x1, y1)
            else:
                c1, c2 = r["plane"]
                yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
                grad = np.clip(np.exp(c1 * (xx - r["cx"]) + c2 * (yy - r["cy"])), 0.85, 1.15).astype(np.float32)
            shade = np.ones((H_, W_), np.float32)
            sheen = np.zeros((H_, W_), np.float32)
            sh_sides = {i for i, s_ in enumerate(f["sides"]) if s_ in shared or side_count.get(s_, 0) > 1}
            edge = _edge_profile(q, x0, y0, W_, H_, sh_sides, cfg["edge_gap"], cfg["edge_highlight"])
            rho = f.get("reflectance", RHO[g])
            E = (D / rho) * grad * edge
            a_out = outer * (1 - occ[y0:y1, x0:x1])
            rng = np.random.default_rng(_grain_seed(pkey, f.get("id", ri), q, seed + ri))
            nz = cv2.GaussianBlur(rng.standard_normal((H_, W_)).astype(np.float32), (0, 0), 0.55)
            r.update(E=E.astype(np.float32), a=a_out.astype(np.float32), rho=float(rho), alpha_h=np.zeros((H_, W_), np.float32),
                     Dloc=None, s_raw=None, s_eff=None, hmask=hm.copy(), shade=shade, sheen=sheen, noise=nz,
                     Elevel=float(D / rho), w_plain=0.0, tex=0.0, aniso=0.0)
            for k in ("outer", "face"):
                r.pop(k, None)
            continue
        # broad light across the door (as v5)
        sg = max(8, 0.35 * min(W_, H_))
        clipped = np.minimum(sub, 1.6 * stats[f["id"]])
        smooth, _ = _nblur(clipped, door, sg)
        if lvl_plane.get(g) is not None and cfg["even_light"] >= 1 and not r.get("side"):
            grad = _wall_light(r, x0, y0, x1, y1)              # v8: the run's light, not this front's own
        else:
            lo, hi = (0.85, 1.12) if g == "U" else (0.8, 1.15)
            grad = np.clip(smooth / max(stats[f["id"]], 1e-6), lo, hi)
        if f.get("shadow_top", f["sides"][0] in ("CT", "CTC")):
            msk = door
            rows = np.array([np.median(sub[i][msk[i] > 0]) if (msk[i] > 0).sum() > 10 else np.nan
                             for i in range(H_)])
            ok = ~np.isnan(rows)
            if ok.sum() > 2:
                rows = np.interp(np.arange(H_), np.arange(H_)[ok], rows[ok])
                prof = cv2.GaussianBlur(rows[:, None].astype(np.float32), (1, 0), sigmaX=1, sigmaY=3).ravel()
                prof = np.clip(prof / np.percentile(rows, 80), 0.35, 1.0)
                prof = np.maximum.accumulate(prof)
                # v8: the shadow under the worktop is a band at the top of the front, not the whole drawer
                # (on a very dark old front the row profile is mostly noise and darkened the drawer against
                # its neighbours)
                band = np.clip(np.arange(H_) / max(cfg["shadow_top_depth"] * H_, 1.0), 0, 1) ** 1.5
                prof = np.maximum(np.maximum(prof, band), cfg["shadow_top_min"])
                grad = grad * prof[:, None]
        # the photo's own shading: local mean (mid scale) and the fine shadows, old texture removed
        fill_level, _ = _nblur(sub, door, 6.0)
        Yd = np.where(door > 0, sub, fill_level)
        mid, cov = _nblur(Yd, np.maximum(door, 0.05), 10.0)
        ratio = Yd / np.maximum(mid, 1e-6)
        if DOT_PATTERN:                                         # 15.11 (יובל, מטבח-E): a dotted / perforated old front -
            ratio = _dots_out(ratio, door)                      # its dots do not go into the new colour
        rt = cv2.morphologyEx(ratio.astype(np.float32), cv2.MORPH_CLOSE, e5)      # thin dark grain lines out
        rt = cv2.medianBlur(np.clip(rt, 0, 4).astype(np.float32), 5)
        fine = np.clip(rt, 0.35, 1.0)
        dm = door > 0
        tex = 1.4826 * float(np.median(np.abs(ratio[dm] - 1))) if dm.sum() > 50 else 0.2
        # wood grain and other old patterns are oriented (stripes); noise and real shadows are not
        bp = cv2.GaussianBlur(np.clip(ratio, 0, 3).astype(np.float32), (0, 0), 1.0)
        gx_ = cv2.Sobel(bp, cv2.CV_32F, 1, 0, ksize=3)
        gy_ = cv2.Sobel(bp, cv2.CV_32F, 0, 1, ksize=3)
        dmi = cv2.erode(dm.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        if dmi.sum() > 50:
            ex_, ey_ = float(np.median(gx_[dmi] ** 2)), float(np.median(gy_[dmi] ** 2))
            aniso = max(ex_, ey_) / max(min(ex_, ey_), 1e-12)
        else:
            aniso = 3.0
        w_plain = (float(np.clip((cfg["plain_tex"] + 0.015 - tex) / 0.015, 0, 1))
                   * float(np.clip((cfg["plain_aniso"] + 0.4 - aniso) / 0.4, 0, 1)) * cfg["shadow_transfer"])
        midr = np.clip(mid / np.maximum(smooth, 1e-6), 0.86, 1.08)
        shade = (1 - w_plain * (1 - fine)) * (1 - w_plain * (1 - midr))     # textured old front: none of it
        if hmode and hm.any():
            # מנוע 1 (13.11, ידיות): the old pull's soft shadow is wider than its mask and stayed in the shading
            # as a grey "ghost" (kitchen-E).  Around the old handle the shading comes from the door around it.
            k2 = float(max(9.0, GHOST_K * min(W_, H_)))
            # (13.11 אחה״צ, שמעיה: ידית C גדולה – הצל שלה יורד ~רוחב אחד מתחת לידית) – רדיוס k2, ועוד k2 למטה
            zone = cv2.dilate(hm.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(k2) + 1,) * 2))
            dn2 = int(k2)
            zone = np.maximum(zone, cv2.warpAffine(zone, np.float32([[1, 0, 0], [0, 1, dn2]]), (W_, H_)))
            soft = np.clip(cv2.GaussianBlur(zone.astype(np.float32), (0, 0), k2 / 3.0) * 1.6, 0, 1)   # inside too
            keep_m = (cv2.erode((door > 0).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & (zone == 0)   # not the gap's dark rim
            if keep_m.sum() > 50 and soft.any():
                ref, cov = _nblur(shade.astype(np.float32), keep_m.astype(np.float32), k2)
                wc = np.clip(cov / 0.05, 0, 1)                   # no clean door within reach: the door's median
                ref = ref * wc + float(np.median(shade[keep_m])) * (1 - wc)
                shade = shade * (1 - soft) + ref * soft
        # sheen: where the old surface showed windows / lamps (bright above its local level), a broad soft glow
        hi_ = np.clip(sub / np.maximum(smooth, 1e-6) - 1.08, 0, 1.5) * (door > 0)
        sheen = cv2.GaussianBlur(hi_.astype(np.float32), (0, 0), 9.0) * cfg["sheen"]
        # joints and edges
        sh_sides = {i for i, s_ in enumerate(f["sides"]) if s_ in shared or side_count.get(s_, 0) > 1}
        edge = _edge_profile(q, x0, y0, W_, H_, sh_sides, cfg["edge_gap"], cfg["edge_highlight"])
        # handles: matte the metal against the door (no halo, no ring of old finish).  alpha = share of metal
        # in the pixel; the door part of a pixel (and the handle's real cast shadow) gets the new colour.
        lin_w = lin[y0:y1, x0:x1]
        alpha_h = np.zeros((H_, W_), np.float32)
        Dloc = s_raw = s_eff = None
        if hm.any() and not hmode:
            core_h = cv2.erode(hm.astype(np.uint8), e5) > 0
            Dl = np.empty_like(lin_w)
            for ch in range(3):
                Dl[..., ch], _ = _nblur(lin_w[..., ch], door, 4.0)
            yD = np.maximum(Dl @ YW, 1e-5)
            yP = np.maximum(lin_w @ YW, 1e-5)
            cD, cP = Dl / yD[..., None], lin_w / yP[..., None]
            cpx = core_h if core_h.sum() >= 4 else hm
            dev = np.abs(yP - yD)[cpx]
            sel = dev >= np.median(dev)
            Hc = np.median(lin_w[cpx][sel], 0)
            yH = max(float(Hc @ YW), 1e-5)
            cH = Hc / yH
            dc = cH[None, None, :] - cD
            n2 = (dc ** 2).sum(-1)
            a_chroma = np.clip(((cP - cD) * dc).sum(-1) / np.maximum(n2, 1e-6), 0, 1)
            chroma_diff = np.abs(cP - cD).max(-1)
            ratio_ = yP / yD
            shadow_like = ((yP < yD) * np.clip((0.12 - chroma_diff) / 0.04, 0, 1)
                           * np.clip((ratio_ - 0.4) / 0.1, 0, 1))
            yDm = float(np.median(yD[hm]))
            # the metal has its own colour - clearly more than the door's own colour varies (wood grain)
            ring_d = (cv2.dilate(hm.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~hm & (door > 0)
            if ring_d.sum() > 30:
                cdv = cP[ring_d] - np.median(cP[ring_d], 0)
                door_var = float(np.median((cdv ** 2).sum(-1)))
            else:
                door_var = 0.0
            distinct = float(np.median(n2[hm])) > max(0.012, 9.0 * door_var)
            # soft shadow on the door: darker, the door's colour, and away from the crisp edges of the metal
            lys = cv2.GaussianBlur(np.log(np.maximum(yP, 1e-4)).astype(np.float32), (0, 0), 0.8)
            gmag = np.hypot(cv2.Sobel(lys, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(lys, cv2.CV_32F, 0, 1, ksize=3)) / 8
            near_edge = cv2.dilate((gmag > 0.45).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            core_in = cv2.erode(core_h.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            soft_shadow = (yP < yD) & ~near_edge & (chroma_diff < 0.12)
            use_colour = (f.get("handle_metal", cfg.get("handle_metal")) == "colour")   # brass / gold (operator)
            if yH > 1.3 * yDm and not use_colour:
                # bright metal on a darker door (steel on wenge): by luminance only - everything darker than
                # the door is door or shadow (the chroma of a dark door is mostly noise)
                # linear-light mixing against the brightest metal within 2 px (a bar is bright on top,
                # darker underneath; its anti-aliased rim is mostly door)
                ym = np.where(core_h & (yP > yD), yP, 0).astype(np.float32)
                yHl = cv2.dilate(ym, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
                yHl = np.maximum(yHl, yD + 0.35 * (yH - yD))
                t_ = np.clip((yP - yD) / np.maximum(yHl - yD, 1e-4), 0, 1)
                # the lit face of the bar is kept; its dark underside and rim mostly reflect the door, so they
                # take the new colour (a clean steel line, like a real bar on a light door)
                # one solid piece of metal: the lit part, its small gaps closed (brushed steel has dark stripes)
                ab = ((t_ > 0.42) & hm).astype(np.uint8)
                ab = cv2.morphologyEx(ab, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
                a = cv2.GaussianBlur(ab.astype(np.float32), (0, 0), 0.6)
                # the darker part of a steel bar is a reflection of the old dark door: on a new light colour it
                # lightens with it (refl), and the metal is cleaned of JPEG mottling
                refl = (np.clip(1 - (yP - yD) / np.maximum(yHl - yD, 1e-4), 0, 1) * hm).astype(np.float32)
                # brushed steel is smooth along the bar: average along its axis (dots and JPEG blocks go,
                # the bright-top / dark-bottom profile across the bar stays)
                ys_, xs_ = np.nonzero(ab)
                if xs_.size > 10:
                    pts = np.c_[xs_, ys_].astype(np.float32)
                    pts -= pts.mean(0)
                    ev, evec = np.linalg.eigh(np.cov(pts.T))
                    u = evec[:, 1]
                    kl = 25
                    ker = np.zeros((kl, kl), np.float32)
                    c_ = (kl - 1) / 2
                    cv2.line(ker, (int(round(c_ - u[0] * c_)), int(round(c_ - u[1] * c_))),
                             (int(round(c_ + u[0] * c_)), int(round(c_ + u[1] * c_))), 1.0, 1, cv2.LINE_AA)
                    ker /= max(ker.sum(), 1e-6)
                    mk = ab.astype(np.float32)
                    den = cv2.filter2D(mk, -1, ker, borderType=cv2.BORDER_CONSTANT)
                    ms_ = np.dstack([cv2.filter2D(lin_w[..., ch] * mk, -1, ker, borderType=cv2.BORDER_CONSTANT)
                                     for ch in range(3)]) / np.maximum(den, 1e-4)[..., None]
                    ms_ = np.where((den > 0.2)[..., None], ms_, lin_w)
                    ms_ = cv2.GaussianBlur(ms_.astype(np.float32), (0, 0), 0.7)
                    refl = np.where(den > 0.2, cv2.filter2D(refl * mk, -1, ker, borderType=cv2.BORDER_CONSTANT)
                                    / np.maximum(den, 1e-4), refl)
                    r["metal_s"] = ms_.astype(np.float32)
                else:
                    r["metal_s"] = lin_w.astype(np.float32)
                r["refl"] = refl.astype(np.float32)
            elif distinct or use_colour:
                # metal with its own colour (brass on white, black on oak): by colour.  The metal's
                # brightness varies (highlights, dark side), its colour does not; a grey shadow on the door
                # and the bright door right next to the handle keep the door's colour, so they are door.
                a = np.clip((np.clip(a_chroma * 1.4, 0, 1) - 0.12) / 0.75, 0, 1)
                a = np.where(core_h & (yP > 1.15 * yD) & (a_chroma > 0.25), 1.0, a)   # highlights
            elif yH < 0.7 * yDm:
                # neutral dark metal on a lighter door (chrome / black on white or light wood): by luminance;
                # a pixel only a little darker than the door is metal only if it is also as neutral as the
                # light (chrome) - a shadow on the door keeps the door's colour
                a = np.clip((yD - yP) / np.maximum(yD - yH, 1e-4), 0, 1)
                cN = light[g] / float(light[g] @ YW)
                dN = cN[None, None, :] - cD
                nN = (dN ** 2).sum(-1)
                if float(np.median(nN[hm])) > 0.0015:
                    t = np.clip(((cP - cD) * dN).sum(-1) / np.maximum(nN, 1e-4), 0, 1)
                    a = np.where(ratio_ < 0.3, a, a * np.clip((t - 0.35) / 0.3, 0, 1))
                a = np.where(a < 0.6, a * (1 - shadow_like), a)
                a = np.clip((a - 0.12) / 0.7, 0, 1)
                a = np.where(soft_shadow, 0.0, a)
                hl = core_in & (yP > 1.5 * yD) & (chroma_diff > 0.02)
                hl &= cv2.dilate((a > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
                a = np.where(hl, 1.0, a)                                     # highlights inside the metal
            else:
                # neutral metal close to the door's brightness: by distance from the door colour
                dHD = float(np.linalg.norm(Hc - np.median(Dl[hm], 0)))
                dist = np.linalg.norm(lin_w - Dl, axis=-1)
                a = np.clip(dist / max(dHD, 0.25 * yDm + 0.01), 0, 1)
                a = np.clip((a - 0.12) / 0.7, 0, 1)
                a = np.where(core_h, np.maximum(a, 0.85), a * (1 - shadow_like))
                a = np.where(soft_shadow, 0.0, a)
            a = np.where(hm, a, 0).astype(np.float32)
            # specks: small separate bits are door, not metal (keep the handle's own pieces)
            nlab, lab_, st_, _ = cv2.connectedComponentsWithStats((a > 0.5).astype(np.uint8), connectivity=8)
            if nlab > 2:
                areas = st_[1:, cv2.CC_STAT_AREA]
                keep = np.zeros(nlab, bool)
                keep[1:] = areas >= max(12, 0.08 * areas.max())
                small = ~keep[lab_] & (lab_ > 0)
                grow = cv2.dilate(small.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
                a = np.where(grow & ~cv2.dilate(keep[lab_].astype(np.uint8) * (lab_ > 0), np.ones((3, 3), np.uint8)).astype(bool), 0, a)
            alpha_h = (cv2.GaussianBlur(a, (0, 0), 0.5) * hm).astype(np.float32)
            r["hbranch"] = ("colour" if use_colour else "bright" if yH > 1.3 * yDm else "colour" if distinct else
                            "dark" if yH < 0.7 * yDm else "near")
            # shading of the door part: measured where the pixel is door, filled under the metal
            dl_ = (alpha_h < 0.2).astype(np.float32)
            sr = np.clip(ratio_, 0.2, 1.5).astype(np.float32)
            sf, _ = _nblur(sr, dl_ * hm + door, 2.0)
            s_raw = np.where(dl_ > 0, sr, sf).astype(np.float32)
            # inside the handle area the real shading is always used (its shadow gives the handle its depth;
            # a misread piece of metal is re-lit in the new colour instead of keeping the old finish)
            # (on a very dark old door the ratio is mostly sensor noise: there the synthetic shadow is used)
            w_rel = float(np.clip((yDm - 0.012) / 0.03, 0, 1))
            s_sm = cv2.GaussianBlur(s_raw, (0, 0), 1.2)
            s_eff = (1 - w_rel * (1 - np.clip(s_sm, 0.3, 1.0))).astype(np.float32)
            r["w_rel"] = w_rel
            Dloc = Dl.astype(np.float32)
        # the synthetic handle shadow: only where the real one cannot be read (dark / textured old fronts)
        hsd = cfg["handle_shadow"] * (1 - w_plain)
        if hsd > 0 and hm.any() and not hmode:
            hs = (alpha_h > 0.5).astype(np.float32)
            M = np.float32([[1, 0, 0], [0, 1, 3.0]])
            hshadow = cv2.GaussianBlur(cv2.warpAffine(hs, M, (W_, H_)), (0, 0), 2.0)
            shade = shade * (1 - hsd * np.clip(hshadow, 0, 1) * (1 - hm * r.get("w_rel", 0.0)))   # inside: the real one if readable
        rho = f.get("reflectance", RHO[g])
        E = (D / rho) * grad * shade * edge
        a_out = outer * (1 - occ[y0:y1, x0:x1])
        # grain: the photo's own noise (deterministic per photo and front: the same in every shade)
        rng = np.random.default_rng(_grain_seed(pkey, f.get("id", ri), q, seed + ri))
        nz = cv2.GaussianBlur(rng.standard_normal((H_, W_)).astype(np.float32), (0, 0), 0.55)
        r.update(E=E.astype(np.float32), a=a_out.astype(np.float32), rho=float(rho), alpha_h=alpha_h, Dloc=Dloc,
                 s_raw=s_raw, s_eff=s_eff, hmask=hm.copy() if not hmode else np.zeros_like(hm), shade=shade.astype(np.float32),
                 sheen=sheen.astype(np.float32), noise=nz, Elevel=float(D / rho), w_plain=w_plain, tex=tex,
                 aniso=aniso)
        for k in ("outer", "face"):
            r.pop(k, None)
    # virtual fronts: the handle of a neighbour ("handle_like": "f", "handle_mirror": true), metal and all.
    # "handle" stays a yes/no field (export_calc reads it); the older form "handle": "like:f" still works.
    byid = {r["f"]["id"]: r for r in recs}
    for r in recs:
        src_id = str(r["f"].get("handle_like") or "")
        old = str(r["f"].get("handle", ""))
        if not src_id and old.startswith("like:"):
            src_id = old[5:]
        if not (r["virt"] and src_id) or hmode:
            continue
        sr = byid.get(src_id)
        if sr is None or sr["virt"] or not sr["hmask"].any():
            continue
        sx0, sy0, sx1, sy1 = sr["win"]
        x0, y0, x1, y1 = r["win"]
        sq = np.asarray(sr["q"], np.float32) - [sx0, sy0]
        if r["f"].get("handle_mirror"):
            sq = sq[[1, 0, 3, 2]]
        tq = np.asarray(r["q"], np.float32) - [x0, y0]
        Hm = cv2.getPerspectiveTransform(np.float32(sq), np.float32(tq))
        W_, H_ = x1 - x0, y1 - y0
        a_src = sr["alpha_h"] * sr["hmask"]
        va = cv2.warpPerspective(a_src.astype(np.float32), Hm, (W_, H_), flags=cv2.INTER_LINEAR)
        vrgb = cv2.warpPerspective(lin[sy0:sy1, sx0:sx1].astype(np.float32), Hm, (W_, H_), flags=cv2.INTER_LINEAR)
        va = np.clip(va, 0, 1) * r["a"]
        hs = (va > 0.5).astype(np.float32)
        hshadow = cv2.GaussianBlur(cv2.warpAffine(hs, np.float32([[1, 0, 0], [0, 1, 3.0]]), (W_, H_)), (0, 0), 2.0)
        r["E"] = (r["E"] * (1 - cfg["handle_shadow"] * np.clip(hshadow, 0, 1) * (1 - va))).astype(np.float32)
        r["vh_a"], r["vh_rgb"] = va.astype(np.float32), vrgb
    if hmode in ("bar", "integrated"):                          # stage 3: the new handles (shadow / groove in E)
        _plan_handles(img, spec, recs, cfg, hmode, info)
    if hmode:
        info["handles_mode"] = hmode
    # v8: what the neighbour check measures - every front's flat inner part (no joints, handles, occluders)
    e21 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
    for r in recs:
        x0, y0, x1, y1 = r["win"]
        m = (r["a"] > 0.99) & ~(cv2.dilate(r["hmask"].astype(np.uint8), e5) > 0)
        if r.get("vh_a") is not None:
            m &= r["vh_a"] < 0.02
        mi = cv2.erode(m.astype(np.uint8), e21) > 0
        if mi.sum() < 150:
            mi = cv2.erode(m.astype(np.uint8), e5) > 0
        r["inner"] = mi                                         # (the quality gate measures the render here)
        if mi.sum() >= 30:
            idx = np.flatnonzero(mi.ravel())
            if idx.size > 1500:                                 # a fixed sample (the same in every shade)
                idx = idx[np.linspace(0, idx.size - 1, 1500).astype(int)]
            r["m_E"] = r["E"].ravel()[idx].astype(np.float32)[None, :]
            r["m_sheen"] = r["sheen"].ravel()[idx].astype(np.float32)[None, :]
        else:
            r["m_E"] = r["m_sheen"] = None
    pairs = _neighbour_pairs([(r["f"]["id"], r["g"], r["q"]) for r in recs if not r.get("side")])
    info["neighbours"] = [list(p) for p in pairs]
    # the noise std of the generated pattern after the same high-pass (to match the photo)
    t = cv2.GaussianBlur(np.random.default_rng(1).standard_normal((256, 256)).astype(np.float32), (0, 0), 0.55)
    k_hp = float((t - cv2.GaussianBlur(t, (0, 0), 1.2)).std())
    touched = np.zeros(img.shape[:2], bool)
    for r in recs:
        x0, y0, x1, y1 = r["win"]
        touched[y0:y1, x0:x1] |= r["a"] > 1e-4
    xrecs = []
    if extras or cfg.get("seams"):
        xrecs = _prepare_extras(img, spec, extras, recs, cfg, Y, lin, occ, RHO, light, info, seed, pkey)
        for x in xrecs:
            x0, y0, x1, y1 = x["win"]
            touched[y0:y1, x0:x1] |= x["a"] > 1e-4
    ys, xs = np.nonzero(touched)
    region = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if xs.size else None
    info["fronts"] = {r["f"]["id"]: dict(tex=round(r["tex"], 3), aniso=round(r["aniso"], 2), plain=round(r["w_plain"], 2),
                                         handle=r.get("hbranch")) for r in recs}
    return dict(cfg=cfg, lin=lin, recs=recs, light=light, info=info, touched=touched, region=region,
                shape=img.shape, noise=(nl, ns, k_hp), pairs=pairs, xrecs=xrecs)


def _prepare_style(base, style):
    recs = []
    frames = shaker_frames(base["recs"], SHAKER_STYLES[style]) if style in SHAKER_STYLES else {}
    for r in base["recs"]:
        S = Hl = None
        f, q = r["f"], r["q"]
        if style in SHAKER_STYLES and f.get("kind") != "panel" and frames.get(f["id"], 0) is not None:
            x0, y0, x1, y1 = r["win"]
            fq = inset(q, 1.0)
            w = int(round(np.linalg.norm(fq[1] - fq[0]) + np.linalg.norm(fq[2] - fq[3])) / 2)
            h = int(round(np.linalg.norm(fq[3] - fq[0]) + np.linalg.norm(fq[2] - fq[1])) / 2)
            if w > 4 and h > 4:
                Ms, Mh = shaker_shade(w, h, f["kind"], f=frames.get(f["id"]), hl=True,
                                      bevel_k=SHAKER_STYLES["shaker"] / SHAKER_STYLES[style])
                Hm = door_warp(fq - [x0, y0], (w, h), None)
                S = cv2.warpPerspective(Ms, Hm, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR, borderValue=1.0)
                Hl = cv2.warpPerspective(Mh, Hm, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR, borderValue=0.0)
        recs.append(dict(r, S=S, Hl=Hl))
    return dict(base, recs=recs, base=base, style=style)


# ---- the colour ----------------------------------------------------------------------------------
def _colour(paint, L, rho, ES, sheen, Elevel, cfg, gloss):
    """the new colour of a front (linear BGR, H x W x 3) from its light ES - no grain, no handles"""
    F = cfg["interreflect"]
    k0 = cfg["shoulder"]
    desat, sc = cfg["desat"], cfg["shadow_chroma"]
    pl = paint * L
    if F > 0:
        gain = (1 - rho * F) / (1 - np.clip(pl, 0, 0.95) * F)
        pl = pl * gain
    newc = pl[None, None, :] * ES[:, :, None]
    if cfg["sheen"] > 0:                                     # matte sheen, by the finish (acryl 0.1, polymer 0.05)
        newc = newc + (L * Elevel * 0.85 * min(gloss / 0.1, 2.0))[None, None, :] * sheen[:, :, None]
    if desat > 0:
        Yd = (newc @ YW)[:, :, None]
        newc = Yd + (newc - Yd) * (1 - desat)
    Yn = newc @ YW
    Ys = np.where(Yn > k0, k0 + (1 - k0) * (1 - np.exp(-(Yn - k0) / (1 - k0))), Yn)
    newc = newc * (Ys / np.maximum(Yn, 1e-6))[:, :, None]
    if sc > 0:
        lab = lin_bgr_to_oklab(newc)
        ref = lin_bgr_to_oklab((paint * L)[None, None, :])[0, 0]
        C = np.hypot(lab[..., 1], lab[..., 2]) + 1e-6
        Cref = float(np.hypot(ref[1], ref[2]))
        t = np.clip(lab[..., 0] / max(float(ref[0]), 1e-6), 0, 1)
        Cwant = C * (1 - sc) + sc * Cref * t ** 0.5
        Cwant = np.minimum(Cwant, C * 1.8)
        lab[..., 1:] *= (Cwant / C)[..., None]
        newc = np.maximum(oklab_to_lin_bgr(lab), 0)
    Yn = (newc @ YW)[:, :, None]
    mx = newc.max(2, keepdims=True)
    s_ = np.where(mx > 1.0, np.clip((1.0 - Yn) / np.maximum(mx - Yn, 1e-6), 0, 1), 1.0)
    return np.minimum(Yn + (newc - Yn) * s_, 1.0)


def _lab_of(c_lin):
    s = (to_srgb(np.asarray(c_lin, np.float32).reshape(1, 1, 3)) / 255.0).astype(np.float32)
    return cv2.cvtColor(s, cv2.COLOR_BGR2LAB)[0, 0].astype(float)


def _uniform(prep, paint, gloss):
    """v8 (9.11, manager 6): neighbouring fronts of a group must look the same colour.  Measures every front's
    flat inner colour in this shade (the same colour pipeline, on its median light) and, while a pair of
    neighbours differs by more than uniform_dL / uniform_dE, brings the two closer (a scale on the light of the
    whole front - shadows, handles and grain inside it stay) and measures again.  Returns {id: scale}."""
    cfg = prep["cfg"]
    recs = {r["f"]["id"]: r for r in prep["recs"] if r.get("m_E") is not None}
    pairs = [(a, b) for a, b in prep.get("pairs", []) if a in recs and b in recs]
    u = {k: 0.0 for k in recs}
    rep = {}
    tolL, tolE = cfg["uniform_dL"], cfg["uniform_dE"]
    if not pairs or tolL <= 0:
        return {}, {}

    def colour(k):
        """median Lab and luminance of the front's inner sample in this shade"""
        r = recs[k]
        s_ = float(np.exp(u[k]))
        c = _colour(paint, prep["light"][r["g"]], r["rho"], r["m_E"] * s_, r["m_sheen"], r["Elevel"] * s_,
                    cfg, gloss)
        lab = cv2.cvtColor((to_srgb(c) / 255.0).astype(np.float32), cv2.COLOR_BGR2LAB)[0]
        return np.median(lab, 0).astype(float), max(float(np.median(c[0] @ YW)), 1e-6)
    worst0 = None
    for it in range(12):
        for k in recs:
            rep[k] = colour(k)
        over, worst = False, 0.0
        acc = {k: [] for k in recs}
        for a, b in pairs:
            la, lb = rep[a][0], rep[b][0]
            dL, dE = abs(la[0] - lb[0]), float(np.linalg.norm(la - lb))
            ratio = max(dL / tolL, dE / tolE)
            worst = max(worst, ratio)
            if ratio > 1.0:
                over = True
                # close the gap in lightness (L*), on the light of the front: dlnE ~ dL / (dL/dlnE)
                gap = (la[0] - lb[0]) * (1 - 0.85 / ratio)
                acc[a].append(-0.5 * gap)
                acc[b].append(0.5 * gap)
        if worst0 is None:
            worst0 = worst
        if not over:
            break
        for k, mv in acc.items():                               # every front: the mean of what its pairs ask
            if mv:
                # dL*/dlnE of this front in this shade (numerically, on its own sample)
                u0 = u[k]
                u[k] = u0 + 0.05
                l_hi = colour(k)[0][0]
                u[k] = u0
                slope = max((l_hi - rep[k][0][0]) / 0.05, 3.0)
                u[k] = float(np.clip(u0 + 0.8 * np.mean(mv) / slope, -0.5, 0.5))
    scale = {k: float(np.exp(v)) for k, v in u.items() if abs(v) > 1e-4}
    return scale, dict(passes=it + 1, worst_before=round(worst0, 2), worst_after=round(worst, 2))


# RULER-APP (T-093): flatten_light measures the slow light on the fronts' own pixels only (alpha > 0.98, no handle).
# Yuval's: weighted by the fronts' soft alpha, so the edge pixels - part front, part whatever lies under them (a
# plinth, a strip) - carried that part into the light field, and changing a plinth moved the fronts above it by
# ~1 level up to ~60 px away. The gain is still applied with the soft alpha. False = Yuval's behaviour.
RULER_FLATTEN_OWN = True


def flatten_light(lin, weights, k=0.5, sigma=40.0, field_weights=None):
    """14.11 (יובל: "הגוונים צריכים להיות זהים ויפים"): the slow light along a run (a window on one side, a shadow
    under the worktop on the other) is real, but on new fronts it reads as "this door is another colour".  Inside
    every group (U / B) the low-frequency colour (each channel, linear light, a Gaussian of `sigma` px, normalised
    over the group's own fronts) moves `k` of the way to the group's median; the detail above that scale - edges,
    grain, the shading of a single door - stays.  lin: float BGR, linear, changed in place; weights: {group: HxW
    float 0..1} (0 = not a front of the group / a handle / a side panel)."""
    for g, w in weights.items():
        if w is None or float(w.max()) <= 0:
            continue
        ys, xs = np.nonzero(w > 0)
        pad = int(3 * sigma)
        y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad + 1, lin.shape[0])
        x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad + 1, lin.shape[1])
        ww = w[y0:y1, x0:x1].astype(np.float32)
        reg = lin[y0:y1, x0:x1]
        fw = ww if field_weights is None or field_weights.get(g) is None else \
            field_weights[g][y0:y1, x0:x1].astype(np.float32)          # RULER-APP (T-093)
        den = cv2.GaussianBlur(fw, (0, 0), sigma)
        lf = cv2.GaussianBlur(reg * fw[..., None], (0, 0), sigma) / np.maximum(den, 1e-4)[..., None]
        inside = ww > 0.5
        if inside.sum() < 500:
            continue
        ref = np.median(lf[inside], 0).astype(np.float32)
        tgt = ref + k * (lf - ref)
        gain = np.clip(tgt / np.maximum(lf, 1e-5), 0.6, 1.6)
        lin[y0:y1, x0:x1] = reg * (1 + (gain - 1) * ww[..., None])
    return lin


def _group_even(prep, out, flatten=True):
    """14.11 (מטבח שמעיה, מנהל 8): the final colour of every front, measured on the painted image, must be within
    group_even (dE76) of the median of its group (U / B).  _uniform evens neighbours on the model; a slow light
    gradient along a run, or a narrow strip lit by the old colour next to it, still drifts further.  A front out of
    the range gets one gain per channel over its whole face (its shading, edges and grain stay): the group's hue,
    and - for a front-facing front - a lightness clamped to group_even_L.  Side panels ("facing": "side") keep their
    own lightness (a real shadow), only the hue moves.  Changes `out` in place; returns {id: dE before} of the fronts
    it moved."""
    cfg = prep["cfg"]
    tol, tolL = float(cfg.get("group_even", 0.5)), float(cfg.get("group_even_L", 0.3))
    meas = []
    for r in prep["recs"]:
        if r.get("virt") or r.get("a") is None:
            continue
        x0, y0, x1, y1 = r["win"]
        a = r["a"]
        m = a > 0.98
        if r.get("alpha_h") is not None:
            m &= r["alpha_h"] < 0.05
        m = cv2.erode(m.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
        if m.sum() < 400:
            continue
        c = np.median(out[y0:y1, x0:x1][m], 0).astype(np.float32)
        lab = cv2.cvtColor((to_srgb(c[None, None, :]) / 255.0).astype(np.float32), cv2.COLOR_BGR2LAB)[0, 0]
        meas.append((r, c, lab.astype(float)))
    moved = {}
    for g in sorted({r["g"] for r, _, _ in meas}):
        grp = [t for t in meas if t[0]["g"] == g]
        ref_set = [t for t in grp if not t[0].get("side")] or grp
        if len(grp) < 2:
            continue
        ref = np.median(np.array([t[2] for t in ref_set]), 0)
        ref_c = np.median(np.array([t[1] for t in ref_set]), 0)
        ref_chr = ref_c / max(float(ref_c @ YW), 1e-6)                 # the group's hue, at luminance 1
        for r, c, lab in grp:
            d = lab - ref
            dE = float(np.linalg.norm(d))
            if dE <= tol or dE > 6.0:                                    # > 6: a real other place (deep shadow), not a drift
                continue
            Lt = lab[0] if r.get("side") else float(np.clip(lab[0], ref[0] - tolL, ref[0] + tolL))
            fy = (Lt + 16.0) / 116.0                                    # L* -> relative luminance Y (white = 1)
            Yt = fy ** 3 if fy > 0.20689655 else (fy - 16.0 / 116.0) / 7.787
            target = ref_chr * Yt
            gain = np.clip(target / np.maximum(c, 1e-6), 0.6, 1.6).astype(np.float32)
            x0, y0, x1, y1 = r["win"]
            w = r["a"].astype(np.float32)
            if r.get("alpha_h") is not None:
                w = w * (1 - r["alpha_h"])
            reg = out[y0:y1, x0:x1]
            out[y0:y1, x0:x1] = reg * (1 + (gain[None, None, :] - 1) * w[:, :, None])
            moved[r["f"]["id"]] = round(dE, 2)
    k = float(cfg.get("light_flatten", 0.25)) if flatten else 1.0
    if k < 1.0:
        H, W = out.shape[:2]
        wg, wf = {}, {}
        for r in prep["recs"]:
            if r.get("virt") or r.get("side") or r.get("a") is None:
                continue
            x0, y0, x1, y1 = r["win"]
            w = r["a"].astype(np.float32)
            if r.get("alpha_h") is not None:
                w = w * (1 - r["alpha_h"])
            m = wg.setdefault(r["g"], np.zeros((H, W), np.float32))
            m[y0:y1, x0:x1] = np.maximum(m[y0:y1, x0:x1], w)
            if RULER_FLATTEN_OWN:                                     # RULER-APP (T-093): the field from own px only
                own = (r["a"] > 0.98) & ((r["alpha_h"] < 0.05) if r.get("alpha_h") is not None else True)
                mo = wf.setdefault(r["g"], np.zeros((H, W), np.float32))
                mo[y0:y1, x0:x1] = np.maximum(mo[y0:y1, x0:x1], own.astype(np.float32))
        flatten_light(out, wg, k, float(cfg.get("light_flatten_sigma", 0.02)) * W, wf if RULER_FLATTEN_OWN else None)
    return moved


def _paint(prep, img, paint_hex, style, gloss=0.1, report=None, mat=None):
    cfg = prep["cfg"]
    paint = hex_lin(paint_hex).astype(np.float32)
    if cfg["chroma_gain"] != 1.0:
        lab_p = lin_bgr_to_oklab(paint[None, None, :])
        lab_p[..., 1:] *= cfg["chroma_gain"]
        paint = np.maximum(oklab_to_lin_bgr(lab_p), 0)[0, 0].astype(np.float32)
    scale, uinfo = _uniform(prep, paint, gloss)
    if report is not None:
        report["uniform"] = dict(uinfo, scale={k: round(v, 3) for k, v in scale.items()})
    out = prep["lin"].copy()
    nl, ns, k_hp = prep["noise"]
    grain = np.zeros(prep["shape"][:2], np.float32)
    hmode = prep["info"].get("handles_mode")
    bar_mat = None
    if hmode is not None:                                        # stage 3: which bar for this colour
        Lp = float(_lab_of(paint)[0])
        bar_mat = "black" if Lp >= H_DEFAULTS["bar_dark_L"] else "nickel"
        if report is not None:
            report["handles"] = dict(mode=hmode, paint_L=round(Lp, 1),
                                     bar=bar_mat if hmode == "bar" else None,
                                     n=sum(1 for r in prep["recs"] if r.get("hbar") is not None) if hmode == "bar"
                                     else len(prep["info"].get("handles_plan") or {}))
    if mat is None or mat[0] == "wood":                         # glass: the strips and plinths stay as they are
        for x in prep.get("xrecs") or []:                        # strips, plinths, seams - under the fronts
            _paint_extra(prep, x, paint, gloss, out, grain, report)
    ppmm_of = front_ppmm(prep["recs"]) if mat is not None else {}
    gplan = _grain_plan(prep["recs"], ppmm_of) if (WOOD_GRAIN_RULE and mat is not None and mat[0] == "wood") else {}
    for r in prep["recs"]:
        if (mat is not None and mat[0] == "wood" and r.get("S") is not None and r["f"].get("kind") == "drawer"
                and _front_h_mm(r, ppmm_of) < WOOD_SHAKER_SLAB_DRAWER_MM):
            r = dict(r, S=None, Hl=None)                         # מנוע 26: מגירה נמוכה בשייקר עץ – חלקה
        x0, y0, x1, y1 = r["win"]
        L = prep["light"][r["g"]]
        k_ = scale.get(r["f"]["id"], 1.0)
        ES = r["E"] * k_ if r["S"] is None else r["E"] * r["S"] * k_
        newc = _colour(paint, L, r["rho"], ES, r["sheen"], r["Elevel"] * k_, cfg, gloss)
        if mat is not None and mat[0] == "wood":
            wl = _wood_layer(mat[1], r, ppmm_of.get(r["f"]["id"], 0.4), gplan.get(r["f"]["id"]))
            if wl is not None:
                newc = newc * wl
                if report is not None and report.get("want_wood"):      # מנוע 7: the layer alone (wood_texture)
                    lay = report.setdefault("wood_layer", np.ones(out.shape, np.float32))
                    a_ = r["a"][:, :, None]
                    lay[y0:y1, x0:x1] = wl * a_ + lay[y0:y1, x0:x1] * (1 - a_)
        elif mat is not None and mat[0] == "glass":
            gl = _glass_layers(r, ppmm_of.get(r["f"]["id"], 0.4))
            if gl is not None:
                fa = gl["frame_a"][..., None]
                albd = hex_lin(GLASS_MILK)[None, None, :] * (1 - fa) + hex_lin(GLASS_FRAME["hex"])[None, None, :] * fa
                diffuse = albd * L[None, None, :] * (np.maximum(ES, r["Elevel"] * k_) * gl["shade"])[..., None]
                F = GLASS_REFLECT * (1 - fa)
                newc = np.minimum(diffuse * (1 - F) + _room_reflection(prep, r["win"]) * F, 1.0)
        if r.get("Hl") is not None:                              # shaker: the lit bevel - visible on any colour
            newc = newc + (L * r["Elevel"] * k_ * SHAKER_SHEEN)[None, None, :] * (r["Hl"] * r["E"] / max(r["Elevel"], 1e-6))[:, :, None]
        a = r["a"][:, :, None]
        reg = out[y0:y1, x0:x1]
        comp = newc * a + reg * (1 - a)
        if r["Dloc"] is not None:                                # handles: matte the metal
            ah = r["alpha_h"][:, :, None]
            hmask = r["hmask"]
            orig = prep["lin"][y0:y1, x0:x1]
            wD = np.clip(ah / 0.15, 0, 1)
            D_true = wD * (r["Dloc"] * r["s_raw"][:, :, None]) + (1 - wD) * orig
            if r.get("metal_s") is not None:                     # steel on a dark old door: clean + re-lit reflection
                ms = r["metal_s"]
                base_m = orig * (1 - ah) + ms * ah
                dN = newc * r["s_eff"][:, :, None] - r["Dloc"] * r["s_raw"][:, :, None]
                matted = np.maximum(base_m + (1 - ah) * (newc * r["s_eff"][:, :, None] - D_true)
                                    + ah * 0.35 * r["refl"][:, :, None] * dN, 0)
            else:
                matted = np.maximum(orig + (1 - ah) * (newc * r["s_eff"][:, :, None] - D_true), 0)
            comp = np.where(hmask[..., None], matted * a + reg * (1 - a), comp)
        if r.get("vh_a") is not None:                            # virtual front: the neighbour's handle
            va = r["vh_a"][:, :, None]
            comp = r["vh_rgb"] * va + comp * (1 - va)
        hb = r.get("hbar")
        if hb is not None:                                       # stage 3: the new bar, in this front's light
            fac = hb["fb"] if bar_mat == "black" else hb["fn"]
            bc = np.minimum(_ALB[bar_mat][None, None, :] * L[None, None, :] * (hb["Eb"] * k_) * fac[:, :, None], 1.0)
            ab = hb["a"][:, :, None]
            comp = comp * (1 - ab) + bc * ab
            hb["bc"] = bc                                        # מנוע 8: for the overlay (LAST_BAR)
        out[y0:y1, x0:x1] = comp
        if cfg["grain"] > 0:                                     # the photo's grain, at the new brightness
            lvl = to_srgb(newc @ YW)
            if hb is not None:
                lvl = lvl * (1 - hb["a"]) + to_srgb(bc @ YW) * hb["a"]
            sig = np.interp(lvl, nl, ns) / max(k_hp, 1e-6) * cfg["grain"]
            gw = grain[y0:y1, x0:x1]
            av = r["a"] * (1 - r["alpha_h"]) * (1 - (r["vh_a"] if r.get("vh_a") is not None else 0))
            grain[y0:y1, x0:x1] = gw * (1 - av) + (r["noise"] * sig) * av
    if cfg.get("group_even", 0) > 0:
        ev = _group_even(prep, out)
        for k_, v_ in _group_even(prep, out, flatten=False).items():   # a 2nd pass after the flattening
            ev.setdefault(k_, v_)
        if report is not None and ev:
            report["group_even"] = ev
    res = img.copy()
    if prep["region"] is None:
        return res
    X0, Y0, X1, Y1 = prep["region"]
    o = out[Y0:Y1, X0:X1]
    s = to_srgb(o) + grain[Y0:Y1, X0:X1, None]
    s = np.clip(s + 0.5, 0, 255).astype(np.uint8)
    t = prep["touched"][Y0:Y1, X0:X1]
    res[Y0:Y1, X0:X1][t] = s[t]
    return res


if __name__ == "__main__":
    mp = sys.argv[2] if len(sys.argv) > 2 else "kitchen4_map.json"
    spec = load(mp)
    img = cv2.imread(spec.get("image", "kitchen4.jpg"))
    styles = json.loads(sys.argv[1])
    for name, st in styles.items():
        r = render(img, spec, st["paint"], st.get("style", "slab"))
        cv2.imwrite(f"r_{name}.jpg", r, [cv2.IMWRITE_JPEG_QUALITY, 94])
        print("wrote", name)


# ---- מנוע 3 (שלב 2–3, 14.11): ידית אינטגרלית - מגרעת מצוירת מעל צבע הקטלוג --------------------------------------
# The routed finger pull is a drawn detail on top of the catalogue colour (export_web.catalog_look flattens the light
# of the render, so a groove "in the light" disappears).  Profile measured on the professional kitchen-H render
# (hero-main-v3, drawers, L* ratios to the face): a sharp dark line right under the cut (0.47), the recess getting
# lighter towards the face (0.64 -> 0.82), a lit lip where the cut meets the face (1.09), the face.
# Base fronts and drawers (group B): along the top edge.  Wall fronts (U): along the bottom edge.  Tall (T): none.
# סבב 3 (יובל 20:24): a run of fronts is ONE cut - the whole band (dark line, recess, lip) is laid once per run: a
# common top line and a common lip line, continuous through the gaps (no step between fronts, even when the map's
# edges are not aligned - the band is redrawn over them, inside the fronts).  A run may turn a corner (a front at an
# angle): the line is a continuous broken line, one straight piece per wall.  A panel in a run (a blind corner, a
# filler) carries the groove too, so the line goes on.
GROOVE_MM = 36.0           # the groove across its height, mm (as in the kitchen-H render)
GROOVE_MIN_PX = 7.0        # at least this many px (a phone photo) - below it the groove reads as a seam
GROOVE_MAX_SHARE = 0.32    # at most this share of the front's height
GROOVE_ROW_MM = 25.0       # edges this close (mm, both along and across) = one run, one cut
GROOVE_TURN_DEG = 2.5      # a change of direction bigger than this inside a run = a corner (a new straight piece)
GROOVE_SS = 4              # supersampling per axis: sharp, anti-aliased lines (no blur)
GROOVE_MIN_IMG = 900       # photos smaller than this (long side): the groove is not offered (integrated_ok = False)
TALL_DRAWER_GROOVE = True  # 19.11: drawers inside a tall unit (under an oven) get the routed pull too
GROOVE_TALL_MM = 1300.0    # a base-group door whose top is higher than this above the floor = tall (no groove)
# מנוע 17 (21.11, יובל 20.11 11:15 בקשה 1115): a tall door (group T, or a base-group door taller than GROOVE_TALL_MM) gets
# the routed pull as a VERTICAL strip along its opening edge, the whole height of the door - like the fridge column -
# not a horizontal cut.  The side = handle_plan (the same side the bar takes: hinge in the map, the pair, the corner, the
# middle of the run); a narrow door ("C"), a top row over the fridge (= a wall cabinet) or a door whose opening edge is
# outside the photo: none.  False = as before (no pull on tall doors).  export_web sets it from switches.json TALL_VGROOVE.
TALL_VGROOVE = False
# L* ratios (to the face) -> linear multipliers below (Y of L*), so the profile holds on any catalogue colour
GROOVE_PROFILE = dict(core=0.47, recess0=0.64, recess1=0.82, lip=1.09)
GROOVE_PROFILE_WALL = dict(core=0.50, recess0=0.80, recess1=0.90, lip=1.04)   # uppers: a quiet pull under the door
GROOVE_MM_WALL = 20.0      # uppers: narrower (the kitchen-H render shows the uppers almost flat)
GROOVE_LIP_ADD = 0.022     # linear light added on the lip (x lip coverage): the lit edge shows on charcoal too


def _y_of_lratio(r, L0=77.0):
    """multiplier of linear light that gives L* = r * L0 (L0 = the face in the reference render)"""
    def Y(L):
        L = max(L, 0.0)
        return ((L + 16.0) / 116.0) ** 3 if L > 8.0 else L / 903.3
    return Y(r * L0) / Y(L0)


def _groove_fronts(img, spec, style="slab"):
    """per front that may carry the groove: id, role, routed edge (two image points), px per mm (the plausible-size
    pose of _plan_handles), the front quad, panel (a panel only joins a run of doors / drawers).
    Uses the cached preparation of render(..., handles="none")."""
    sp = _keep_original(img, spec)                              # exactly as render(): the same cached preparation
    if SEAM_REFINE:
        from geom import refine_seams
        sp = refine_seams(sp, img)
    if EDGE_SNAP > 0:
        from geom import snap_edges
        sp = snap_edges(sp, img, EDGE_SNAP)
    prep = _prepared(img, sp, style, "none")
    recs = prep["recs"]
    cfg = dict(V7)
    cfg.update({k: v for k, v in (sp.get("config", {}) or {}).items()})
    H = dict(H_DEFAULTS)
    H.update({k: v for k, v in cfg.items() if k in H_DEFAULTS})
    Hi, Wi = img.shape[:2]
    f35 = float(((cfg.get("camera") or {}).get("f35")) or 26.0)
    fpx = f35 / 36.0 * max(Hi, Wi)
    K = np.array([[fpx, 0, Wi / 2.0], [0, fpx, Hi / 2.0], [0, 0, 1]], np.float64)
    ppm_at, floor_at = _photo_scale(recs, sp, H)
    vdir = _vertical([r for r in recs if not r["virt"]], K)
    out = []
    for r in recs:
        f = r["f"]
        panel = f.get("kind") == "panel"
        if (r.get("side") or r["virt"] or f.get("type", "front") != "front" or f.get("facing") == "side"
                or f.get("_frame_of")):                          # 15.11: no routed pull on a glass door's frame
            continue
        if not panel and not _eligible(f):
            continue
        g0 = str(f.get("_group_label") or f.get("group") or r["g"])[:1].upper()
        vert = False
        if g0 == "T" and not (TALL_DRAWER_GROOVE and f.get("kind") == "drawer"):
            if not (TALL_VGROOVE and f.get("kind") == "door"):
                continue
            vert = True                                          # מנוע 17: a tall door - a vertical pull (below)                                             # tall units: no routed pull on the doors; 19.11
            # (יובל, המטבח הכחול): a drawer under the oven is a drawer like any other - it gets the pull
        q = np.asarray(r["q"], np.float64)
        ppm = ppm0 = ppm_at(r["cx"])
        hpx = 0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1]))
        cut = q[:, 0].min() < 3 or q[:, 0].max() > Wi - 4 or q[:, 1].min() < 3 or q[:, 1].max() > Hi - 4
        if not panel and not cut:                               # the plausible-size pose (a cut front: the column scale)
            try:
                _, _, _, _, (Wm, Hl, Hr, _) = _pose(q, K, vdir, ppm)
                lo, hi = (300.0, 1200.0) if f["kind"] == "drawer" else (250.0, 620.0)
                k_ = float(np.clip(Wm, lo, hi) / max(Wm, 1e-6))
                if max(Hl, Hr) * k_ > 2500:
                    k_ = 2500.0 / max(Hl, Hr)
                ppm = ppm / float(np.clip(k_, 0.6, 1.6))
            except Exception:
                pass
        if not vert and g0 != "U" and f["kind"] == "door" and not panel:
            fl = floor_at(r["cx"])
            if fl is not None and (fl - _edge_y(q, r["cx"], True)) / ppm0 > GROOVE_TALL_MM:
                if not TALL_VGROOVE:
                    continue                                     # a tall door / pantry in a base run
                vert = True
        if vert:                                                 # מנוע 17: groove_plan lays it along the opening edge
            wpx = 0.5 * (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3]))
            out.append(dict(id=f["id"], g=g0, role="tall", q=q, ppm=float(ppm), hpx=float(hpx), wpx=float(wpx),
                            vert=True, panel=False, bottom=False, a=q[0].copy(), b=q[1].copy()))
            continue
        if g0 == "U":
            role, a, b = "wall", q[3], q[2]
        else:
            if f["kind"] != "drawer":
                fl = floor_at(r["cx"])
                if fl is not None and (fl - _edge_y(q, r["cx"], True)) / ppm0 > GROOVE_TALL_MM:
                    continue                                     # a tall door / pantry in a base run
            role, a, b = ("drawer" if f["kind"] == "drawer" else "panel" if panel else "base"), q[0], q[1]
        out.append(dict(id=f["id"], g=g0, role=role, a=a.copy(), b=b.copy(), ppm=float(ppm), hpx=float(hpx), q=q,
                        bottom=(role == "wall"), panel=panel))
    return out


def _spline_basis(x, knots):
    x = np.asarray(x, np.float64)
    return np.column_stack([np.ones_like(x), x] + [np.maximum(x - k, 0.0) for k in knots])


def groove_plan(img, spec, style="slab"):
    """The grooves of a photo, per run: the fronts, a continuous broken top line (straight per wall) and the groove
    width along it.  {"runs": [{"ids", "bottom", "knots", "top" (spline coefs), "W" (a, b: W = a x + b), "x0", "x1"}],
    "fronts": {id: {...}}, "integrated_ok", "why", "skipped"}.  A routed edge outside the photo (a front cut by the
    frame) gets no groove - we do not invent one."""
    Hi, Wi = img.shape[:2]
    res = dict(fronts={}, runs=[], integrated_ok=max(Hi, Wi) >= GROOVE_MIN_IMG, skipped={})
    if not res["integrated_ok"]:
        res["why"] = "photo %dpx < %d" % (max(Hi, Wi), GROOVE_MIN_IMG)
    if any(e["type"] == "strip" and str(e.get("kind", "")).lower() in PROFILE_KINDS for e in _extras(spec)):
        res["integrated_ok"] = False
        res["why"] = "profile in the map"                        # the kitchen already has a pull profile (13:51 J)
        return res
    fr = _groove_fronts(img, spec, style)
    vfr = [g for g in fr if g.get("vert")]                      # מנוע 17: tall doors - vertical pulls, laid apart
    fr = [g for g in fr if not g.get("vert")]
    res["vgrooves"] = []
    flaps = set(flap_ids(spec)) if FLAP_NO_HANDLE else set()    # מנוע 9 (יובל 22:44): no routed pull on a flap
    hp_none = {}
    if HANDLE_PLAN:                                             # מנוע 10: the planner decides (scale-free rules: flaps
        import handle_plan as _hp                               # - no mm sizes on this path)
        flaps = set()
        hp_none = {k: o.get("why") for k, o in _hp.plan(spec.get("fronts", []), None, Wi).items()
                   if o.get("handle") == "none" and o.get("role") in ("klafa", "wall_door")}
        res["handle_plan_none"] = hp_none
    keep = []
    for g in fr:
        if g["id"] in hp_none:
            res["skipped"][g["id"]] = "plan: " + str(hp_none[g["id"]])
            continue
        if g["id"] in flaps:
            res["skipped"][g["id"]] = "flap (no handle)"
            continue
        ys = np.array([g["a"][1], g["b"][1]])
        if ys.min() < 2.0 or ys.max() > Hi - 3.0:               # the routed edge is cut by the frame
            res["skipped"][g["id"]] = "edge outside the photo"
            continue
        if max(g["a"][0], g["b"][0]) < 2 or min(g["a"][0], g["b"][0]) > Wi - 3:
            res["skipped"][g["id"]] = "outside"
            continue
        W = max((GROOVE_MM_WALL if g["bottom"] else GROOVE_MM) * g["ppm"], GROOVE_MIN_PX * (0.7 if g["bottom"] else 1.0))
        W = min(W, GROOVE_MAX_SHARE * g["hpx"])
        if W < 3.0:
            res["skipped"][g["id"]] = "too small"
            continue
        g["W"] = float(W)
        keep.append(g)
    # runs: same group and side, the right end of one meets the left end of the next within GROOVE_ROW_MM
    par = {g["id"]: g["id"] for g in keep}

    def root(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for g in keep:
        for h in keep:
            if g is h or g["bottom"] != h["bottom"] or g["g"] != h["g"]:
                continue
            tol = GROOVE_ROW_MM * 0.5 * (g["ppm"] + h["ppm"])
            if abs(h["a"][0] - g["b"][0]) <= tol + 2 and abs(h["a"][1] - g["b"][1]) <= tol + 1:
                par[root(h["id"])] = root(g["id"])
    runs = {}
    for g in keep:
        runs.setdefault(root(g["id"]), []).append(g)
    ang = lambda e: np.degrees(np.arctan2(e["b"][1] - e["a"][1], e["b"][0] - e["a"][0]))
    for members in runs.values():
        if all(g["panel"] for g in members):                     # panels alone (fillers, end panels): no groove
            for g in members:
                res["skipped"][g["id"]] = "panel without a door / drawer in its run"
            continue
        members.sort(key=lambda g: 0.5 * (g["a"][0] + g["b"][0]))
        # straight pieces: a new piece where the direction turns (a corner)
        knots = []
        for i in range(1, len(members)):
            if abs(ang(members[i]) - ang(members[i - 1])) > GROOVE_TURN_DEG:
                knots.append(0.5 * (members[i - 1]["b"][0] + members[i]["a"][0]))
        pts = np.array([p for g in members for p in (g["a"], g["b"])], np.float64)
        tolp = np.array([max(2.0, 6.0 * g["ppm"]) for g in members for _ in (0, 1)])
        A = _spline_basis(pts[:, 0], knots)
        use = np.ones(len(pts), bool)
        coef = np.linalg.lstsq(A, pts[:, 1], rcond=None)[0]
        for _ in range(3):                                       # robust: a front whose edge is off does not tilt it
            resid = np.abs(A @ coef - pts[:, 1])
            nu = resid <= np.maximum(tolp, np.percentile(resid, 50))
            if nu.sum() < A.shape[1] + 1 or (nu == use).all():
                break
            use = nu
            coef = np.linalg.lstsq(A[use], pts[use, 1], rcond=None)[0]
        xs = np.array([0.5 * (g["a"][0] + g["b"][0]) for g in members])
        ws = np.array([g["W"] for g in members])
        wl = np.polyfit(xs, ws, 1) if len(members) > 1 and np.ptp(xs) > 5 else np.array([0.0, float(ws.mean())])
        x0 = float(min(min(g["a"][0], g["b"][0]) for g in members))
        x1 = float(max(max(g["a"][0], g["b"][0]) for g in members))
        run = dict(ids=[g["id"] for g in members], bottom=members[0]["bottom"], knots=[float(k) for k in knots],
                   top=[float(c) for c in coef], W=[float(wl[0]), float(wl[1])], x0=x0, x1=x1,
                   off=float(np.max(np.abs(A @ coef - pts[:, 1]))))
        res["runs"].append(run)
        for g in members:
            res["fronts"][g["id"]] = dict(role=g["role"], bottom=g["bottom"], q=g["q"].tolist(), ppm=round(g["ppm"], 3),
                                          W=round(g["W"], 1), run=len(res["runs"]) - 1)
    if TALL_VGROOVE and vfr and res["integrated_ok"]:
        _tall_vgrooves(res, spec, fr, vfr, Wi, Hi)
    return res


def _tall_vgrooves(res, spec, fr, vfr, Wi, Hi):
    """מנוע 17: res["vgrooves"] = [{id, side, a (top), b (bottom) of the opening edge, sg (+1: the front is to the right
    of the edge), W (px), q}].  The side from handle_plan with the sizes of this pose (px / ppm) - one place decides."""
    sides, why = {}, {}
    if HANDLE_PLAN:
        import handle_plan as _hp
        mm = {g["id"]: (g.get("wpx", 0.5 * (np.linalg.norm(g["q"][1] - g["q"][0]) + np.linalg.norm(g["q"][2] - g["q"][3])))
                        / g["ppm"], g["hpx"] / g["ppm"]) for g in fr + vfr if g["ppm"] > 0}
        hp = _hp.plan(spec.get("fronts", []), mm, Wi)
        for g in vfr:
            o = hp.get(g["id"]) or {}
            if o.get("handle") == "bar" and o.get("side") in ("L", "R"):
                sides[g["id"]] = o["side"]
            else:
                why[g["id"]] = "plan: " + str(o.get("why") or ("narrow door - centre" if o.get("side") == "C" else o.get("role")))
    else:
        xs = [float(g["q"][:, 0].mean()) for g in vfr]
        mid = 0.5 * (min(xs) + max(xs)) if xs else Wi / 2.0
        for g, x in zip(vfr, xs):
            h = str(next((f.get("hinge", "") for f in spec.get("fronts", []) if f.get("id") == g["id"]), "")).upper()[:1]
            sides[g["id"]] = ("R" if h == "L" else "L") if h in ("L", "R") else ("L" if x > mid else "R")
    for g in vfr:
        if g["id"] in why:
            res["skipped"][g["id"]] = why[g["id"]]
            continue
        sd = sides[g["id"]]
        q = g["q"]
        a, b = (q[0], q[3]) if sd == "L" else (q[1], q[2])
        if min(a[0], b[0]) < 2.0 or max(a[0], b[0]) > Wi - 3.0:
            res["skipped"][g["id"]] = "opening edge outside the photo"
            continue
        W = min(max(GROOVE_MM * g["ppm"], GROOVE_MIN_PX), GROOVE_MAX_SHARE * g["wpx"])
        if W < 3.0:
            res["skipped"][g["id"]] = "too small"
            continue
        res["vgrooves"].append(dict(id=g["id"], side=sd, a=[float(a[0]), float(a[1])], b=[float(b[0]), float(b[1])],
                                    sg=1.0 if sd == "L" else -1.0, W=float(W), q=q.tolist()))


def _vg_edge_x(vg, y):
    (ax, ay), (bx, by) = vg["a"], vg["b"]
    return ax + (np.asarray(y, np.float64) - ay) * (bx - ax) / max(by - ay, 1e-6)


def _run_top(run, x):
    return _spline_basis(np.ravel(x), run["knots"]) @ np.asarray(run["top"])


def _groove_mult(d, W, bottom):
    """multiplier (linear light), lip coverage and core coverage at signed distance d (px) from the cut, into the front"""
    P = GROOVE_PROFILE_WALL if bottom else GROOVE_PROFILE
    core = np.maximum(0.075 * W, 1.0)
    lip = np.maximum(0.10 * W, 1.6)
    m_core, m0, m1, m_lip = (_y_of_lratio(P[k]) for k in ("core", "recess0", "recess1", "lip"))
    t = np.clip((d - core) / np.maximum(W - lip - core, 1e-3), 0, 1)
    rec = m0 + (m1 - m0) * t
    mult = np.ones_like(d)
    mult = np.where(d < W, rec, mult)
    mult = np.where((d >= W - lip) & (d < W), m_lip, mult)
    mult = np.where(d < core, m_core, mult)
    mult = np.where(d < 0, 1.0, mult)
    lipc = ((d >= W - lip) & (d < W)).astype(np.float32)
    corec = ((d >= 0) & (d < core)).astype(np.float32)
    return mult.astype(np.float32), lipc, corec


def draw_grooves(out, ref, spec, plan, keep_ids=()):
    """out: the final render (sRGB uint8, after catalog_look); ref: the photo it is laid on (the exposed "before").
    Per run, the band is laid ONCE over the whole run: base = the face colour x the run's own column detail (the
    vertical gaps and the shade of every front, read just past the band), x the groove profile from the common cut.
    The old horizontal gap lines of the map inside the band (fronts whose edges are a few px off the common cut) are
    redrawn: just above the cut - the face of the front above.  Only inside the fronts and where the render painted
    (a chair in front stays).  Supersampled: the dark line and the lit lip are sharp."""
    if not plan or not (plan.get("runs") or plan.get("vgrooves")):
        return out
    res = out.copy()
    Hi, Wi = out.shape[:2]
    painted = np.any(out != ref, axis=2).astype(np.uint8)
    painted = cv2.morphologyEx(painted, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    fronts_all = [f for f in spec.get("fronts", []) if f.get("type", "front") == "front" and f.get("quad") is not None
                  and f.get("id") not in keep_ids]
    fmask = fill((Hi, Wi), [np.asarray(f["quad"], np.float64) for f in fronts_all]) > 127 if fronts_all else \
        np.zeros((Hi, Wi), bool)
    # the fronts as the render drew them (snapped edges): the band may also cover the 1-2 px the snap added
    rq = [np.asarray(g["q"], np.float64) for g in plan["fronts"].values()]
    rq += [np.asarray(v["q"], np.float64) for v in plan.get("vgrooves") or []]   # מנוע 17
    fmask = fmask | (fill((Hi, Wi), rq) > 127)
    # 15.11: + the 1-2 px the colour pass painted on the mask's own edge - left out, they stayed face-bright above the
    # dark groove: a dotted light line on the worktop's edge (שמעיה)
    fmask = cv2.dilate(fmask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    ok = fmask & painted
    s = GROOVE_SS
    off = (np.arange(s) + 0.5) / s
    for run in plan["runs"]:
        bottom = run["bottom"]
        sg = -1.0 if bottom else 1.0                              # into the front: down (top cut) / up (bottom cut)
        x0 = int(max(0, np.floor(run["x0"]) - 1))
        x1 = int(min(Wi, np.ceil(run["x1"]) + 2))
        xs_c = np.arange(x0, x1) + 0.5
        top = _run_top(run, xs_c)
        Wc = run["W"][0] * xs_c + run["W"][1]
        Wmax = float(Wc.max())
        above = int(np.clip(np.ceil(run.get("off", 0.0)) + 4, 3, 14))   # how far the map's edges are off the cut
        if bottom:
            y0 = int(max(0, np.floor((top - Wc).min()) - 12))
            y1 = int(min(Hi, np.ceil(top.max()) + above + 12))
        else:
            y0 = int(max(0, np.floor(top.min()) - above - 12))
            y1 = int(min(Hi, np.ceil((top + Wc).max()) + 12))
        if x1 <= x0 or y1 <= y0:
            continue
        win_ok = ok[y0:y1, x0:x1]
        if not win_ok.any():
            continue
        win = res[y0:y1, x0:x1]
        lin = _lin8(win)
        yy = np.arange(y0, y1)[:, None] + 0.5
        dpx = sg * (yy - top[None, :])                           # px into the front from the common cut (centre)
        Wg = np.broadcast_to(Wc[None, :], dpx.shape)
        # the face colour of the run and its column detail just past the band / just before the cut
        past = win_ok & (dpx >= Wg + 3) & (dpx < Wg + 9)
        before = win_ok & (dpx <= -above - 3) & (dpx > -above - 9)
        face_pts = lin[past]
        if len(face_pts) < 20:
            continue
        face = np.median(face_pts, axis=0)
        Y = lin @ YW
        fY = float(face @ YW)

        def col_detail(sel):
            # RULER-APP (T-053): the median only over columns that have a sample; a column without one stays NaN, as
            # nanmedian gave it (the caller turns NaN into its default). Same values; no "All-NaN slice" warning on
            # every render and no median over empty columns.
            v = np.where(sel, Y / max(fY, 1e-6), np.nan)
            has = sel.any(axis=0)
            d = np.full(v.shape[1], np.nan, dtype=v.dtype)
            if has.any():
                with np.errstate(all="ignore"):
                    d[has] = np.nanmedian(v[:, has], axis=0)
            return d
        with np.errstate(all="ignore"):
            det_b = col_detail(past)
            det_a = col_detail(before)
        det_b = np.where(np.isfinite(det_b), det_b, 1.0)
        det_a = np.where(np.isfinite(det_a), det_a, det_b)
        det_b = np.clip(det_b, 0.2, 1.3).astype(np.float32)
        det_a = np.clip(det_a, 0.2, 1.3).astype(np.float32)
        # supersampled profile
        mult = np.zeros(dpx.shape, np.float32)
        lipc = np.zeros(dpx.shape, np.float32)
        corec = np.zeros(dpx.shape, np.float32)
        for oy in off:
            for ox in off:
                xs = (np.arange(x0, x1) + ox)[None, :]
                ys = (np.arange(y0, y1) + oy)[:, None]
                t_ = _run_top(run, xs.ravel())[None, :]
                W_ = run["W"][0] * xs + run["W"][1]
                d = sg * (ys - t_)
                mu, lc, cc = _groove_mult(d, W_, bottom)
                mult += mu
                lipc += lc
                corec += cc
        mult /= s * s
        lipc /= s * s
        corec /= s * s
        m_core = _y_of_lratio((GROOVE_PROFILE_WALL if bottom else GROOVE_PROFILE)["core"])
        band = win_ok & (dpx > -above - 0.5) & (dpx < Wg + 1.0)
        if not band.any():
            continue
        # base: the render itself (its grain and its vertical gaps); only near the cut, where the map's own edges
        # (and their gap lines) lie, the pixels are taken from the clean rows next to it - past the zone on the same
        # side of the cut (the vertical gaps continue, the old horizontal gap line goes)
        is_before = dpx < 0
        zone = np.abs(dpx) <= above + 1
        sh = above + 3
        Hw = y1 - y0
        rows = np.arange(Hw)[:, None]
        src = np.where(is_before, rows - int(sg) * sh, rows + int(sg) * sh)
        src_ok = (src >= 0) & (src < Hw)
        srcc = np.clip(src, 0, Hw - 1)
        cols = np.broadcast_to(np.arange(x1 - x0)[None, :], srcc.shape)
        lin_s = lin[srcc, cols]
        ok_s = src_ok & win_ok[srcc, cols]
        det = np.where(is_before, det_a[None, :], det_b[None, :])
        fb = face[None, None, :] * det[..., None]
        base = np.where((zone & ok_s)[..., None], lin_s, np.where(zone[..., None], fb, lin))
        # the core (the dark line under the cut) is the cut itself: the face x core (lighter than a gap line, which
        # is not doubled), the rest: the face x the profile; the lit lip also gets a little light (shows on charcoal)
        new = base * mult[..., None] + (GROOVE_LIP_ADD * lipc)[..., None]
        new = new * (1 - corec[..., None]) + (base * m_core) * corec[..., None]
        hi = new > 0.8
        new[hi] = 0.8 + 0.2 * np.tanh((new[hi] - 0.8) / 0.2)
        nw = _srgb8(new)
        win[band] = nw[band]
        res[y0:y1, x0:x1] = win
    for vg in plan.get("vgrooves") or []:                       # מנוע 17: the tall doors - a vertical strip
        res = _draw_vgroove(res, ok, vg)
    return res


def _draw_vgroove(res, ok, vg):
    """one vertical routed pull: the same profile (_groove_mult), across x from the opening edge into the door, the
    whole height of the door (inside its own quad only - the cabinet above / the plinth stay).  Near the cut the base
    is taken from the clean columns just inside (the map's vertical gap line, a few px off the cut, goes)."""
    Hi, Wi = res.shape[:2]
    W, sg = float(vg["W"]), float(vg["sg"])
    q = np.asarray(vg["q"], np.float64)
    dm = cv2.dilate((fill((Hi, Wi), [q]) > 127).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    ys_ = [vg["a"][1], vg["b"][1]]
    xs_ = [vg["a"][0], vg["b"][0]]
    y0, y1 = int(max(0, np.floor(min(ys_)) - 2)), int(min(Hi, np.ceil(max(ys_)) + 3))
    lo, hi = (14.0, W + 14.0) if sg > 0 else (W + 14.0, 14.0)
    x0, x1 = int(max(0, np.floor(min(xs_) - lo))), int(min(Wi, np.ceil(max(xs_) + hi)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return res
    win_ok = ok[y0:y1, x0:x1] & dm[y0:y1, x0:x1]
    if not win_ok.any():
        return res
    win = res[y0:y1, x0:x1].copy()
    lin = _lin8(win)
    yy = np.arange(y0, y1)[:, None] + 0.5
    xx = np.arange(x0, x1)[None, :] + 0.5
    dpx = sg * (xx - _vg_edge_x(vg, yy))
    above = 4
    band = win_ok & (dpx > -0.5) & (dpx < W + 1.0)
    if not band.any():
        return res
    s = GROOVE_SS
    off = (np.arange(s) + 0.5) / s
    mult = np.zeros(dpx.shape, np.float32)
    lipc = np.zeros(dpx.shape, np.float32)
    corec = np.zeros(dpx.shape, np.float32)
    for oy in off:
        ys = (np.arange(y0, y1) + oy)[:, None]
        xe = _vg_edge_x(vg, ys)
        for ox in off:
            d = sg * ((np.arange(x0, x1) + ox)[None, :] - xe)
            mu, lc, cc = _groove_mult(d, np.full(d.shape, W), False)
            mult += mu
            lipc += lc
            corec += cc
    mult /= s * s
    lipc /= s * s
    corec /= s * s
    sh = above + 3
    Ww = x1 - x0
    cols = np.arange(Ww)[None, :]
    src = np.broadcast_to(cols + int(sg) * sh, dpx.shape)
    src_ok = (src >= 0) & (src < Ww)
    srcc = np.clip(src, 0, Ww - 1)
    rows = np.broadcast_to(np.arange(y1 - y0)[:, None], srcc.shape)
    ok_s = src_ok & win_ok[rows, srcc]
    zone = (dpx >= -0.5) & (dpx <= above + 1)
    base = np.where((zone & ok_s)[..., None], lin[rows, srcc], lin)
    m_core = _y_of_lratio(GROOVE_PROFILE["core"])
    new = base * mult[..., None] + (GROOVE_LIP_ADD * lipc)[..., None]
    new = new * (1 - corec[..., None]) + (base * m_core) * corec[..., None]
    h_ = new > 0.8
    new[h_] = 0.8 + 0.2 * np.tanh((new[h_] - 0.8) / 0.2)
    nw = _srgb8(new)
    win[band] = nw[band]
    res = res.copy()
    res[y0:y1, x0:x1] = win
    return res


def _lin8(x):
    x = x.astype(np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _srgb8(x):
    x = np.clip(x, 0, 1)
    return (np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055) * 255 + 0.5).clip(0, 255).astype(np.uint8)
