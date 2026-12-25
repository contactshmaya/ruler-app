# -*- coding: utf-8 -*-
"""19.11 (מחקר 10, גרסה 2 - יובל אישר לבנות מאחורי מתג כבוי): the REAL_LOOK of the new fronts.
The new front = the catalogue colour x the LIGHT OF THE PHOTO (one smooth field for a whole run of fronts, not a level
per door), at the room's own level, with the door's lip drawn by the viewing angle, the photo's own sharpness on
what was drawn, the smooth colour of the light, a light sharpening and the photo's grain (measured after the JPEG).
Built from kitchen\\bench-מחקר-10\\קוד\\r10_v2.py (the reference) - the same formulas and numbers; here they are called
from export_web (catalog_look -> look, real_gaps -> lips, after recess_depth -> post, in measure() -> page).
numpy + cv2 only.  Every entry point is wrapped by export_web: any error = today's look.  Switch: REAL_LOOK (off)."""
import zlib
import hashlib
import numpy as np
import cv2

WY = np.array([0.0722, 0.7152, 0.2126], np.float32)          # BGR -> Y (linear light)

R10 = dict(
    # 1. אור מהצילום (שדה חלק ורציף לכל רצף חזיתות)
    light=True,
    field_px=640,        # השדה מחושב על צילום מוקטן (צלע ארוכה) – מהיר, והשדה חלק ממילא
    sig_lo=0.036,        # סיגמה של האור, כחלק מהצלע הארוכה (1280 -> 46 px)
    win_lo=12, win_hi=95,  # חיתוך אחוזונים בתוך כל חזית (ידיות, חריצים, נצנוצים יוצאים)
    gamma0=0.60,         # כמה מהאור של הצילום נשאר (לפני נירמול הטווח)
    range_lo=0.25, range_hi=0.60,   # טווח האור בתוך רצף אחרי הנירמול (עצירות, P5..P95)
    dark_y=0.08, dark_sig=1.6,      # חזית ישנה כהה (חציון Y ליניארי מתחת ל-dark_y): האור שלה הוא בעיקר השתקפות -> שדה חלק יותר
    gamma_max=1.0,       # לא מגבירים אור מעבר למה שבצילום
    beta_grp=0.20,       # כמה מההבדל בין רצפים (עליונים / תחתונים / גבוהים) נשאר
    grp_cap=0.20,        # ...ולא יותר מזה (log טבעי; 0.2 = 0.29 עצירה)
    ref_pct=70,          # האחוזון של האור שמקבל את הרמה המלאה
    lo=0.50, hi=1.12,    # גבולות האור
    # 2. רמה (בלי "זוהר"): הגוון מהקטלוג x L
    level=True,
    level_soft=0.86,     # הרמה של היום (SOFT_LEVEL)
    level_alpha=0.50,    # כמה מהדרך אל הרמה של האור האמיתי בחדר (0 = כמו היום, 1 = כמו בצילום)
    level_min=0.64, level_max=0.90,
    refl_lo=0.10, refl_hi=0.50,   # אמינות ההחזר של החזית הישנה (config.reflectance)
    # 3. גרעין כמו בצילום
    grain=True,
    grain_match=0.65,    # הרעש על החזית = זה מהרעש של הצילום (נמדד בגודל הדף, אחרי קידוד ה-JPEG)
    grain_corr=0.55,     # סיגמת המתאם של הרעש (px של הדף)
    grain_chroma=0.0,
    grain_max=3.2,       # ערכי sRGB (סטיית תקן של הגרעין שנוסף)
    # 4. חדות כמו בצילום (PSF) על מה שצויר
    psf=True,
    psf_max=1.6,
    # 5. מרווח + עומק (על real_gaps / recess_depth של מנוע 3)
    gaps=dict(slot=0.10, lit=0.22, lit_under=-0.12, lit_side=-0.14, core=0.7),
    sin_base=0.32, sin_wall=0.22,   # זווית מבט טיפוסית כשאין קו אופק אמין: תחתונים מלמעלה, עליונים מלמטה
    # --- גרסה 2 (19.11 ערב, אחרי המשוב של יובל: "דהוי, ברזולוציה לא טובה, לא חי") – כבוי כברירת מחדל
    chroma=True,         # 6. אור צבעוני: גם שינויי הגוון של האור עוברים מהצילום (לא רק הבהירות)
    chroma_sig=0.022,    # סיגמה כחלק מהצלע הארוכה של הדף (1280 -> 28 px)
    chroma_gamma=0.80,   # כמה משינוי הגוון נשאר
    chroma_cap=0.045,    # ...ולא יותר מזה לכל ערוץ (log טבעי; ~4.5%)
    chroma_out=0.06,     # חזית שהצבע הישן שלה שונה מהרצף (דו-גוני): רק השינוי בתוך החזית עצמה
    usm=0.45,            # 7. חידוד כמו של מצלמת טלפון על החזיתות, בגודל הדף (0 = כבוי)
    usm_sigma=1.0,
    psf_k=0.7,           # מכפיל לטשטוש של שלב 3 (1 = כמו בגרסה 1)
)


def _lin(x):
    x = x.astype(np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _srgb(x):
    x = np.clip(x, 0, 1)
    return (np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055) * 255 + 0.5).clip(0, 255).astype(np.uint8)


def _mblur(a, m, s):
    """טשטוש גאוסי בתוך מסכה (קונבולוציה מנורמלת): מה שמחוץ למסכה לא נכנס."""
    k = (0, 0)
    return cv2.GaussianBlur(a * m, k, s) / np.maximum(cv2.GaussianBlur(m, k, s), 1e-4)


def front_layers(img_shape, spec, keep, front_mask):
    """(lbl, grp, quads): תווית לכל חזית, רצף (U / B / T / צד) לכל חזית."""
    H, W = img_shape[:2]
    lbl = np.zeros((H, W), np.int32)
    grp = np.zeros((H, W), np.int32)
    names, quads = {}, []
    for i, f in enumerate(spec["fronts"]):
        if f.get("type", "front") != "front" or f.get("id") in keep or f.get("quad") is None:
            continue
        s1 = dict(spec)
        s1["fronts"] = [f]
        mf = front_mask(img_shape, s1, 0)
        g = str(f.get("_group_label") or f.get("group") or "?")[:1].upper()
        if f.get("facing") == "side":
            g = g + "s"
        gi = names.setdefault(g, len(names) + 1)
        lbl[mf] = i + 1
        grp[mf] = gi
        quads.append((i + 1, f, np.asarray(f["quad"], np.float64)))
    return lbl, grp, quads


# RULER-APP (T-010 follow-up 2026-12-16, D-137 "light must make sense", hp03): an "odd" front (its old face > 0.5 ln
# off its run) takes the light its neighbours carry over it - but only where they reach (d2 > 0.01); past that line
# Yuval's code switched to ONE constant (the run's median), so a front reaching far from its neighbours got a hard,
# straight step in brightness across its face that the photo does not have (hp03 F1 above the fridge: -0.055 vs
# +0.113 ln, 178 vs 193 luma; the photo is smooth there). With the switch on, the part past the line takes the value of
# the nearest pixel of the same front that the neighbours reach (no step, no new light); a front they do not reach at
# all keeps the run's median, as before. False = Yuval's behaviour.
RULER_ODD_CONTINUOUS = True


def _odd_fill(v, reach, lbl, odd, om, gm_):
    """v where `reach`; elsewhere on each odd front the v of its nearest reached pixel (same front); gm_ if none."""
    out = np.where(reach, v, gm_).astype(np.float32)
    for i in odd:
        m = om & (lbl == i)
        ok = m & reach
        if not ok.any() or not (m & ~ok).any():
            continue
        _, lab = cv2.distanceTransformWithLabels((~ok).astype(np.uint8), cv2.DIST_L2, 5,
                                                 labelType=cv2.DIST_LABEL_PIXEL)
        lut = np.zeros(int(lab.max()) + 1, np.float32)
        lut[lab[ok]] = v[ok]
        fill = m & ~ok
        out[fill] = lut[lab[fill]]
    return out


def light_field(yP, lbl, grp, P):
    """האור של הצילום על החזיתות: log-shade (טבעי) לכל פיקסל חזית.
    yP: בהירות ליניארית של הצילום (אחרי החשיפה).  שדה חלק ורציף בתוך כל רצף חזיתות (לא לכל דלת בנפרד);
    העוצמה מנורמלת לטווח סביר (range_lo..range_hi עצירות) – כך גם חזית ישנה כהה ומבריקה נותנת אור עדין;
    ההבדל בין רצפים (עליונים / תחתונים) מוקטן ל-beta ומוגבל.  מחושב בקטן (צלע ארוכה field_px) – השדה חלק."""
    H0, W0 = yP.shape
    sc = min(1.0, P["field_px"] / float(max(H0, W0)))
    if sc < 1.0:
        yS = cv2.resize(yP, (int(round(W0 * sc)), int(round(H0 * sc))), interpolation=cv2.INTER_AREA)
        lbl_s = cv2.resize(lbl, (yS.shape[1], yS.shape[0]), interpolation=cv2.INTER_NEAREST)
        grp_s = cv2.resize(grp, (yS.shape[1], yS.shape[0]), interpolation=cv2.INTER_NEAREST)
    else:
        yS, lbl_s, grp_s = yP, lbl, grp
    H, W = yS.shape
    k = max(H, W)
    w = lbl_s > 0
    ly = np.log(np.maximum(yS, 2e-3)).astype(np.float32)
    lw = ly.copy()
    fmed = {}
    for i in np.unique(lbl_s[w]):                              # חיתוך בתוך כל חזית: ידיות / חריצים / נצנוצים החוצה
        m = lbl_s == i
        er = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        v = ly[er] if er.sum() > 40 else ly[m]
        a, b = np.percentile(v, [P["win_lo"], P["win_hi"]])
        lw[m] = np.clip(ly[m], a, b)
        fmed[i] = float(np.median(v))
    s_lo = np.zeros((H, W), np.float32)
    G = np.zeros((H, W), np.float32)
    gmed, grng, areas = {}, {}, {}
    a_old = float(np.exp(np.median(ly[w])))
    sig = P["sig_lo"] * k * (P["dark_sig"] if a_old < P["dark_y"] else 1.0)
    for g in np.unique(grp_s[w]):
        mg = (grp_s == g).astype(np.float32)
        # מנוע 3 (19.11, שמעיה: פנל העץ בפינה יצא כהה מהשכנים): a front whose OLD face is much darker / lighter than
        # its run (a two-tone kitchen: wood panels in a white run) is not "in shade" - it stays out of the run's
        # field and gets the light its neighbours carry over it.
        ids = [i for i in np.unique(lbl_s[(mg > 0) & w])]
        ar = np.array([float((lbl_s == i).sum()) for i in ids])
        md = np.array([fmed[i] for i in ids])
        o_ = np.argsort(md)
        gm_ = float(md[o_][np.searchsorted(np.cumsum(ar[o_]), 0.5 * ar.sum())])     # the area-weighted median
        odd = [i for i, v_ in zip(ids, md) if abs(v_ - gm_) > P.get("odd_ln", 0.5)]
        if odd and len(odd) < len(ids):
            mk = ((mg > 0) & ~np.isin(lbl_s, odd)).astype(np.float32)
            f = _mblur(lw, mk, sig)
            f2 = _mblur(lw, mk, 3.0 * sig)
            d1 = cv2.GaussianBlur(mk, (0, 0), sig)
            d2 = cv2.GaussianBlur(mk, (0, 0), 3.0 * sig)
            om = np.isin(lbl_s, odd) & (mg > 0)
            a_ = np.clip(d1 / 0.25, 0.0, 1.0)
            if RULER_ODD_CONTINUOUS:                               # RULER-APP (T-010 follow-up, D-137, hp03)
                f = np.where(om, _odd_fill(a_ * f + (1 - a_) * f2, d2 > 0.01, lbl_s, odd, om, gm_), f)
            else:
                f = np.where(om, np.where(d2 > 0.01, a_ * f + (1 - a_) * f2, gm_), f)
        else:
            f = _mblur(lw, mg, sig)
        s_lo[mg > 0] = f[mg > 0]
        v = f[mg > 0]
        gmed[g] = float(np.median(v))
        grng[g] = float(np.percentile(v, 95) - np.percentile(v, 5)) / np.log(2.0)      # עצירות
        areas[g] = int((mg > 0).sum())
        G[mg > 0] = gmed[g]
    g0 = max(areas, key=areas.get)                             # הרצף הגדול קובע את הרמה
    R = max(float(np.average([grng[g] for g in grng], weights=[areas[g] for g in grng])), 1e-3)
    gamma = min(P["gamma_max"], float(np.clip(P["gamma0"] * R, P["range_lo"], P["range_hi"])) / R)
    dG = np.clip(P["beta_grp"] * (G - gmed[g0]), -P["grp_cap"], P["grp_cap"])
    sh = dG + gamma * (s_lo - G)
    ref = float(np.percentile(sh[w], P["ref_pct"]))
    sh = np.clip(sh - ref, np.log(P["lo"]), np.log(P["hi"]))
    sh[~w] = 0.0
    if sc < 1.0:                                               # חזרה לגודל העבודה (השדה חלק; בקצה – הערך הקרוב)
        fill = cv2.dilate(sh, np.ones((5, 5), np.uint8))
        fill2 = -cv2.dilate(-sh, np.ones((5, 5), np.uint8))
        sh_f = np.where(w, sh, np.where(fill > 0, fill, fill2))
        sh = cv2.resize(sh_f, (W0, H0), interpolation=cv2.INTER_LINEAR)
        sh[lbl == 0] = 0.0
    return sh, dict(gamma=round(gamma, 3), range_in_stops=round(R, 2), a_old=round(a_old, 3), groups={int(g): round(v, 3) for g, v in gmed.items()})


def level_for(yP, lbl, spec, P):
    """הרמה L: הגוון x L.  אור החדר נמדד על החזית הישנה (בהירות / ההחזר שלה מהמפה) – ורק כשההחזר אמין."""
    w = lbl > 0
    refl = float(((spec.get("config") or {}).get("reflectance")) or 0.0)
    trust = float(np.clip((refl - P["refl_lo"]) / (P["refl_hi"] - P["refl_lo"]), 0.0, 1.0))
    if not w.any() or trust <= 0:
        return P["level_soft"], dict(trust=0.0, refl=refl)
    y_old = float(np.percentile(yP[w], 70))                    # החלק המואר של החזיתות הישנות
    L_scene = y_old / max(refl, 0.05)
    a = P["level_alpha"] * trust
    L = float(np.clip(P["level_soft"] ** (1 - a) * L_scene ** a, P["level_min"], P["level_max"]))
    return L, dict(trust=round(trust, 2), refl=refl, L_scene=round(L_scene, 3), L=round(L, 3))


def noise_sigma(gray, mask):
    """רעש הצילום (ערכי sRGB): MAD של שארית high-pass באזורים החלקים של המסכה."""
    hp = gray - cv2.GaussianBlur(gray, (0, 0), 1.2)
    act = cv2.GaussianBlur(np.abs(cv2.Laplacian(cv2.GaussianBlur(gray, (0, 0), 2.0), cv2.CV_32F)), (0, 0), 3)
    if mask.sum() < 500:
        return 0.0
    thr = np.percentile(act[mask], 40)
    mm = mask & (act <= thr)
    return float(1.4826 * np.median(np.abs(hp[mm] - np.median(hp[mm]))))


# RULER-APP (T-093): the v8 path's grain (add_grain, when photo_base is not used) is fitted per front. Yuval's: the
# target from the photo's noise in a ring around ALL painted pixels and one amplitude fitted over all fronts, so adding
# a plinth or moving a door re-grained every front (hp15: 69k px > 1 level on fronts the change did not touch). Now
# the target is the photo's noise over the whole page (no map in it) and each front gets its own amplitude, fitted on
# its own pixels; small fronts and painted px outside the fronts (joints, plinths) get the fronts' median amplitude.
# False = Yuval's behaviour.
RULER_LOOK_GRAIN_PER_FRONT = True
LOOK_GRAIN_MIN_PX = 500


LOOK_GRAIN_MARGIN = 33       # px: a front's grain is measured this far (k x k) inside its own edge - past the JPEG's
                             # 16 px reach (8 px blocks, half-size colour), so a part painted next to it never changes it


def _inner_by_label(lbl, k=LOOK_GRAIN_MARGIN):
    """RULER-APP (T-093): pixels whose k x k neighbourhood is all the same front (each front eroded on its own, so a
    neighbour - or a plinth painted under it - never changes where a front is measured)"""
    out = np.zeros(lbl.shape, bool)
    ker = np.ones((k, k), np.uint8)
    ys, xs = np.nonzero(lbl > 0)
    if not len(ys):
        return out
    for i in np.unique(lbl[ys, xs]):
        yy, xx = np.nonzero(lbl == i)
        y0, y1, x0, x1 = max(yy.min() - k, 0), yy.max() + k + 1, max(xx.min() - k, 0), xx.max() + k + 1
        win = (lbl[y0:y1, x0:x1] == i).astype(np.uint8)
        out[y0:y1, x0:x1] |= cv2.erode(win, ker, borderValue=0) > 0
    return out


def _sigmas(gray, lbl, mask, ids):
    """{label: noise_sigma over mask & label} (one high-pass / activity pass for all labels)"""
    hp = gray - cv2.GaussianBlur(gray, (0, 0), 1.2)
    act = cv2.GaussianBlur(np.abs(cv2.Laplacian(cv2.GaussianBlur(gray, (0, 0), 2.0), cv2.CV_32F)), (0, 0), 3)
    out = {}
    for i in ids:
        mk = mask & (lbl == i)
        if mk.sum() < LOOK_GRAIN_MIN_PX:
            continue
        mm = mk & (act <= np.percentile(act[mk], 40))
        out[i] = float(1.4826 * np.median(np.abs(hp[mm] - np.median(hp[mm]))))
    return out


def _add_grain_per_front(out, ref, m, P, seed, codec, lbl):
    inner = _inner_by_label(lbl) & m
    if inner.sum() < 500:
        return out, dict(added=0.0)
    gray = lambda x: cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32)
    dec = codec if codec is not None else (lambda x: x)
    s_ref = noise_sigma(gray(dec(ref)), np.ones(m.shape, bool))          # the whole page: no map in it
    target = P["grain_match"] * s_ref
    rep = dict(photo=round(s_ref, 2), added=0.0, per_front=True)
    if target < 0.08:
        return out, rep
    ids = sorted(int(i) for i in np.unique(lbl[inner]) if i > 0)
    s0 = _sigmas(gray(dec(out)), lbl, inner, ids)
    todo = sorted(s0)
    H, W = out.shape[:2]
    rs = np.random.RandomState(seed)
    n = cv2.GaussianBlur(rs.standard_normal((H, W)).astype(np.float32), (0, 0), P["grain_corr"])
    n /= max(float(n.std()), 1e-4)
    amp = {i: float(np.clip(1.1 * target, 0.4, P["grain_max"])) for i in todo}

    def comp(ad, rest):
        am = np.where(lbl > 0, 0.0, rest).astype(np.float32)          # painted px outside the fronts: rest
        for i in ids:
            if i in ad:
                am[lbl == i] = ad[i]
            elif i not in s0:
                am[lbl == i] = rest                                    # too small to measure
        res = np.clip(out.astype(np.float32) + am[:, :, None] * n[:, :, None] + 0.5, 0, 255).astype(np.uint8)
        o = out.copy()
        o[m] = res[m]
        return o
    # continuous in the measurements (no band / skip thresholds that flip when a neighbour changes): noise adds in
    # quadrature - one probe, then two fixed refining steps; a front already as grainy as the target gets none
    it = 0
    for it in range(3):
        s1 = _sigmas(gray(dec(comp(amp, 0.0))), lbl, inner, todo)
        for i in todo:
            need = max(target ** 2 - s0[i] ** 2, 0.0)
            have = max(s1.get(i, 0.0) ** 2 - s0[i] ** 2, 1e-6)
            if it == 0:
                amp[i] = float(np.clip(amp[i] * np.sqrt(need / have), 0.0, P["grain_max"]))
            elif amp[i] > 0:
                amp[i] = float(np.clip(amp[i] * np.clip(np.sqrt(need / have), 0.78, 1.30), 0.0, P["grain_max"]))
    rest = float(np.median(list(amp.values())))
    rep.update(added=round(rest, 2), fronts=len(todo), steps=it + 1)
    return comp(amp, rest), rep


def add_grain(out, ref, m, P, seed=7, codec=None, lbl=None):
    """גרעין על החזיתות בגודל הדף (out, sRGB uint8), כך שאחרי קידוד ה-JPEG הרעש עליהן = grain_match x הרעש של
    הצילום ref סביבן.  codec(img) -> התמונה אחרי קידוד ופענוח (לולאה סגורה: JPEG באיכות 80 מוחק גרעין עדין,
    ולכן מודדים אחרי הקידוד ומגבירים עד היעד, 4 צעדים לכל היותר).  אותו seed לכל הגוונים של אותו צילום."""
    if RULER_LOOK_GRAIN_PER_FRONT and lbl is not None:                   # RULER-APP (T-093)
        return _add_grain_per_front(out, ref, m, P, seed, codec, lbl)
    mu = m.astype(np.uint8)
    ring = (cv2.dilate(mu, np.ones((121, 121), np.uint8)) > 0) & ~(cv2.dilate(mu, np.ones((17, 17), np.uint8)) > 0)
    inner = cv2.erode(mu, np.ones((11, 11), np.uint8)) > 0
    if inner.sum() < 500:
        return out, dict(added=0.0)
    gray = lambda x: cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32)
    dec = codec if codec is not None else (lambda x: x)
    s_ref = noise_sigma(gray(dec(ref)), ring if ring.sum() > 5000 else ~m)
    s0 = noise_sigma(gray(dec(out)), inner)
    target = P["grain_match"] * s_ref
    rep = dict(photo=round(s_ref, 2), fronts=round(s0, 2), added=0.0)
    if s0 >= 0.85 * target or target < 0.08:
        return out, rep
    H, W = out.shape[:2]
    rs = np.random.RandomState(seed)
    n = cv2.GaussianBlur(rs.standard_normal((H, W)).astype(np.float32), (0, 0), P["grain_corr"])
    n /= max(float(n.std()), 1e-4)
    amp = float(np.clip(1.1 * target, 0.4, P["grain_max"]))
    best = out
    for it in range(5):
        res = np.clip(out.astype(np.float32) + amp * n[:, :, None] + 0.5, 0, 255).astype(np.uint8)
        o = out.copy()
        o[m] = res[m]
        s1 = noise_sigma(gray(dec(o)), inner)
        best = o
        rep.update(added=round(amp, 2), after=round(s1, 2), steps=it + 1)
        if 0.85 * target <= s1 <= 1.25 * target or (s1 < 0.85 * target and amp >= P["grain_max"]):
            break
        amp = float(np.clip(amp * (1.3 if s1 < 0.85 * target else 0.82), 0.3, P["grain_max"]))
    return best, rep


def chroma_field(before, lbl, grp, P):
    """אור צבעוני (גודל הדף): הגוון של האור משתנה על פני המטבח (חלון קריר, החזר חם מהרצפה).  לוקחים מהצילום את
    שינוי הגוון החלק של כל ערוץ ביחס לבהירות, ביחס לחציון של הרצף, ומכפילים בו את החזית החדשה."""
    H, W = lbl.shape
    k = max(H, W)
    w = lbl > 0
    lb = np.log(np.maximum(_lin(before), 2e-3)).astype(np.float32)
    c = lb - np.log(np.maximum(_lin(before) @ WY, 2e-3)).astype(np.float32)[:, :, None]   # גוון ביחס לבהירות
    cw = c.copy()
    fmed = {}
    for i in np.unique(lbl[w]):
        m = lbl == i
        er = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        mm = er if er.sum() > 40 else m
        lo, hi = np.percentile(c[mm], [10, 90], axis=0)
        cw[m] = np.clip(c[m], lo, hi)
        fmed[i] = np.median(c[mm], axis=0)
    field = np.zeros((H, W, 3), np.float32)
    for g in np.unique(grp[w]):
        mg = (grp == g)
        ids = [i for i in np.unique(lbl[mg & w])]
        gm = np.median(np.array([fmed[i] for i in ids]), axis=0)
        # מנוע 3 (19.11, שמעיה: פנלי העץ בפינה יצאו ירקרקים): a front whose OLD colour is far from its run (a two-tone
        # kitchen) says nothing about the colour of the LIGHT - in the reference it was blurred together with its
        # neighbours and then compared with its own median, so the neighbours' colour came in as "light".  Here it
        # stays out of the run's field and gets the field its neighbours carry over it (one light, one colour).
        odd = [i for i in ids if float(np.abs(fmed[i] - gm).max()) > P["chroma_out"]]
        mgf = (mg & ~np.isin(lbl, odd)).astype(np.float32) if odd else mg.astype(np.float32)
        if not mgf.any():
            continue
        den = cv2.GaussianBlur(mgf, (0, 0), P["chroma_sig"] * k)
        f = np.stack([cv2.GaussianBlur(cw[:, :, ch] * mgf, (0, 0), P["chroma_sig"] * k) / np.maximum(den, 1e-4)
                      for ch in range(3)], -1)
        if odd:                                                 # carried further over a wide odd front
            den2 = cv2.GaussianBlur(mgf, (0, 0), 3.0 * P["chroma_sig"] * k)
            f2 = np.stack([cv2.GaussianBlur(cw[:, :, ch] * mgf, (0, 0), 3.0 * P["chroma_sig"] * k) /
                           np.maximum(den2, 1e-4) for ch in range(3)], -1)
        for i in ids:
            m = lbl == i
            if i in odd:
                a_ = np.clip(den[m] / 0.25, 0.0, 1.0)[:, None]
                ok2 = (den2[m] > 0.01)[:, None]
                field[m] = np.where(ok2, a_ * f[m] + (1 - a_) * f2[m] - gm, 0.0)
            else:
                field[m] = f[m] - gm
    field = np.clip(P["chroma_gamma"] * field, -P["chroma_cap"], P["chroma_cap"])
    field -= (field @ WY)[:, :, None]                           # הבהירות לא זזה – רק הגוון
    return np.exp(field).astype(np.float32), w


def chroma_light(after, before, lbl, grp, P, cache=None):
    """the colour of the photo's light on the new fronts (page size).  The field depends on the photo and the map
    only - cache (a dict) keeps it for the other renders of the photo."""
    key = (before.shape, hashlib.sha256(np.ascontiguousarray(before[::37, ::41]).tobytes()).hexdigest(),
           hashlib.sha256(np.ascontiguousarray(lbl[::5, ::7]).tobytes()).hexdigest())
    if cache is not None and cache.get("key") == key:
        ef, w = cache["field"]
    else:
        ef, w = chroma_field(before, lbl, grp, P)
        if cache is not None:
            cache.clear()
            cache.update(key=key, field=(ef, w))
    out = _lin(after) * ef
    res = after.copy()
    res[w] = _srgb(out)[w]
    return res


def unsharp(after, m, amount, sigma):
    """חידוד עדין על החזיתות (גודל הדף), בבהירות בלבד – כמו החידוד שמצלמת הטלפון עשתה לשאר הצילום."""
    g = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY).astype(np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), sigma)
    al = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 1.0) * m
    res = np.clip(after.astype(np.float32) + (amount * hp * al)[:, :, None] + 0.5, 0, 255).astype(np.uint8)
    return res


def photo_psf(gray, mask_out):
    """סיגמת הטשטוש של הצילום (px): מרוחב הקצוות החדים ביותר שמחוץ לחזיתות (10%-90% של קצה = 2.56 סיגמה)."""
    g = cv2.GaussianBlur(gray, (0, 0), 0.6)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    mag = np.sqrt(gx * gx + gy * gy)
    mx = cv2.dilate(g, np.ones((9, 9), np.uint8))
    mn = cv2.erode(g, np.ones((9, 9), np.uint8))
    step = mx - mn
    ok = mask_out & (step > 40) & (mag >= cv2.dilate(mag, np.ones((3, 3), np.uint8)) - 1e-6)
    if ok.sum() < 200:
        return 0.9
    wdt = step[ok] / np.maximum(mag[ok], 1e-3)                 # רוחב הקצה אם הוא רמפה
    s = float(np.percentile(wdt, 20)) / 2.5066                 # קצה גאוסי: step / max-gradient = sigma * sqrt(2 pi)
    return float(np.clip(np.sqrt(max(s * s - 0.6 ** 2, 0.04)), 0.3, 3.0))


def horizon_y(spec, H):
    """גובה קו האופק בצילום (px): הקווים האופקיים של החזיתות מתכנסים אליו – השיפוע שלהם גדל ליניארית עם המרחק ממנו.
    בלי מספיק קווים: 0.45 מגובה הצילום (גובה עין טיפוסי)."""
    ys, sl = [], []
    for f in spec.get("fronts", []):
        if f.get("type", "front") != "front" or f.get("quad") is None or f.get("facing") == "side":
            continue
        q = np.asarray(f["quad"], np.float64)
        for a, b in ((q[0], q[1]), (q[3], q[2])):
            dx = b[0] - a[0]
            if abs(dx) > 60:
                ys.append((a[1] + b[1]) / 2)
                sl.append((b[1] - a[1]) / dx)
    if len(ys) >= 6 and (max(ys) - min(ys)) > 0.25 * H:
        ys, sl = np.array(ys), np.array(sl)
        A = np.stack([ys, np.ones_like(ys)], 1)
        wt = np.ones(len(ys))
        co = np.array([0.0, 0.0])
        for _ in range(6):                                     # ישר חסין: slope = a*y + b  ->  y_h = -b/a
            co = np.linalg.lstsq(A * wt[:, None], sl * wt, rcond=None)[0]
            rs = sl - A @ co
            sc = max(1.4826 * np.median(np.abs(rs)), 1e-4)
            wt = 1.0 / (1.0 + (rs / (2.5 * sc)) ** 2)
        if abs(co[0]) > 2e-5:
            yh = -co[1] / co[0]
            if -0.5 * H < yh < 1.5 * H:
                return float(yh), "lines"
    return 0.45 * H, "default"




# ------------------------------------------------------------------ the entry points export_web calls
_CACHE = {}                                                    # one photo at a time (the 18 renders of a photo share it)


def _photo_key(img, spec, E=0.0):
    import render as _R
    return (img.shape, hashlib.sha256(np.ascontiguousarray(img[::53, ::47]).tobytes()).hexdigest(), _R._spec_key(spec),
            round(float(E), 4))


_CACHE_PSF = {}
_CACHE_CHROMA = {}


def _slot(key, store=None):
    store = _CACHE if store is None else store
    if store.get("key") != key:
        store.clear()
        store["key"] = key
    return store


def look(X, img, r, spec, code, E, paint=True, P=None, rep=None):
    """Steps 0 + 1: catalog_look's flat base (catalogue colour x SOFT_LEVEL x detail) x the photo's light field x the
    room's level (x SIDE_SHADE on a side).  The field and the level depend on the photo and the map only - made once
    per photo.  wood / glass (paint=False): catalog_look."""
    if not paint:
        return X.catalog_look(img, r, spec, code, E, paint)
    import render as _R
    P = dict(R10, **(P or {}))
    base = X.catalog_look(img, r, spec, code, E, paint, soft_gamma=0.0, side_shade=1.0)
    c = _slot(_photo_key(img, spec, E))
    if "layers" not in c:
        keep = set(_R.outlier_fronts(img, spec))
        lbl, grp, quads = front_layers(img.shape, spec, keep, X._front_mask)
        side = np.zeros(img.shape[:2], bool)
        for i, f, q in quads:
            if f.get("facing") == "side":
                side |= lbl == i
        c["layers"] = (lbl, grp, side)
    lbl, grp, side = c["layers"]
    painted = np.any(base != X.expose(img, E), axis=2)
    painted = cv2.morphologyEx(painted.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    w = (lbl > 0) & painted
    if not w.any():
        return base
    wk = hashlib.sha256(np.ascontiguousarray(w[::7, ::5]).tobytes()).hexdigest()     # the same fronts painted: the same field
    if c.get("field_key") != wk:
        yP = X._tone(X._lin(img), E) @ WY
        lblw, grpw = np.where(w, lbl, 0), np.where(w, grp, 0)
        info = {}
        sh = np.zeros(img.shape[:2], np.float32)
        if P["light"]:
            sh, info["light"] = light_field(yP, lblw, grpw, P)
        L = P["level_soft"]
        if P["level"]:
            L, info["level"] = level_for(yP, lblw, spec, P)
        c["field_key"], c["field"] = wk, (sh, L, info)
    sh, L, info = c["field"]
    mult = (L / X.SOFT_LEVEL) * np.exp(sh)
    mult = np.where(side, mult * X.SIDE_SHADE, mult).astype(np.float32)
    out = X._lin(base) * mult[:, :, None]
    res = base.copy()
    res[w] = _srgb(out)[w]
    if rep is not None:
        rep.update(info)
    return res


def gaps_params(X):
    """REAL_GAPS_P for real_gaps under REAL_LOOK: the slot a little darker, the lip by the viewing angle"""
    return dict(R10["gaps"], sin_base=R10["sin_base"], sin_wall=R10["sin_wall"])


def lip_setup(X, spec, H, W, ppmm):
    """Step 2, once per render: the horizon (eye level) and the focal length - for the door's lip by the viewing angle"""
    cam = ((spec.get("config") or {}).get("camera") or {})
    f35 = float(cam.get("f35") or 26.0)
    fpx = f35 / 36.0 * max(W, H)
    yh, yh_src = horizon_y(spec, H)
    tops = {"U": [], "B": []}                                  # the eye is above the base tops and under the wall tops
    for f_ in spec.get("fronts", []):
        g_ = str(f_.get("group") or "")[:1].upper()
        if g_ in tops and f_.get("quad") is not None and f_.get("type", "front") == "front":
            tops[g_].append(float(np.asarray(f_["quad"], np.float64)[:, 1].min()))
    yh_ok = yh_src == "lines" and (not tops["B"] or yh < np.median(tops["B"]) + 0.02 * H) and \
        (not tops["U"] or yh > np.median(tops["U"]) - 0.02 * H)
    return dict(H=H, W=W, fpx=fpx, yh=yh, yh_ok=bool(yh_ok), yh_src=yh_src, xc=W / 2.0, ppmm=ppmm, f35=f35, lips=[])


def lip_at(G, f, n, a, b, mid, d, hw, along, k, P):
    """Step 2, per joint: (amp, coverage) of the lip beside the slot, or None.  A level joint under the horizon: the
    top face of the LOWER front is seen (lit); above it: the under face of the UPPER front (in shade); an upright
    joint: the side of the front farther from the camera's axis (a little darker).  Width = door_mm x sin(angle)."""
    mx, my = (a + b) / 2 + mid * n
    gname = str(f.get("_group_label") or f.get("group") or "")[:1].upper()
    if abs(n[1]) > 0.6:                                         # a level joint
        if G["yh_ok"]:
            off = my - G["yh"]                                  # > 0: under the horizon
            sin_ = abs(off) / np.sqrt(G["fpx"] ** 2 + off * off)
            below = off > 0
        else:                                                   # no sure horizon: base seen from above, wall from below
            below = gname != "U" if gname in ("U", "B") else my > 0.45 * G["H"]
            sin_ = P["sin_base"] if below else P["sin_wall"]
        wl = P["door_mm"] * G["ppmm"] * sin_
        amp = P["lit"] if below else P["lit_under"]
        toward_lower = d if n[1] > 0 else -d
        dd = toward_lower if below else -toward_lower
    else:                                                       # an upright joint
        off = mx - G["xc"]
        sin_ = abs(off) / np.sqrt(G["fpx"] ** 2 + off * off)
        wl = P["door_mm"] * G["ppmm"] * sin_
        amp = P.get("lit_side", -0.14)
        toward_right = d if n[0] > 0 else -d
        dd = toward_right if off > 0 else -toward_right
    wl = float(np.clip(wl, 0.0, 4.0 * k))
    if wl < 0.35 * k:
        return None
    hwl = max(0.5 * wl, 0.45 * k)
    e_ = np.clip(1.0 - (np.abs(dd - hw - hwl) - hwl + 0.5) / 1.0, 0.0, 1.0) * along * min(1.0, wl / (0.8 * k))
    G["lips"].append(round(wl / k, 2))
    return amp, e_


def lip_report(G):
    lips = G["lips"]
    return dict(horizon=round(G["yh"] / G["H"], 3), horizon_src=G["yh_src"] if G["yh_ok"] else "groups", f35=G["f35"],
                lip_px_page=[float(np.median(lips)) if lips else 0.0, float(max(lips)) if lips else 0.0],
                ppmm=round(G["ppmm"], 3))


def post(X, out, img, spec, P=None, rep=None):
    """Step 3 (work size, after recess_depth): what was DRAWN (slots, lips) gets the photo's own sharpness x psf_k -
    a vector-sharp line beside a phone photo reads as a sticker.  The fronts' texture is not blurred again."""
    P = dict(R10, **(P or {}))
    m = np.any(out != img, axis=2)
    if not m.any() or not P["psf"]:
        return out
    c = _slot(_photo_key(img, spec), _CACHE_PSF)             # (img here = the exposed photo: its own slot)
    if "psf" not in c:
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        c["psf"] = photo_psf(g, ~cv2.dilate(m.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool))
    s = min(c["psf"], P["psf_max"]) * P.get("psf_k", 1.0)
    if rep is not None:
        rep["psf"] = round(s, 2)
    if s <= 0.45:
        return out
    lo_ = _lin(out)
    bl = cv2.GaussianBlur(lo_, (0, 0), s)
    y0_, y1_ = lo_ @ WY, bl @ WY
    band = (np.abs(y0_ - y1_) / np.maximum(y1_, 0.05)) > 0.04
    band = cv2.dilate(band.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    mm = band & (cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    o2 = out.copy()
    o2[mm] = _srgb(bl)[mm]
    return o2


def page_labels(spec, page_shape, work_w):
    """labels and runs (U / B / T, a side apart) at the page size, from the map"""
    sc = page_shape[1] / float(work_w)
    lbl = np.zeros(page_shape[:2], np.int32)
    grp = np.zeros(page_shape[:2], np.int32)
    names = {}
    for i, f in enumerate(spec["fronts"]):
        if f.get("type", "front") != "front" or f.get("quad") is None:
            continue
        m = np.zeros(page_shape[:2], np.uint8)
        cv2.fillPoly(m, [np.round(np.asarray(f["quad"], np.float64) * sc).astype(np.int32)], 1)
        g = str(f.get("group") or "?")[:1].upper() + ("s" if f.get("facing") == "side" else "")
        lbl[m > 0] = i + 1
        grp[m > 0] = names.setdefault(g, len(names) + 1)
    return lbl, grp


def page(X, after, before, spec, work_w, quality, P=None, rep=None):
    """Steps 6, 3b, 4 (page size, after the resize, before the JPEG): the smooth colour of the photo's light ->
    a light sharpening (luma only) -> the photo's grain, measured AFTER encoding (JPEG 80 wipes a fine grain).
    Only pixels the render changed are touched - outside the fronts nothing moves."""
    P = dict(R10, **(P or {}))
    if not (P.get("grain") or P.get("chroma") or P.get("usm", 0) > 0):
        return after
    m = np.any(after != before, axis=2)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
    if m.sum() < 500:
        return after
    a = after
    if P.get("chroma"):
        lbl, grp = page_labels(spec, a.shape, work_w)
        lbl = np.where(m, lbl, 0)
        if (lbl > 0).any():
            a = chroma_light(a, before, lbl, np.where(m, grp, 0), P, _CACHE_CHROMA)
    if P.get("usm", 0) > 0:
        a = unsharp(a, m, P["usm"], P["usm_sigma"])
    if P.get("grain"):
        seed = zlib.crc32(np.ascontiguousarray(before[::61, ::59]).tobytes()) % (2 ** 31)
        codec = lambda x: X._decode(X._encode(x, quality))
        gl = None
        if RULER_LOOK_GRAIN_PER_FRONT:                                    # RULER-APP (T-093): the fronts' own labels
            gl = np.where(m, page_labels(spec, a.shape, work_w)[0], 0)
        a, g = add_grain(a, before, m, P, seed, codec, gl)
        if rep is not None:
            rep["grain"] = g
    return a
