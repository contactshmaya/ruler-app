# -*- coding: utf-8 -*-
"""מנוע 26 (תור 1118/1120, יובל 23.11 11:36 "שחור בלבד"): כפתור עגול 8059 (44 מ״מ, יעד פרזול) על שייקר / שייקר צר.
מצויר על ההדמיה הגמורה (בלי רינדור נוסף) – export_web.render_job, KNOB_SHAKER.
המיקום (מתכנן v2.1 במפרט של מנהל 18): דלת תחתונה – פינה עליונה בצד הפתיחה, על הסטייל · דלת עליונה – פינה תחתונה ·
מגירה – מרכז הרייל העליון · גבוהה – בגובה ~1 מ' מהרצפה.  הצד = handle_plan (כמו ידית המוט)."""
import numpy as np, cv2
import render as R

FINISH = {"black": dict(rgb=(0.035, 0.035, 0.037), spec=0.10, rough=0.55),
          "nickel": dict(rgb=(0.50, 0.50, 0.48), spec=0.45, rough=0.30),
          "gold": dict(rgb=(0.55, 0.40, 0.17), spec=0.45, rough=0.30)}
KNOB_MM = 44.0


def prep_for(img, spec, style, hmode="bar"):
    spec = R._keep_original(img, spec)
    if R.SEAM_REFINE:
        from geom import refine_seams
        spec = refine_seams(spec, img)
    if R.EDGE_SNAP > 0:
        from geom import snap_edges
        spec = snap_edges(spec, img, R.EDGE_SNAP)
    return R._prepared(img, spec, style, hmode)


_MEMO = {}


def positions_for(img, spec_path, style, frame_mm=45.0):
    """[(q, W, H, u, v)] per (map, style) – בלי צבע, פעם אחת לכל תהליך"""
    import os
    from geom import load
    key = (spec_path, os.path.getmtime(spec_path), style, img.shape)
    if key not in _MEMO:
        import render as _R
        saved = _R.HANDLE_PLAN
        try:
            _R.HANDLE_PLAN = False                              # הכפתור: על כל חזית (גם עליונות) – לא מתכנן המוט
            prep = prep_for(img, load(spec_path), style, "bar")
        finally:
            _R.HANDLE_PLAN = saved
        _MEMO.clear()
        _MEMO[key] = [(np.asarray(r["q"], np.float32), W, H, u, v) for r, W, H, u, v in positions(prep, frame_mm)]
    return _MEMO[key]


def positions(prep, frame_mm=45.0):
    plan = prep["info"].get("handles_plan") or {}
    out = []
    for r in prep["recs"]:
        fid = r["f"]["id"]
        p = plan.get(fid)
        if not p or r.get("virt"):
            continue
        W, H = p["size_mm"]
        role, sd = p.get("role", ""), p.get("side", "C")
        kind = r["f"].get("kind")
        fr = R.shaker_frame_mm(W, H, "drawer" if kind == "drawer" else "door", frame_mm)
        st, ra = (fr if fr else (min(frame_mm, W / 2), min(frame_mm, H / 2)))
        flap = str(fid).upper().startswith("FLAP") or (W >= R.FLAP_RATIO * H and role in ("wall", "tall"))
        appl = kind == "appliance" or r["f"].get("ref") == "dishwasher" or r["f"].get("_was_appliance")
        if kind == "drawer" or role == "drawer":                           # מגירה: מרכז החזית (הרייל צר מ־44 מ״מ)
            u, v = W / 2.0, H / 2.0
        elif appl or p.get("horizontal"):                                  # מדיח משולב: מרכז הרייל העליון
            u, v = W / 2.0, max(ra / 2.0, KNOB_MM / 2.0 + 4)
        elif flap:                                                          # קלפה: מרכז הרייל התחתון
            u, v = W / 2.0, H - (ra / 2.0 if fr else H / 2.0)
        else:
            if role == "tall" and H < 1000:                                 # שורה עליונה מעל מקרר = עליון
                role = "wall"
            u = st / 2.0 if sd == "L" else (W - st / 2.0 if sd == "R" else W / 2.0)
            if "wall" in role or role in ("upper", "top_row"):
                v = H - 80.0
            elif "tall" in role:
                v = max(80.0, H - 1000.0)
            else:
                v = 80.0
        out.append((r, W, H, u, v))
    return out


def draw(final_bgr, prep=None, finish="black", frame_mm=45.0, shadow=0.45, items=None, scale=1.0):
    """final_bgr: the finished render (uint8).  items = positions_for(...) (or prep -> positions); scale = final / work
    width.  Returns (a copy with the knobs, how many)."""
    f = final_bgr.astype(np.float32) / 255.0
    lin = np.power(f, 2.2)
    Fi = FINISH[finish]
    base = np.power(np.array(Fi["rgb"][::-1], np.float32), 1.0)          # linear BGR albedo
    if items is None:
        items = [(np.asarray(r["q"], np.float32), W, H, u, v) for r, W, H, u, v in positions(prep, frame_mm)]
    for q0, W, H, u, v in items:
        q = (q0 * float(scale)).astype(np.float32)
        Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [W, 0], [W, H], [0, H]]), q)
        Rk = KNOB_MM / 2.0
        box = np.float32([[u - 1.6 * Rk, v - 1.6 * Rk], [u + 1.6 * Rk, v - 1.6 * Rk], [u + 1.6 * Rk, v + 2.4 * Rk], [u - 1.6 * Rk, v + 2.4 * Rk]])
        pb = cv2.perspectiveTransform(box[None], Hm)[0]
        x0, y0 = np.floor(pb.min(0)).astype(int) - 2
        x1, y1 = np.ceil(pb.max(0)).astype(int) + 2
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, lin.shape[1]), min(y1, lin.shape[0])
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        SS = 4
        ys, xs = np.mgrid[y0:y1:1.0 / SS, x0:x1:1.0 / SS]
        pts = np.stack([xs.ravel() + 0.5 / SS, ys.ravel() + 0.5 / SS], 1).astype(np.float32)
        mm = cv2.perspectiveTransform(pts[None], np.linalg.inv(Hm))[0]
        du, dv = (mm[:, 0] - u) / Rk, (mm[:, 1] - v) / Rk
        rr = np.sqrt(du ** 2 + dv ** 2)
        a = np.clip((1.0 - rr) * 14.0, 0, 1)                             # the knob's disc (AA)
        z = np.sqrt(np.clip(1 - np.minimum(rr, 1) ** 2, 0, 1)) * 0.55 + 0.45  # a low dome
        nx, ny, nz = du * 0.55, dv * 0.55, z
        nn = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2)
        nx, ny, nz = nx / nn, ny / nn, nz / nn
        lx, ly, lz = -0.25, -0.75, 0.62                                  # light: above, a little left, toward us
        lam = np.clip(nx * lx + ny * ly + nz * lz, 0, 1)
        hx, hy, hz = lx, ly, lz + 1.0
        hn = np.sqrt(hx * hx + hy * hy + hz * hz)
        sp = np.clip((nx * hx + ny * hy + nz * hz) / hn, 0, 1) ** (8 / Fi["rough"])
        rim = np.clip((rr - 0.86) / 0.14, 0, 1) * 0.55                    # the edge turns away
        shade = (0.22 + 0.78 * lam) * (1 - rim)
        sdu, sdv = du, dv - 0.42                                          # the shadow: down from the light, soft
        srr = np.sqrt(sdu ** 2 + sdv ** 2)
        sh = np.clip((1.35 - srr) / 0.6, 0, 1) * (1 - a)
        def down(x):
            return x.reshape(ys.shape).reshape(y1 - y0, SS, x1 - x0, SS).mean((1, 3))
        A, S, SP, SH = down(a), down(shade), down(sp), down(sh)
        patch = lin[y0:y1, x0:x1]
        ref = float(np.median(patch[(SH < 0.02) & (A < 0.02)].mean(-1))) if ((SH < 0.02) & (A < 0.02)).any() else 0.5
        illum = np.clip(ref / max(np.median(lin.mean(-1)), 1e-3), 0.55, 1.25)
        col = base[None, None, :] * S[..., None] * illum + Fi["spec"] * SP[..., None] * illum
        patch = patch * (1 - shadow * SH[..., None])
        lin[y0:y1, x0:x1] = patch * (1 - A[..., None]) + np.clip(col, 0, 1) * A[..., None]
    return np.clip(np.power(np.clip(lin, 0, 1), 1 / 2.2) * 255 + 0.5, 0, 255).astype(np.uint8), len(items)
