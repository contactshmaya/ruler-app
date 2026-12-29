"""On-screen visibility rule (D-02, D-18; Ruler CLAUDE.md §4, approved 2026-11-23): REPORT ONLY in the app (T-159).

Copied byte-for-byte from Ruler/engine/qa.py (T2; see SOURCES.md): `VISIBILITY_DEFAULTS`, `_lab`, `_dE`,
`visibility_qa` (lines 54-204 of the source). Nothing else in this file. No threshold changed. Report only:
since T-159 r2 / r3 the render job hands each render to it on a background worker (cloud/visibility_report.py), which
only logs; the only refusal on a render is still engine/qa.assert_no_bleed (0.00 % exterior bleed). Wiring this rule
into the refusal path is the owner's call.
"""
import numpy as np

__version__ = "T2"


VISIBILITY_DEFAULTS = {          # CLAUDE.md §4 - approved 2026-11-23; change only with human approval
    "view_long_pt": 1366,        # reference view: tablet landscape, photo fit to screen
    "rim_pt_max": 1.0,           # edge rim always allowed up to 1 pt ...
    "rim_pt_max_lowcontrast": 2.0,   # ... and up to 2 pt when its colour is close to the paint
    "low_contrast_dE": 10.0,     # ΔE76 below this = low contrast
    "hole_min_area_pt2": 4.0,    # a hole / notch of >= 2 x 2 pt ...
    "hole_visible_dE": 10.0,     # ... with ΔE >= 10 is a visible defect
    "large_front_pt": 100.0,     # fronts >= 100 pt on both sides ...
    "large_coverage_pct": 98.0,  # ... must also keep >= 98 % coverage
    "rim_percentile": 95,
    "rim_door_only": True,      # 2026-11-23 approved: unpainted pixels that look like the outside (countertop / wall)
                                # rather than the door are not a defect (they were correctly left unpainted)
}


def _lab(img):
    import cv2
    return cv2.cvtColor(img.astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)


def _dE(lab_a, sel_a, lab_b, sel_b):
    if not sel_a.any() or not sel_b.any():
        return None
    a = np.median(lab_a[sel_a], axis=0)
    b = np.median(lab_b[sel_b], axis=0)
    return float(np.linalg.norm(a - b))


def visibility_qa(orig, out, paint_mask, fronts, occ, handles, cfg=None):
    """On-screen visibility rule (CLAUDE.md §4), per front of the rendered map.

    Sizes are converted to on-screen points at the reference view (scale = view_long_pt / photo long side).
    paintable = quad - occluders - handles; unpainted = paintable - paint mask.
    Unpainted components touching the front's edge are rim; their pixels deeper than the 2 pt band are a notch.
    Components not touching the edge are holes. ΔE76 compares the unpainted pixels' original colour with the paint
    right next to them in the output. Returns (rows, summary)."""
    import cv2
    c = dict(VISIBILITY_DEFAULTS)
    c.update(cfg or {})
    H, W = paint_mask.shape
    scale = c["view_long_pt"] / float(max(H, W))            # pt per photo px
    # the 2 pt rim band, but never thinner than the edge pixel itself (on small upscaled photos 2 pt < 1 px)
    band_px = max(1.5, c["rim_pt_max_lowcontrast"] / scale)
    lab_o, lab_x = _lab(orig), _lab(out)
    ring_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    rows = []
    for fid, qm_full in fronts:
        ys, xs = np.nonzero(qm_full)
        if ys.size == 0:
            continue
        y0, y1 = max(0, ys.min() - 4), min(H, ys.max() + 5)
        x0, x1 = max(0, xs.min() - 4), min(W, xs.max() + 5)
        sl = (slice(y0, y1), slice(x0, x1))
        qm, pm = qm_full[sl], paint_mask[sl]
        paintable = qm & ~occ[sl] & ~handles[sl]
        n = int(paintable.sum())
        if n == 0:
            continue
        lo, lx = lab_o[sl], lab_x[sl]
        unp = paintable & ~pm
        if c.get("rim_door_only") and unp.any():
            # APPROVED 2026-11-23 (CLAUDE.md §4, default on): an unpainted pixel whose original colour is closer to what
            # lies just outside the quad than to the door itself is not door, so leaving it unpainted is correct
            door = pm & qm
            outside = (cv2.dilate(qm.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~qm
            if door.any() and outside.any():
                Ld, Lout = np.median(lo[door], 0), np.median(lo[outside], 0)
                ys_, xs_ = np.nonzero(unp)
                px = lo[ys_, xs_]
                not_door = np.linalg.norm(px - Ld, axis=1) >= np.linalg.norm(px - Lout, axis=1)
                unp[ys_[not_door], xs_[not_door]] = False
        # edge distance inside the quad; the photo frame is not an edge (crop edge-padded only where it is the frame)
        pads = (4 if y0 == 0 else 0, 4 if y1 == H else 0, 4 if x0 == 0 else 0, 4 if x1 == W else 0)
        m = cv2.copyMakeBorder(qm.astype(np.uint8), *pads, cv2.BORDER_REPLICATE)
        d = cv2.distanceTransform(m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        d = d[pads[0]:d.shape[0] - pads[1], pads[2]:d.shape[1] - pads[3]]
        cnt, _ = cv2.findContours(qm.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        (_, _), (rw, rh), _ = cv2.minAreaRect(max(cnt, key=cv2.contourArea))
        w_pt, h_pt = rw * scale, rh * scale
        cov = 100.0 * float((pm & paintable).sum()) / n

        rim = np.zeros_like(unp)
        deep = np.zeros_like(unp)
        on_edge = np.zeros_like(unp)
        if unp.any():
            k, cc = cv2.connectedComponents(unp.astype(np.uint8), connectivity=8)
            touch = np.zeros(k, bool)
            edge_lab = np.unique(cc[unp & (d <= 1.5)])
            touch[edge_lab] = True
            touch[0] = False
            on_edge = touch[cc] & unp
            rim = on_edge & (d <= band_px)
            deep = (on_edge & (d > band_px)) | (unp & ~on_edge)
        # rim width over ALL edge-connected unpainted pixels, so a uniformly wide rim cannot hide in the notch rule;
        # a local deep notch barely moves the 95th percentile and is judged by the hole rule instead
        if c.get("rim_width_mode", "unpainted_pixels") == "along_edge":
            # DIAGNOSTIC VARIANT (not approved as the gate): rim width at each position along the front's edge
            # (0 where the edge is painted); p95 over the edge, so a few stray pixels do not make the whole edge a rim
            perim = qm & (d <= 1.5)
            if on_edge.any() and perim.any():
                r = int(np.ceil(band_px)) + 1
                depth = np.where(on_edge, d, 0).astype(np.float32)
                local = cv2.dilate(depth, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
                rim_px = float(np.percentile(local[perim], c["rim_percentile"]))
            else:
                rim_px = 0.0
        else:
            rim_px = float(np.percentile(d[on_edge], c["rim_percentile"])) if on_edge.any() else 0.0
        rim_pt = rim_px * scale
        rim_dE = _dE(lo, rim, lx, (cv2.dilate(rim.astype(np.uint8), ring_k) > 0) & pm & qm) if rim.any() else None

        worst = {"area_pt2": 0.0, "dE": None, "visible": False}
        n_visible = 0
        # a visible hole / notch must contain a 2 x 2 pt square (the approved "≥ 4 pt² (2 × 2 pt)"): opening by that
        # square keeps blobs and drops long 1-px slivers along the edge, which are rim and judged by the rim rule
        side = max(1, int(round(np.sqrt(c["hole_min_area_pt2"]) / scale)))
        if deep.any() and side > 1:
            deep = cv2.morphologyEx(deep.astype(np.uint8), cv2.MORPH_OPEN, np.ones((side, side), np.uint8)) > 0
        if deep.any():
            k, cc, st, _ = cv2.connectedComponentsWithStats(deep.astype(np.uint8), connectivity=8)
            for i in range(1, k):
                a_pt2 = float(st[i, cv2.CC_STAT_AREA]) * scale * scale
                if a_pt2 < c["hole_min_area_pt2"] and a_pt2 <= worst["area_pt2"]:
                    continue
                comp = cc == i
                dE = _dE(lo, comp, lx, (cv2.dilate(comp.astype(np.uint8), ring_k) > 0) & pm & qm)
                vis = bool(a_pt2 >= c["hole_min_area_pt2"] and (dE is None or dE >= c["hole_visible_dE"]))
                n_visible += int(vis)
                if (vis, a_pt2) > (worst["visible"], worst["area_pt2"]):
                    worst = {"area_pt2": round(a_pt2, 1), "dE": None if dE is None else round(dE, 1), "visible": vis}

        reasons = []
        low = rim_dE is not None and rim_dE < c["low_contrast_dE"]
        if rim_pt > c["rim_pt_max"] and not (low and rim_pt <= c["rim_pt_max_lowcontrast"]):
            reasons.append(f"rim {rim_pt:.2f} pt (dE {rim_dE:.0f})" if rim_dE is not None else f"rim {rim_pt:.2f} pt")
        if n_visible:
            reasons.append(f"{n_visible} visible hole/notch, worst {worst['area_pt2']} pt2 dE {worst['dE']}")
        large = min(w_pt, h_pt) >= c["large_front_pt"]
        if large and cov < c["large_coverage_pct"]:
            reasons.append(f"large front coverage {cov:.2f} %")
        rows.append({"id": fid, "w_pt": round(w_pt, 1), "h_pt": round(h_pt, 1), "large": bool(large),
                     "coverage_pct": round(cov, 2), "rim_px": round(rim_px, 2), "rim_pt": round(rim_pt, 2),
                     "rim_dE": None if rim_dE is None else round(rim_dE, 1), "holes_visible": n_visible,
                     "worst_hole": worst, "pass": not reasons, "reasons": reasons, "paintable_px": n})
    summary = {"fronts": len(rows), "pass": sum(r["pass"] for r in rows),
               "fail": sum(not r["pass"] for r in rows), "scale_pt_per_px": round(scale, 4),
               "fail_rim": sum(any(s.startswith("rim") for s in r["reasons"]) for r in rows),
               "fail_holes": sum(r["holes_visible"] > 0 for r in rows),
               "fail_large_cov": sum(any(s.startswith("large") for s in r["reasons"]) for r in rows),
               "max_rim_pt": max((r["rim_pt"] for r in rows), default=0.0)}
    return rows, summary
