"""
Risotto export_web.py - RENDER PART ONLY (ruler-app copy, see server/vendor/yuval/SOURCES.md).

Source: our Ruler copy of Yuval's delivery 08 (agent/export_web.py, with Ruler patches 1-3 of 2026-11-29). Kept:
render_job and every helper it uses (lines 57-2057 of the source) and the RULER PATCHES section. Removed: the original
module docstring (web page / manifest / price notes), and everything from run_jobs on (web page export, prices,
client messages, manifests, renew, run_all, main) - no price data or customer-message text in this repo.
Our changes in this copy are marked "RULER-APP" and listed in SOURCES.md.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUTBOX = os.path.join(HERE, "outbox")
KITCHENS = os.path.join(OUTBOX, "_kitchens")
INBOX = os.path.join(HERE, "inbox")
WEB = os.path.normpath(os.path.join(HERE, "..", "web"))
OPTIONS_FILE = os.path.join(HERE, "web_options.json")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{22}$")
PHOTO_RE = re.compile(r"_(r?)(\d+)$", re.I)          # <lead>_2 = photo 2; <lead>_r1 = retake 1
READY = ("ready", "ready_partial")
# 16.11 (מהירות שלב ב׳): the engine adds a photo's first render to the manifest while stage 2 renders another
# photo - every manifest read-change-write of a live page holds this lock (not the long LEGACY_LOCK)
MANIFEST_LOCK = threading.RLock()
GENERATED = re.compile(r"^(before_\d+|r\d+_[A-Za-z0-9#]+_(slab|shaker)(_bar)?)\.jpg$")   # מנוע 9: _bar = the bar variant
DEFAULT_URL = "https://risotto-kitchens.co.il/k/"


# ------------------------------------------------------------------ small helpers
def _read(p):
    try:
        return json.load(open(p, encoding="utf-8-sig"))
    except Exception:
        return None


def _write_json(p, d):
    tmp = p + ".tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
    _retry(os.replace, tmp, p)


def _retry(fn, *a):
    """os.replace / os.remove on Windows can hit a file Dropbox is syncing right now: try a few times."""
    for i in range(5):
        try:
            return fn(*a)
        except PermissionError:
            if i == 4:
                raise
            time.sleep(0.5 * (i + 1))


def _rmtree(path, log=print):
    """Remove the work folder <code>.new.  On Windows Dropbox can hold the (empty) folder for a moment and
    shutil.rmtree(..., ignore_errors=True) then fails silently (client screen 5): try os.rmdir again a few times;
    still there = a warning in the log, not a failure."""
    shutil.rmtree(path, ignore_errors=True)
    for i in range(6):
        if not os.path.exists(path):
            return True
        try:
            os.rmdir(path)
        except FileNotFoundError:
            return True
        except OSError:
            shutil.rmtree(path, ignore_errors=True)
            time.sleep(0.5 * (i + 1))
    if os.path.exists(path):
        log(f"  ! לא הצלחתי למחוק את התיקייה הזמנית {path} (כנראה Dropbox מחזיק אותה). אפשר למחוק ידנית; הדף לא נפגע")
        return False
    return True


def _now():
    return datetime.datetime.now().astimezone().replace(microsecond=0)


def no_price(opt):
    """בנייה 3: web_options.json "price_mode": "none" - no personal price anywhere."""
    return str(opt.get("price_mode", "price")).strip().lower() == "none"


def options(path=OPTIONS_FILE):
    o = json.load(open(path, encoding="utf-8-sig"))
    o.setdefault("web_base_url", DEFAULT_URL)
    o.setdefault("valid_days", 30)
    o.setdefault("image", {}).setdefault("width", 1280)
    o["image"].setdefault("jpeg_quality", 80)
    o.setdefault("check", {})
    return o


def web_url(opt, token):
    base = (opt.get("web_base_url") or DEFAULT_URL).strip()
    return base + token if base.endswith(("/", "=")) else base + "/" + token     # .../k/<code> or ...?c=<code>


def first_name(name):
    return (name or "").strip().split()[0] if (name or "").strip() else ""


def material_of(finish, style, code):
    """Calculator material id for shade x style in a finish (web_options.json), or None = no price."""
    if style not in finish.get("styles", []):
        return None
    m = (finish.get("material") or {}).get(style) or {}
    for k in (code, code.upper()):                             # מנוע 7: an explicit null = not in this finish ("*" too)
        if k in m:
            return m[k] or None
    return m.get("*")


def text_of(finish, key, style):
    """label / info of a finish for one style (web_options.json: {"slab": "...", "shaker": "..."} or one text)."""
    t = finish.get(key, "")
    if isinstance(t, dict):
        return t.get(style) or t.get("slab") or next(iter(t.values()), "")
    return t or ""


def page_texts(finish, colors, key):
    """The contract of the page (KitchenView.jsx): label / info = {shade: text, "*": every shade}.  The page reads
    map[shade] ?? map["*"].  When the shaker text is different, it is added as "<shade>_shaker" / "*_shaker" (the
    page reads those first when shaker is chosen; a page that does not know them shows the slab text)."""
    styles = finish.get("styles", [])
    out = {}
    for i, st in enumerate(styles):
        has = [c for c in colors if material_of(finish, st, c)]
        if not has:
            continue
        txt = text_of(finish, key, st)
        allc = len(has) == len(colors) and "*" in ((finish.get("material") or {}).get(st) or {})
        base = text_of(finish, key, styles[0])
        if i == 0 or not out:
            if allc:
                out["*"] = txt
            else:
                out.update({c: txt for c in has})
        elif txt != base:
            if allc:
                out[f"*_{st}"] = txt
            else:
                out.update({f"{c}_{st}": txt for c in has})
    return out


# ------------------------------------------------------------------ the photos of a lead
def lead_photos(lead, st):
    """[(n, status, folder or None, photo name)] in page order.  Photo <lead>_<n> keeps number n; a retake
    that replaced a rejected photo takes its number (status.json "resolved"); another retake gets a new one."""
    folders = sorted(d for d in os.listdir(OUTBOX) if d.startswith(lead + "__"))
    by_photo = {}
    for d in folders:
        src = _read(os.path.join(OUTBOX, d, "source.json")) or {}
        by_photo[src.get("photo") or d.split("__", 1)[1]] = os.path.join(OUTBOX, d)
    replaced = {r["replaced_by"]: r["photo"] for r in st.get("resolved", [])}
    open_rej = {r["photo"] for r in st.get("rejected", [])}
    dup = set(st.get("duplicate") or [])                       # client screen 6: the same wall again
    num, extra = {}, []
    for p in by_photo:
        m = PHOTO_RE.search(os.path.splitext(p)[0])
        if m and not m.group(1):
            num[p] = int(m.group(2))
    for p in sorted(by_photo):
        if p in num:
            continue
        if p in replaced and replaced[p] in num:
            num[p] = num[replaced[p]]
        else:
            extra.append(p)
    nxt = max(list(num.values()) or [0]) + 1
    for p in extra:
        num[p], nxt = nxt, nxt + 1
    out, seen = [], set()
    for p in sorted(by_photo, key=lambda x: (num[x], x in replaced)):   # the retake wins over the photo it replaced
        f = by_photo[p]
        rv = _read(os.path.join(f, "review.json")) or {}
        ok = rv.get("status") == "ok" and os.path.exists(os.path.join(f, "map_final.json")) \
            and os.path.exists(os.path.join(f, "work.jpg"))
        n = num[p]
        if ok:
            out = [x for x in out if x[0] != n]                 # a passed retake replaces a rejected original
            out.append((n, "ok", f, p))
            seen.add(n)
        elif n not in seen and p in open_rej:                  # a wall still waiting for a retake
            out = [x for x in out if x[0] != n]
            out.append((n, "reshoot", None, p))
        elif n not in seen and p in dup:                       # a duplicate: no card on the page
            out = [x for x in out if x[0] != n]
            out.append((n, "duplicate", None, p))
    return sorted(out)


def original_of(lead, photo):
    for base in (os.path.join(INBOX, lead), os.path.join(INBOX, "ישן", lead)):
        p = os.path.join(base, photo)
        if os.path.exists(p):
            return p
    return None


# ------------------------------------------------------------------ orientation (no photo may turn)
def exif_orientation(path):
    from PIL import Image
    try:
        return Image.open(path).getexif().get(0x0112)
    except Exception:
        return None


def check_upright(work, original):
    """work.jpg must have no rotation of its own, and the same shape as the original after it was turned
    upright by its EXIF Orientation (as agent.prepare did).  Returns (ok, note)."""
    o = exif_orientation(work)
    if o not in (None, 1):
        return False, f"ב־work.jpg יש Orientation={o} - התמונה עלולה להסתובב"
    if not original:
        return True, "המקור לא נמצא - הכיוון נבדק רק ב־work.jpg"
    try:
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except ImportError:
            pass
        from PIL import Image, ImageOps
        im = Image.open(original)
        ow, oh = ImageOps.exif_transpose(im).size
        ww, wh = Image.open(work).size
        if abs(ow / oh - ww / wh) > 0.01:
            return False, (f"work.jpg ({ww}x{wh}) לא באותו כיוון כמו המקור אחרי Orientation "
                           f"({ow}x{oh}, Orientation={im.getexif().get(0x0112)})")
        return True, f"Orientation של המקור={im.getexif().get(0x0112) or 1}, work.jpg ישר"
    except Exception as e:
        return True, f"בדיקת הכיוון מול המקור לא רצה ({type(e).__name__}) - נבדק רק work.jpg"


# ------------------------------------------------------------------ one render (runs in a worker process)
def _front_mask(img_shape, spec, grow):
    import cv2
    from geom import fill
    quads = [f["quad"] for f in spec["fronts"] if f.get("type", "front") == "front"]
    m = fill(img_shape, quads) > 0
    try:                                                       # שלב 1-2: strips, plinths, seams (None on old maps)
        from render import extra_mask
        ex = extra_mask(img_shape, spec)
        if ex is not None:
            m |= ex
    except ImportError:
        pass
    if grow > 0:
        m = cv2.dilate(m.astype(np.uint8), np.ones((2 * grow + 1, 2 * grow + 1), np.uint8)) > 0
    return m


def _resize(a, width, interp=None):
    import cv2
    h, w = a.shape[:2]
    if w <= width:
        return a.copy()
    return cv2.resize(a, (width, int(round(h * width / w))), interpolation=interp or cv2.INTER_AREA)


def _encode(a, q):
    import cv2
    ok, buf = cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, int(q)])
    if not ok:
        raise RuntimeError("JPEG encode failed")
    return buf.tobytes()


def _decode(b):
    import cv2
    return cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)


ROLE = {"U": "wall", "B": "base", "T": "tall", "H": "tall"}


# מנוע 1 (13.11, מסירת מנוע 2 – "צבע לכל דלת"): 3 הדמיות נוספות לכל צילום, לבחירה לכל דלת בדף (אתר 7).
# לא נכנסות לבחירת הגוון הכללית (colors) – רק photos[].extras + extras_info ב־manifest.
EXTRAS = [dict(code="WAL", name="אגוז", hex="#8A6C59", abet="ABET 616W", groups=["*"]),
          dict(code="OAK", name="אלון בהיר", hex="#BC9466", abet=None, groups=["*"])]
# מנוע 7 (20.11, יובל 18:52: "עד שאין את האופציה, לא צריך את התמונה שלה"): זכוכית חלבית לא מרונדרת יותר כתמונה
# נפרדת לכל צילום.  חוזרת כשאופציית הזכוכית (בכל דלת / בכפתור) מוכנה – להחזיר את השורה:
GLASS_EXTRA = dict(code="GLASS", name="זכוכית חלבית", hex="#F0EEE8", abet=None, groups=["U"],
                   note="רק בארונות קיר; שאר החזיתות בהדמיה הזו – כמו בצילום")


def _has_wall_fronts(folder, map_name="map_final.json"):
    spec = _read(os.path.join(folder, map_name)) or {}
    return any(str(f.get("group", ""))[:1] == "U" and f.get("kind") != "panel"
               and f.get("type", "front") in ("front", "glass") for f in spec.get("fronts", []))

def write_fronts(folder, map_name, n, width, out_dir):
    """מנוע 2 → מנוע 1 (13.11, "צבע לכל דלת"): מפת מזהים של החזיתות לכל צילום, באותו גודל כמו ההדמיות.
    fronts_<n>.png – PNG 8 ביט: לכל פיקסל מספר החזית (0 = לא חזית).  fronts_<n>.json – [{idx, id, kind, group, role,
    bbox, keep_original, price}].  המקור: אותן מסכות שהמנוע צובע (המפה; בלי אנשים/כיסאות).  לא משנה את ההדמיה.
    מחזיר את השדות לרשומת הצילום ב־manifest, או {} אם נכשל (הדף עובד בלי זה)."""
    import cv2
    import tools
    from geom import load, fill
    try:
        img = tools.imread(os.path.join(folder, "work.jpg"))
        spec = load(os.path.join(folder, map_name))
        try:                                       # 15.11: the same geometry as the render (glass doors, seams, rows)
            import render as _Rf
            from geom import refine_seams, split_glass_frames
            spec = refine_seams(spec, img) if getattr(_Rf, "SEAM_REFINE", True) else split_glass_frames(spec, img)
        except Exception:
            pass
        try:
            from render import outlier_fronts
            keep = set(outlier_fronts(img, spec))
        except Exception:
            keep = set()
        try:                                       # 14.11: נצבעת, אבל הדף יודע שהיא שונה במקור (אתר 8)
            from render import differing_fronts
            differs = set(differing_fronts(img, spec))
        except Exception:
            differs = set()
        H, W = img.shape[:2]
        occ = np.zeros((H, W), bool)
        for p_ in spec.get("occluders") or []:
            occ |= fill(img.shape, [p_]) > 127
        ids = np.zeros((H, W), np.uint8)
        info = []
        fr = [f for f in spec.get("fronts", []) if f.get("type", "front") == "front" and f.get("quad") is not None]
        for i, f in enumerate(fr[:255], 1):
            m = (fill(img.shape, [f["quad"]]) > 127) & ~occ
            ids[m] = i
        # 16.11: _resize(.., INTER_NEAREST) fell back to INTER_AREA (INTER_NEAREST == 0) - door numbers were averaged at
        # the edges into OTHER doors' numbers (stray specks, a bbox the size of the photo).  Nearest, explicitly:
        small = ids.copy() if W <= width else cv2.resize(ids, (width, int(round(H * width / W))),
                                                         interpolation=cv2.INTER_NEAREST)
        sx = small.shape[1] / float(W)
        for i, f in enumerate(fr[:255], 1):
            ys, xs = np.nonzero(small == i)
            if not xs.size:
                continue
            grp_ = f.get("_group_label") or f.get("group")              # 14.11: T (tall) as the agent wrote it
            info.append({"idx": i, "id": f.get("id"), "kind": f.get("_kind_label") or f.get("kind") or "door",
                         "group": grp_, "role": ROLE.get(str(grp_ or "")[:1].upper(), "base"),
                         "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
                         "keep_original": f.get("id") in keep, "original_differs": f.get("id") in differs,
                         "price": f.get("price") is not False})
        ok, buf = cv2.imencode(".png", small)
        if not ok:
            return {}
        open(os.path.join(out_dir, f"fronts_{n}.png"), "wb").write(buf.tobytes())
        _write_json(os.path.join(out_dir, f"fronts_{n}.json"), {"v": 1, "size": [int(small.shape[1]), int(small.shape[0])],
                                                                 "scale": round(sx, 5), "fronts": info})
        return {"fronts_map": f"fronts_{n}.png", "fronts_info": f"fronts_{n}.json"}
    except Exception:
        return {}


# 14.11 (יובל, ניסוי "צבע אחיד"): "בוא נביא את התמונה אלינו" - כל החזיתות בצבע הקטלוג המדויק (בלי אור וצל מהצילום;
# נשארים הקווים בין החזיתות, המרקם ופרופיל השייקר), וכל הצילום מואר (לפני ואחרי באותה מידה - רק החזיתות שונות).
# RULER-APP (T-084, D-185 + D-242): the old handles are removed and the front painted whole, no routed pull drawn
# ("none" = render.py's handleless clean fronts; "integrated" = the same plus the routed pull). Yuval's: "integrated".
WEB_DEFAULT_HANDLES = "none"         # 14.11 (יובל 22:25, "תחושת הוואו הראשונית"): render_job without a handle
def _switch(name, default):
    """A feature switch: <agent>\\switches.json {"REAL_LIGHT": true, ...} (read once, when the engine starts) over
    the default written here - so a feature is turned on or off without touching the code."""
    try:
        with open(os.path.join(HERE, "switches.json"), encoding="utf-8-sig") as fh:
            v = json.load(fh).get(name, default)
        return type(default)(v) if isinstance(default, (bool, int, float)) else v
    except Exception:
        return default


CATALOG_LOOK = True
# RULER-APP (T-149): a wall cabinet's underside strip (type "strip", kind "underside") keeps the photo's own shade against
# its doors. render.py paints a strip as the new colour x (photo luminance / old reflectance), smoothed, and the look step
# (catalog_look / real_look) then re-levels only the fronts, so on the owner's low-angle photo the underside ended 28 %
# darker than the photo's underside/door ratio (0.37 against 0.52) and flatter. On: after the look step every underside
# pixel is the doors' new colour (their median, linear) x the photo's own luminance there / the photo's door median -
# the photo's ratio and its light fall-off, in the doors' new colour. Maps without an underside strip: unchanged.
# False = Yuval's (render.py's strip as it is).
RULER_UNDERSIDE_TONE = True
RULER_EXPOSE = False       # RULER-APP: no whole-photo exposure lift (expose() changes every pixel outside the fronts,
                           # which the app's 0.00 % exterior bleed rule refuses). True = Yuval's look.
EXPOSE_TARGET = 0.6        # הרבעון העליון של הבהירות (ליניארי) מגיע לכאן
EXPOSE_MAX = 1.8           # לא יותר מזה (פי, באור ליניארי)
FAST_FALLBACK = True       # 15.11 (מהירות 1, א3): the v8 fallback is finished only when it is used
FAST_LIGHT = True          # 15.11 (מהירות 1, א1): with CATALOG_LOOK the double light levelling (render._group_even +
                           # magazine v8_light / group_even) is skipped - the catalogue colour replaces it anyway
FAST_LIGHT_V8 = False      # ... also render._group_even (v8): off - Shmaya's neighbours went to dE 2.75 without it
FAST_MEMO = True           # 15.11 (מהירות 1, א2): what is the same for all 18 renders of a photo is computed once
LIGHT_SOFT = True          # 15.11 (יובל 22:21, "מואר־מוגן"): the photo is lifted in shadows and mid-tones only (the light
SOFT_KNEE = 0.92           # end stays - no burnt whites), and the fronts get the catalogue colour a step below white
SOFT_LEVEL = 0.86          # (SOFT_LEVEL) with the room's soft light across them (their broad shading ^ SOFT_GAMMA,
SOFT_GAMMA = 0.5           # over SOFT_SIGMA px) - three whites stay apart, a run of fronts is lit like a room.
SOFT_SIGMA = 40.0          # False = the 14.11 look ("מואר כמו היום")
CATALOG_DETAIL_SIGMA = 6.0  # px - פרטים קטנים מזה נשארים מהרינדור (קווים, מרקם, שייקר)
SIDE_SHADE = 0.84           # חזית בזווית ("facing": "side" – פנל סוף, פינה): קצת יותר כהה, כדי שהפינה תיראה פינה


def apply_repairs(after, before, spec):
    """14.11 (יובל: "האחרי צריך להיות מושלם"): a front fixed in the map (a door that was ajar, a sagging door) leaves
    a sliver of the old door outside its new outline.  spec["repairs"] = [{"poly": [[x, y], ...], "shift": [dx, dy]}]:
    the poly gets the photo from (x+dx, y+dy) - the plinth / floor next to it.  Returns (after, mask of the repairs)."""
    import cv2
    m = np.zeros(after.shape[:2], np.uint8)
    for rp in spec.get("repairs") or []:
        poly = np.round(np.array(rp["poly"], np.float32) * 16).astype(np.int32)
        one = np.zeros_like(m)
        cv2.fillPoly(one, [poly], 1, cv2.LINE_8, 4)
        dx, dy = (float(v) for v in rp.get("shift", [0, 0]))
        M = np.float32([[1, 0, -dx], [0, 1, -dy]])
        src = cv2.warpAffine(before, M, (after.shape[1], after.shape[0]), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        after = np.where(one[..., None] > 0, src, after)
        m |= one
    return after, m > 0


LEAF_FILL = True


def close_leaves(after, before, spec, report=None):
    """18.11 (בקרה 1): a door photographed open is drawn closed - what the open leaf covered OUTSIDE the fronts
    (a bit of ceiling, wall, plinth or floor) gets the background beside it.  The background next to a run of
    cabinets runs ALONG the run (the shadow line under the ceiling, the plinth, the floor's edge), so every piece is
    filled along the nearest edge of the door's closed place: true background only (never the old fronts, the leaf
    or the new paint), then the photo's grain.  Returns (after, mask).
    report: {"share": of the photo, "texture": of the background around (plain ~1-3, tiles / objects > 6)}."""
    import cv2
    leaves = spec.get("_leaves") or []
    H, W = after.shape[:2]
    none = np.zeros((H, W), bool)
    if not (LEAF_FILL and leaves):
        return after, none
    fm = _front_mask(after.shape, spec, 0)
    occ = np.zeros((H, W), np.uint8)
    for o in spec.get("occluders") or []:
        cv2.fillPoly(occ, [np.round(np.asarray(o, np.float32).reshape(-1, 2)).astype(np.int32)], 1)
    quads = {f.get("id"): np.asarray(f["quad"], np.float64) for f in spec["fronts"] if f.get("quad") is not None}
    lm_all = np.zeros((H, W), np.uint8)
    per = []
    for lf in leaves:
        one = np.zeros((H, W), np.uint8)
        cv2.fillPoly(one, [np.round(np.asarray(lf["poly"], np.float32)).astype(np.int32)], 1)
        one = cv2.dilate(one, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))   # with its dark edge / shadow
        per.append((lf.get("id"), one))
        lm_all |= one
    # the true background: not the fronts or the px along them, not a leaf
    src = ~(cv2.dilate(fm.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & (lm_all == 0) & (occ == 0)
    out = after.copy()
    mask = np.zeros((H, W), bool)
    texs, done = [], np.zeros((H, W), bool)
    g = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY).astype(np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), 2.0)
    for fid, one in per:
        zone = (one > 0) & ~fm & (occ == 0) & ~done
        if zone.sum() < 20:
            continue
        done |= zone
        q = quads.get(fid)
        n_, cc, st, cen = cv2.connectedComponentsWithStats(zone.astype(np.uint8))
        for k in range(1, n_):
            if st[k, 4] < 12:
                continue
            ang = 0.0
            if q is not None:                                   # along the nearest edge of the closed door
                best = None
                for a_, b_ in ((0, 1), (1, 2), (3, 2), (0, 3)):
                    p0, p1 = q[a_], q[b_]
                    e = p1 - p0
                    t = float(np.clip(np.dot(cen[k] - p0, e) / max(float(e @ e), 1e-6), 0, 1))
                    d = float(np.linalg.norm(cen[k] - (p0 + t * e)))
                    if best is None or d < best[0]:
                        best = (d, float(np.degrees(np.arctan2(e[1], e[0]))))
                ang = best[1]
            pad = int(max(80, 0.08 * max(H, W)))
            x0, y0 = max(0, st[k, 0] - pad), max(0, st[k, 1] - pad)
            x1, y1 = min(W, st[k, 0] + st[k, 2] + pad), min(H, st[k, 1] + st[k, 3] + pad)
            a = out[y0:y1, x0:x1].astype(np.float32)
            v = src[y0:y1, x0:x1].astype(np.float32)
            z = cc[y0:y1, x0:x1] == k
            hh, ww = z.shape
            M = cv2.getRotationMatrix2D((ww / 2.0, hh / 2.0), ang, 1.0)      # the edge becomes horizontal
            Mi = cv2.invertAffineTransform(M)
            ar = cv2.warpAffine(a * v[..., None], M, (ww, hh), flags=cv2.INTER_LINEAR)
            vr = cv2.warpAffine(v, M, (ww, hh), flags=cv2.INTER_LINEAR)
            fill, conf = None, None
            for sx, sy in ((8.0, 1.0), (25.0, 1.2), (70.0, 1.5), (160.0, 2.5), (30.0, 30.0), (120.0, 120.0)):
                den = cv2.GaussianBlur(vr, (0, 0), sigmaX=sx, sigmaY=sy)
                num = cv2.GaussianBlur(ar, (0, 0), sigmaX=sx, sigmaY=sy) / np.maximum(den, 1e-6)[..., None]
                if fill is None:
                    fill, conf = num, den
                else:
                    wgt = np.clip(conf / 0.2, 0, 1)[..., None]
                    fill = fill * wgt + num * (1 - wgt)
                    conf = np.maximum(conf, den)
            fill = cv2.warpAffine(fill, Mi, (ww, hh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            fill = cv2.GaussianBlur(fill, (0, 0), 1.0)
            ring = (cv2.dilate(z.astype(np.uint8), np.ones((41, 41), np.uint8)) > 0) & (v > 0)
            tex = float(np.std(hp[y0:y1, x0:x1][ring])) if ring.sum() > 50 else 0.0
            texs.append((int(st[k, 4]), tex))
            rng = np.random.default_rng(int(st[k, 4]) % 100003)
            nz = cv2.GaussianBlur(rng.standard_normal(z.shape).astype(np.float32), (0, 0), 0.6) * min(tex, 4.0) * 1.6
            fill = np.clip(fill + nz[..., None], 0, 255)
            al = np.maximum(cv2.GaussianBlur(z.astype(np.float32), (0, 0), 1.2), z.astype(np.float32))
            al = np.where(fm[y0:y1, x0:x1] | (occ[y0:y1, x0:x1] > 0), 0.0, al)[..., None]
            out[y0:y1, x0:x1] = (a * (1 - al) + fill * al + 0.5).astype(np.uint8)
            mask[y0:y1, x0:x1] |= al[..., 0] > 0
    if report is not None and texs:
        tot = float(sum(t[0] for t in texs))
        report.update(share=round(float(done.mean()), 4), texture=round(sum(t[0] * t[1] for t in texs) / tot, 2))
    return out, mask


def _underside_tone(photo, r, spec):
    """RULER-APP (T-149, RULER_UNDERSIDE_TONE): r with every underside strip re-toned on its doors (see the switch)"""
    import cv2
    strips = [f for f in spec.get("fronts", []) if f.get("type") == "strip" and f.get("kind") == "underside"
              and f.get("quad") is not None]
    if not strips:
        return r
    H, W = photo.shape[:2]
    wy = np.array([0.0722, 0.7152, 0.2126], np.float32)
    lp = _lin(photo)
    yp = lp @ wy
    changed = np.any(r != photo, axis=2)
    out = r
    for st in strips:
        sm = np.zeros((H, W), np.uint8)
        cv2.fillPoly(sm, [np.round(np.asarray(st["quad"], np.float64)).astype(np.int32)], 1)
        near = cv2.dilate(sm, np.ones((7, 7), np.uint8))
        door = np.zeros((H, W), np.uint8)
        for f in spec.get("fronts", []):
            if f.get("type", "front") not in ("front", "panel") or f.get("quad") is None:
                continue
            fm = np.zeros((H, W), np.uint8)
            cv2.fillPoly(fm, [np.round(np.asarray(f["quad"], np.float64)).astype(np.int32)], 1)
            if (fm & near).any():                              # the strip's own doors: their quads meet it
                door |= cv2.erode(fm, np.ones((9, 9), np.uint8))
        dm = (door > 0) & changed
        px = (sm > 0) & changed
        if dm.sum() < 50 or not px.any():
            continue
        y_door = float(np.median(yp[dm]))
        if y_door <= 1e-4:
            continue
        c_door = np.median(_lin(r[dm]), axis=0)                # the doors' new colour (linear, median)
        if out is r:
            out = r.copy()
        out[px] = _srgb(c_door[None, :] * (yp[px] / y_door)[:, None])
    return out


def _lin(x):
    x = x.astype(np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _srgb(x):
    x = np.clip(x, 0, 1)
    return (np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055) * 255 + 0.5).clip(0, 255).astype(np.uint8)


def photo_exposure(img):
    """One number per photo (the same for every shade - "before" stays one file): the upper quartile of the light
    reaches EXPOSE_TARGET, never darker, at most EXPOSE_MAX."""
    y = _lin(img[::4, ::4]) @ np.array([0.0722, 0.7152, 0.2126], np.float32)
    return float(np.clip(EXPOSE_TARGET / max(float(np.percentile(y, 75)), 1e-3), 1.0, EXPOSE_MAX))


def _tone(v, E):
    """15.11 (מואר־מוגן): shadows and mid-tones x E, the light end stays (v*E / (1 + v*(E-1)/SOFT_KNEE))."""
    return v * E / (1.0 + v * (E - 1.0) / SOFT_KNEE)


def expose(img, E):
    """The whole photo brighter by E (linear light), with a soft shoulder so windows and white walls don't burn."""
    if E <= 1.0001:
        return img
    if LIGHT_SOFT:
        return _srgb(np.clip(_tone(_lin(img), E), 0, 1))
    v = _lin(img) * E
    hi = v > 0.8
    v[hi] = 0.8 + 0.2 * np.tanh((v[hi] - 0.8) / 0.2)
    return _srgb(v)


CATALOG_LUMA_DETAIL = True   # 15.11 (שמעיה): the render's detail as light only - a shadow darkens, it never tints
WORKTOP_TRIM = False         # 15.11 (שמעיה: "פינת השיש נצבעה מעט"): the worktop's rounded nosing is not paint


def _worktop_trim(img, spec, keep):
    """Pixels in the top band of a base front that are the worktop (its rounded, shiny nosing curves down over the
    map's straight line): nearer the worktop's colour (just above the edge) than the front's (just below).  Bool."""
    import cv2
    H, W = img.shape[:2]
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    band_px = max(4, int(round(0.005 * max(H, W))))
    out = np.zeros((H, W), bool)

    def samp(pts):
        x = np.clip(np.round(pts[:, 0]).astype(int), 0, W - 1)
        y = np.clip(np.round(pts[:, 1]).astype(int), 0, H - 1)
        return lab[y, x]
    for f in spec["fronts"]:
        if f.get("type", "front") != "front" or f.get("id") in keep or f.get("quad") is None:
            continue
        if str(f.get("_group_label") or f.get("group") or "")[:1].upper() != "B":
            continue
        q = np.asarray(f["quad"], np.float64)
        p0, p1 = q[0], q[1]
        e = p1 - p0
        ln = float(np.linalg.norm(e))
        if ln < 20:
            continue
        u = e / ln
        n = np.array([-u[1], u[0]])
        if np.dot(q.mean(0) - p0, n) > 0:                       # n points out of the front (up, to the worktop)
            n = -n
        ss = np.linspace(0.1, 0.9, 17)
        base = p0[None, :] + ss[:, None] * e[None, :]
        wt = np.median(np.concatenate([samp(base + n * d) for d in (4, 6, 8, 10)]), 0)
        fr = np.median(np.concatenate([samp(base - n * d) for d in (14, 18, 22)]), 0)
        if float(np.linalg.norm(wt - fr)) < 10:
            continue
        x0, y0 = np.floor(q.min(0)).astype(int) - 2
        x1, y1 = np.ceil(q.max(0)).astype(int) + 3
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        m = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.fillPoly(m, [np.round(q - [x0, y0]).astype(np.int32)], 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        dist = (xx - p0[0]) * (-n[0]) + (yy - p0[1]) * (-n[1])     # px below the top line
        band = (m > 0) & (dist <= band_px)
        sub = lab[y0:y1, x0:x1]
        wgt = np.array([0.5, 2.0, 2.0], np.float32)              # the stone's tint counts more than its light
        like = np.linalg.norm((sub - wt) * wgt, axis=2) < np.linalg.norm((sub - fr) * wgt, axis=2)
        cand = (band & like).astype(np.uint8)
        if not cand.any():
            continue
        # only the stone that hangs over the edge: pieces touching the top line, not light patches lower down
        n_, cc = cv2.connectedComponents(cand)
        top = np.unique(cc[(cand > 0) & (dist <= 1.5)])
        keep_m = np.isin(cc, top[top > 0])
        out[y0:y1, x0:x1] |= keep_m
    return out


EDGE_CLEAN = True


def _clean_edges(out, ref, spec):
    """מנוע 1 (15.11, שמעיה: "פס השתקפות על שפת השיש"): on a slanted edge (a base front's top under the worktop) the
    painted mask is a staircase, and the pixels on it alternate light / dark - a dotted line along the stone.  A 3x3
    median on the fronts' own 2-px edge ring (inside the fronts, only where the render changed the photo)."""
    import cv2
    fr = [np.asarray(f["quad"], np.float64) for f in spec.get("fronts", []) if f.get("type", "front") == "front"
          and f.get("quad") is not None]
    if not fr:
        return out
    from geom import fill
    fm = cv2.dilate((fill(out.shape, fr) > 127).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    ch = np.any(out != ref, axis=2).astype(np.uint8)            # the painted area (with the px the edge snap added)
    ring = fm & (ch > 0) & (cv2.erode(ch, np.ones((5, 5), np.uint8)) == 0)
    if not ring.any():
        return out
    med = cv2.medianBlur(out, 3)
    res = out.copy()
    res[ring] = med[ring]
    return res


# RULER-APP (T-148, owner's high-angle photo: PL4 rendered 194-207 under door B11's 173-178): render.py holds a
# plinth to the fronts' light as the ENGINE draws them (T-113 b), but the looks after it repaint the fronts (the
# catalogue look: catalogue colour x SOFT_LEVEL 0.86 x the room's broad light; the later gap / seam / depth steps
# darken them again) and leave the plinth as the engine drew it, so the fronts came out 10-30 levels darker than the
# light the plinth was held to. After the last look step (_plinth_face_cap_u8, just before the keep cut-out), no
# recoloured plinth pixel is lighter (luminance) than the face right above its column: the median of the face's rows
# just above the plinth (past the face's 2 px edge ring), with thin dark joints in that profile filled the way
# render.py fills a plinth's old board joints (a grey closing along x, 2 x PLINTH_JOINT_PX + 1 wide). r2 (owner's eye,
# own_hob_std PL3: held per column it showed three tones in one run, a flat grey block under a shaded side panel with
# hard steps to the cream beside it): one blended cap per plinth run (one run id, or touching) - each face's level,
# ramped up in L* to the run's lightest face over BAY_CAP_COLS columns (the bay cap's ramp), lowest wins - on the whole
# run, columns with no face above included. Never above the face right above, no step. Only plinths painted in the
# fronts' colour (rule "front", the
# default, and "auto" which maps to it); "keep" and Yuval's white / black / silver materials are never touched (a white
# plinth under dark fronts stays white; Vera on fdfbed6). Only pixels the render painted change; the colour is
# scaled, its hue kept. A plinth darker than the face (every correct one) is byte-for-byte unchanged. False = as before.
RULER_PLINTH_FACE_CAP = True


def _plinth_face_cap_u8(r, img, spec):
    """RULER-APP (T-148): _plinth_face_cap on the finished render r (sRGB uint8). The faces: the painted fronts as in
    catalog_look (type front, not kept as photographed). Only the held pixels are written back. Returns (r, held)."""
    import render as _R
    keep = set(_R.outlier_fronts(img, spec))
    fr = [f for f in spec.get("fronts", []) if f.get("type", "front") == "front" and f.get("id") not in keep
          and f.get("quad") is not None]
    if not fr or not any(e["type"] == "plinth" for e in _R._extras(spec)):
        return r, 0
    from geom import fill
    painted = np.any(r != img, axis=2)
    w = ((fill(img.shape, [f["quad"] for f in fr]) > 0) & painted).astype(np.float32)
    lin = _lin(r)
    capped, held = _plinth_face_cap(lin.copy(), w, spec, painted)
    if not held:
        return r, 0
    ch = np.any(capped != lin, axis=2)
    out = r.copy()
    out[ch] = _srgb(capped[ch])
    return out, held


def _plinth_face_cap(out, w, spec, painted=None):
    """RULER-APP (T-148): out (linear BGR, the look's result) with each recoloured plinth run held to the face above it.
    w: the painted fronts' weight (> 0 on a face); painted: the pixels the render changed (None = all).
    r2 (owner's eye, own_hob_std PL3: held per column, the part under a shaded side panel came out a flat grey block
    with hard steps against the cream parts beside it, three tones in one run): one cap over the whole plinth RUN (its
    pieces share a "run" id; plinths that touch count as one run too), blended: at each column the lowest of, for every
    measured face column, that face's level ramped up to the run's lightest face over BAY_CAP_COLS columns (the bay
    cap's ramp length). So it is never above the face right above, never steps, and covers the columns with no face
    above too. (A single level per run, the darkest face, was tried first: it darkened correct runs by 15-50 L on the
    bench wherever one shaded or odd face column sat over a long run.) Returns (out, pixels held)."""
    import cv2
    import render as _R
    wy = np.array([0.0722, 0.7152, 0.2126], np.float32)
    H, W = out.shape[:2]
    face = w > 0
    jw = int(getattr(_R, "PLINTH_JOINT_PX", 6))
    held = 0
    runs, items = {}, []
    for e in _R._extras(spec):
        if e["type"] != "plinth":
            continue
        mode = str(e.get("plinth", _R.RULER_PLINTH_DEFAULT))  # as render._prepare_extras reads it
        if mode == "auto":
            mode = _R.RULER_PLINTH_DEFAULT
        if mode != "front":                                 # Vera: only a plinth in the fronts' own paint; "keep",
            continue                                        # white / black / silver keep their own tone
        q = np.asarray(e["poly"], float)
        x0, y0 = max(int(np.floor(q[:, 0].min())), 0), max(int(np.floor(q[:, 1].min())), 0)
        x1, y1 = min(int(np.ceil(q[:, 0].max())) + 1, W), min(int(np.ceil(q[:, 1].max())) + 1, H)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        m = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.fillPoly(m, [np.round(q - (x0, y0)).astype(np.int32)], 1)
        P = (m > 0) & ~face[y0:y1, x0:x1]
        if painted is not None:
            P &= painted[y0:y1, x0:x1]
        lvl = np.full(x1 - x0, np.nan, np.float32)
        for c in np.where(P.any(0))[0]:
            rows = np.where(P[:, c])[0]
            top, hc = y0 + int(rows[0]), int(rows.size)
            X = x0 + c
            lo = max(top - 1 - 3 * max(hc, 8), 0)
            fr = [y for y in range(top - 1, lo - 1, -1) if face[y, X]]
            if not fr:
                continue
            run = [fr[0]]                                   # the face's first rows above the plinth, contiguous
            for y in fr[1:]:
                if y != run[-1] - 1:
                    break
                run.append(y)
            run = run[2:2 + max(6, hc)]                     # past the 2 px edge ring
            if len(run) < 3:
                continue
            lvl[c] = float(np.median(out[run, X] @ wy))
        ok = np.isfinite(lvl)
        n = lvl.size
        dil = np.full(n, np.nan, np.float32)                # grey closing over the measured columns only
        for c in range(n):
            v = lvl[max(c - jw, 0):c + jw + 1]
            v = v[np.isfinite(v)]
            if v.size:
                dil[c] = v.max()
        cap = np.full(n, np.inf, np.float32)
        for c in np.where(ok)[0]:
            v = dil[max(c - jw, 0):c + jw + 1]
            v = v[np.isfinite(v)]
            cap[c] = v.min()
        rk = str(e.get("run") or e.get("split_from") or e.get("id"))
        items.append(dict(rk=rk, box=(x0, y0, x1, y1), m=m > 0, P=P, cap=cap))
    # r2: the plinths that read as one kick blend together: one run id, or touching (2 px) - own_hob_std's PL3 meets
    # the end of the PL2 run at the panel's edge, and the eye reads both as one plinth
    par = list(range(len(items)))

    def _f(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            if a["rk"] == b["rk"]:
                par[_f(i)] = _f(j)
                continue
            (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = a["box"], b["box"]
            X0, Y0, X1, Y1 = max(ax0, bx0) - 2, max(ay0, by0) - 2, min(ax1, bx1) + 2, min(ay1, by1) + 2
            if X1 <= X0 or Y1 <= Y0:
                continue
            ma = np.zeros((Y1 - Y0, X1 - X0), bool)
            mb = np.zeros_like(ma)
            for it, mm in ((a, ma), (b, mb)):
                x0, y0, x1, y1 = it["box"]
                sx0, sy0 = max(x0, X0), max(y0, Y0)
                sx1, sy1 = min(x1, X1), min(y1, Y1)
                if sx1 > sx0 and sy1 > sy0:
                    mm[sy0 - Y0:sy1 - Y0, sx0 - X0:sx1 - X0] = it["m"][sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0]
            if (cv2.dilate(ma.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & mb).any():
                par[_f(i)] = _f(j)
    for i, it in enumerate(items):
        runs.setdefault(_f(i), []).append((it["box"], it["P"], it["cap"]))
    nb = int(getattr(_R, "BAY_CAP_COLS", 30))
    for rk, pieces in runs.items():                         # r2: one blended cap over the whole run
        X0 = min(b[0] for b, _, _ in pieces)                # the run's face profile along x (all its pieces)
        prof = np.full(max(b[2] for b, _, _ in pieces) - X0, np.inf, np.float32)
        for (x0, _, x1, _), _, c in pieces:
            prof[x0 - X0:x1 - X0] = np.minimum(prof[x0 - X0:x1 - X0], c)
        ok = np.isfinite(prof)                              # ramp sources: measured columns at least PLINTH_JOINT_PX
        src = ok.copy()                                     # inside a measured stretch (the closing cannot fill a
        for k_ in range(1, jw + 1):                         # face's dark side edge at a stretch's end; own_075318)
            src[k_:] &= ok[:-k_]
            src[:-k_] &= ok[k_:]
        src[:jw] = False
        src[-jw:] = False
        xs, cs = np.arange(X0, X0 + prof.size)[src], prof[src]
        if xs.size:
            mx = xs.astype(np.float32)
            mc = 116.0 * np.cbrt(np.maximum(cs, 0.0)) - 16.0    # the ramp in L* (even to the eye), back to Y below
            top = float(mc.max())                           # the run's lightest face
        for (x0, y0, x1, y1), P, c in pieces:
            env = c.astype(np.float32)                      # every measured column: never above its own face
            if xs.size:
                X = np.arange(x0, x1, dtype=np.float32)[:, None]
                t = np.minimum(np.abs(X - mx[None, :]) / nb, 1.0)
                envL = (mc[None, :] + (top - mc[None, :]) * t).min(1)   # <= each face, ramps up
                env = np.minimum(env, (((envL + 16.0) / 116.0) ** 3).astype(np.float32))
            if not np.isfinite(env).any():
                continue
            reg = out[y0:y1, x0:x1]
            Y = reg @ wy
            over = P & (Y > env[None, :])
            k = int(over.sum())
            if k:
                f = np.where(over, env[None, :] / np.maximum(Y, 1e-6), 1.0).astype(np.float32)
                out[y0:y1, x0:x1] = reg * f[..., None]
                held += k
    return out, held


HALO_CAP = 1.035


def catalog_look(img, r, spec, code, E, paint=True, soft_gamma=None, side_shade=None):
    """(soft_gamma / side_shade: None = SOFT_GAMMA / SIDE_SHADE; real_light_look asks for the flat base.)
    The fronts of the render r: exactly the catalogue colour (paint) - the render's own detail under
    CATALOG_DETAIL_SIGMA px stays (joints, grain, shaker profile) as LIGHT only (15.11: a strong shadow in the photo,
    the worktop's, darkens the new front; it does not tint it - no warm stripes, no lighter blue block; an old
    orange edge band becomes the new colour with its shading, like a wrapped front); a side seen at an angle keeps
    the photo's broad shading (its perspective), one step darker; the worktop's nosing over a base front's top edge
    stays as photographed.  wood / glass (paint=False) only get the exposure.  Outside the fronts: the exposed photo."""
    import cv2
    soft_gamma = SOFT_GAMMA if soft_gamma is None else soft_gamma
    side_shade = SIDE_SHADE if side_shade is None else side_shade
    out = _tone(_lin(r), E) if LIGHT_SOFT else _lin(r) * E
    if paint:
        from colorlib import resolve
        from render import hex_lin
        import render as _R
        keep = set(_R.outlier_fronts(img, spec))
        w = np.zeros(img.shape[:2], np.float32)
        shade = np.ones(img.shape[:2], np.float32)
        side = np.zeros(img.shape[:2], np.float32)
        for f in spec["fronts"]:
            if f.get("type", "front") != "front" or f.get("id") in keep:
                continue
            s1 = dict(spec)
            s1["fronts"] = [f]
            mf = _front_mask(img.shape, s1, 0)
            w = np.maximum(w, mf.astype(np.float32))
            if f.get("facing") == "side":                     # a face at an angle (end panel, corner): one step darker
                shade[mf] = side_shade
                side[mf] = 1.0
        # only what the render really painted: a chair, a bag or a table in front of a door stays as photographed
        painted = np.any(r != img, axis=2).astype(np.uint8)
        painted = cv2.morphologyEx(painted, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        w = w * painted.astype(np.float32)
        trim = _worktop_trim(img, spec, keep) if WORKTOP_TRIM else None
        if trim is not None and trim.any():
            w[trim] = 0.0
            out[trim] = (_tone(_lin(img), E) if LIGHT_SOFT else _lin(img) * E)[trim]
        if w.max() > 0:
            cat = hex_lin(resolve(code)[0]).astype(np.float32)
            lr = _lin(r)
            den = cv2.GaussianBlur(w, (0, 0), CATALOG_DETAIL_SIGMA)
            if CATALOG_LUMA_DETAIL:
                yr = lr @ np.array([0.0722, 0.7152, 0.2126], np.float32)        # BGR -> Y
                ylf = cv2.GaussianBlur(yr * w, (0, 0), CATALOG_DETAIL_SIGMA) / np.maximum(den, 1e-4)
                detail = np.clip(yr / np.maximum(ylf, 1e-4), 0.0, 2.0)
                if REAL_GAPS:                                     # 19.11: no glowing rim beside a dark joint (the blur dips
                    detail = np.minimum(detail, HALO_CAP)          # there, so the face next to it came out lighter than the face)
                if side.any():                                    # the side's own light falloff stays (perspective)
                    sm = side > 0
                    n_, lab_ = cv2.connectedComponents(sm.astype(np.uint8))
                    for k in range(1, n_):
                        mk = lab_ == k
                        med = float(np.median(yr[mk & (w > 0)])) if (mk & (w > 0)).any() else 0.0
                        if med > 1e-4:
                            detail[mk] = np.clip(yr[mk] / med, 0.4, 1.6)
                # the mask's own edge (2 px): a pixel the render blended with the worktop / wall beyond is not a
                # highlight of the front - no brighter than the face (it showed as a dotted light line on the stone)
                wm = (w > 0).astype(np.uint8)
                ring = (wm > 0) & (cv2.erode(wm, np.ones((5, 5), np.uint8)) == 0)
                detail[ring] = np.minimum(detail[ring], 1.0)
                if KNOB_GHOSTS:                                   # 16.11: round cut-out handles of the old front
                    detail = _knob_ghosts_out(detail, w)
                detail = detail[..., None]
            else:
                lf = cv2.GaussianBlur(lr * w[..., None], (0, 0), CATALOG_DETAIL_SIGMA) / np.maximum(den, 1e-4)[..., None]
                detail = np.clip(lr / np.maximum(lf, 1e-4), 0.0, 2.0)
            if LIGHT_SOFT:                                    # the room's soft light across the run of fronts
                yb = lr @ np.array([0.0722, 0.7152, 0.2126], np.float32)
                bw = cv2.GaussianBlur(w, (0, 0), SOFT_SIGMA)
                broad = cv2.GaussianBlur(yb * w, (0, 0), SOFT_SIGMA) / np.maximum(bw, 1e-4)
                rel = broad / max(float(np.median(broad[w > 0])), 1e-4)
                shade = shade * (SOFT_LEVEL * np.clip(rel, 0.6, 1.3) ** soft_gamma).astype(np.float32)
            out = np.where(w[..., None] > 0, cat[None, None, :] * shade[..., None] * detail, out)
    if LIGHT_SOFT:
        return _srgb(np.clip(out, 0, 1))
    hi = out > 0.8
    out[hi] = 0.8 + 0.2 * np.tanh((out[hi] - 0.8) / 0.2)
    return _srgb(out)


REAL_LIGHT = _switch("REAL_LIGHT", False)
HYBRID = _switch("HYBRID", False)        # the hybrid path (hybrid.py): the image model's door under our map
# ------------------------------------------------------------------ 19.11 (יובל 18.11: "אור אמיתי לכל דלת", בקרה 2)
# Instead of one level for all (SOFT_LEVEL x the broad light ^ 0.5) every front gets the smooth light that was
# measured on the OLD door in the photo: catalogue colour x that light.  Built from the bench experiment
# kitchen\bench-בקרה-2\ניסוי-אור-אמיתי\lookc_ניסוי.py; the light map depends on the photo and the map only, so it is
# made once per photo and serves all 18 renders.  Off = the bytes of before.  Any error = today's look.
REAL_LOOK = _switch("REAL_LOOK", False)  # 19.11 (מחקר 10, גרסה 2): the photo's light, level, sharpness, colour of light
                                         # and grain on the new fronts (real_look.py).  Off = the bytes of before.
PHOTO_BASE = _switch("PHOTO_BASE", False)  # 20.11 (מחקר 10, גרסה 3 "מתחילים מהצילום"): the new front = the photo itself in
PHOTO_BASE_MODE = _switch("PHOTO_BASE_MODE", "clean")   # the new colour (photo_base.py), over the look of version 2 -
if PHOTO_BASE:                                          # so it turns REAL_LOOK on.  "clean" = חלק ונקי / "color" = רק
    REAL_LOOK = True                                    # הצבע.  Off = the bytes of before.
WOOD_LIGHT = _switch("WOOD_LIGHT", False)  # 20.11 (מנוע 7, "עץ במנוע"): wood (OAK / WAL) goes the way of a painted shade -
                                          # the wood's mean colour through catalog / real look / photo base, joints and
                                          # pull - and the board's grain (render.wood_texture) is laid over it at the
                                          # end.  Off = wood as before (v8 + exposure only).
WOOD_SHAKER = _switch("WOOD_SHAKER", False)  # ... and wood in shaker too (export: OAK/WAL x shaker).  Off = wood slab only.
BAR_HANDLES = _switch("BAR_HANDLES", False)  # 20.11 (מנוע 8, יובל 22:00 "ידית אמיתית בהדמיה"): handles="bar" draws a thin bar
HANDLE_PLAN = _switch("HANDLE_PLAN", False)        # מנוע 10 (יובל 23:05): the rules of "מתכנן ידיות 1" (handle_plan.py + handles.json)
FLAP_NO_HANDLE = _switch("FLAP_NO_HANDLE", False)   # מנוע 9 (יובל 22:44 "בקלפות אין ידית"): no bar / pull on a flap
TALL_VGROOVE = _switch("TALL_VGROOVE", False)       # מנוע 17 (בקשה 1115): a tall door - a vertical routed pull
WOOD_GRAIN_RULE = _switch("WOOD_GRAIN_RULE", False)  # מנוע 26 (תור 1758): כיוון סיב לפי מיקום – בסיס לרוחב, גבוהים לאורך
KNOB_SHAKER = _switch("KNOB_SHAKER", False)  # מנוע 26 (תור 1118/1120, יובל "שחור"): כפתור 8059 שחור – photos[].renders_knob לשייקר
SLAB_DEFAULT_INTEGRATED = _switch("SLAB_DEFAULT_INTEGRATED", False)  # מנוע 26 (תור 1115, יובל 11:36): חלקה – ברירת מחדל אינטגרלית (H18), מוט אפשרות


def _bar_variants(opt):
    """מנוע 9 (יובל 22:46, "שתי אפשרויות בדף"): the styles that get a second render with the bar (r<n>_<code>_<style>_bar.jpg,
    photo entry "renders_bar"), so the page offers integrated (the default) + bar.  [] = as before.  Needs BAR_HANDLES
    and web_options "handles": {"render_variants": true, "bar_styles": ["slab"]}."""
    h = opt.get("handles") or {}
    if not (BAR_HANDLES and h.get("render_variants")):
        return []
    return list(h.get("bar_styles") or ["slab"])
                                             # (render.H_DEFAULTS) - kept through magazine / PHOTO_BASE by render.draw_bars
REAL_GAPS = _switch("REAL_GAPS", False)  # 19.11 (יובל: "אנחנו לא יכולים שזה יהיה קו דק"): the joints as the photo has them
REAL_GAPS_P = dict(gap_mm=4.0, narrow_mm=95.0, door_mm=17.0, band=5.0, seg=72, lo=0.30, hi=1.12, core=0.7, depth=0.52,
                   slot=0.13, lit=0.06, tone=0.010,
                   recess=0.84, shadow=0.56, contact=0.58, light=0.45, edge_px=1.4, edge_up=1.09, edge_dn=0.86, reach=14, erode=5, sigma=7.0)


def _ppmm_guess(spec):
    """px per mm of the photo, from the doors: a base door is ~720 mm tall, any door ~700 (a rough scale is enough -
    it only sizes a 4 mm joint and a 17 mm door shadow)."""
    hb, ha = [], []
    for f in spec.get("fronts", []):
        if f.get("type", "front") != "front" or f.get("quad") is None or f.get("kind") not in (None, "door"):
            continue
        q = np.asarray(f["quad"], np.float64)
        h = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
        (hb if str(f.get("group", "")).upper().startswith("B") else ha).append(h)
    if hb:
        return float(np.clip(np.median(hb) / 720.0, 0.12, 2.0))
    if ha:
        return float(np.clip(np.median(ha) / 700.0, 0.12, 2.0))
    return 0.45


def _is_frame(f, q, ppmm, P):
    """a frame member / filler / carcass edge: a narrow panel in the front plane - it sits a door's thickness BEHIND
    the doors (יובל 19.11: "רואים שזה שני עומקים שונים")."""
    if f.get("kind") != "panel" or f.get("facing") == "side":
        return False
    w_ = min(np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3]), np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
    return w_ < P["narrow_mm"] * ppmm


def recess_depth(r, img, spec, seam_mask=None, P=None, rep=None):
    """19.11 (יובל, על רוני: "ברור לעין שאין פה שום הבדל בעומק... החלק הזה מוכנס 17 מילימטר פנימה"): what sits behind
    the doors - the face frame's stiles and rails, a carcass edge, a filler, the strips the seam judge had painted -
    gets the new colour one step darker, with the shadow the door (17 mm thick) throws on it and a dark line where
    they meet.  The same colour, two depths.  r: sRGB uint8 at the work size.  Any error -> r as it was."""
    import cv2
    from geom import fill
    P = dict(REAL_GAPS_P, **(P or {}))
    H, W = r.shape[:2]
    k = max(1.0, max(W, H) / 1280.0)
    ppmm = _ppmm_guess(spec)
    proud = np.zeros((H, W), bool)
    rec = np.zeros((H, W), bool)
    for f in spec.get("fronts", []):
        if f.get("type", "front") != "front" or f.get("quad") is None:
            continue
        q = np.asarray(f["quad"], np.float64)
        m = fill(r.shape, [q]) > 127
        if _is_frame(f, q, ppmm, P):
            rec |= m
        else:
            proud |= m
    if seam_mask is not None:
        rec |= seam_mask
    rec &= ~proud & np.any(r != img, axis=2)
    if rep is not None:
        rep.update(recessed=round(float(rec.mean()), 5), ppmm=round(ppmm, 3))
    if not rec.any() or not proud.any():
        return r
    dist, lab = cv2.distanceTransformWithLabels((~proud).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    py, _px = np.nonzero(proud)
    lut = np.zeros(int(lab.max()) + 1, np.float32)
    lut[lab[py, _px]] = py
    vy = np.mgrid[0:H, 0:W][0].astype(np.float32) - lut[lab]    # > 0: under the door that shades it (the light is above)
    lit = 1.0 + P["light"] * np.clip(vy / np.maximum(dist, 1.0), -1.0, 1.0)
    D = max(3.5 * k, P["reach"] * 0 + 1.3 * P["door_mm"] * ppmm)   # how far the door's shadow reaches on the frame
    sh = 1.0 - np.clip(P["shadow"] * lit, 0.0, 0.8) * np.clip(1.0 - dist / D, 0.0, 1.0) ** 1.5
    sh = np.where(dist <= 0.9 * k, np.minimum(sh, P["contact"]), sh)
    mult = np.where(rec, P["recess"] * sh, 1.0).astype(np.float32)
    # the door's own edge (its 17 mm): the top and the sides catch the light, the bottom edge is in its shade
    d2, lab2 = cv2.distanceTransformWithLabels((~rec).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    ry, _rx = np.nonzero(rec)
    lut2 = np.zeros(int(lab2.max()) + 1, np.float32)
    lut2[lab2[ry, _rx]] = ry
    uy = (lut2[lab2] - np.mgrid[0:H, 0:W][0].astype(np.float32)) / np.maximum(d2, 1.0)   # +1: the frame is under this edge
    ez = proud & (d2 <= P["edge_px"] * k) & np.any(r != img, axis=2)
    edge = np.where(uy > 0.5, P["edge_dn"], P["edge_up"])
    mult = np.where(ez, edge, mult).astype(np.float32)
    mult = cv2.GaussianBlur(mult, (0, 0), 0.6 * k)
    mult = np.where(rec | ez | (cv2.dilate(rec.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0), mult, 1.0)
    out = _srgb(_lin(r) * mult[:, :, None])
    res = r.copy()
    ch = np.abs(mult - 1.0) > 0.001
    res[ch] = out[ch]
    return res



def real_gaps(r, img, spec, protect=None, P=None, rep=None):
    """19.11 (יובל: "אתה מסתכל על זה, אתה רואה שזה פס... זה עניין של לעשות את זה באמת שתי חזיתות"): the joint between
    two fronts is a SLOT - 4 mm wide (מסמך המרווחים של מטבח-H + יובל: 4), deep, almost no light in it: nearly black
    whatever the fronts' colour, crisp, the whole length of the edge, never under ~1.4 px on the page (the render is
    resized from the work photo).  The soft grey line the render drew there is taken out first (the face's own colour
    from its flat inner part).  The front under a slot catches the light on its top edge; every front gets its own
    tone (+-1%: two boards are never the same).  A frame between two doors is recess_depth's.  r, img: sRGB uint8 at
    the work size; protect: a mask that stays (the routed groove).  Any error -> r as it was."""
    import cv2
    import zlib
    from geom import fill
    geo = None
    P0 = P
    P = dict(REAL_GAPS_P, **(P or {}))
    H, W = img.shape[:2]
    k = max(1.0, max(W, H) / 1280.0)                            # work px per page px
    ppmm = _ppmm_guess(spec)
    if REAL_LOOK:                                              # 19.11 (מחקר 10): the door's lip by the viewing angle
        try:
            import real_look as _K
            P = dict(REAL_GAPS_P, **dict(_K.gaps_params(sys.modules[__name__]), **(P0 or {})))
            geo = _K.lip_setup(sys.modules[__name__], spec, H, W, ppmm)
        except Exception:
            geo, P = None, dict(REAL_GAPS_P, **(P0 or {}))
    fr = [(f, np.asarray(f["quad"], np.float64)) for f in spec.get("fronts", []) if f.get("type", "front") == "front"
          and f.get("quad") is not None]
    if len(fr) < 2:
        return r
    painted = np.any(r != img, axis=2)
    lbl = np.zeros((H, W), np.int32)                           # the faces: a slot is between two of them
    allf = np.zeros((H, W), bool)
    tone = np.ones((H, W), np.float32)
    for i, (f, q) in enumerate(fr):
        mq = fill(img.shape, [q]) > 127
        allf |= mq
        if not _is_frame(f, q, ppmm, P):
            lbl[mq] = i + 1
            tone[mq] = 1.0 + P["tone"] * ((zlib.crc32(str(f.get("id")).encode()) % 2001) / 1000.0 - 1.0)
    hw = max(P["core"] * k, 0.5 * P["gap_mm"] * ppmm)           # half the slot, px of the work photo
    pad = hw + 3.0 * k                                          # the render's own line is cleared this far
    cov = np.zeros((H, W), np.float32)
    lit = np.zeros((H, W), np.float32)
    clear = np.zeros((H, W), np.float32)
    n_sides = 0
    for i, (f, q) in enumerate(fr):
        if lbl[int(np.clip(q[:, 1].mean(), 0, H - 1)), int(np.clip(q[:, 0].mean(), 0, W - 1))] != i + 1:
            continue
        c = q.mean(0)
        for s_ in range(4):
            a, b = q[s_], q[(s_ + 1) % 4]
            v = b - a
            L = float(np.linalg.norm(v))
            if L < 24 * k:
                continue
            u = v / L
            n = np.array([-u[1], u[0]])
            if np.dot(c - a, n) > 0:
                n = -n                                           # n points OUT of the front
            ts = np.arange(2.0, L - 2.0, 1.0)
            pts = a[None, :] + ts[:, None] * u[None, :]
            other = np.zeros(len(ts), np.int32)                 # the front across the joint, if one is near
            gapw = np.zeros(len(ts), np.float32)
            for g in np.arange(1.5, P["reach"] * k, 1.0):
                pp = pts + g * n[None, :]
                xi = np.clip(np.round(pp[:, 0]).astype(int), 0, W - 1)
                yi = np.clip(np.round(pp[:, 1]).astype(int), 0, H - 1)
                lb = lbl[yi, xi]
                hit = (other == 0) & (lb > 0) & (lb != i + 1)
                other[hit] = lb[hit]
                gapw[hit] = g
            ok = (other > i + 1)                                # every pair once: from the lower label's side
            if ok.sum() < 20 * k:
                continue
            gw = max(0.0, float(np.median(gapw[ok])) - 1.5)     # the joint's width in the map
            if gw > 3.0 * k:                                    # a frame between the two: recess_depth draws it
                continue
            n_sides += 1
            mid = 0.5 * gw
            okf = cv2.dilate(ok.astype(np.uint8)[None, :], np.ones((1, int(8 * k) | 1), np.uint8))[0]
            if okf.mean() > 0.8:                                # the whole edge: a slot does not stop short
                okf[:] = 1
            x0, x1 = int(max(0, min(a[0], b[0]) - 2 * pad)), int(min(W, max(a[0], b[0]) + 2 * pad + 2))
            y0, y1 = int(max(0, min(a[1], b[1]) - 2 * pad)), int(min(H, max(a[1], b[1]) + 2 * pad + 2))
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            gy, gx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
            gx += 0.5
            gy += 0.5
            t = (gx - a[0]) * u[0] + (gy - a[1]) * u[1]
            d = (gx - a[0]) * n[0] + (gy - a[1]) * n[1] - mid
            ti = np.clip(np.round(t - 2.0).astype(int), 0, len(ts) - 1)
            along = (t >= 0.0) & (t <= L) & (okf[ti] > 0)
            cv_ = np.clip((hw - np.abs(d)) / 0.8 + 0.5, 0.0, 1.0) * along
            cl_ = np.clip((pad - np.abs(d)) / (1.5 * k), 0.0, 1.0) * along
            sub = cov[y0:y1, x0:x1]
            np.maximum(sub, cv_, out=sub)
            sub = clear[y0:y1, x0:x1]
            np.maximum(sub, cl_, out=sub)
            if geo is not None:
                la = _K.lip_at(geo, f, n, a, b, mid, d, hw, along, k, P)
                if la is not None:
                    sub = lit[y0:y1, x0:x1]                     # here lit = the lip itself: > 0 lit, < 0 in shade
                    if la[0] >= 0:
                        np.maximum(sub, la[0] * la[1], out=sub)
                    else:
                        np.minimum(sub, la[0] * la[1], out=sub)
            elif abs(n[1]) > 0.6:                               # a level joint: the front UNDER it catches the light
                dd = -d if n[1] < 0 else d                      # > 0: into the lower front
                e_ = np.clip(1.0 - np.abs(dd - hw - 0.9 * k) / (0.9 * k), 0.0, 1.0) * along
                sub = lit[y0:y1, x0:x1]
                np.maximum(sub, e_, out=sub)
    if rep is not None:
        rep["sides"] = n_sides
        if geo is not None:
            rep.update(_K.lip_report(geo))
    lr = _lin(r) * tone[:, :, None]
    zone = (clear > 0) & allf & painted
    keep = (lbl > 0) & painted
    if protect is not None:
        zone &= ~protect
        keep &= ~protect
    if zone.any():
        flat = ((lbl > 0) & painted & (clear <= 0)).astype(np.float32)
        if protect is not None:
            flat[protect] = 0.0
        sf = max(2.0, 0.6 * pad)
        den = cv2.GaussianBlur(flat, (0, 0), sf)
        base = cv2.GaussianBlur(lr * flat[:, :, None], (0, 0), sf) / np.maximum(den, 1e-4)[:, :, None]
        zone &= den > 0.03
        wz = clear[:, :, None]
        face = lr * (1 - wz) + base * wz                        # the face, the old line gone
        face = face * (1.0 + (lit if geo is not None else P["lit"] * lit) * (1 - cov))[:, :, None]
        new = face * (1.0 - (1.0 - P["slot"]) * cov)[:, :, None]
        lr = np.where(zone[:, :, None], new, lr)
    res = r.copy()
    ch = zone | (keep & (np.abs(tone - 1.0) > 1e-4))
    res[ch] = _srgb(lr)[ch]
    return res


def _real_look(img, r, spec, code, E, paint=True):
    """catalog_look with the photo's light field and the room's level (REAL_LOOK, real_look.look).  Any error:
    catalog_look."""
    try:
        import real_look as _K
        return _K.look(sys.modules[__name__], img, r, spec, code, E, paint)
    except Exception:
        return catalog_look(img, r, spec, code, E, paint)


REAL_LIGHT_P = dict(gamma=0.9, lo=0.55, hi=1.2, gap=1.25, plain=0.035)
_RL_CACHE = {}


def _real_light_map(img, spec, E, base, base_def):
    """(S, w): the light factor of every front pixel (1 = the bright end of the fronts), and the fronts it covers."""
    import cv2
    import render as _R
    P = REAL_LIGHT_P
    keep = set(_R.outlier_fronts(img, spec))
    H, W = img.shape[:2]
    wy = np.array([0.0722, 0.7152, 0.2126], np.float32)
    yi = _tone(_lin(img), E) @ wy
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    fr = []
    for f in spec["fronts"]:
        if f.get("type", "front") != "front" or f.get("id") in keep or f.get("quad") is None or f.get("virtual"):
            continue
        s1 = dict(spec)
        s1["fronts"] = [f]
        mf = _front_mask(img.shape, s1, 0)
        if mf.sum() < 50:
            continue
        ys, xs = np.where(mf)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        m = mf[y0:y1, x0:x1]
        y = yi[y0:y1, x0:x1]
        er = cv2.erode(m.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
        if er.sum() < 60:
            er = m
        vv, uu = np.where(er)
        if len(vv) > 5000:
            idx = np.random.RandomState(1).choice(len(vv), 5000, False)
            vv, uu = vv[idx], uu[idx]
        hh, ww = m.shape

        def feats(u, v, ww=ww, hh=hh):
            u = u / max(ww - 1, 1) * 2 - 1
            v = v / max(hh - 1, 1) * 2 - 1
            return np.stack([np.ones_like(u), u, v, u * u, v * v, u * v], -1)
        Fm = feats(uu.astype(np.float32), vv.astype(np.float32))
        t = np.log(np.maximum(y[vv, uu], 1e-4))
        wt = np.ones(len(t), np.float32)
        co = np.array([np.median(t), 0, 0, 0, 0, 0], np.float32)
        reg = 1e-3 * np.eye(6, dtype=np.float32) * len(t) * np.array([0, .2, .2, 1, 1, 1], np.float32)
        sc = 0.02
        for _ in range(8):                                     # robust quadratic fit: handles, dots, shadows out
            A = Fm * wt[:, None]
            co = np.linalg.lstsq(A.T @ Fm + reg, A.T @ t, rcond=None)[0]
            rs = t - Fm @ co
            sc = max(1.4826 * float(np.median(np.abs(rs - np.median(rs)))), 0.02)
            z = rs / (3.0 * sc)
            wt = np.where(np.abs(z) < 1, (1 - z * z) ** 2, 0).astype(np.float32)
        V, U = np.mgrid[0:hh, 0:ww].astype(np.float32)
        sm = np.exp(np.clip(feats(U, V) @ co, -9, 3)).astype(np.float32)
        fr.append(dict(box=(y0, y1, x0, x1), m=m, sm=sm, med=float(np.exp(co[0] + (co[3] + co[4]) / 3.0)),
                       tex=float(sc), lab=np.median(lab[y0:y1, x0:x1][m], 0), n=int(m.sum()),
                       side=f.get("facing") == "side"))
    if not fr:
        return None
    labs = np.array([d["lab"] for d in fr])
    ns = np.array([d["n"] for d in fr])
    best, bi = -1, 0
    for i in range(len(fr)):                                   # the dominant old finish shares one level
        s_ = ns[np.linalg.norm(labs - labs[i], axis=1) < 14].sum()
        if s_ > best:
            best, bi = s_, i
    dom = np.linalg.norm(labs - labs[bi], axis=1) < 14
    ref = float(np.median([d["med"] for d, o in zip(fr, dom) if o]))
    S = np.ones((H, W), np.float32)
    w = np.zeros((H, W), bool)
    for d, o in zip(fr, dom):
        y0, y1, x0, x1 = d["box"]
        a = float(np.clip(1 - (d["tex"] - P["plain"]) / P["plain"], 0.0, 1.0))   # plain surface: its light = the room's
        lv = ref if (o and not d["side"] and a > 0.5) else d["med"]
        s_ = 1 + (d["sm"] / max(lv, 1e-4) - 1) * a
        d["a"] = a
        if not o or d["side"]:
            s_ = s_ * (0.9 if d["side"] else 1.0)
        S[y0:y1, x0:x1][d["m"]] = s_[d["m"]]
        w[y0:y1, x0:x1] |= d["m"]
    p = max(float(np.percentile(S[w], 85)), 1e-4)
    S = np.clip(S / p, P["lo"], P["hi"]) ** P["gamma"]
    bl = _lin(base)
    fb = (_lin(base_def) @ wy) / np.maximum(bl @ wy, 1e-4) / SOFT_LEVEL        # today's soft shade (x side shade)
    for d in fr:
        if d["a"] < 1:                                         # textured old front (wood, old shaker): today's light
            y0, y1, x0, x1 = d["box"]
            mm = d["m"]
            S[y0:y1, x0:x1][mm] = (d["a"] * S[y0:y1, x0:x1] + (1 - d["a"]) * np.clip(fb[y0:y1, x0:x1], 0.5, 1.3))[mm]
    rep = {"plain": sum(d["a"] >= 0.99 for d in fr), "partial": sum(0 < d["a"] < 0.99 for d in fr),
           "textured": sum(d["a"] == 0 for d in fr)}
    return S, w, rep


def real_light_look(img, r, spec, code, E, paint=True):
    """catalog_look with the real light of every door (REAL_LIGHT).  wood / glass and any failure: catalog_look."""
    if not paint:
        return catalog_look(img, r, spec, code, E, paint)
    try:
        import cv2
        import render as _R
        base = catalog_look(img, r, spec, code, E, paint, soft_gamma=0.0, side_shade=1.0)   # cat x 0.86 x detail
        key = (img.shape, hashlib.sha256(np.ascontiguousarray(img[::53, ::47]).tobytes()).hexdigest(),
               _R._spec_key(spec), round(float(E), 4))
        hit = _RL_CACHE.get(key)
        if hit is None:
            hit = _real_light_map(img, spec, E, base, catalog_look(img, r, spec, code, E, paint))
            _RL_CACHE.clear()                                   # one photo at a time
            _RL_CACHE[key] = hit if hit is not None else False
        if not hit:
            return catalog_look(img, r, spec, code, E, paint)
        S, w, _ = hit
        wy = np.array([0.0722, 0.7152, 0.2126], np.float32)
        bl = _lin(base)
        painted = np.any(base != expose(img, E), axis=2) & w
        yb = bl @ wy
        det = np.clip(yb / np.maximum(cv2.GaussianBlur(yb, (0, 0), 6), 1e-4), 0, 1.0)   # joints: a little deeper
        out = bl * S[..., None] * (det ** (REAL_LIGHT_P["gap"] - 1))[..., None]
        return _srgb(np.clip(np.where(painted[..., None], out, bl), 0, 1))
    except Exception:
        return catalog_look(img, r, spec, code, E, paint)


KNOB_GHOSTS = True        # 16.11 (מטבח-N, השופט: "נשארו עיגולי ידיות ישנות"): round finger-hole / knob marks of the old
                         # fronts left a ring in the new colour - a small round spot in a front's light detail is old
                         # hardware, not the room's light: flat there


def _knob_ghosts_out(detail, w, dev=0.2, min_count=3):
    """detail (H x W, ~1 on a front's face): round finger holes / knobs of the old fronts.  Circles (Hough on the
    detail blurred 2 px), radius 0.6-3 % of the width, lying on fronts (80 % of the disc and of the ring around
    it), whose inside differs from that ring by > dev - and at least min_count of them of about one size (a
    kitchen's holes repeat).  They take the face's own light around them (blurred) out to 1.25 x the radius, feathered.  Measured 16.11: Naama's
    holes r 14-20 px / contrast 0.28-0.38; bar-handle ghosts, joints and corners elsewhere r <= 12 / <= 0.17, or
    r <= 10 - none passes.  No such holes: untouched (the same bytes)."""
    import cv2
    H_, W_ = detail.shape[:2]
    ds = cv2.GaussianBlur(detail.astype(np.float32), (0, 0), 2.0)
    d8 = np.clip(ds * 128.0, 0, 255).astype(np.uint8)
    rmin, rmax = max(6, int(0.006 * W_)), max(10, int(0.03 * W_))
    cs = cv2.HoughCircles(d8, cv2.HOUGH_GRADIENT, dp=1.0, minDist=2 * rmin, param1=50, param2=12,
                          minRadius=rmin, maxRadius=rmax)
    if cs is None:
        return detail
    yy, xx = np.ogrid[:H_, :W_]
    wb = w > 0
    hits = []
    for cx, cy, r in cs[0][:200]:
        x0, x1 = int(max(0, cx - 2 * r)), int(min(W_, cx + 2 * r + 1))
        y0, y1 = int(max(0, cy - 2 * r)), int(min(H_, cy + 2 * r + 1))
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        rr = np.sqrt((xx[:, x0:x1] - cx) ** 2 + (yy[y0:y1, :] - cy) ** 2)
        inn, ring = rr <= 0.8 * r, (rr >= 1.3 * r) & (rr <= 1.8 * r)
        wl = wb[y0:y1, x0:x1]
        if inn.sum() < 10 or ring.sum() < 10 or wl[inn].mean() < 0.8 or wl[ring].mean() < 0.8:
            continue
        dl = ds[y0:y1, x0:x1]
        if abs(float(np.median(dl[inn])) - float(np.median(dl[ring]))) > dev:
            hits.append((x0, y0, x1, y1, rr, r))
    if len(hits) < min_count:
        return detail
    rmed = float(np.median([h[5] for h in hits]))
    hits = [h for h in hits if abs(h[5] - rmed) <= 0.3 * rmed]
    if len(hits) < min_count:
        return detail
    flat = np.zeros((H_, W_), np.float32)
    for x0, y0, x1, y1, rr, r in hits:
        flat[y0:y1, x0:x1] = np.maximum(flat[y0:y1, x0:x1], (rr <= 1.25 * r).astype(np.float32))
    a = cv2.GaussianBlur(flat, (0, 0), 1.5) * wb
    keep = (1.0 - np.clip(cv2.dilate(flat, np.ones((3, 3), np.uint8)), 0, 1)) * wb   # the face around the holes
    s = max(4.0, rmed)
    fill = cv2.GaussianBlur(detail.astype(np.float32) * keep, (0, 0), s) / np.maximum(
        cv2.GaussianBlur(keep.astype(np.float32), (0, 0), s), 1e-4)                  # its own light, not flat 1.0
    return (detail * (1 - a) + fill * a).astype(detail.dtype)


_MEMO_ON = False


def _memo_install(_Rn):
    """15.11 (מהירות 1, א2): refine_seams, groove_plan, outlier_fronts and photo_exposure give the same answer for
    every shade of a photo - one computation per (image, map) in each worker process, a deep copy handed out (the
    callers change the spec they get).  The key: the array's shape + every 7th pixel, and the spec as JSON."""
    global _MEMO_ON, photo_exposure
    if _MEMO_ON:
        return
    import copy
    import hashlib
    import geom as _G

    def key(*a):
        h = hashlib.blake2b(digest_size=16)
        for x in a:
            if isinstance(x, np.ndarray):
                h.update(repr((x.shape, x.dtype.str)).encode())
                h.update(np.ascontiguousarray(x[::7, ::7]).data)
            else:
                h.update(json.dumps(x, sort_keys=True, default=lambda o: o.tolist() if isinstance(o, np.ndarray)
                                    else str(o)).encode())
        return h.hexdigest()

    def memo(fn, deep=True, cap=64):
        cache = {}

        def w(*a, **kw):
            k = key(*a, kw)
            if k not in cache:
                if len(cache) >= cap:
                    cache.clear()
                cache[k] = fn(*a, **kw)
            return copy.deepcopy(cache[k]) if deep else cache[k]
        w.__wrapped__ = fn
        return w
    _G.refine_seams = memo(_G.refine_seams)
    _Rn.groove_plan = memo(_Rn.groove_plan)
    _Rn.outlier_fronts = memo(_Rn.outlier_fronts)
    photo_exposure = memo(photo_exposure, deep=False)
    _MEMO_ON = True


# ------------------------------------------------------------------ 19.11 (יובל: ההיברידי לחי): hybrid.py in the engine
# One call per photo to the image model (hybrid.call_api: the photo + our sage sketch -> a photo-like picture of the
# new doors), aligned on the photo and checked by hybrid.gate; kept in the photo's folder (hybrid.json +
# hybrid_aligned.jpg).  render_job then takes the LIGHT of that picture for the fronts of every painted slab shade
# (catalogue colour x the model's light) and goes on as always: handle grooves, repairs, seams, the pixel check
# outside the fronts.  Gate failed / API error / no key / another map: today's render, nothing waits.
HYBRID_FILE = "hybrid.json"
HYBRID_IMG = "hybrid_aligned.jpg"
_HY_CACHE = {}


def _hybrid_print(folder, map_name):
    return _map_print(os.path.join(folder, map_name))


def hybrid_make(folder, map_name="map_final.json", width=1280, grow=3, tol=16, attempts=2, timeout=90,
                budget_s=200, cached=None, log=print):
    """The image model's picture for one photo -> <folder>/hybrid.json (+ hybrid_aligned.jpg when the gate passed).
    Returns the report ({"ok": bool, "reasons": [...], "metrics": {...}, "seconds": ...}).  cached = a model result
    on disk instead of the API (bench)."""
    import cv2
    import tools
    import hybrid as HY
    from geom import load, fill
    t0 = time.time()
    rep = {"ok": False, "map": _hybrid_print(folder, map_name), "at": datetime.datetime.now().isoformat(timespec="seconds"),
           "model": HY.MODEL, "reasons": []}
    hp = os.path.join(folder, HYBRID_FILE)
    if os.environ.get("RISOTTO_FAKE_API") == "1":              # tests: a model result from disk, or none
        cached = cached or os.environ.get("RISOTTO_FAKE_HYBRID") or None
        if not cached:
            rep["reasons"].append("fake API: no model result")
            return rep
    try:
        if os.path.exists(hp):                                 # the sketch is today's render, never an older hybrid
            os.replace(hp, hp.replace(".json", "_off.json"))
        key = os.environ.get("GEMINI_API_KEY")
        if not key and not cached:
            rep["reasons"].append("GEMINI_API_KEY is not set")
            _write_json(hp, rep)
            return rep
        sk = render_job((folder, HY.NEUTRAL, "slab", width, 92, grow, tol, map_name))
        if not sk.get("jpg"):
            rep["reasons"].append("no sketch render: " + str(sk.get("error")))
            _write_json(hp, rep)
            return rep
        dec = lambda b: cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)
        before, sketch = dec(sk["before_jpg"]), dec(sk["jpg"])
        H, W = before.shape[:2]
        img = tools.imread(os.path.join(folder, "work.jpg"))
        spec = load(os.path.join(folder, map_name))
        sx, sy = W / float(img.shape[1]), H / float(img.shape[0])
        labels = np.zeros((H, W), np.uint16)
        k = 0
        for f in spec["fronts"]:
            if f.get("type", "front") == "front" and f.get("quad") is not None:
                k += 1
                labels[fill((H, W), [np.asarray(f["quad"], float) * [sx, sy]]) > 0] = k
        mask = ((labels > 0) & (HY.build_mask(before, sketch) > 0)).astype(np.uint8)
        if mask.sum() < 500:
            rep["reasons"].append("no fronts in the sketch")
            _write_json(hp, rep)
            return rep
        HY.TIMEOUT = timeout
        tries, al, ok = [], None, False
        for attempt in range(1, (1 if cached else attempts) + 1):
            t1 = time.time()
            if cached:
                gen, meta = tools.imread(cached), {"api": "cached", "file": os.path.basename(cached)}
            else:
                gen, meta = HY.call_api(sk["before_jpg"], sk["jpg"], key)
                meta.pop("raw", None)
            al, st = HY.align(gen, before, mask)
            ok, why, mx = HY.gate(al, before, mask, st, labels, sketch)
            tries.append({"attempt": attempt, "call": meta, "gate_ok": bool(ok), "gate_reasons": why, "metrics": mx,
                          "seconds": round(time.time() - t1, 1)})
            if ok or time.time() - t0 > budget_s / 2.0:
                break
        rep.update(ok=bool(ok), reasons=list(tries[-1]["gate_reasons"]), metrics=tries[-1]["metrics"], tries=tries,
                   size=[W, H])
        if ok:
            tools.imwrite(os.path.join(folder, HYBRID_IMG), al, [cv2.IMWRITE_JPEG_QUALITY, 96])
    except Exception as e:
        rep["reasons"].append(f"{type(e).__name__}: {e}"[:300])
    rep["seconds"] = round(time.time() - t0, 1)
    try:
        _write_json(hp, rep)
    except Exception:
        pass
    return rep


def load_hybrid(folder, map_name):
    """The aligned model picture of this photo (BGR, page size) when it passed the gate and belongs to this map."""
    if not HYBRID:
        return None
    import tools
    hp, ip = os.path.join(folder, HYBRID_FILE), os.path.join(folder, HYBRID_IMG)
    if not (os.path.exists(hp) and os.path.exists(ip)):
        return None
    key = (hp, os.path.getmtime(hp), os.path.getmtime(ip))
    hit = _HY_CACHE.get(key)
    if hit is None:
        d = _read(hp)
        ok = isinstance(d, dict) and d.get("ok") and d.get("map") == _hybrid_print(folder, map_name)
        _HY_CACHE.clear()
        hit = _HY_CACHE[key] = {"al": tools.imread(ip)} if ok else False
    return hit or None


def hybrid_fronts(img, r, spec, code, hy):
    """r with the painted fronts in the catalogue colour under the MODEL's light (hybrid.light_of / recolour) - the
    fronts the render really painted, nothing else.  img = the exposed photo r was made from."""
    import cv2
    import hybrid as HY
    import render as _R
    from colorlib import resolve
    from render import hex_lin
    H, W = img.shape[:2]
    if "S" not in hy or hy.get("shape") != (H, W):
        keep = set(_R.outlier_fronts(img, spec))
        w = np.zeros((H, W), bool)
        for f in spec["fronts"]:
            if f.get("type", "front") != "front" or f.get("id") in keep:
                continue
            s1 = dict(spec)
            s1["fronts"] = [f]
            w |= _front_mask(img.shape, s1, 0)
        al = cv2.resize(hy["al"], (W, H), interpolation=cv2.INTER_CUBIC)
        hy["S"], hy["cast"] = HY.light_of(al, w.astype(np.uint8))
        hy["w"], hy["shape"] = w, (H, W)
    painted = cv2.morphologyEx(np.any(r != img, axis=2).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    w = hy["w"] & painted
    if not w.any():
        return r
    cat = hex_lin(resolve(code)[0]).astype(np.float32)
    out = HY.srgb(cat[None, None, :] * HY.LEVEL * hy["S"][..., None] * hy["cast"]).astype(np.float32)
    soft = cv2.GaussianBlur(w.astype(np.float32), (0, 0), 1.2)[..., None]
    soft = np.where(painted[..., None], soft, 0.0)
    return np.clip(out * soft + r.astype(np.float32) * (1 - soft) + 0.5, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------ 19.11 (יובל): "שופט התפרים" - what lies BETWEEN the fronts
# Every front alone looks right, but the frames, stiles, rails, side panels and gaps between them kept the old colour
# ("a sticker").  Nothing is painted blind (bench 19.11: the old colour next to the fronts is also the wall, the
# ceiling and the worktop's edge in a light kitchen).  The engine only PROPOSES: seam_candidates() numbers every
# patch of the fronts' old colour that hangs on the fronts; the judge, who sees the whole kitchen, answers each number
# (paint / gap / keep) - gate.judge; the answers are kept in <photo folder>\seams.json and paint_seams() paints them in
# every shade and style.  No seams.json = the render is byte for byte what it was.
SEAM_PAINT = True
SEAMS_FILE = "seams.json"
SEAM = {"dab": 8.0, "dl_lo": -70.0, "dl_hi": 28.0, "reach": 0.25, "min_area": 0.0005, "min_share": 0.004,
        "max_share": 0.35, "hug_px": 0.05, "hug_min": 0.35, "max_regions": 6, "chain_px": 9, "narrow": 0.02,
        "gap_shade": 0.3}


def _map_print(map_path):
    """A fingerprint of the map FILE's geometry: seams.json belongs to ONE map (a second look at the map voids it;
    map.json and its copy map_final.json give the same print)."""
    spec = _read(map_path) or {}
    fr = [[f.get("id"), f.get("type", "front"), f.get("sides"), f.get("state"), f.get("panel")]
          for f in spec.get("fronts", []) or []]
    s = json.dumps({"lines": spec.get("lines"), "fronts": fr}, sort_keys=True)
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def _seam_ref(img, spec):
    """The fronts as the seams see them: label image (1..n) of the fronts that still show their old face, the
    old Lab colour and luma of each, and the mask no seam may touch (everything the render owns, appliances, glass,
    the things in front of the cabinets)."""
    import cv2
    from geom import fill
    H, W = img.shape[:2]
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    Y = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) + 1.0
    occ = np.zeros((H, W), np.uint8)
    for o in spec.get("occluders") or []:
        cv2.fillPoly(occ, [np.round(np.asarray(o, np.float32).reshape(-1, 2)).astype(np.int32)], 1)
    occ = occ > 0
    fr = [f for f in spec["fronts"] if f.get("type", "front") == "front" and f.get("quad") is not None]
    lbl = np.zeros((H, W), np.int32)
    old, oy, cores = [np.zeros(3, np.float32)], [1.0], [None]
    for f in fr:
        if f.get("virtual"):                                   # an open / missing door: its place shows the inside
            continue
        m = fill((H, W), [np.asarray(f["quad"], float)]) > 0
        core = (cv2.erode(m.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~occ
        if core.sum() < 50:
            continue
        i = len(old)
        lbl[m] = i
        old.append(np.median(lab[core], axis=0))
        oy.append(float(np.median(Y[core])))
        cores.append(core)
    own = _front_mask(img.shape, spec, 3)                      # what the render may change: never a seam
    for f in spec["fronts"]:
        if f.get("type") in ("appliance", "glass") and f.get("quad") is not None:
            own |= fill((H, W), [np.asarray(f["quad"], float)]) > 0
    hard = _front_mask(img.shape, spec, 0) | (own & ~_front_mask(img.shape, spec, 3)) | occ
    own |= occ
    for rp in spec.get("repairs") or []:
        one = np.zeros((H, W), np.uint8)
        cv2.fillPoly(one, [np.round(np.asarray(rp["poly"], np.float32)).astype(np.int32)], 1)
        own |= one > 0
        hard |= one > 0
    if spec.get("_leaves"):
        try:
            lm = close_leaves(img, img, spec)[1]
            own |= lm
            hard |= lm
        except Exception:
            pass
    # own = no seam may START there (the fronts and the 3 px rim the page's mask adds); hard = never painted at all
    return {"lab": lab, "Y": Y, "lbl": lbl, "old": np.asarray(old, np.float32), "oy": np.asarray(oy, np.float32),
            "cores": cores, "own": own, "hard": hard}


def _nearest(lbl):
    """(distance to the nearest labelled front, that front's label) for every pixel."""
    import cv2
    union = lbl > 0
    d, li = cv2.distanceTransformWithLabels((~union).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    zl = np.zeros(int(li.max()) + 1, np.int32)
    zl[li[union]] = lbl[union]
    return d, zl[li]


def _mask_polys(mask):
    """A boolean mask as outer contours + holes (lists of [x, y])."""
    import cv2
    cs, hier = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    polys, holes = [], []
    for c, h in zip(cs, hier[0] if hier is not None else []):
        if len(c) < 3:
            continue
        (holes if h[3] >= 0 else polys).append(c.reshape(-1, 2).astype(int).tolist())
    return polys, holes


def _polys_mask(shape, polys, holes=()):
    import cv2
    m = np.zeros(shape[:2], np.uint8)
    if polys:
        cv2.fillPoly(m, [np.asarray(p, np.int32) for p in polys], 1)
    if holes:
        cv2.fillPoly(m, [np.asarray(p, np.int32) for p in holes], 0)
    return m > 0


def seam_candidates(img, spec):
    """Numbered regions that still show the fronts' OLD colour and hang on the fronts: [{"n", "kind": "gaps" (the
    narrow strips between neighbouring fronts, all as one region) | "area", "polys", "holes", "area", "share" (of the
    fronts' area), "box"}], top to bottom, left to right.  A proposal only - nothing here is painted."""
    import cv2
    H, W = img.shape[:2]
    ref = _seam_ref(img, spec)
    lbl = ref["lbl"]
    union = lbl > 0
    if not union.any():
        return []
    d, near = _nearest(lbl)
    lab = ref["lab"]
    dl = lab[..., 0] - ref["old"][near][..., 0]
    dab = np.sqrt(((lab[..., 1:] - ref["old"][near][..., 1:]) ** 2).sum(-1))
    cand = (dab < SEAM["dab"]) & (dl > SEAM["dl_lo"]) & (dl < SEAM["dl_hi"]) & ~ref["own"] & (d <= SEAM["reach"] * W)
    cand = cv2.morphologyEx(cand.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
    kb = 2 * int(SEAM["narrow"] * W) + 1
    between = (cv2.morphologyEx(union.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((kb, kb), np.uint8)) > 0) & ~union
    gaps = cand & between
    rest = cand & ~between
    fa = float(union.sum())
    out = []
    if gaps.sum() >= 0.0001 * H * W:
        out.append({"kind": "gaps", "mask": gaps})
    n, cc, stats, cen = cv2.connectedComponentsWithStats(rest.astype(np.uint8), connectivity=8)
    sel = np.zeros(n, bool)
    grown = union | gaps
    k = 2 * 5 + 1
    for _ in range(3):                                         # a frame hangs on the fronts, a shelf's frame on the frame
        touch = cv2.dilate(grown.astype(np.uint8), np.ones((k, k), np.uint8)) > 0
        ids = np.unique(cc[touch & (cc > 0)])
        new = [i for i in ids if not sel[i] and stats[i, cv2.CC_STAT_AREA] >= SEAM["min_area"] * H * W]
        if not new:
            break
        sel[new] = True
        grown = grown | sel[cc]
        k = 2 * int(SEAM["chain_px"]) + 1
    # a frame HUGS the fronts and is small next to them; a patch that is as big as the fronts or runs far away from
    # them is the wall / ceiling / worktop in the same colour - not even proposed
    hug = d <= SEAM["hug_px"] * W
    ok = []
    for i in np.nonzero(sel)[0]:
        a = float(stats[i, cv2.CC_STAT_AREA])
        if a < SEAM["min_share"] * fa or a > SEAM["max_share"] * fa:
            continue
        mk = cc == i
        if float((mk & hug).sum()) / a < SEAM["hug_min"]:
            continue
        ok.append((a, i))
    for a, i in sorted(ok, reverse=True)[: int(SEAM["max_regions"]) - len(out)]:
        out.append({"kind": "area", "mask": cc == i})
    for r_ in out:
        ys, xs = np.nonzero(r_["mask"])
        r_["box"] = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
        r_["area"] = int(r_["mask"].sum())
        r_["share"] = round(r_["area"] / max(fa, 1.0), 4)
        r_["_c"] = (float(ys.mean()), float(xs.mean()))
    out.sort(key=lambda r_: (0 if r_["kind"] == "gaps" else 1, int(r_["_c"][0] // max(H * 0.08, 1)), r_["_c"][1]))
    for j, r_ in enumerate(out, 1):
        r_["n"] = j
        r_["polys"], r_["holes"] = _mask_polys(r_.pop("mask"))
        r_.pop("_c")
    return out


SEAM_COLOURS = [(40, 40, 235), (235, 40, 235), (20, 150, 255), (235, 90, 30), (20, 210, 240), (160, 30, 160),
                (40, 170, 60), (120, 60, 20), (200, 200, 0), (90, 90, 200)]


def seam_overlay(after, regions, src_shape):
    """The AFTER picture (any size) with every candidate region tinted and numbered - the judge's 4th image."""
    import cv2
    out = after.copy()
    H, W = out.shape[:2]
    sx, sy = W / float(src_shape[1]), H / float(src_shape[0])
    sc = lambda ps: [(np.asarray(p, np.float32) * [sx, sy]).round().astype(np.int32).tolist() for p in ps]
    badge = max(11, int(round(W * 0.014)))
    marks = []
    for r_ in regions:
        m = _polys_mask(out.shape, sc(r_["polys"]), sc(r_.get("holes") or []))
        if not m.any():
            continue
        c = np.array(SEAM_COLOURS[(r_["n"] - 1) % len(SEAM_COLOURS)], np.float32)
        out[m] = (0.3 * out[m] + 0.7 * c).astype(np.uint8)
        n, cc, st, cen = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
        for i in sorted(range(1, n), key=lambda i: -st[i, cv2.CC_STAT_AREA])[:2 if r_["kind"] == "area" else 4]:
            dt = cv2.distanceTransform((cc == i).astype(np.uint8), cv2.DIST_L2, 3)
            y, x = np.unravel_index(int(dt.argmax()), dt.shape)
            marks.append((int(x), int(y), r_["n"], tuple(int(v) for v in c)))
    for x, y, n_, c in marks:
        x, y = min(max(x, badge + 1), W - badge - 2), min(max(y, badge + 1), H - badge - 2)
        cv2.circle(out, (x, y), badge, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(out, (x, y), badge, c, 2, cv2.LINE_AA)
        fs = badge / 22.0
        (tw, th), _ = cv2.getTextSize(str(n_), cv2.FONT_HERSHEY_SIMPLEX, fs, 2)
        cv2.putText(out, str(n_), (x - tw // 2, y + th // 2), cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 0, 0), 2, cv2.LINE_AA)
    return out


def save_seams(folder, map_name, regions, answers, by="judge"):
    """answers {n: "paint" | "gap" | "keep"} -> <folder>\\seams.json (only paint / gap are kept).  Returns how many."""
    keep = []
    for r_ in regions:
        a = str(answers.get(r_["n"]) or answers.get(str(r_["n"])) or "keep").lower()
        if a in ("paint", "gap"):
            keep.append({"n": r_["n"], "kind": r_["kind"], "action": a, "polys": r_["polys"],
                         "holes": r_.get("holes") or [], "share": r_.get("share")})
    p = os.path.join(folder, SEAMS_FILE)
    if not keep:
        if os.path.exists(p):
            os.replace(p, p.replace(".json", "_off.json"))
        return 0
    _write_json(p, {"map": _map_print(os.path.join(folder, map_name)), "by": by, "at": datetime.datetime.now().isoformat(timespec="seconds"),
                    "regions": keep})
    return len(keep)


def load_seams(folder, map_name):
    """The approved seam regions of this photo, or None (no file, switched off, or made for another map)."""
    if not SEAM_PAINT:
        return None
    p = os.path.join(folder, SEAMS_FILE)
    if not os.path.exists(p):
        return None
    d = _read(p)
    if not isinstance(d, dict) or not d.get("regions") or d.get("map") != _map_print(os.path.join(folder, map_name)):
        return None
    return d["regions"]


def paint_seams(r, img, spec, seams):
    """r with the approved seam regions painted like the front next to them: that front's new colour (its median in
    r) under the photo's own shading of the seam (frame, stile, rail, side panel); "gap" = the dark reveal between two
    fronts.  img = the photo r was made from (same exposure).  Returns (r, mask of what was painted)."""
    import cv2
    H, W = r.shape[:2]
    none = np.zeros((H, W), bool)
    if not seams:
        return r, none
    ref = _seam_ref(img, spec)
    lbl = ref["lbl"]
    if not (lbl > 0).any():
        return r, none
    S = np.zeros((H, W), bool)
    G = np.zeros((H, W), bool)
    for s_ in seams:
        m = _polys_mask(r.shape, s_.get("polys") or [], s_.get("holes") or [])
        if s_.get("action") == "gap":
            G |= m
        else:
            S |= m
    d, near = _nearest(lbl)
    S = cv2.morphologyEx(S.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    # the rim between an approved seam and the front next to it (the mask's 3 px, the door's lit edge): old colour
    # there is the same frame - painted with it (a dark reveal stays: it fails the colour test)
    dl = ref["lab"][..., 0] - ref["old"][near][..., 0]
    dab = np.sqrt(((ref["lab"][..., 1:] - ref["old"][near][..., 1:]) ** 2).sum(-1))
    rim = (cv2.dilate(S.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~S
    S |= rim & (dab < 1.6 * SEAM["dab"]) & (dl > 0.5 * SEAM["dl_lo"]) & (dl < 1.5 * SEAM["dl_hi"])
    # squeezed between an approved seam and a front (the door's lit edge, the mask's rim): cabinet by position -
    # everything there that is not the dark reveal (on a dark new shade a pale old line shows at once)
    fr0 = _front_mask(r.shape, spec, 0)
    sq = (cv2.dilate(S.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0) & \
         (cv2.dilate(fr0.astype(np.uint8), np.ones((13, 13), np.uint8)) > 0) & ~S
    S |= sq & (dl > 0.5 * SEAM["dl_lo"])
    S &= ~ref["hard"]
    G &= ~ref["hard"] & ~S
    if not (S.any() or G.any()):
        return r, none
    new = np.zeros((len(ref["cores"]), 3), np.float32)
    rf = r.astype(np.float32)
    for i, core in enumerate(ref["cores"]):
        if core is not None:
            new[i] = np.median(rf[core], axis=0)
    ratio = np.clip(ref["Y"] / ref["oy"][near], 0.45, 1.08)
    ratio = np.where((lbl == 0) & (ref["lab"][..., 0] - ref["old"][near][..., 0] <= SEAM["dl_lo"]), 0.45, ratio)
    col = new[near] * ratio[..., None]
    col = np.where(G[..., None], new[near] * SEAM["gap_shade"], col)
    M = S | G
    a = cv2.GaussianBlur(M.astype(np.float32), (0, 0), 0.8)
    a = np.where(M, a, 0.0)[..., None]
    out = np.clip(rf * (1.0 - a) + col * a, 0, 255).astype(np.uint8)
    return out, M


def render_job(args):
    """(folder, code, style, width, quality, grow, margin[, map_name[, handles]]) -> dict with the JPEG bytes and the check
    numbers.  The render is put back on the original outside the fronts, then before and after get the same resize.
    map_name (אוטומציה 4): the first render is made from the agent's map.json, before the gate writes map_final.json."""
    folder, code, style, width, quality, grow, margin = args[:7]
    map_name = args[7] if len(args) > 7 and args[7] else "map_final.json"
    handles = args[8] if len(args) > 8 and args[8] else None   # stage 3: "bar" / "none" / "integrated" (None = as today)
    sys.path.insert(0, HERE)
    import cv2
    import tools
    from geom import load
    from render import render
    t0 = time.time()
    img = tools.imread(os.path.join(folder, "work.jpg"))
    mp = os.path.join(folder, map_name)
    warn = None
    wood_code = None
    if WOOD_LIGHT:                                             # מנוע 7: wood = its mean colour + the grain at the end
        import render as _Rw
        if code in getattr(_Rw, "WOODS", {}):
            wood_code, code = code, _Rw.WOODS[code]["hex"]
    # 14.11 (יובל 22:20-22:30, מסירת מנוע 3): the handle = "integrated" (the look of a painted H18: a routed pull along
    # the front edge, drawn after the catalogue colour) by default.  "bar" (the old pasted H18) is gone -> integrated.
    # "No handle" only for shaker, a photo < 900 px, or a J / gola profile in the map (groove_plan integrated_ok).
    import render as _Rn
    if CATALOG_LOOK and FAST_LIGHT:
        if FAST_LIGHT_V8:
            _Rn.V7["group_even"] = 0
        try:
            import magazine_live as _ML
            _ML.FORCE.update(v8_light=False)
        except Exception:
            pass
    if FAST_MEMO:
        _memo_install(_Rn)
    _Rn.FLAP_NO_HANDLE = FLAP_NO_HANDLE                        # מנוע 9: flaps get no handle
    _Rn.HANDLE_PLAN = HANDLE_PLAN                              # מנוע 10: handle_plan decides where a handle goes
    _Rn.TALL_VGROOVE = TALL_VGROOVE                            # מנוע 17: the vertical pull on tall doors
    _Rn.WOOD_GRAIN_RULE = WOOD_GRAIN_RULE                      # מנוע 26: כיוון הסיב לפי מיקום החזית
    h_req = handles or ((_read(mp) or {}).get("config") or {}).get("handles") or WEB_DEFAULT_HANDLES
    if h_req == "bar" and not BAR_HANDLES:                     # מנוע 8: the bar comes back behind BAR_HANDLES
        h_req = "integrated"
    h_eng = "none" if h_req == "integrated" else h_req
    kw = {"handles": h_eng} if h_eng else {}
    bars = None
    try:
        r = render(img, load(mp), code, style, **kw)
        if h_eng == "bar":                                     # מנוע 8: the bars, to put back at the very end
            bars = getattr(_Rn, "LAST_BAR", None)
    except Exception as e:
        if wood_code or code in {x["code"] for x in EXTRAS}:   # 14.11: עץ/זכוכית שנכשלו לא מפילים את שאר הגוונים
            return {"code": wood_code or code, "style": style, "error": f"{type(e).__name__}: {e}"[:300]}
        if style not in ("shaker", "shaker_narrow"):           # מנוע 21: גם שייקר צר נופל לחלק
            raise
        r = render(img, load(mp), code, "slab", **kw)
        warn = f"שייקר נכשל ברינדור ({type(e).__name__}) - בקובץ השייקר מוצג חלק"
    wood_T, wood_rep = None, None
    if wood_code:                                              # מנוע 7: the board's grain in every front (1 elsewhere)
        try:
            _, wood_T = render(img, load(mp), wood_code, style, wood_layer=True, **kw)
            wood_rep = {"code": wood_code, "layer": wood_T is not None}
        except Exception as e:                                 # no grain = no wood: this render is dropped
            return {"code": wood_code, "style": style, "error": f"wood layer {type(e).__name__}: {e}"[:300]}
        if wood_T is None:
            return {"code": wood_code, "style": style, "error": "wood layer: no fronts"}
    engine, mag_rep, r_v8 = "v8", None, r
    if not warn:                                               # מנוע 1 (13.11): "חזית מגזין" מעל v8; כשל ← v8
        try:
            import magazine_live
            out, mag_rep = magazine_live.apply(img, mp, r, code, style, photo_key=folder,
                                               handles="none" if h_eng == "bar" else h_eng)   # מנוע 8: bars at the end
            if out is not None:
                r, engine = out, "magazine"
        except Exception as e:                                 # כל תקלה במגזין: הלקוח מקבל v8
            mag_rep = {"engine": "v8", "why": f"error {type(e).__name__}: {e}"}
    spec = load(mp)
    img0 = img
    if getattr(_Rn, "SEAM_REFINE", False):                    # 14.11: the same seams as the render (geom.refine_seams)
        from geom import refine_seams
        spec = refine_seams(spec, img)
    # 15.11 (מהירות 1, א3): the v8 fallback of a magazine render gets the same steps only if it is really needed
    # (the magazine JPEG check failed) - v8_ops are replayed on it then.  Byte-identical to the old order.
    v8_ops = []
    lazy = FAST_FALLBACK and r_v8 is not None and engine == "magazine"
    if CATALOG_LOOK:                                           # 14.11 (יובל): צבע קטלוג אחיד + תמונה מוארת
        E = photo_exposure(img) if RULER_EXPOSE else 1.0     # RULER-APP
        paint = code not in {x["code"] for x in EXTRAS}
        look = real_light_look if REAL_LIGHT else catalog_look     # 19.11: the real light of every door
        if REAL_LOOK and not REAL_LIGHT:                           # 19.11 (מחקר 10): the photo's light field + level
            look = _real_look
        img, r = expose(img, E), look(img, r, spec, code, E, paint)
        if RULER_UNDERSIDE_TONE:                               # RULER-APP (T-149)
            r = _underside_tone(img, r, spec)
        if r_v8 is not None and engine == "magazine":
            if lazy:
                v8_ops.append(lambda x: _underside_tone(img0, look(img0, x, spec, code, E, paint), spec)
                              if RULER_UNDERSIDE_TONE else look(img0, x, spec, code, E, paint))
            else:
                r_v8 = look(tools.imread(os.path.join(folder, "work.jpg")), r_v8, spec, code, E, paint)
                if RULER_UNDERSIDE_TONE:
                    r_v8 = _underside_tone(img0, r_v8, spec)
        else:
            r_v8 = r
    hy_rep = None
    if HYBRID and CATALOG_LOOK and paint and style == "slab":     # 19.11: the image model's light on the fronts
        try:
            hy = load_hybrid(folder, map_name)
            if hy is not None:
                r = hybrid_fronts(img, r, spec, code, hy)
                hy_rep = {"used": True}
        except Exception as e:                                 # never lose the render for it: today's look
            hy_rep = {"error": f"{type(e).__name__}: {e}"[:200]}
    m = _front_mask(img.shape, spec, grow)
    if spec.get("repairs"):                                     # 14.11: what a straightened front left behind
        r, rm = apply_repairs(r, img, spec)
        if lazy:
            v8_ops.append(lambda x: apply_repairs(x, img, spec)[0])
        else:
            r_v8, _ = apply_repairs(r_v8, img, spec)
        m = m | rm
    leaf_rep = {}
    if spec.get("_leaves"):                                     # 18.11: an open door drawn closed - the background behind it
        r, lm_ = close_leaves(r, img, spec, leaf_rep)
        if lazy:
            v8_ops.append(lambda x: close_leaves(x, img, spec)[0])
        elif r_v8 is not None:
            r_v8 = close_leaves(r_v8, img, spec)[0]
        m = m | lm_
    h_used, h_why = ("none" if h_req == "integrated" else h_req), None
    pb_plan = None                                             # 20.11 (PHOTO_BASE): the pull's plan, for the real joint
    h_miss = []
    _pre_groove = r if REAL_GAPS else None
    if h_req == "integrated":                                  # מנוע 3: the groove over the catalogue colour (slab only)
        if style != "slab":
            h_why = "shaker"
        elif code == "GLASS":                                  # frosted glass uppers: no routed pull
            h_why = "glass"
        else:
            try:
                plan = _Rn.groove_plan(img0, spec, style)
                if plan.get("integrated_ok") and (plan.get("runs") or plan.get("vgrooves")):
                    keep = set(_Rn.outlier_fronts(img0, spec))
                    same = r_v8 is r
                    r = _Rn.draw_grooves(r, img, spec, plan, keep)
                    if lazy:
                        v8_ops.append(lambda x: _Rn.draw_grooves(x, img, spec, plan, keep))
                    else:
                        r_v8 = r if same else _Rn.draw_grooves(r_v8, img, spec, plan, keep)
                    h_used = "integrated"
                    pb_plan = plan
                    try:                                       # 19.11 (יובל, "שופט היה אמור לשים לב"): a drawer that
                        _got = set(plan.get("fronts") or {})   # got no pull while the others did - into the report
                        h_miss = [{"id": f.get("id"), "why": (plan.get("skipped") or {}).get(f.get("id")) or "not in a run"}
                                  for f in spec.get("fronts", []) if f.get("kind") == "drawer"
                                  and f.get("type", "front") == "front" and not f.get("virtual")
                                  and f.get("facing") != "side" and f.get("id") not in _got]
                    except Exception:
                        h_miss = []
                else:
                    h_why = plan.get("why") or "no fronts for a groove"
            except Exception as e:                             # never lose the render for the groove: no handle
                h_why = f"error {type(e).__name__}: {e}"[:200]
    if EDGE_CLEAN:                                              # 15.11: no dotted line on the fronts' edges
        same = r_v8 is r
        r = _clean_edges(r, img, spec)
        if lazy:
            v8_ops.append(lambda x: _clean_edges(x, img, spec))
        else:
            r_v8 = r if same else _clean_edges(r_v8, img, spec)
    gap_rep = None
    look_rep = {}
    if REAL_GAPS and CATALOG_LOOK and style == "slab":          # 19.11: the joints as the photo has them
        try:
            gap_rep = {}
            prot = None
            if h_used == "integrated" and _pre_groove is not None:
                prot = cv2.dilate(np.any(r != _pre_groove, axis=2).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            r = real_gaps(r, img, spec, prot, rep=gap_rep)
            if r_v8 is not None and not lazy and r_v8 is not r:
                r_v8 = r
        except Exception as e:                                 # never lose the render for a joint: as it was
            gap_rep = {"error": f"{type(e).__name__}: {e}"[:200]}
    seam_rep = None
    seams = load_seams(folder, map_name)                       # 19.11: what the judge approved between the fronts
    if seams:
        try:
            same = r_v8 is r
            r, sm = paint_seams(r, img, spec, seams)
            if lazy:
                v8_ops.append(lambda x: paint_seams(x, img, spec, seams)[0])
            elif r_v8 is not None:
                r_v8 = r if same else paint_seams(r_v8, img, spec, seams)[0]
            m = m | sm
            seam_rep = {"regions": len(seams), "share": round(float(sm.mean()), 5)}
        except Exception as e:                                 # never lose the render for a seam: as it was
            seam_rep = {"error": f"{type(e).__name__}: {e}"[:200]}
    if REAL_GAPS and CATALOG_LOOK and style == "slab":          # 19.11: two depths - the frame behind the doors
        try:
            r = recess_depth(r, img, spec, sm if seams and seam_rep and "error" not in seam_rep else None, rep=gap_rep)
            if r_v8 is not None and not lazy:
                r_v8 = r
        except Exception as e:
            gap_rep = dict(gap_rep or {}, error2=f"{type(e).__name__}: {e}"[:200])
        if REAL_LOOK:                                          # 19.11 (מחקר 10): what was drawn - as sharp as the photo
            try:
                import real_look as _K
                r = _K.post(sys.modules[__name__], r, img, spec, rep=look_rep)
                if r_v8 is not None and not lazy:
                    r_v8 = r
            except Exception as e:
                look_rep["error"] = f"{type(e).__name__}: {e}"[:200]
    if RULER_PLINTH_FACE_CAP:                                  # RULER-APP (T-148): never lighter than the face above
        try:
            same = r_v8 is r
            r = _plinth_face_cap_u8(r, img0, spec)[0]
            if lazy:
                v8_ops.append(lambda x: _plinth_face_cap_u8(x, img0, spec)[0])
            elif r_v8 is not None:
                r_v8 = r if same else _plinth_face_cap_u8(r_v8, img0, spec)[0]
        except Exception as e:                                 # never lose the render for it
            look_rep["error_plinth_cap"] = f"{type(e).__name__}: {e}"[:200]
    # RULER PATCH 1 (2026-11-29, "keep wins"): map elements with finish "keep" (profiles, rails, trims) are cut out of
    # the paint area here and put back from the photo at the very end (_ruler_finish), so no step can paint over them.
    keep_full = _ruler_keep_mask(img.shape, spec)
    if keep_full is not None:
        m = m & ~keep_full
    keep_s = None if keep_full is None else _resize(keep_full.astype(np.uint8) * 255, width) > 127   # mostly-kept px
    fronts_s = _resize(_front_mask(img.shape, spec, 0).astype(np.uint8) * 255, width) > 127
    try:
        fo_s = _ruler_fronts_only(img.shape, spec, width)                       # RULER PATCH 3
    except Exception:
        fo_s = None
    ruler_rep = {}
    before = _resize(img, width)
    pb_on = bool(PHOTO_BASE and REAL_LOOK and CATALOG_LOOK and paint and style == "slab" and not hy_rep)
    pb_force = pb_skip = None
    if pb_on:                                                  # 20.11 (מחקר 10, גרסה 3): where the engine's drawing
        try:                                                   # always stays - a virtual / closed door, a repair
            from geom import fill as _fill
            fe = np.zeros(img.shape[:2], bool)
            vq = [f["quad"] for f in spec.get("fronts", []) if f.get("virtual") and f.get("quad") is not None]
            if vq:
                fe |= _fill(img.shape, vq) > 0
            if spec.get("repairs"):
                fe |= rm
            if spec.get("_leaves"):
                fe |= lm_
            if fe.any():
                fe = cv2.dilate(fe.astype(np.uint8), np.ones((5, 5), np.uint8))
                pb_force = _resize(fe * 255, width, cv2.INTER_NEAREST) > 0
            pb_skip = tuple(sorted(str(x) for x in _Rn.outlier_fronts(img0, spec)))
        except Exception as e:
            pb_on = False
            look_rep["error_photo"] = f"{type(e).__name__}: {e}"[:200]
    m_out = _resize(m.astype(np.uint8) * 255, width, cv2.INTER_NEAREST) > 0   # (in fact INTER_AREA: any partial pixel - kept as is)
    k = 2 * margin + 1
    far = ~(cv2.dilate(m_out.astype(np.uint8), np.ones((k, k), np.uint8)) > 0)
    near = ~(cv2.dilate(m_out.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    b_bytes = _encode(before, quality)
    db = _decode(b_bytes)

    _last = {}                                                 # RULER-APP: the final array, before JPEG

    def measure(rr, baked=False):
        comp = np.where(m[:, :, None], rr, img)                # outside the fronts: the original, pixel for pixel
        after = _resize(comp, width)
        redraw = False
        if REAL_LOOK and CATALOG_LOOK and paint:               # 19.11 (מחקר 10): colour of the light, sharpening, grain
            after0, pb = after, None
            if pb_on:                                          # 20.11 (מחקר 10, גרסה 3): the photo itself in the new
                try:                                           # colour, over version 2 without its grain; any error
                    import real_look as _K                     # (or no front it fits) = version 2 as it is
                    import photo_base as _PB
                    eng_ = _K.page(sys.modules[__name__], after0, before, spec, img.shape[1], quality,
                                   P={"grain": False})
                    pb = _PB.page(sys.modules[__name__], eng_, before, spec, img.shape[1], code, quality,
                                  force_eng=pb_force, plan=pb_plan if h_used == "integrated" else None,
                                  mode=PHOTO_BASE_MODE, skip=pb_skip or (), rep=look_rep)
                except Exception as e:
                    pb = None
                    look_rep["error_photo"] = f"{type(e).__name__}: {e}"[:200]
            if pb is not None:
                after = pb
                redraw = True
            else:
                try:
                    import real_look as _K
                    after = _K.page(sys.modules[__name__], after0, before, spec, img.shape[1], quality, rep=look_rep)
                except Exception as e:
                    look_rep["error_page"] = f"{type(e).__name__}: {e}"[:200]
        if wood_T is not None:                                 # מנוע 7: the grain over the finished front (light,
            after = wood_grain(after, wood_T, m_out)           # joints, pull and photo grain stay)
        if bars is not None and (redraw or not baked):         # מנוע 8: the bar over the finished front (the v8
            after = _Rn.draw_bars(after, bars)                 # render has it already - only after PHOTO_BASE)
        after = _ruler_finish(after, before, fronts_s, keep_s, ruler_rep, fo_s)   # RULER PATCHES 1-3
        raw = int((np.abs(before.astype(int) - after.astype(int)).max(2)[near] > 0).sum())
        _last["after"] = after                                  # RULER-APP
        ab = _encode(after, quality)
        a_dec = _decode(ab)
        return raw, ab, a_dec, np.abs(db.astype(int) - a_dec.astype(int)).max(2)[far]

    raw_diff, a_bytes, da, d = measure(r, baked=engine != "magazine")
    if engine == "magazine":
        # 13.11: המרקם של "מגזין" עדין, וקידוד JPEG ליד שולי החזיתות יכול לעבור את סף הבדיקה – אז v8 (ולא כשל)
        chk = (_read(os.path.join(HERE, "web_options.json")) or {}).get("check", {})
        if raw_diff or (d.size and (float(d.mean()) > chk.get("max_mean_diff", 0.1) or
                                    float((d > 3).mean()) > chk.get("max_share_over_3", 0.001))):
            mag_rep = dict(mag_rep or {}, engine="v8", why="jpeg check near the fronts")
            engine = "v8"
            for op in v8_ops:
                r_v8 = op(r_v8)
            raw_diff, a_bytes, da, d = measure(r_v8, baked=True)
    knob_jpg = None                                            # מנוע 26: הכפתור – על ההדמיה הגמורה, בלי רינדור נוסף
    if KNOB_SHAKER and style in ("shaker", "shaker_narrow") and h_req != "bar" and not warn and max(img.shape[:2]) >= 900:
        try:
            import knob26
            sc = da.shape[1] / float(img.shape[1])
            if abs(da.shape[0] / float(img.shape[0]) - sc) < 0.02 * sc:
                kimg, kn = knob26.draw(da, finish="black", items=knob26.positions_for(img, mp, style), scale=sc)
                if kn:
                    knob_jpg = _encode(kimg, quality)
        except Exception:
            knob_jpg = None
    return {"code": wood_code or code, "style": style, "jpg": a_bytes, "before_jpg": b_bytes, "wood": wood_rep,
            "knob_jpg": knob_jpg,
            "shape": list(da.shape), "before_shape": list(db.shape),
            "raw_diff_outside": raw_diff, "mean_diff": float(d.mean()) if d.size else 0.0,
            "share_over_3": float((d > 3).mean()) if d.size else 0.0, "outside_share": float(far.mean()),
            "changed_share": float((np.abs(db.astype(int) - da.astype(int)).max(2) > 3).mean()),
            "seconds": round(time.time() - t0, 2), "warning": warn, "engine": engine, "magazine": mag_rep,
            "handles": h_used, "handles_why": h_why, "handles_missing": h_miss or None, "leaf_fill": leaf_rep or None, "seams": seam_rep, "hybrid": hy_rep,
            "gaps": gap_rep or None, "look": look_rep or None, "ruler": ruler_rep or None,
            # RULER-APP: the final image before JPEG and the area it may change (page size), for assert_no_bleed
            "after_raw": _last.get("after"), "paint_mask": m_out}


def write_swatches(dest, colors, size=240, mm=300.0):
    """מנוע 7 (20.11, בקשת האתר): swatch_<code>.jpg for every wood shade of the page - a square cut (mm x mm) of the
    board as the render uses it (render._wood_rel x the shade).  Written once; any error = no swatch file."""
    import cv2
    for c in colors:
        if not _is_wood(c):
            continue
        p = os.path.join(dest, f"swatch_{c}.jpg")
        if os.path.exists(p):
            continue
        try:
            import render as _Rw
            rel = _Rw._wood_rel(c)
            n = int(mm * _Rw.WOOD_PPMM)
            y0 = (rel.shape[0] - n) // 3
            cut = rel[y0:y0 + n, :n] * _Rw.hex_lin(_Rw.WOODS[c]["hex"])[None, None, :]
            img = cv2.resize(_Rw.to_srgb(cut), (size, size), interpolation=cv2.INTER_AREA).clip(0, 255).astype(np.uint8)
            _write_file(p, _encode(img, 90))
        except Exception:
            pass


def _is_wood(code):
    """מנוע 7: OAK / WAL (render.WOODS) as a shade of the page (the look: WOOD_LIGHT)."""
    import render as _Rw
    return str(code).upper() in getattr(_Rw, "WOODS", {})


def _styles_for(code, styles):
    """מנוע 7: wood = slab only (החלטות 1) unless WOOD_SHAKER."""
    if _is_wood(code) and not WOOD_SHAKER:
        return [s for s in styles if s == "slab"] or ["slab"]
    return list(styles)


def wood_grain(after, T, m_out):
    """מנוע 7 (20.11): the wood's relative layer T (work size, ~1, 1 outside the fronts) over the finished render
    `after` (page size) - linear light x T, inside the front mask only."""
    import cv2
    h, w = after.shape[:2]
    Tr = cv2.resize(T, (w, h), interpolation=cv2.INTER_AREA) if T.shape[:2] != (h, w) else T
    if m_out is not None and m_out.shape == (h, w):
        Tr = np.where(m_out[:, :, None], Tr, 1.0)
    return np.where(np.abs(Tr - 1.0).max(2, keepdims=True) > 1e-4, _srgb(_lin(after) * Tr), after)


# ---------------------------------------------------------------------------------------------------------------------
# RULER PATCHES (2026-11-29). Our copy, owner's free hand on copies; original kept as export_web.py.orig, every change
# listed in Ruler/vendor_patches/yuval_08/CHANGES.md. Numbers here are the kitchen pack's defaults for now.
RULER_EDGE = {"band_px": 2, "close_px": 7, "drop": 25}     # outer-edge band (1280-px image), joint closing, luma drop
RULER_EDGE_IN_EXTRA = 1   # RULER-APP (D-115): the dark-edge fill reaches 1 px deeper inside the front than band_px
RULER_KEEP_SKIP_KINDS =("handle",)   # handles follow the handle choice (keep old / integrated), not "keep wins"


def _ruler_keep_mask(shape, spec):
    """PATCH 1: pixels of map elements with finish "keep" (full resolution), or None when the map has none.
    Kinds in RULER_KEEP_SKIP_KINDS are left to the engine's own handling (l1234 / l1111: old knobs marked keep would
    come back with old-colour patches while the integrated handle style removes them)."""
    try:
        import render as _R
        polys = [e["poly"] for e in _R._extras(spec)
                 if e.get("finish") == "keep" and e.get("kind") not in RULER_KEEP_SKIP_KINDS]
        if not polys:
            return None
        km = _R._poly_full(polys, shape) > 0
        return km if km.any() else None
    except Exception:
        return None


RULER_SHADE = {"on": True, "line": 0.65, "band_px": 2, "win": 21}


def _ruler_fronts_only(shape, spec, width):
    """Fronts only (no strips / plinths / seams) on the 1280-px page: {"fo": mask, "edge": every front's outline
    1 px wide, "band": the outline widened to +-band_px}. From the map's own quads, so a joint between two touching
    fronts is an edge here although it lies inside the fronts' union."""
    import cv2
    from geom import fill as _fill
    q = [np.asarray(f["quad"], float) for f in spec.get("fronts", [])
         if f.get("type", "front") == "front" and f.get("quad") is not None]
    m = _fill(shape, q) > 0 if q else np.zeros(shape[:2], bool)
    fo = _resize(m.astype(np.uint8) * 255, width) > 127
    sc = width / float(shape[1]) if shape[1] > width else 1.0
    edge = np.zeros(fo.shape, np.uint8)
    band = np.zeros(fo.shape, np.uint8)
    b = 2 * RULER_SHADE["band_px"] + 1
    for qq in q:
        pts = np.round(qq * sc * 8).astype(np.int32).reshape(-1, 1, 2)          # sub-pixel (shift 3)
        cv2.polylines(edge, [pts], True, 255, 1, cv2.LINE_AA, 3)                # anti-aliased: smooth, no steps
        cv2.polylines(band, [pts], True, 1, b, cv2.LINE_8, 3)
    return {"fo": fo, "edge": edge.astype(np.float32) / 255.0, "band": band > 0}


def _ruler_shade_lines(out, paint_s, fo, rep, before=None):
    """PATCH 3 v2 (owner's rule, 2026-11-29): a line on the painted surface is a DARKER SHADE of the colour around it,
    never black, and it runs where the map says the edge is. Where a front's edge has paint on BOTH sides (a joint
    between two fronts, or a front against a painted frame / filler / cladding - rule 4c), the band of +-band_px
    around the map's edge is repainted in the local paint colour, and a clean 1-px line = local colour x line is drawn
    on the edge. This replaces the jagged near-black joints PHOTO_BASE draws. Outer edges (paint on one side only)
    are left to PATCH 2.
    RULER-APP (T-133): the local paint colour counts only pixels the render really painted (out != before). An
    occluder kept as photo (a chair in front of a cabinet) or unpainted photo inside the paint union never feeds it;
    before, a light chair under the 21x21 window turned the band over the chair rail light (115 against 92)."""
    import cv2
    S = RULER_SHADE
    p8 = paint_s.astype(np.uint8)
    b = 2 * S["band_px"] + 1
    both = cv2.erode(p8, np.ones((b + 2, b + 2), np.uint8)) > 0                    # paint on both sides of the band
    J = fo["band"] & both
    inner = (cv2.erode(p8, np.ones((5, 5), np.uint8)) > 0) & ~fo["band"]
    if before is not None and before.shape == out.shape:
        inner &= np.any(out != before, axis=2)                                    # RULER-APP (T-133): painted only
    w = cv2.blur(inner.astype(np.float32), (S["win"], S["win"]))
    col = cv2.blur(np.where(inner[..., None], out, 0).astype(np.float32), (S["win"], S["win"])) / np.maximum(w, 1e-3)[..., None]
    J &= w > 0.05
    lum = lambda x: 0.114 * x[..., 0] + 0.587 * x[..., 1] + 0.299 * x[..., 2]
    res = out.astype(np.float32)
    ink = J & (lum(res) < 0.92 * lum(col))                # only the old dark joint ink goes; the grain stays
    res[ink] = col[ink]
    a = np.where(J, fo["edge"], 0.0)[..., None]           # anti-aliased coverage of the new line
    res = res * (1 - a) + (col * S["line"]) * a
    rep["shade_ink_px"], rep["shade_line_px"] = int(ink.sum()), int((a[..., 0] > 0.5).sum())
    return np.clip(res, 0, 255).astype(np.uint8)


def _ruler_finish(after, before, fronts_s, keep_s, rep, fo_s=None):
    """Runs on the finished 1280-px image, after every look step.
    PATCH 2 ("joint lines only on joints"): on the OUTER edge of the fronts (front next to worktop, wall, plinth,
    shelf - not a joint between two fronts) nothing may be drawn darker than the photo: outside the front such a pixel
    is the photo's, inside it is filled from the paint next to it. Joints between fronts keep their lines.
    PATCH 1 ("keep wins"): kept elements are the photo's pixels, whatever any step drew there."""
    import cv2
    out = after.copy()
    try:
        c = RULER_EDGE["close_px"]
        f8 = fronts_s.astype(np.uint8)
        closed = cv2.morphologyEx(f8, cv2.MORPH_CLOSE, np.ones((c, c), np.uint8)) > 0     # joints filled in
        b = 2 * RULER_EDGE["band_px"] + 1
        k = np.ones((b, b), np.uint8)
        outer = (cv2.dilate(closed.astype(np.uint8), k) > 0) & ~(cv2.erode(closed.astype(np.uint8), k) > 0)
        la = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY).astype(int)
        lb = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY).astype(int)
        drop = RULER_EDGE["drop"]
        inner = cv2.erode(f8, np.ones((7, 7), np.uint8)) > 0
        if before.shape == out.shape:                  # RULER-APP (T-133 Patch 2): painted pixels only, as in patch 3:
            inner &= np.any(out != before, axis=2)     # an occluder's photo must not lift ref / col (075445 r4d rim)
        wsum = cv2.blur(inner.astype(np.float32), (15, 15))                            # paint luma nearby
        ref = cv2.blur(np.where(inner, la, 0).astype(np.float32), (15, 15)) / np.maximum(wsum, 1e-3)
        # RULER-APP (D-115): the fill is the local paint colour (mean of the front's own inner paint), not an inpaint
        # from all around - TELEA pulled the wall / old front colour in and left a light old-colour rim inside the
        # front. The ring 1 px outside the front gets the paint too (owner: one pixel out rather than one in);
        # only what lies further out goes back to the photo.
        col = cv2.blur(np.where(inner[..., None], out, 0).astype(np.float32), (15, 15)) / np.maximum(wsum, 1e-3)[..., None]
        ring1 = (cv2.dilate(f8, np.ones((3, 3), np.uint8)) > 0) & ~fronts_s
        dark_out = outer & ~fronts_s & (la < lb - drop)
        out_paint = dark_out & ring1 & (wsum > 0.05)
        out_side = dark_out & ~out_paint
        out[out_side] = before[out_side]
        bi = 2 * (RULER_EDGE["band_px"] + RULER_EDGE_IN_EXTRA) + 1                    # D-115: 3 px inside, not 2:
        rim_in = closed & ~(cv2.erode(closed.astype(np.uint8), np.ones((bi, bi), np.uint8)) > 0)   # slanted edges
        in_side = rim_in & fronts_s & (wsum > 0.05) & (la < ref - drop)               # left a dark 3rd-px stair
        fill = in_side | out_paint
        if fill.any():
            out[fill] = np.clip(np.round(col[fill]), 0, 255).astype(np.uint8)
        rep["edge_fixed_px"] = int(out_side.sum() + fill.sum())
    except Exception as e:
        rep["edge_error"] = f"{type(e).__name__}: {e}"[:200]
        out = after.copy()
    if RULER_SHADE["on"] and fo_s is not None:
        try:
            out = _ruler_shade_lines(out, fronts_s, fo_s, rep, before)              # RULER-APP (T-133)
        except Exception as e:
            rep["shade_error"] = f"{type(e).__name__}: {e}"[:200]
    if keep_s is not None:
        out[keep_s] = before[keep_s]
        rep["keep_px"] = int(keep_s.sum())
    return out
