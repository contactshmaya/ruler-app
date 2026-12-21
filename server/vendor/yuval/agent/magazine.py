# -*- coding: utf-8 -*-
r"""מנוע 2 – "חזית מגזין" (סביבת ניסוי בלבד; לא נוגע במנוע החי).

הרעיון: לא נותנים ל־AI לצייר. לכל גוון יש "אריח חזית" אחד (materials\<קוד>\slab.png) – אותו חומר בדיוק
מולבש על כל החזיתות (homography לפוליגון של כל חזית לפי המפה), ואז:
  * אור וצל מהצילום: L של הצילום המקורי בחזיתות → קיטום הבהקים/סיבים בכל חזית → טשטוש חזק ורציף על כל
    הקבוצה (U/B), גם מעבר לפוגות → מנורמל לחציון הקבוצה → שכבת אור כפלית בעוצמה s.
  * פוגות ועומק: קו צל דק בכל צד משותף + AO עדין לאורך כל הקצוות.
  * ידיות: הידית מהצילום (מתכת שמזוהה לפי ניגוד וצורה מוארכת, או "surfaces" עם finish=keep) נשארת מעל החומר,
    עם צל מגע קטן מתחתיה.
  * אחידות: ΔL ≤ 1.5 בין חזיתות שכנות (מכפלה אחת לכל חזית; הגרדיאנט שבתוך החזית נשמר).
  * מחוץ למסכה: 0 פיקסלים שונים (assert על ה־PNG), חוץ מגרסה ד׳ (הבהרת כל התמונה – להצגה בלבד).
גרסאות: a=שטוח (s=0) · b=אור עדין (s=0.5) · c=אור מלא (s=1) · d=c + הבהרה עדינה של כל התמונה.

הרצה:  python magazine.py <photo.jpg> <map.json> --paint AC18 --materials <תיקיית materials> --out <תיקייה>
        [--target <v8.jpg>]   (גוון היעד לכל קבוצה = החציון של v8 באור החדר; בלי זה – הקטלוג)
        [--handles auto|off]
"""
import argparse, json, os, sys, time
import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from colorx import PAINTS, bgr8_to_lin, lin_to_bgr8, lin_to_lab, lab_to_lin, bgr8_to_lab, de76  # noqa: E402

PAINT_TYPES = ("front",)            # glass / appliance / strip – נשארים מהצילום
S_LEVELS = {"a": 0.0, "b": 0.5, "c": 1.0, "d": 1.0}
# תגובת הגימור להחזרי האור שכבר קיימים בצילום (חלונות/מנורות על החזיתות הישנות). לא ממציאים החזרים.
#   k – עוצמה (חלק מ"לבן החדר"), blur – רוחב ההחזר בפיקסלים (×scale), contrast – מעריך נוסף לשדה האור, chroma – כרומה בצל
FINISH = {
    "acryl":   dict(k=0.004, blur=16.0, edge=(0.05, 0.70), contrast=1.00, chroma=0.00, he="מט קטיפתי"),
    "polymer": dict(k=0.015, blur=10.0, edge=(0.05, 0.60), contrast=1.00, chroma=0.00, he="מט משי"),
    "gloss":   dict(k=0.22, blur=1.2, edge=(0.22, 0.34), broad=0.02, contrast=1.15, chroma=0.08, he="מבריק"),
}
NEIGH_MAX_DL = 1.15                 # יעד פנימי (הכלל: ≤ 1.5)


# ---------------------------------------------------------------- geometry
def _line(m, name):
    (x1, y1), (x2, y2) = m["lines"][name]
    return np.array([x1, y1], float), np.array([x2, y2], float)


def _inter(m, a, b):
    p1, p2 = _line(m, a)
    p3, p4 = _line(m, b)
    d1, d2 = p2 - p1, p4 - p3
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-9:
        raise ValueError("parallel lines %s %s" % (a, b))
    t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / den
    return p1 + t * d1


def front_quad(m, f):
    T, R, B, L = f["sides"]
    return np.array([_inter(m, T, L), _inter(m, T, R), _inter(m, B, R), _inter(m, B, L)], np.float32)  # TL TR BR BL


def _poly_mask(shape, pts, val=255):
    mk = np.zeros(shape[:2], np.uint8)
    p = np.round(np.asarray(pts, np.float64) * 16).astype(np.int32)
    cv2.fillPoly(mk, [p], val, lineType=cv2.LINE_8, shift=4)
    return mk


def _poly_cov(shape, pts, ss=4):
    """כיסוי פיקסל (0..1) של מצולע – דגימת־על ×4 רק בתיבה התוחמת. לשוליים חלקים בלי מדרגות."""
    H, W = shape[:2]
    pts = np.asarray(pts, np.float64)
    x0 = int(max(0, np.floor(pts[:, 0].min()) - 1)); x1 = int(min(W, np.ceil(pts[:, 0].max()) + 2))
    y0 = int(max(0, np.floor(pts[:, 1].min()) - 1)); y1 = int(min(H, np.ceil(pts[:, 1].max()) + 2))
    cov = np.zeros((H, W), np.float32)
    if x1 <= x0 or y1 <= y0:
        return cov
    big = np.zeros(((y1 - y0) * ss, (x1 - x0) * ss), np.uint8)
    p = np.round(((pts - [x0, y0]) * ss - 0.5 + 0.5) * 16).astype(np.int32)
    cv2.fillPoly(big, [p], 255, lineType=cv2.LINE_8, shift=4)
    cov[y0:y1, x0:x1] = cv2.resize(big.astype(np.float32) / 255, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
    return cov


def _line_dist(m, name, y0, y1, x0, x1):
    p1, p2 = _line(m, name)
    d = p2 - p1
    n = np.array([-d[1], d[0]]) / (np.linalg.norm(d) + 1e-9)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    return np.abs((xx - p1[0]) * n[0] + (yy - p1[1]) * n[1]).astype(np.float32)


def build_geometry(img, m):
    H, W = img.shape[:2]
    excl = np.zeros((H, W), np.uint8)
    for poly in m.get("occluders") or []:
        excl |= _poly_mask(img.shape, poly)
    keep_handles = np.zeros((H, W), np.uint8)
    for s in m.get("surfaces") or []:
        if s.get("type") == "plinth" or (s.get("type") == "strip" and s.get("kind") in ("underside", "frame")):
            continue
        pm = _poly_mask(img.shape, s["poly"])
        excl |= pm
        if s.get("kind") == "handle":
            keep_handles |= pm
    paint = [f for f in m["fronts"] if f.get("type") in PAINT_TYPES
             or (f.get("type") == "strip" and f.get("kind") == "rail")]     # פס תחתון של העליונים – בגוון
    for f in m["fronts"]:          # זכוכית, מכשירים ופרופילים (למשל פס זהב) – נשארים מהצילום, גם אם חזית גולשת עליהם
        if f not in paint:
            try:
                excl |= _poly_mask(img.shape, front_quad(m, f))
            except Exception:
                pass
    use = {}
    for f in paint:
        for s in f["sides"]:
            use[s] = use.get(s, 0) + 1
    shared = set(k for k, v in use.items() if v >= 2) | set((m.get("config") or {}).get("shared") or [])
    fronts = []
    items = []
    for s_ in m.get("surfaces") or []:          # פס תחתון של העליונים / מסגרת – נצבעים כמו פנל (החזיתות מעליהם)
        if s_.get("type") == "strip" and s_.get("kind") in ("underside", "frame"):
            poly = np.asarray(s_["poly"], np.float32)
            box = cv2.boxPoints(cv2.minAreaRect(poly)).astype(np.float32)
            o = np.argsort(box[:, 1]); top = box[o[:2]][np.argsort(box[o[:2], 0])]; bot = box[o[2:]][np.argsort(box[o[2:], 0])]
            cy = float(poly[:, 1].mean()) / img.shape[0]
            items.append((dict(id=s_["id"], group=s_.get("group") or ("U" if cy < 0.5 else "B"), kind=s_["kind"], sides=[]),
                          np.array([top[0], top[1], bot[1], bot[0]], np.float32), poly))
    items += [(f, front_quad(m, f), None) for f in paint]
    for f, q, poly in items:
        cov = _poly_cov(img.shape, q if poly is None else poly)
        cov[excl > 0] = 0
        mk = ((cov > 0.02) * 255).astype(np.uint8)
        if mk.sum() == 0:
            continue
        fronts.append(dict(id=f["id"], group=f.get("group", "B"), kind=f.get("kind"), quad=q, mask=mk, cov=cov,
                           sides=list(f.get("sides") or []), shared=[s in shared for s in f.get("sides") or []],
                           wh=(float(np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2,
                               float(np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2)))
    return fronts, excl, keep_handles


# ---------------------------------------------------------------- helpers
def _normconv(v, w, sigma):
    """טשטוש מנורמל (רק פיקסלים עם משקל). לסיגמה גדולה – מחושב ברזולוציה מוקטנת ומוגדל חזרה."""
    H, W = v.shape
    f = max(1, int(sigma // 6))
    if f > 1:
        sv = cv2.resize(v * w, (W // f, H // f), interpolation=cv2.INTER_AREA)
        sw = cv2.resize(w, (W // f, H // f), interpolation=cv2.INTER_AREA)
        num = cv2.resize(cv2.GaussianBlur(sv, (0, 0), sigma / f), (W, H), interpolation=cv2.INTER_LINEAR)
        den = cv2.resize(cv2.GaussianBlur(sw, (0, 0), sigma / f), (W, H), interpolation=cv2.INTER_LINEAR)
    else:
        num = cv2.GaussianBlur(v * w, (0, 0), sigma)
        den = cv2.GaussianBlur(w, (0, 0), sigma)
    return num / np.maximum(den, 1e-6), den


def _erode(mk, r):
    r = int(max(1, round(r)))
    return cv2.erode(mk, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))


def _luma(lin):
    return lin @ np.array([0.2126729, 0.7151522, 0.0721750])


def detect_handles(Y, fronts, scale):
    """ידיות מתכת בצילום: ניגוד מקומי חזק + רכיב מוארך וקטן. מחזיר מסכה uint8."""
    H, W = Y.shape
    out = np.zeros((H, W), np.uint8)
    lg = np.log(np.maximum(Y, 1e-4))
    for f in fronts:
        mk = f["mask"]
        inner = _erode(mk, max(2, 1.5 * scale))
        if inner.sum() < 255 * 50:
            continue
        mn = min(f["wh"])
        k = int(max(7, round(mn * 0.12))) | 1
        v = lg.copy()
        med = np.median(lg[inner > 0])
        v[inner == 0] = med
        bg = cv2.blur(v, (k, k))
        bg2 = cv2.medianBlur(np.clip((bg - med) * 40 + 128, 0, 255).astype(np.uint8), 5).astype(np.float32) / 40 - 128 / 40 + med
        D = (lg - bg2) * (inner > 0)
        Lmed = 116 * np.cbrt(np.exp(med)) - 16
        if Lmed < 45:          # חזית כהה: ידית מתכת = בהירה
            cand = (D > 0.45)
        elif Lmed > 62:        # חזית בהירה: ידית = כהה יותר
            cand = (D < -0.25)
        else:
            cand = (D > 0.35) | (D < -0.35)
        cand = cand.astype(np.uint8)
        cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(cand, 8)
        area_f = inner.sum() / 255.0
        for i in range(1, n):
            a = st[i, cv2.CC_STAT_AREA]
            if a < max(12, 4 * scale * scale) or a > 0.12 * area_f:
                continue
            comp = (lab == i).astype(np.uint8)
            ring = cv2.dilate(comp, np.ones((3, 3), np.uint8)) & (inner == 0)
            if ring.sum() > 0.25 * np.sqrt(a) * 2:      # נוגע בשפת החזית לאורך – פוגה/השתקפות, לא ידית
                continue
            ys, xs = np.nonzero(lab == i)
            (cx, cy), (rw, rh), _ = cv2.minAreaRect(np.stack([xs, ys], 1).astype(np.float32))
            lo, hi = sorted([max(rw, 1), max(rh, 1)])
            if hi / lo < 4.0 or hi < 0.08 * mn:
                continue
            if a / (rw * rh + 1e-6) < 0.45:          # לא קו עץ מפוזר
                continue
            out[lab == i] = 255
    return out


def detect_handles_v8(v8, fronts, scale, orig=None):
    """ידיות "כמו היום": במנוע היום (v8) החזית צבועה אחיד והידית נשארת – לכן הידית = מה שבולט מול הצבע
    האחיד בתוך כל חזית בהדמיית v8 (פוגות בשפה נדחות)."""
    lab = bgr8_to_lab(v8).astype(np.float32)
    orig_lab = bgr8_to_lab(orig).astype(np.float32) if orig is not None else None
    H, W = v8.shape[:2]
    out = np.zeros((H, W), np.uint8)
    for f in fronts:
        inner = _erode(f["mask"], max(2, 1.5 * scale))
        ii = inner > 0
        if ii.sum() < 50:
            continue
        ref = np.median(lab[ii], axis=0)
        dist = np.linalg.norm(lab - ref, axis=2)
        cand = ((dist > 9) & ii).astype(np.uint8)
        cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labs, st, _ = cv2.connectedComponentsWithStats(cand, 8)
        area_f = ii.sum()
        mn = min(f["wh"])
        for i in range(1, n):
            a = st[i, cv2.CC_STAT_AREA]
            if a < max(10, 3 * scale * scale) or a > 0.12 * area_f:
                continue
            comp = (labs == i).astype(np.uint8)
            ring = cv2.dilate(comp, np.ones((3, 3), np.uint8)) & (inner == 0)
            ys, xs = np.nonzero(comp)
            (cx, cy), (rw, rh), _ = cv2.minAreaRect(np.stack([xs, ys], 1).astype(np.float32))
            lo, hi = sorted([max(rw, 1), max(rh, 1)])
            if ring.sum() > 0.5 * hi:                   # צמוד לשפה לאורכו – קו פוגה
                continue
            if hi < 0.04 * mn and a < 30 * scale * scale:
                continue
            if orig_lab is not None:          # במנוע היום הידית נשארת כמו בצילום; ברק/כתם ש־v8 צבע – לא ידית
                cc = comp > 0
                if np.median(np.linalg.norm(lab[cc] - orig_lab[cc], axis=1)) > 8:
                    continue
            out[comp > 0] = 255
    return out


# ---------------------------------------------------------------- main render
class Magazine:
    def __init__(self, img, m, handles="auto"):
        t0 = time.time()
        self._m = m
        self.img = img
        self.H, self.W = img.shape[:2]
        self.scale = max(self.H, self.W) / 2016.0
        self.fronts, self.excl, keep = build_geometry(img, m)
        self.mask = np.zeros((self.H, self.W), np.uint8)
        self.cov = np.zeros((self.H, self.W), np.float32)
        for f in self.fronts:
            self.mask |= f["mask"]
            self.cov += f["cov"]
        self.cov = np.clip(self.cov, 0, 1)
        self.lin = bgr8_to_lin(img)
        self.Y = _luma(self.lin)
        if isinstance(handles, np.ndarray):
            hm = detect_handles_v8(handles, self.fronts, self.scale, img)
        elif handles == "auto":
            hm = detect_handles(self.Y, self.fronts, self.scale)
        else:
            hm = np.zeros_like(self.mask)
        if not isinstance(handles, np.ndarray):     # במסכה מ־v8 הידית כבר הדוקה – בלי הרחבה (אחרת נשארת הילה של העץ הישן)
            hm = cv2.dilate(hm, np.ones((3, 3), np.uint8), iterations=max(1, int(round(self.scale))))
        self.handles = (hm & self.mask)
        self.keep_handles = keep
        self._geometry_fields()
        self._light_field()
        self._highlights()
        self._grain()
        self.prep_seconds = time.time() - t0

    # -- gaps + AO + per-front inner regions
    def _geometry_fields(self):
        H, W = self.H, self.W
        g = max(1.0, 1.5 * self.scale)            # חצי רוחב פוגה בפיקסלים
        self.depth = np.ones((H, W), np.float32)
        for f in self.fronts:
            mk = f["mask"] > 0
            ys, xs = np.nonzero(mk)
            y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            sub = np.ones((y1 - y0, x1 - x0), np.float32)
            mn = min(f["wh"])
            for side, sh in zip(f["sides"], f["shared"]):
                d = _line_dist(self._m, side, y0, y1, x0, x1)
                if sh:
                    sub *= 1 - 0.72 * np.exp(-(d / g) ** 2)                 # הפוגה עצמה
                    sub *= 1 - 0.06 * np.exp(-d / max(2.0, 0.03 * mn))       # AO ליד פוגה
                else:
                    sub *= 1 - 0.035 * np.exp(-d / max(2.0, 0.025 * mn))     # AO בקצה חיצוני
            blk = self.depth[y0:y1, x0:x1]
            blk[mk[y0:y1, x0:x1]] = sub[mk[y0:y1, x0:x1]]
            f["inner"] = _erode(f["mask"], max(3, 0.06 * mn)) & (255 - self.handles)
            if f["inner"].sum() < 255 * 30:
                f["inner"] = _erode(f["mask"], 2) & (255 - self.handles)

    def _light_field(self):
        """שדה אור רציף לכל קבוצה מהצילום: קיטום בכל חזית (p15–p85) → טשטוש מנורמל → יחס לחציון הקבוצה."""
        lg = np.log(np.maximum(self.Y, 1e-4)).astype(np.float32)
        self.field = np.ones((self.H, self.W), np.float32)
        self.sigma = {}
        for grp in sorted(set(f["group"] for f in self.fronts)):
            fs = [f for f in self.fronts if f["group"] == grp]
            v = np.zeros_like(lg)
            w = np.zeros_like(lg)
            for f in fs:
                ii = f["inner"] > 0
                if ii.sum() < 20:
                    continue
                lo, hi = np.percentile(lg[ii], [15, 85])
                v[ii] = np.clip(lg[ii], lo, hi)
                w[ii] = 1.0
            mins = [min(f["wh"]) for f in fs]
            sigma = max(3.0, 0.30 * float(np.median(mins)))
            self.sigma[grp] = round(sigma, 1)
            F, den = _normconv(v, w, sigma)
            gm = np.zeros(self.mask.shape, bool)
            for f in fs:
                gm |= f["mask"] > 0
            # מישור גיבוי (לחזיתות בלי מספיק תמיכה בטשטוש)
            Fw, _ = _normconv(v, w, sigma * 3)
            F = np.where(den > 0.05, F, Fw)
            ref = np.median(F[gm])
            r = np.exp(np.clip(F - ref, np.log(0.5), np.log(1.6)))
            self.field[gm] = r[gm]

    def _highlights(self):
        """החזרים קיימים בצילום (חלון/מנורה על החזיתות הישנות): מה שבהיר בבירור ממגמת האור הרחבה של הקבוצה,
        אחרי החלקה שמעלימה סיבי עץ ונקודות. הצורה נשמרת (לא ממציאים החזרים); המבריק רק מחדד את השוליים שלה."""
        lg = np.log(np.maximum(self.Y, 1e-4)).astype(np.float32)
        self.spec = np.zeros_like(lg)
        mins = float(np.median([min(f["wh"]) for f in self.fronts]))
        for grp in sorted(set(f["group"] for f in self.fronts)):
            w = np.zeros_like(lg)
            for f in self.fronts:
                if f["group"] == grp:
                    w[(f["inner"] > 0)] = 1
            if w.sum() < 100:
                continue
            sm, _ = _normconv(lg, w, max(1.5, 0.03 * mins))         # בלי סיבים/נקודות
            trend, _ = _normconv(lg, w, max(4.0, 0.9 * mins))       # מגמת האור הרחבה
            R = np.clip(sm - trend, 0, 2.5) * w
            self.spec = np.maximum(self.spec, R)
        self.spec_energy = {f["id"]: float(self.spec[f["mask"] > 0].mean()) for f in self.fronts}

    def _grain(self):
        """רעש הצילום (60%), כמו v8 – כדי שהחזית תיראה כמו צילום ולא מילוי."""
        L = bgr8_to_lab(self.img)[..., 0].astype(np.float32)
        hp = L - cv2.GaussianBlur(L, (0, 0), 1.5)
        flat = np.abs(cv2.Laplacian(cv2.GaussianBlur(L, (0, 0), 3), cv2.CV_32F)) < 0.15
        sel = hp[flat & (self.mask == 0)]
        sig = 1.4826 * np.median(np.abs(sel - np.median(sel))) if sel.size > 500 else 0.8
        self.grain_sigma = float(np.clip(0.5 * sig, 0.2, 2.5))
        rng = np.random.default_rng(1234)
        self.grain_field = (rng.standard_normal((self.H, self.W)).astype(np.float32) * self.grain_sigma)

    # -- tile warp
    def _warp_tile(self, tile_lin):
        out = np.zeros((self.H, self.W, 3), np.float32)
        th, tw = tile_lin.shape[:2]
        for f in self.fronts:
            w, h = f["wh"]
            # קטע מהאריח ביחס הצלעות של החזית (בלי מתיחה של המרקם)
            if w >= h:
                cw, ch = tw, max(8, int(th * h / w))
            else:
                ch, cw = th, max(8, int(tw * w / h))
            src = np.array([[0, 0], [cw - 1, 0], [cw - 1, ch - 1], [0, ch - 1]], np.float32)
            Hm = cv2.getPerspectiveTransform(src, f["quad"])
            wt = cv2.warpPerspective(tile_lin[:ch, :cw], Hm, (self.W, self.H), flags=cv2.INTER_AREA,
                                     borderMode=cv2.BORDER_REFLECT)
            mk = f["mask"] > 0
            out[mk] = wt[mk]
        return out

    def render(self, tile_bgr, target_lab_by_group, version="c", neighbours=True, finish="acryl"):
        t0 = time.time()
        fin = FINISH[finish]
        s = S_LEVELS[version] * (fin["contrast"] if S_LEVELS[version] > 0 else 1)
        tile_lin = bgr8_to_lin(tile_bgr).astype(np.float32)
        base = self._warp_tile(tile_lin)
        tile_mean_lin = tile_lin.reshape(-1, 3).astype(np.float64).mean(0)
        mk = self.mask > 0
        light = np.power(self.field, s) if s > 0 else np.ones_like(self.field)
        # הגבר לכל קבוצה: יעד (Lab) ÷ הממוצע של האריח – כולל גוון האור של החדר (a*, b*)
        gain = np.ones((self.H, self.W, 3), np.float32)
        for grp, tlab in target_lab_by_group.items():
            gl = lab_to_lin(np.array(tlab, float)) / np.maximum(tile_mean_lin, 1e-6)
            for f in self.fronts:
                if f["group"] == grp:
                    gain[f["mask"] > 0] = gl
        pre = base * gain * (light * self.depth)[..., None]
        # צל מגע מתחת לידיות
        hand = ((self.handles > 0) | (self.keep_handles > 0)).astype(np.float32)
        if hand.any():
            off = max(1, int(round(3 * self.scale)))
            sh = np.zeros_like(hand)
            sh[off:] = hand[:-off]
            sh = cv2.GaussianBlur(sh, (0, 0), 1.6 * self.scale + 0.6)
            pre *= (1 - 0.22 * sh * (1 - hand))[..., None]
        if finish != "gloss":       # במט – ברק רך הוא חלק מהאור, ולכן לפני השוואת השכנות
            pre = pre + self._spec_layer(fin, version, gain)
        # אחידות בין שכנות: מכפלה אחת לכל חזית (נמדד על התמונה עצמה, 3 סבבים)
        kf = {f["id"]: 1.0 for f in self.fronts}
        if neighbours and s > 0:
            for _ in range(3):
                k2 = self._neighbour_factors(pre)
                if all(abs(v - 1) < 1e-4 for v in k2.values()):
                    break
                for f in self.fronts:
                    pre[f["mask"] > 0] *= k2[f["id"]]
                    kf[f["id"]] *= k2[f["id"]]
        new = pre
        dl_colour = self._dl_of(pre)
        if finish == "gloss":       # במבריק – ההחזרים הם השתקפות מעל הצבע (לא נכנסים לכלל ΔL של הגוון)
            new = new + self._spec_layer(fin, version, gain)
        lab = lin_to_lab(new[mk].astype(np.float64))
        lab[:, 0] += self.grain_field[mk]
        if fin["chroma"] > 0 and s > 0:      # מבריק: מעט יותר כרומה בצל
            boost = 1 + fin["chroma"] * np.clip(1 - light[mk], 0, 1) * 3
            lab[:, 1] *= boost
            lab[:, 2] *= boost
        newlin = lab_to_lin(lab)
        out_lin = self.lin.copy()
        out_lin[mk] = newlin
        out = self.img.copy()
        newpix = lin_to_bgr8(out_lin[mk]).astype(np.float32)
        cv_ = self.cov[mk][:, None]
        out[mk] = np.clip(np.round(newpix * cv_ + self.img[mk].astype(np.float32) * (1 - cv_)), 0, 255).astype(np.uint8)
        # ידיות מהצילום, עם שוליים רכים (רק בתוך המסכה)
        a = cv2.GaussianBlur((self.handles > 0).astype(np.float32), (0, 0), 0.7) * mk
        a = np.maximum(a, (self.handles > 0).astype(np.float32))
        a3 = a[..., None]
        out = np.where(a3 > 0, np.round(out * (1 - a3) + self.img * a3), out).astype(np.uint8)
        # assert: מחוץ למסכה – 0 פיקסלים שונים
        outside = np.any(out != self.img, axis=2) & ~mk
        assert int(outside.sum()) == 0, "pixels changed outside the mask"
        if version == "d":
            out = magazine_grade(out)
        return out, dict(seconds=round(time.time() - t0, 2), s=s, k=kf, dL_colour=dl_colour)

    def _neighbour_factors(self, pre):
        """מכפלה לכל חזית כך ש־ΔL (חציון אזור פנימי) ≤ 1.4 בין שכנות. הגרדיאנט שבתוך החזית נשמר."""
        Ls = {}
        for f in self.fronts:
            ii = f["inner"] > 0
            if ii.sum() < 10:
                ii = f["mask"] > 0
            Ls[f["id"]] = float(np.median(lin_to_lab(pre[ii].astype(np.float64))[:, 0]))
        nb = self.neighbours()
        k = {i: 1.0 for i in Ls}
        L = dict(Ls)
        for _ in range(60):
            worst = 0
            for i, j in nb:
                d = L[i] - L[j]
                if abs(d) > NEIGH_MAX_DL:
                    e = (abs(d) - NEIGH_MAX_DL) / 2 + 0.02
                    hi, lo = (i, j) if d > 0 else (j, i)
                    L[hi] -= e
                    L[lo] += e
                    worst = max(worst, abs(d))
            if worst == 0:
                break
        for i in Ls:   # ΔL → מכפלה ב־Y (נוסחת L*)
            k[i] = float(((L[i] + 16) / (Ls[i] + 16)) ** 3)
        return k

    def _spec_layer(self, fin, version, gain):
        """החזרים מהגימור – רק מה שקיים בצילום (ב־a: בלי, זו גרסת הביקורת השטוחה)."""
        z = np.zeros((self.H, self.W, 3), np.float32)
        if version == "a" or fin["k"] <= 0 or not self.spec.any():
            return z
        R = self.spec
        t0_, t1_ = fin.get("edge", (0.10, 0.45))
        x = np.clip((R - t0_) / (t1_ - t0_), 0, 1)
        shape = x * x * (3 - 2 * x)                      # smoothstep – שוליים חדים במבריק
        sp = cv2.GaussianBlur(shape * np.minimum(R, 1.2), (0, 0), fin["blur"] * self.scale)
        if fin.get("broad"):
            sp = sp + fin["broad"] / fin["k"] * cv2.GaussianBlur(R, (0, 0), 10 * self.scale)
        sp *= (self.mask > 0)
        return (fin["k"] * S_LEVELS[version]) * sp[..., None] * gain

    def _dl_of(self, pre):
        L = {}
        for f in self.fronts:
            ii = f["inner"] > 0
            if ii.sum() >= 10:
                L[f["id"]] = float(np.median(lin_to_lab(pre[ii].astype(np.float64))[:, 0]))
        d = [abs(L[i] - L[j]) for i, j in self.neighbours() if i in L and j in L]
        return round(max(d), 2) if d else 0.0

    def neighbours(self):
        if hasattr(self, "_nb"):
            return self._nb
        r = max(3, int(round(4 * self.scale)))
        dil = {f["id"]: cv2.dilate(f["mask"], np.ones((2 * r + 1, 2 * r + 1), np.uint8)) for f in self.fronts}
        nb = []
        ids = [f["id"] for f in self.fronts]
        big = {f["id"]: (f["inner"] > 0).sum() >= max(200, 60 * self.scale * self.scale) and f["kind"] not in ("underside", "rail", "frame")
               for f in self.fronts}
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                fa, fb = self.fronts[a], self.fronts[b]
                if big[ids[a]] and big[ids[b]] and (dil[ids[a]] & fb["mask"]).any():
                    nb.append((ids[a], ids[b]))
        self._nb = nb
        return nb

    # -- measurements
    def stats(self, out):
        lab = bgr8_to_lab(out)
        med = {}
        for f in self.fronts:
            ii = f["inner"] > 0
            if ii.sum() < 10:
                continue
            med[f["id"]] = np.median(lab[ii], axis=0)
        dl = [abs(med[i][0] - med[j][0]) for i, j in self.neighbours() if i in med and j in med]
        de = [de76(med[i], med[j]) for i, j in self.neighbours() if i in med and j in med]
        grp = {}
        for g in sorted(set(f["group"] for f in self.fronts)):
            pix = np.concatenate([lab[f["inner"] > 0] for f in self.fronts if f["group"] == g and f["id"] in med])
            grp[g] = [round(float(x), 2) for x in np.median(pix, axis=0)]
        return dict(neigh_dL_max=round(max(dl), 2) if dl else 0, neigh_dE_max=round(max(de), 2) if de else 0,
                    group_median_lab=grp)

    def texture_leak(self, out, flat):
        """דליפת מרקם ישן: אנרגיית תדר־ביניים (DoG 1.5–6 px) בתוך החזיתות, מול הגרסה השטוחה. 1.0 = אין דליפה."""
        def e(img):
            L = bgr8_to_lab(img)[..., 0].astype(np.float32)
            s = self.scale
            dog = cv2.GaussianBlur(L, (0, 0), 1.5 * s) - cv2.GaussianBlur(L, (0, 0), 6 * s)
            vals = []
            for f in self.fronts:
                ii = _erode(f["inner"], 6 * s) > 0
                if ii.sum() > 50:
                    vals.append(float(dog[ii].std()))
            return np.array(vals)
        a, b = e(out), e(flat)
        r = a / np.maximum(b, 1e-6)
        return dict(leak_median=round(float(np.median(r)), 3), leak_max=round(float(r.max()), 3))


def magazine_grade(img):
    """ד׳ – הבהרה עדינה של כל התמונה (חשיפה +7%, כתף רכה, מעט ניגוד). משנה גם פיקסלים מחוץ לחזיתות!"""
    lin = bgr8_to_lin(img)
    x = lin * 1.07
    x = np.where(x > 0.8, 0.8 + (x - 0.8) / (1 + (x - 0.8) / 0.25), x)   # כתף רכה – בלי שריפה
    L = lin_to_lab(x)
    L[..., 0] = 50 + (L[..., 0] - 50) * 1.03
    return lin_to_bgr8(lab_to_lin(L))


def group_targets_from_v8(mag, v8_img, paint):
    """היעד לכל קבוצה = חציון ה־Lab של v8 על החזיתות (הגוון באור החדר, כמו היום)."""
    if v8_img.shape[:2] != (mag.H, mag.W):
        v8_img = cv2.resize(v8_img, (mag.W, mag.H), interpolation=cv2.INTER_AREA)
    lab = bgr8_to_lab(v8_img)
    corner = np.zeros((mag.H, mag.W), bool)                   # תווית המספור בלוחות הישנים (פינה ימנית עליונה)
    corner[: int(0.16 * mag.H), int(0.84 * mag.W):] = True
    t = {}
    for g in sorted(set(f["group"] for f in mag.fronts)):
        sel = np.zeros((mag.H, mag.W), bool)
        for f in mag.fronts:
            if f["group"] == g:
                sel |= _erode(f["inner"], 2) > 0
        sel &= ~corner
        t[g] = [float(x) for x in np.median(lab[sel], axis=0)]
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photo"); ap.add_argument("map")
    ap.add_argument("--paint", default="AC18"); ap.add_argument("--materials", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--target"); ap.add_argument("--handles", default="auto")
    ap.add_argument("--tag", default=None)
    a = ap.parse_args()
    img = cv2.imread(a.photo)
    m = json.load(open(a.map, encoding="utf-8"))
    mag = Magazine(img, m, a.handles)
    tile = cv2.imread(os.path.join(a.materials, a.paint, "slab.png"))
    if a.target:
        tg = group_targets_from_v8(mag, cv2.imread(a.target), a.paint)
    else:
        tg = {g: list(PAINTS[a.paint][2]) for g in set(f["group"] for f in mag.fronts)}
    os.makedirs(a.out, exist_ok=True)
    tag = a.tag or os.path.splitext(os.path.basename(a.photo))[0] + "_" + a.paint
    for v in "abcd":
        out, info = mag.render(tile, tg, v)
        cv2.imwrite(os.path.join(a.out, "%s_%s.jpg" % (tag, v)), out, [cv2.IMWRITE_JPEG_QUALITY, 93])
        print(v, info["seconds"], mag.stats(out))


if __name__ == "__main__":
    main()
