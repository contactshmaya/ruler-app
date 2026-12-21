__version__ = "T10b"
"""
Shadow-safe recolouring - the core renderer (port of experiment/recolor.py v2, vertical-agnostic).

    render(image_bgr, ref_map, target_hex, pack) -> (out_bgr, paint_mask, info)

T1 changes against v2:
  * Perimeter shrink scales with the photo's long side (engine.masks.erode_px_for): 2 px at 2016 px, 1 px on small
    photos (t1311 1062 px, l1234 640 px, l1351 447 px) where a fixed 2 px left a visible unpainted line.
  * 1 px interior anti-aliasing: the outermost `aa_px` ring of the hard mask is alpha-blended (alpha = d/(aa_px+1),
    d = L2 distance to the mask edge), so the paint edge is soft but NOTHING outside the hard mask changes.
  * All parameters come from the rule-pack; the exterior-bleed assertion is engine.qa.assert_no_bleed.
With pack edges {"erode_scale": false, "aa_px": 0} the output is pixel-identical to v2 (tests/test_parity_v2.py).
T10b: with pack handles.paint_over (D-185) the shading under a detected handle is filled from the door around it
(inpaint of the lightness), so the handle is painted over instead of cut out.
"""
import cv2
import numpy as np

from .masks import build_mask
from .qa import assert_no_bleed


# ---------------------------------------------------------------- colour helpers
def hex_to_lab(hex_):
    h = hex_.lstrip("#")
    bgr = np.array([[[int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)]]], np.float32) / 255.0
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)[0, 0]


def to_lab(img):
    return cv2.cvtColor(img.astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)


def from_lab(lab):
    return np.clip(np.round(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR) * 255.0), 0, 255).astype(np.uint8)


def L_to_Y(L):
    L = np.asarray(L, np.float64)
    f = (L + 16.0) / 116.0
    return np.where(L > 8.0, f ** 3, L / 903.3)


def Y_to_L(Y):
    Y = np.asarray(Y, np.float64)
    return np.where(Y > 0.008856, 116.0 * np.cbrt(Y) - 16.0, 903.3 * Y)


# ---------------------------------------------------------------- materials / exposure
def material_clusters(Y, fronts, final, split):
    meds = []
    for fid, qm in fronts:
        m = qm & final
        if m.sum() >= 30:
            meds.append((float(np.median(Y[m])), fid, m))
    meds.sort(key=lambda t: t[0])
    groups, cur = [], []
    for t in meds:
        if cur and t[0] > split * cur[-1][0]:
            groups.append(cur)
            cur = []
        cur.append(t)
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        m = np.zeros_like(final)
        for _, _, mm in g:
            m |= mm
        out.append({"ids": [fid for _, fid, _ in g], "mask": m, "Y_med": float(np.median(Y[m])), "px": int(m.sum())})
    return out


def masked_blur(v, m, sigma):
    num = cv2.GaussianBlur(np.where(m, v, 0).astype(np.float32), (0, 0), sigma)
    den = cv2.GaussianBlur(m.astype(np.float32), (0, 0), sigma)
    return num / np.maximum(den, 1e-4)


def interior_alpha(mask, aa_px, soften_image_border=False):
    """1.0 deep inside, d/(aa_px+1) on the outermost aa_px ring, 0 outside. Never > 0 outside the mask.
    The photo frame is not an edge: unless soften_image_border, the mask is edge-padded so no ring forms there."""
    if aa_px <= 0:
        return mask.astype(np.float32)
    pad = 0 if soften_image_border else aa_px + 1
    m = cv2.copyMakeBorder(mask.astype(np.uint8), pad, pad, pad, pad, cv2.BORDER_REPLICATE) if pad else \
        mask.astype(np.uint8)
    d = cv2.distanceTransform(m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    d = d[pad:pad + mask.shape[0], pad:pad + mask.shape[1]] if pad else d
    return np.where(mask, np.clip(d / (aa_px + 1.0), 0.0, 1.0), 0.0).astype(np.float32)


def fill_shading(Y, L, region, radius=5):
    """D-185 paint over handles: the lightness inside `region` is inpainted from around it (Telea), so the recoloured
    front shows no handle. Only `region` changes; returns a new Y."""
    ys, xs = np.nonzero(region)
    H, W = region.shape
    m = 3 * radius
    y0, y1, x0, x1 = max(0, ys.min() - m), min(H, ys.max() + m + 1), max(0, xs.min() - m), min(W, xs.max() + m + 1)
    L8 = np.clip(np.round(L[y0:y1, x0:x1] * 2.55), 0, 255).astype(np.uint8)
    r = region[y0:y1, x0:x1]
    fil = cv2.inpaint(L8, r.astype(np.uint8), radius, cv2.INPAINT_TELEA).astype(np.float32) / 2.55
    out = Y.copy()
    sub = out[y0:y1, x0:x1]
    sub[r] = L_to_Y(fil[r]).astype(np.float32)
    return out


# ---------------------------------------------------------------- render
def render(image_bgr, ref_map, target_hex, pack):
    sp = pack["shading"]
    lab = to_lab(image_bgr)
    final_mask, fronts, info = build_mask(image_bgr, lab, ref_map, pack)
    out = image_bgr.copy()
    info["painted_px"] = int(final_mask.sum())
    if not final_mask.any():
        assert_no_bleed(image_bgr, out, final_mask)
        return out, final_mask, info
    H, W = final_mask.shape
    Y = L_to_Y(lab[..., 0]).astype(np.float32)
    over = (info.get("_aux") or {}).get("handles_over")
    if over is not None and over.any():
        Y = fill_shading(Y, lab[..., 0], over)
    Lt, at, bt = (float(v) for v in hex_to_lab(target_hex))
    Yt = float(L_to_Y(Lt))

    clusters = material_clusters(Y, fronts, final_mask, sp["material_split"])
    main = max(clusters, key=lambda c: c["px"])
    refl = (ref_map.get("config") or {}).get("reflectance")
    illum = float(np.clip(main["Y_med"] / refl, *sp["illum_range"])) if refl else 1.0
    Y_base = Yt * illum if refl else Yt

    s = np.zeros((H, W), np.float32)
    for c in clusters:
        s[c["mask"]] = np.log2(np.maximum(Y[c["mask"]], 1e-5) / max(c["Y_med"], 1e-5))
    cover = np.zeros_like(final_mask)
    for c in clusters:
        cover |= c["mask"]
    s_low = masked_blur(s, cover, max(2.0, sp["shading_sigma"] * max(H, W)))
    s = s_low + sp["texture_gain"] * (s - s_low)
    s = np.where(s < sp["knee"], sp["knee"] + (s - sp["knee"]) * sp["slope"], s)
    s = np.clip(s, sp["floor"], sp["ceil"])
    sm = s[final_mask]
    Y_out = Y_base * np.exp2(sm)
    L_out = np.clip(Y_to_L(Y_out), 0, 100)
    k = np.clip(np.cbrt(Y_out / Yt), 0, 1.3)
    deep = np.clip((sp["knee"] - sm) / (sp["knee"] - sp["floor"]), 0, 1)
    k *= 1 - (1 - sp["chroma_min"]) * deep
    lab_m = lab.copy()
    lab_m[final_mask] = np.stack([L_out, at * k, bt * k], -1).astype(np.float32)
    rec = from_lab(lab_m)

    aa = int(pack["edges"].get("aa_px", 0))
    if aa > 0:
        soft = bool(pack["edges"].get("shrink_at_image_border", False))
        a = interior_alpha(final_mask, aa, soft)[final_mask][:, None]
        blend = image_bgr[final_mask].astype(np.float32) * (1 - a) + rec[final_mask].astype(np.float32) * a
        out[final_mask] = np.clip(np.round(blend), 0, 255).astype(np.uint8)
        info["aa_ring_px"] = int((a[:, 0] < 1.0).sum())
    else:
        out[final_mask] = rec[final_mask]
        info["aa_ring_px"] = 0
    assert_no_bleed(image_bgr, out, final_mask)                    # CLAUDE.md rule 4 - hard
    info.update({"illum": round(illum, 3) if refl else None, "reflectance": refl,
                 "L_target": round(Lt, 1), "L_paint_base": round(float(Y_to_L(Y_base)), 1),
                 "L_front_median_before": round(float(np.median(lab[..., 0][final_mask])), 1),
                 "L_front_median_after": round(float(np.median(L_out)), 1),
                 "materials": [{"ids": c["ids"], "L_med": round(float(Y_to_L(c["Y_med"])), 1)} for c in clusters],
                 "floored_pct": round(100 * float((sm <= sp["floor"] + 1e-3).mean()), 2),
                 "compressed_pct": round(100 * float((sm < sp["knee"]).mean()), 2)})
    return out, final_mask, info


# ---------------------------------------------------------------- comparison sheets
def edge_view(img, mask):
    v = img.copy()
    cnt, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(v, cnt, -1, (0, 0, 255), 1)
    return v


def crop_boxes(ref_map, shape, paint_types=("front",)):
    """Overhang (top edge of the widest base front) and toe-kick (bottom edge of the lowest base front)."""
    from .harness import quads
    H, W = shape[:2]
    Q = quads(ref_map)
    fr = [f for f in ref_map["fronts"] if f.get("type", "front") in paint_types]
    base = [f for f in fr if str(f.get("group", ""))[:1].upper() == "B"] or fr
    side = max(96, int(0.09 * max(H, W)))

    def box(cx, cy):
        x0 = int(np.clip(cx - side, 0, max(0, W - 2 * side)))
        y0 = int(np.clip(cy - side // 2, 0, max(0, H - side)))
        return x0, y0, min(W, x0 + 2 * side), min(H, y0 + side)
    wide = max(base, key=lambda f: np.ptp(Q[f["id"]][:, 0]))
    q = Q[wide["id"]]
    low = max(base, key=lambda f: Q[f["id"]][2:, 1].mean())
    q2 = Q[low["id"]]
    return {"overhang (" + wide["id"] + " top)": box(q[:2, 0].mean(), q[:2, 1].mean()),
            "toe-kick (" + low["id"] + " bottom)": box(q2[2:, 0].mean(), q2[2:, 1].mean())}


def sheet(img, mask, out, ref_map, title, paint_types=("front",)):
    ev = edge_view(img, mask)
    panel_w = 640

    def row(a, b, c, label, interp):
        s = panel_w / a.shape[1]
        size = (panel_w, max(1, int(round(a.shape[0] * s))))
        r = np.hstack([cv2.resize(x, size, interpolation=interp) for x in (a, b, c)])
        bar = np.full((26, r.shape[1], 3), 255, np.uint8)
        cv2.putText(bar, label, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1, cv2.LINE_AA)
        return np.vstack([bar, r])
    rows = [row(img, ev, out, f"{title} - full | Original | Paint mask edge (red) | Recolored", cv2.INTER_AREA)]
    for label, (x0, y0, x1, y1) in crop_boxes(ref_map, img.shape, paint_types).items():
        rows.append(row(img[y0:y1, x0:x1], ev[y0:y1, x0:x1], out[y0:y1, x0:x1],
                        f"{label}  x{x0}-{x1} y{y0}-{y1}  (nearest-neighbour zoom)", cv2.INTER_NEAREST))
    return np.vstack(rows)
