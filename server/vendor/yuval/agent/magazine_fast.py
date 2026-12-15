# -*- coding: utf-8 -*-
r"""מנוע 2 – "חזית מגזין" מהיר (13.11.2026). סביבת ניסוי בלבד; לא נוגע במנוע החי.

אותו צינור כמו magazine.py (גרסה ג׳ = אור מלא, גימור מט – בלי מבריק), אבל:
  * כל מה שלא תלוי בגוון מחושב פעם אחת לתמונה (מסכות, שדה האור, פוגות/AO, צל ידיות, ברק המט, גרעין, שכנות).
  * לכל גוון: warp של האריח רק בתיבה של כל חזית (לא על כל התמונה) + חשבון וקטורי float32 רק על
    פיקסלי המסכה (מערך שטוח) + טבלאות המרה (LUT) במקום pow על כל פיקסל.
  * גוונים במקביל (threads).
  * התוצאה זהה לגרסה הקודמת (נמדד: ראו README).
הרצה:  python magazine_fast.py <photo.jpg> <map.json> --materials <materials> --out <תיקייה> [--paints AC18,P622] [--styles slab,shaker]
"""
import argparse, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import magazine as M  # noqa: E402
from colorx import PAINTS, M_RGB2XYZ, M_XYZ2RGB, WHITE, lab_to_lin  # noqa: E402

cv2.setNumThreads(1)          # המקביליות היא בין גוונים

# ---------------------------------------------------------------- LUTs
_S2L = np.where(np.arange(256) / 255.0 <= 0.04045, np.arange(256) / 255.0 / 12.92,
                ((np.arange(256) / 255.0 + 0.055) / 1.055) ** 2.4).astype(np.float32)
_Q = 65535
_q = np.arange(_Q + 1) / _Q
_L2S8 = np.clip(np.round(np.where(_q <= 0.0031308, _q * 12.92, 1.055 * np.power(_q, 1 / 2.4) - 0.055) * 255), 0, 255).astype(np.uint8)
_D = 6.0 / 29
_RGB2XYZn = (M_RGB2XYZ / WHITE[:, None]).T.astype(np.float32)          # rgb @ this = xyz/white
_XYZn2RGB = (M_XYZ2RGB * WHITE[None, :]).T.astype(np.float32)          # (xyz/white) @ this = rgb
_LUMA = np.array([0.2126729, 0.7151522, 0.0721750], np.float32)


def lin_fast(bgr):
    """uint8 BGR → lin RGB float32 (טבלה)."""
    return _S2L[bgr[..., ::-1]]


def to_srgb8(lin):
    """lin RGB float32 → uint8 RGB (טבלה של 65536)."""
    q = np.clip(lin * _Q + 0.5, 0, _Q).astype(np.int32)
    return _L2S8[q]


def _f32(t):
    return np.where(t > _D ** 3, np.cbrt(t), t / (3 * _D * _D) + 4.0 / 29).astype(np.float32)


def _finv32(t):
    return np.where(t > _D, t * t * t, 3 * _D * _D * (t - 4.0 / 29)).astype(np.float32)


def L_of_Y(Y):
    Y = np.asarray(Y, np.float64)
    return 116 * np.where(Y > _D ** 3, np.cbrt(Y), Y / (3 * _D * _D) + 4 / 29) - 16


def lab_fast(bgr):
    lin = lin_fast(bgr)
    f = _f32(lin @ _RGB2XYZn)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _bbox(mk):
    ys = np.flatnonzero(mk.any(1)); xs = np.flatnonzero(mk.any(0))
    return ys[0], ys[-1] + 1, xs[0], xs[-1] + 1


# ---------------------------------------------------------------- handles (v8) – per bbox
def detect_handles_v8_fast(v8, fronts, scale, orig):
    H, W = v8.shape[:2]
    out = np.zeros((H, W), np.uint8)
    for f in fronts:
        y0, y1, x0, x1 = _bbox(f["mask"] > 0)
        mg = int(max(2, 1.5 * scale)) + 4          # שוליים – כדי שהכרסום ליד שפת התיבה יהיה כמו בתמונה המלאה
        y0, y1, x0, x1 = max(0, y0 - mg), min(H, y1 + mg), max(0, x0 - mg), min(W, x1 + mg)
        inner = M._erode(f["mask"][y0:y1, x0:x1], max(2, 1.5 * scale))
        ii = inner > 0
        if ii.sum() < 50:
            continue
        lab = lab_fast(v8[y0:y1, x0:x1])
        olab = lab_fast(orig[y0:y1, x0:x1])
        ref = np.median(lab[ii], axis=0)
        dist = np.sqrt(((lab - ref) ** 2).sum(-1))
        cand = ((dist > 9) & ii).astype(np.uint8)
        cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labs, st, _ = cv2.connectedComponentsWithStats(cand, 8)
        area_f = ii.sum()
        mn = min(f["wh"])
        for i in range(1, n):
            a = st[i, cv2.CC_STAT_AREA]
            if a < max(10, 3 * scale * scale) or a > 0.12 * area_f:
                continue
            bx, by, bw, bh = st[i, 0], st[i, 1], st[i, 2], st[i, 3]
            sl = (slice(max(0, by - 1), by + bh + 1), slice(max(0, bx - 1), bx + bw + 1))
            comp = (labs[sl] == i).astype(np.uint8)
            ring = cv2.dilate(comp, np.ones((3, 3), np.uint8)) & (inner[sl] == 0)
            ys, xs = np.nonzero(comp)
            (cx, cy), (rw, rh), _ = cv2.minAreaRect(np.stack([xs, ys], 1).astype(np.float32))
            lo, hi = sorted([max(rw, 1), max(rh, 1)])
            if ring.sum() > 0.5 * hi:
                continue
            if hi < 0.04 * mn and a < 30 * scale * scale:
                continue
            cc = comp > 0
            if np.median(np.sqrt(((lab[sl][cc] - olab[sl][cc]) ** 2).sum(-1))) > 8:
                continue
            out[y0:y1, x0:x1][sl][cc] = 255
    return out


# ---------------------------------------------------------------- engine
class MagazineFast(M.Magazine):
    """הכנה לתמונה (פעם אחת) + render(tile, targets) מהיר לכל גוון."""

    def __init__(self, img, m, handles="auto", finishes=("acryl", "polymer")):
        t0 = time.time()
        self._m = m
        self.img = img
        self.H, self.W = img.shape[:2]
        self.scale = max(self.H, self.W) / 2016.0
        self.fronts, self.excl, keep = M.build_geometry(img, m)
        self.mask = np.zeros((self.H, self.W), np.uint8)
        self.cov = np.zeros((self.H, self.W), np.float32)
        for f in self.fronts:
            self.mask |= f["mask"]
            self.cov += f["cov"]
            f.pop("cov", None)
        self.cov = np.clip(self.cov, 0, 1)
        self.lin = lin_fast(img)
        self.Y = (self.lin @ _LUMA).astype(np.float64)
        if isinstance(handles, np.ndarray):
            hm = detect_handles_v8_fast(handles, self.fronts, self.scale, img)
        elif handles == "auto":
            hm = M.detect_handles(self.Y, self.fronts, self.scale)
            hm = cv2.dilate(hm, np.ones((3, 3), np.uint8), iterations=max(1, int(round(self.scale))))
        else:
            hm = np.zeros_like(self.mask)
        self.handles = (hm & self.mask)
        self.keep_handles = keep
        self._geometry_fields()
        self._light_field()
        self._highlights()
        self._grain_fast()
        self._flatten(finishes)
        self.prep_seconds = time.time() - t0

    def _grain_fast(self):
        L = (116 * _f32(self.lin @ _LUMA) - 16).astype(np.float32)     # L* תלוי רק ב־Y
        hp = L - cv2.GaussianBlur(L, (0, 0), 1.5)
        flat = np.abs(cv2.Laplacian(cv2.GaussianBlur(L, (0, 0), 3), cv2.CV_32F)) < 0.15
        sel = hp[flat & (self.mask == 0)]
        sig = 1.4826 * np.median(np.abs(sel - np.median(sel))) if sel.size > 500 else 0.8
        self.grain_sigma = float(np.clip(0.5 * sig, 0.2, 2.5))
        rng = np.random.default_rng(1234)
        self.grain_field = (rng.standard_normal((self.H, self.W)).astype(np.float32) * self.grain_sigma)

    def _flatten(self, finishes):
        """כל השדות שלא תלויים בגוון → מערכים שטוחים על פיקסלי המסכה."""
        H, W = self.H, self.W
        mk = self.mask > 0
        self.idx = np.flatnonzero(mk)
        pos = np.full(H * W, -1, np.int64)
        pos[self.idx] = np.arange(self.idx.size)
        self.groups = sorted(set(f["group"] for f in self.fronts))
        gid = np.zeros(self.idx.size, np.int8)
        for f in self.fronts:
            m_ = f["mask"] > 0
            y0, y1, x0, x1 = _bbox(m_)
            ly, lx = np.nonzero(m_[y0:y1, x0:x1])
            f["bbox"] = (y0, y1, x0, x1)
            f["ly"], f["lx"] = ly, lx
            f["pos"] = pos[(ly + y0) * W + (lx + x0)]
            ii = np.flatnonzero((f["inner"] > 0).ravel())
            if ii.size < 10:
                ii = np.flatnonzero(m_.ravel())
            f["ipos"] = pos[ii]
        for gi, g in enumerate(self.groups):      # כמו magazine.render: לפי סדר הקבוצות (פס/מסגרת חופפים – הקבוצה האחרונה גוברת)
            for f in self.fronts:
                if f["group"] == g:
                    gid[f["pos"]] = gi
        self.gid = gid
        # צל מגע מתחת לידיות (כמו magazine.render)
        hand = ((self.handles > 0) | (self.keep_handles > 0)).astype(np.float32)
        hs = np.ones((H, W), np.float32)
        if hand.any():
            off = max(1, int(round(3 * self.scale)))
            sh = np.zeros_like(hand)
            sh[off:] = hand[:-off]
            sh = cv2.GaussianBlur(sh, (0, 0), 1.6 * self.scale + 0.6)
            hs = 1 - 0.22 * sh * (1 - hand)
        self.depth_f = (self.depth * hs).ravel()[self.idx].astype(np.float32)
        self.field_f = self.field.ravel()[self.idx].astype(np.float32)
        # ברק מט (רך, מהחזרים שקיימים בצילום) – הצורה לכל גימור; מוכפל ב־gain לכל גוון
        self.spec_f = {}
        for fin in finishes:
            fp = M.FINISH[fin]
            if fp["k"] <= 0 or not self.spec.any():
                self.spec_f[fin] = None
                continue
            R = self.spec
            t0_, t1_ = fp.get("edge", (0.10, 0.45))
            x = np.clip((R - t0_) / (t1_ - t0_), 0, 1)
            shape = x * x * (3 - 2 * x)
            sp = cv2.GaussianBlur((shape * np.minimum(R, 1.2)).astype(np.float32), (0, 0), fp["blur"] * self.scale)
            self.spec_f[fin] = (fp["k"] * sp.ravel()[self.idx]).astype(np.float32)
        self.grain_f = self.grain_field.ravel()[self.idx]
        self.cov_f = self.cov.ravel()[self.idx][:, None]
        img_f = self.img.reshape(-1, 3)[self.idx][:, ::-1].astype(np.float32)          # RGB
        self.img_f = img_f
        a = cv2.GaussianBlur((self.handles > 0).astype(np.float32), (0, 0), 0.7) * mk
        a = np.maximum(a, (self.handles > 0).astype(np.float32))
        self.alpha_f = a.ravel()[self.idx][:, None].astype(np.float32)
        self.nb = self.neighbours()
        self.fid = {f["id"]: i for i, f in enumerate(self.fronts)}
        # לשחרר זיכרון שלא צריך יותר
        for f in self.fronts:
            f.pop("inner", None)
        del self.grain_field

    # -- per shade
    def _warp_tile_f(self, tile_lin):
        base = np.zeros((self.idx.size, 3), np.float32)
        th, tw = tile_lin.shape[:2]
        for f in self.fronts:
            w, h = f["wh"]
            if w >= h:
                cw, ch = tw, max(8, int(th * h / w))
            else:
                ch, cw = th, max(8, int(tw * w / h))
            y0, y1, x0, x1 = f["bbox"]
            src = np.array([[0, 0], [cw - 1, 0], [cw - 1, ch - 1], [0, ch - 1]], np.float32)
            Hm = cv2.getPerspectiveTransform(src, f["quad"] - np.array([x0, y0], np.float32))
            wt = cv2.warpPerspective(tile_lin[:ch, :cw], Hm, (x1 - x0, y1 - y0), flags=cv2.INTER_AREA,
                                     borderMode=cv2.BORDER_REFLECT)
            base[f["pos"]] = wt[f["ly"], f["lx"]]
        return base

    def render_fast(self, tile_bgr, targets, finish="acryl", version="c", neighbours=True, tile_lin=None):
        t0 = time.time()
        s = M.S_LEVELS[version]
        if tile_lin is None:
            tile_lin = lin_fast(tile_bgr)
        base = self._warp_tile_f(tile_lin)
        tile_mean = tile_lin.reshape(-1, 3).astype(np.float64).mean(0)
        G = np.ones((len(self.groups), 3), np.float32)
        for g, tlab in targets.items():
            if g in self.groups:
                G[self.groups.index(g)] = lab_to_lin(np.array(tlab, float)) / np.maximum(tile_mean, 1e-6)
        gain = G[self.gid]
        shade = (np.power(self.field_f, s) if s > 0 else 1.0) * self.depth_f
        inner = base * shade[:, None]
        sp = self.spec_f.get(finish)
        if sp is not None and version != "a":
            inner += (M.S_LEVELS[version] * sp)[:, None]
        pre = inner * gain
        if neighbours and s > 0:
            for _ in range(3):
                Y = pre @ _LUMA
                Ls = {f["id"]: float(L_of_Y(np.median(Y[f["ipos"]]))) for f in self.fronts}
                k2 = self._factors_from_L(Ls)
                if all(abs(v - 1) < 1e-4 for v in k2.values()):
                    break
                for f in self.fronts:
                    pre[f["pos"]] *= np.float32(k2[f["id"]])
        # גרעין ב־L* (a*, b* קבועים ⇒ הזזה שווה של fx, fy, fz)
        fxyz = _f32(pre @ _RGB2XYZn)
        fxyz += (self.grain_f / 116.0)[:, None]
        newlin = _finv32(fxyz) @ _XYZn2RGB
        newpix = to_srgb8(newlin).astype(np.float32)
        o = np.clip(np.round(newpix * self.cov_f + self.img_f * (1 - self.cov_f)), 0, 255)
        o = np.where(self.alpha_f > 0, np.round(o * (1 - self.alpha_f) + self.img_f * self.alpha_f), o)
        out = self.img.copy()
        out.reshape(-1, 3)[self.idx] = o[:, ::-1].astype(np.uint8)
        return out, dict(seconds=round(time.time() - t0, 3))

    def _factors_from_L(self, Ls):
        L = dict(Ls)
        for _ in range(60):
            worst = 0
            for i, j in self.nb:
                d = L[i] - L[j]
                if abs(d) > M.NEIGH_MAX_DL:
                    e = (abs(d) - M.NEIGH_MAX_DL) / 2 + 0.02
                    hi, lo = (i, j) if d > 0 else (j, i)
                    L[hi] -= e
                    L[lo] += e
                    worst = max(worst, abs(d))
            if worst == 0:
                break
        return {i: float(((L[i] + 16) / (Ls[i] + 16)) ** 3) for i in Ls}

    def render_many(self, jobs, workers=2):
        """jobs: list of (key, tile_bgr, targets, finish). מחזיר {key: (out, info)}. הראשון מוחזר ראשון (callback)."""
        with ThreadPoolExecutor(workers) as ex:
            futs = {k: ex.submit(self.render_fast, t, tg, fin) for k, t, tg, fin in jobs}
            return {k: f.result() for k, f in futs.items()}


def catalog_targets(mag, paint):
    return {g: list(PAINTS[paint][2]) for g in mag.groups}


def group_targets_from_v8_fast(mag, v8_img):
    """כמו magazine.group_targets_from_v8 – רק על פיקסלי המסכה."""
    if v8_img.shape[:2] != (mag.H, mag.W):
        v8_img = cv2.resize(v8_img, (mag.W, mag.H), interpolation=cv2.INTER_AREA)
    corner = np.zeros((mag.H, mag.W), bool)
    corner[: int(0.16 * mag.H), int(0.84 * mag.W):] = True
    t = {}
    for gi, g in enumerate(mag.groups):
        sel = np.zeros(mag.H * mag.W, bool)
        for f in mag.fronts:
            if f["group"] == g:
                sel[mag.idx[f["ipos"]]] = True
        sel = M._erode(sel.reshape(mag.H, mag.W).astype(np.uint8) * 255, 2) > 0
        sel &= ~corner
        t[g] = [float(x) for x in np.median(lab_fast(v8_img[sel][None])[0], axis=0)]
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photo"); ap.add_argument("map")
    ap.add_argument("--materials", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--paints", default=",".join(PAINTS)); ap.add_argument("--styles", default="slab,shaker")
    ap.add_argument("--handles", default="auto", help="auto | off | <v8.jpg> (מסכת ידיות כמו היום)")
    a = ap.parse_args()
    T0 = time.time()
    img = cv2.imread(a.photo)
    m = json.load(open(a.map, encoding="utf-8"))
    h = a.handles if a.handles in ("auto", "off") else cv2.imread(a.handles)
    mag = MagazineFast(img, m, h)
    os.makedirs(a.out, exist_ok=True)
    stem = os.path.splitext(os.path.basename(a.photo))[0]
    first = None
    for style in a.styles.split(","):
        for p in a.paints.split(","):
            out, info = mag.render_fast(cv2.imread(os.path.join(a.materials, p, style + ".png")), catalog_targets(mag, p), PAINTS[p][1])
            cv2.imwrite(os.path.join(a.out, "%s_%s_%s.jpg" % (stem, p, style)), out, [cv2.IMWRITE_JPEG_QUALITY, 92])
            if first is None:
                first = time.time() - T0
    print("prep %.2fs · first %.2fs · all %.2fs" % (mag.prep_seconds, first, time.time() - T0))


if __name__ == "__main__":
    main()
