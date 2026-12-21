# -*- coding: utf-8 -*-
r"""מנוע 1 (13.11.2026) – "חזית מגזין" במנוע החי.  קוד של מנוע 2 (bench-מנוע-2), מאוחד:
  * הצינור המהיר (magazine_fast.py + magazine.py של השיחה הראשונה) – גרסה ג׳ (אור מלא), מט בלבד;
  * ידיות: "ללא ידית" (ברירת המחדל של המנוע מ־13.11) – הידיות הישנות יורדות כבר ב־v8, והמגזין לוקח
    את המסכה ממנו (מה ש־v8 השאיר כידית נשאר; מה שהוא הוריד – יורד).  מגרעת / H18 של השיחה השנייה
    (tiles.py) נשארים ב־bench עד שהידיות ברמה (החלטת יובל 13.11).
v8 נשאר הבסיס: הוא מרנדר קודם (המסכה, גוון היעד באור החדר, שער האיכות), ו"מגזין" מחליף אותו רק כשכל
הבדיקות עוברות; אחרת – הלקוח מקבל v8.  כיבוי: magazine.json  {"enabled": false}.
"""
import json
import os
import threading
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import _assets  # noqa: E402  RULER-APP: assets outside git (RENDER_ASSETS_DIR)
MAT_DIR = os.path.join(_assets.root(), "materials")
CFG_FILE = os.path.join(HERE, "magazine.json")
DEFAULTS = {"enabled": True, "styles": ["slab"], "max_outside_px": 0, "max_neigh_dL": 1.5,
            "max_dE_v8": 1.0, "leak_median": 1.1, "leak_max": 1.8, "max_off_v8_share": 0.005}

_lock = threading.Lock()
_PREP = {}            # (photo, map, mtimes) -> (MagazineFast, {code: leak})
_TILES = {}           # (code, style) -> tile BGR


FORCE = {}            # 15.11 (מהירות 1, א1): set by export_web (catalogue look: no v8_light / group_even here)


def config():
    c = dict(DEFAULTS)
    try:
        with open(CFG_FILE, encoding="utf-8") as fh:
            c.update(json.load(fh) or {})
    except (OSError, ValueError):
        pass
    c.update(FORCE)
    return c


def _tile(code, style):
    k = (code, style)
    if k not in _TILES:
        p = os.path.join(MAT_DIR, code, style + ".png")
        # 14.11: cv2.imread returns None on a Windows path with Hebrew letters - read the bytes and decode
        t = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR) if os.path.exists(p) else None
        _TILES[k] = t
    return _TILES[k]


def _frames(m):
    """מסגרות מסורתיות (פס frame במפה) – מגזין מעלים את הפאנלים, ולכן v8 (כלל מנוע 2)."""
    return any(s.get("type") == "strip" and s.get("kind") == "frame" for s in (m.get("surfaces") or []))


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


def _stats(mag, img, lab_fast, de76):
    """כמו magazine.stats, על פיקסלי הפנים (ipos) – בגרסה המהירה מסכות "inner" כבר לא נשמרות."""
    flat = img.reshape(-1, 3)
    med, pix = {}, {}
    for f in mag.fronts:
        ii = mag.idx[f["ipos"]]
        if ii.size < 10:
            continue
        lab = lab_fast(flat[ii][None])[0]
        med[f["id"]] = np.median(lab, axis=0)
        pix.setdefault(f["group"], []).append(lab)
    nb = [(i, j) for i, j in mag.nb if i in med and j in med]
    dl = [abs(med[i][0] - med[j][0]) for i, j in nb]
    grp = {g: np.median(np.concatenate(v), axis=0) for g, v in pix.items()}
    return dict(neigh_dL_max=round(float(max(dl)), 2) if dl else 0.0, group_median_lab=grp)


def _leak(mag, out, flat_img):
    """דליפת מרקם ישן (מנוע 2): אנרגיית DoG 1.5–6 px בתוך החזיתות מול הגרסה השטוחה; 1.0 = אין דליפה."""
    def e(im):
        L = cv2.cvtColor(im, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32) * (100.0 / 255)
        s = mag.scale
        dog = (cv2.GaussianBlur(L, (0, 0), 1.5 * s) - cv2.GaussianBlur(L, (0, 0), 6 * s)).ravel()
        return np.array([float(dog[mag.idx[f["ipos"]]].std()) for f in mag.fronts if f["ipos"].size > 50])
    a, b = e(out), e(flat_img)
    r = a / np.maximum(b, 1e-6)
    return dict(leak_median=round(float(np.median(r)), 3), leak_max=round(float(r.max()), 3)) if r.size else \
        dict(leak_median=1.0, leak_max=1.0)


def _v8_light(out, v8, mask, sigma_frac=0.02, lo=0.8, hi=1.25):
    """The low-frequency light of v8 inside the mask, the fine detail (texture, joints, finish) of "magazine":
    out x blur(Y v8) / blur(Y out), blurred only over the mask (normalized), the ratio kept within [lo, hi]."""
    m = (mask > 0).astype(np.float32)
    if not m.any():
        return out, None
    w = np.array([0.114, 0.587, 0.299], np.float32)
    yo = out.astype(np.float32) @ w
    yv = v8.astype(np.float32) @ w
    sg = max(3.0, sigma_frac * max(out.shape[:2]))
    den = cv2.GaussianBlur(m, (0, 0), sg)
    bo = cv2.GaussianBlur(yo * m, (0, 0), sg) / np.maximum(den, 1e-6)
    bv = cv2.GaussianBlur(yv * m, (0, 0), sg) / np.maximum(den, 1e-6)
    ratio = np.clip(bv / np.maximum(bo, 1.0), lo, hi)
    ratio = np.where(m > 0, ratio, 1.0).astype(np.float32)
    res = np.clip(out.astype(np.float32) * ratio[..., None] + 0.5, 0, 255).astype(np.uint8)
    res = np.where((m > 0)[..., None], res, out)
    sel = ratio[m > 0]
    return res, {"sigma_px": round(sg, 1), "ratio_p5": round(float(np.percentile(sel, 5)), 3),
                 "ratio_p95": round(float(np.percentile(sel, 95)), 3)}


def _srgb_lin(x):
    x = x.astype(np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _lin_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055) * 255.0


def _group_even(out, mag, tol, tolL, side=None, flatten=1.0):
    """14.11: the final colour of every front within tol (dE76) of its group's median; a front out of range gets
    one gain per channel (in linear light) - the group's hue and a lightness clamped to tolL.  As render._group_even
    for v8.  Returns (image, {id: dE before})."""
    side = side or {}
    meas = []
    hk = (mag.handles > 0) | (mag.keep_handles > 0)
    for f in mag.fronts:
        m = (f["mask"] > 0) & ~hk
        m = cv2.erode(m.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
        if m.sum() < 400:
            continue
        c = np.median(_srgb_lin(out[m]), 0).astype(np.float32)
        lab = cv2.cvtColor((_lin_srgb(c[None, None, :]) / 255.0).astype(np.float32), cv2.COLOR_BGR2LAB)[0, 0]
        meas.append((f, c, lab.astype(float)))
    moved = {}
    res = None
    yw = np.array([0.0722, 0.7152, 0.2126], np.float32)
    for g in sorted({str(f.get("group", "B")) for f, _, _ in meas}):
        grp = [t for t in meas if str(t[0].get("group", "B")) == g]
        if len(grp) < 2:
            continue
        ref = np.median(np.array([t[2] for t in grp]), 0)
        ref_c = np.median(np.array([t[1] for t in grp]), 0)
        ref_chr = ref_c / max(float(ref_c @ yw), 1e-6)
        for f, c, lab in grp:
            dE = float(np.linalg.norm(lab - ref))
            if dE <= tol or dE > 6.0:                                    # > 6: a real other place (deep shadow), not a drift
                continue
            Lt = lab[0] if side.get(f["id"]) else float(np.clip(lab[0], ref[0] - tolL, ref[0] + tolL))
            fy = (Lt + 16.0) / 116.0
            Yt = fy ** 3 if fy > 0.20689655 else (fy - 16.0 / 116.0) / 7.787
            gain = np.clip(ref_chr * Yt / np.maximum(c, 1e-6), 0.6, 1.6).astype(np.float32)
            if res is None:
                res = out.copy()
            w = ((f["mask"] > 0) & ~hk).astype(np.float32)               # only inside the front (the outside check)
            ys, xs = np.nonzero(w > 0)
            y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            reg = _srgb_lin(res[y0:y1, x0:x1])
            ww = w[y0:y1, x0:x1][..., None]
            new = _lin_srgb(reg * (1 + (gain[None, None, :] - 1) * ww))
            res[y0:y1, x0:x1] = np.where(ww > 0, np.clip(new + 0.5, 0, 255), res[y0:y1, x0:x1]).astype(np.uint8)
            moved[f["id"]] = round(dE, 2)
    if flatten < 1.0:                                    # 14.11: as render.flatten_light (v8)
        res = res if res is not None else out.copy()
        H, W = res.shape[:2]
        wg = {}
        for f in mag.fronts:
            if side.get(f["id"]):
                continue
            m = wg.setdefault(str(f.get("group", "B")), np.zeros((H, W), np.float32))
            m[(f["mask"] > 0) & ~hk] = 1.0
        import render as _Rr                    # noqa: E402
        lin = _srgb_lin(res)
        _Rr.flatten_light(lin, wg, flatten, 0.02 * W)
        any_w = np.zeros((H, W), bool)
        for m in wg.values():
            any_w |= m > 0
        res = np.where(any_w[..., None], np.clip(_lin_srgb(lin) + 0.5, 0, 255), res).astype(np.uint8)
    return (res if res is not None else out), moved


def apply(img, map_path, v8, code, style, photo_key=None, handles=None):
    """v8 = ההדמיה של היום לאותו גוון וסגנון.  מחזיר (תמונה, דוח): התמונה של "מגזין" אם כל הבדיקות עברו,
    אחרת None (והדוח אומר למה)."""
    t0 = time.time()
    cfg = config()
    rep = {"engine": "v8"}
    if not cfg.get("enabled", True):
        rep["why"] = "disabled"
        return None, rep
    if style not in cfg.get("styles", []):
        rep["why"] = "style " + str(style)
        return None, rep
    tile = _tile(code, style)
    if tile is None:
        rep["why"] = "no material " + str(code)
        return None, rep
    with open(map_path, encoding="utf-8") as fh:
        m = json.load(fh)
    try:                                       # 14.11 (מנוע 3 §5): "merge" - pairs of fronts as one (as geom.load)
        from geom import apply_merge as _am    # noqa: E402
        _am(m)
    except ImportError:
        pass
    try:                                       # 14.11: T → B, appliance → door (as geom.load)
        from geom import engine_labels as _el  # noqa: E402
        for f in m.get("fronts", []) or []:
            _el(f)
    except ImportError:
        pass
    # 13.11 (משוב שמעיה 3, יובל אישר): חזית בגוון/חומר שונה בבירור נשארת מקורית – כמו ב־v8.  המגזין לא צובע אותה
    # (היא הופכת ל"strip" עם finish=keep, שהמגזין משאיר מהצילום, ו־v8 כבר השאיר אותה מקורית).
    try:
        import render as _R                    # noqa: E402
        from geom import load as _load         # noqa: E402
        keep = set(_R.outlier_fronts(img, _load(map_path)))
    except Exception:                          # בלי זיהוי – לא מסתכנים: v8
        rep["why"] = "keep check failed"
        return None, rep
    try:                                       # 14.11: the same outer-edge snap as v8 (render.render)
        from geom import snap_edges as _snap, refine_seams as _seams   # noqa: E402
        if getattr(_R, "SEAM_REFINE", False):
            m = _seams(m, img)
        if getattr(_R, "EDGE_SNAP", 0) > 0:
            m = _snap(m, img, _R.EDGE_SNAP)
    except Exception:
        pass
    if keep:
        rep["keep_original"] = sorted(keep)
        m = dict(m)
        m["fronts"] = [dict(f, type="strip", finish="keep", keep_original=True) if f.get("id") in keep else f
                       for f in m.get("fronts", [])]
    if _frames(m):
        rep["why"] = "frames"
        return None, rep
    import magazine as M                      # noqa: E402  (מנוע 2)
    import magazine_fast as MF                # noqa: E402
    from colorx import PAINTS, de76           # noqa: E402
    # 14.11 (מטבח שמעיה): בלי ידיות ("none", ברירת המחדל) ב־v8 אין ידיות – המגזין לא מחפש ידיות ב־v8.  החיפוש
    # מצא "ידית" מדומה בפס בין שתי מגירות בגוון הראשון שהוכן, והמטמון העביר אותה לכל שאר הגוונים (פס בהיר במגירה).
    hmode = handles or (m.get("config") or {}).get("handles") or getattr(_R, "DEFAULT_HANDLES", "none")
    hsrc = "off" if hmode in ("none", "integrated") else v8   # 14.11: integrated = none + grooves drawn later
    key = (photo_key or "", map_path, _mtime(map_path), img.shape, tuple(sorted(keep)), hmode,
           bool(getattr(_R, "SEAM_REFINE", False)))
    with _lock:
        hit = _PREP.get(key)
        if hit is None:
            if len(_PREP) > 2:
                _PREP.clear()
            hit = (MF.MagazineFast(img, m, hsrc), {})
            _PREP[key] = hit
    mag, leaks = hit
    rep["prep_s"] = round(mag.prep_seconds, 2)
    targets = MF.group_targets_from_v8_fast(mag, v8)
    finish = PAINTS[code][1] if code in PAINTS else "acryl"
    # האור המלא (שדה האור, פוגות, AO) מכהה/מבהיר את הקבוצה כולה מעט – עד ~1.5 L* בעליונים.  הגוון חייב להישאר
    # של v8 (ΔE ≤ 1), ולכן היעד מוזז ב־L* לכל קבוצה: פעם אחת לתמונה (נשמר), ובדיקה בכל גוון.
    off = leaks.setdefault("_L_offset", {})
    st8 = _stats(mag, v8, MF.lab_fast, de76)
    for it in range(3):
        tg = {g: [v[0] + off.get(g, 0.0), v[1], v[2]] for g, v in targets.items()}
        out, info = mag.render_fast(tile, tg, finish)
        st = _stats(mag, out, MF.lab_fast, de76)
        gap = {g: float(st8["group_median_lab"][g][0] - st["group_median_lab"][g][0])
               for g in st["group_median_lab"] if g in st8["group_median_lab"]}
        if all(abs(v) <= 0.3 for v in gap.values()):
            break
        for g, v in gap.items():
            off[g] = off.get(g, 0.0) + v
    rep["L_offset"] = {g: round(v, 2) for g, v in off.items()}
    # 14.11 (יובל: "שכולן יהיו באותו צבע"): המרקם והגימור של "מגזין", אבל האור הרך והאחיד של v8.  "מגזין" לוקח
    # מהצילום גם את ההשתקפויות של החזיתות הישנות המבריקות (פסים ונקודות אור) – אז האור בתדר הנמוך מגיע מ־v8.
    if cfg.get("v8_light", True):
        out, rep["v8_light"] = _v8_light(out, v8, mag.mask, float(cfg.get("v8_light_sigma", 0.02)))
    # 14.11 (מטבח שמעיה): כל חזית בטווח dE מהחציון של הקבוצה שלה – כמו v8 (render._group_even)
    if cfg.get("group_even", 0.5) > 0:
        out, ev = _group_even(out, mag, float(cfg.get("group_even", 0.5)), float(cfg.get("group_even_L", 0.3)),
                              {f.get("id"): f.get("facing") == "side" for f in m.get("fronts", [])},
                              float(cfg.get("light_flatten", 0.25)))
        out, ev2 = _group_even(out, mag, float(cfg.get("group_even", 0.5)), float(cfg.get("group_even_L", 0.3)),
                               {f.get("id"): f.get("facing") == "side" for f in m.get("fronts", [])})
        for k_, v_ in ev2.items():                       # a 2nd pass after the flattening
            ev.setdefault(k_, v_)
        if ev:
            rep["group_even"] = ev
    # מה ש־v8 שינה ומחוץ למסכה של "מגזין" (למשל ידית ישנה שבולטת מקצה הדלת – מטבח-H) – נשאר כמו ב־v8
    # (צבע: לפי היחס המקומי בין "מגזין" ל־v8 סביב – כדי שלא יישאר ריבוע בגוון אחר)
    gap = np.any(v8 != img, axis=2) & (mag.mask == 0)
    if gap.any():
        mk = (mag.mask > 0).astype(np.float32)
        ratio = out.astype(np.float32) / np.maximum(v8.astype(np.float32), 1.0)
        sg = max(4.0, 6.0 * mag.scale)
        num = cv2.GaussianBlur(ratio * mk[..., None], (0, 0), sg)
        den = cv2.GaussianBlur(mk, (0, 0), sg)[..., None]
        rr = np.where(den > 0.02, num / np.maximum(den, 1e-6), 1.0)
        fill = np.clip(v8.astype(np.float32) * rr + 0.5, 0, 255).astype(np.uint8)
        out = np.where(gap[..., None], fill, out)
    # ---- the checks (כשל ← v8)
    changed = np.any(out != img, axis=2)
    v8_changed = np.any(v8 != img, axis=2)
    outside = int((changed & (mag.mask == 0) & ~v8_changed).sum())          # רק החזיתות משתנות
    v8_area = cv2.dilate(v8_changed.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    off_v8 = float((changed & ~v8_area).sum()) / max(1, int(changed.sum()))  # המסכה של v8
    dE = {g: round(float(de76(st["group_median_lab"][g], st8["group_median_lab"][g])), 2)
          for g in st["group_median_lab"] if g in st8["group_median_lab"]}
    if "_leak" not in leaks:                      # שדה האור לא תלוי בגוון – בדיקה אחת לתמונה
        flat, _ = mag.render_fast(tile, tg, finish, version="a")
        leaks["_leak"] = _leak(mag, out, flat)
    lk = leaks["_leak"]
    rep.update(outside_px=outside, off_v8_share=round(off_v8, 4), neigh_dL_max=st["neigh_dL_max"],
               dE_v8=dE, leak=lk, render_s=info["seconds"])
    why = []
    if outside > cfg["max_outside_px"]:
        why.append("outside %d px" % outside)
    if off_v8 > cfg["max_off_v8_share"]:
        why.append("outside v8 mask %.3f" % off_v8)
    if st["neigh_dL_max"] > cfg["max_neigh_dL"]:
        why.append("neighbours dL %.2f" % st["neigh_dL_max"])
    if dE and max(dE.values()) > cfg["max_dE_v8"]:
        why.append("dE v8 %.2f" % max(dE.values()))
    if lk["leak_median"] > cfg["leak_median"] or lk["leak_max"] > cfg["leak_max"]:
        why.append("texture leak %s" % lk)
    rep["seconds"] = round(time.time() - t0, 2)
    if why:
        rep["why"] = "; ".join(why)
        return None, rep
    rep["engine"] = "magazine"
    return out, rep
