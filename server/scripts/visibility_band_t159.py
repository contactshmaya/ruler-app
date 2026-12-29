"""T-159 (owner question a): do the visibility rule's failing pixels on a render lie in the T-144 worktop band?

Renders one photo + map with the app's Yuval engine ($0, local), runs the copied rule (report only) and, for the named
fronts, splits pixel by pixel:
  - uncovered = paintable (quad - occluders - hidden) and not in the render's paint mask (what coverage counts),
  - rim pixels = the uncovered pixels connected to the front's edge after the rule's own "not door" filter (what the
    rule's rim width is the 95th percentile of), and the 2 pt rim band among them,
each into: inside the worktop band the render kept as photo (engine/worktop_band.py, as keep_worktop calls it) / elsewhere.
It also gives coverage and rim width with the band's pixels left out of the front, for comparison only (the rule and
its numbers are not changed).

    python scripts/visibility_band_t159.py --photo <jpg> --map <json> --fronts B10,B11 [--save <dir>]

--save writes the render (PNG) and the outlines (JSON) for a review sheet; keep that folder off git and on this PC.
Prints ids and numbers only.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from cloud.providers import YuvalRenderEngine, paints  # noqa: E402
from cloud.visibility_report import qa_fronts, qa_occluders  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from engine.visibility_qa import VISIBILITY_DEFAULTS as C, visibility_qa  # noqa: E402
from engine.worktop_band import worktop_band  # noqa: E402

PAINT = "#C8C6C2"        # the colour test_render_plinth_tone_t148 renders this photo with (step-1 measurement)


def split(name, sel, band):
    n = int(sel.sum())
    b = int((sel & band).sum())
    return {f"{name}_px": n, f"{name}_in_band": b, f"{name}_elsewhere": n - b}


def per_front(img, out, mask, qm, occ, band, scale):
    """The rule's own steps for one front (engine/visibility_qa.py lines for paintable, rim_door_only, edge distance,
    on_edge, rim band), kept to the same order and constants, on the full image."""
    H, W = mask.shape
    paintable = qm & ~occ
    n = int(paintable.sum())
    unc = paintable & ~mask
    lo = cv2.cvtColor(img.astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)
    unp = unc.copy()
    door = mask & qm
    outside = (cv2.dilate(qm.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~qm
    if unp.any() and door.any() and outside.any():
        Ld, Lout = np.median(lo[door], 0), np.median(lo[outside], 0)
        ys, xs = np.nonzero(unp)
        px = lo[ys, xs]
        nd = np.linalg.norm(px - Ld, axis=1) >= np.linalg.norm(px - Lout, axis=1)
        unp[ys[nd], xs[nd]] = False
    m = cv2.copyMakeBorder(qm.astype(np.uint8), 4, 4, 4, 4, cv2.BORDER_REPLICATE)
    d = cv2.distanceTransform(m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[4:-4, 4:-4]
    # the rule pads its crop by 4 px (edge-replicated) only on the sides where the crop meets the photo frame, so the
    # frame is not an edge. Here the whole image is padded on all four sides: on a side where the front meets the frame
    # that is the rule's padding; on the other sides the front does not reach the image border, so the padding changes
    # no distance. B11 DOES touch the photo frame (`touches_frame` true); its rim p95 here (1.37 pt) equals the rule's.
    band_px = max(1.5, C["rim_pt_max_lowcontrast"] / scale)
    on_edge = np.zeros_like(unp)
    if unp.any():
        k, cc = cv2.connectedComponents(unp.astype(np.uint8), connectivity=8)
        touch = np.zeros(k, bool)
        touch[np.unique(cc[unp & (d <= 1.5)])] = True
        touch[0] = False
        on_edge = touch[cc] & unp
    rim = on_edge & (d <= band_px)
    r = {"paintable_px": n, "coverage_pct": round(100.0 * float((mask & paintable).sum()) / n, 2)}
    r.update(split("uncovered", unc, band))
    r.update(split("not_door_removed", unc & ~unp, band))
    r.update(split("edge_connected", on_edge, band))
    r.update(split("rim_band", rim, band))
    r["rim_pt_p95"] = round(float(np.percentile(d[on_edge], C["rim_percentile"])) * scale, 2) if on_edge.any() else 0.0
    keep = paintable & ~band
    r["coverage_pct_band_out"] = round(100.0 * float((mask & keep).sum()) / max(1, int(keep.sum())), 2)
    oe = on_edge & ~band
    r["rim_pt_p95_band_out"] = round(float(np.percentile(d[oe], C["rim_percentile"])) * scale, 2) if oe.any() else 0.0
    ys, xs = np.nonzero(qm)
    r["touches_frame"] = bool(ys.min() == 0 or xs.min() == 0 or ys.max() == H - 1 or xs.max() == W - 1)
    return r


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--photo", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--fronts", default="B10,B11")
    ap.add_argument("--save")
    ap.add_argument("--colour", default=PAINT)
    a = ap.parse_args(argv)
    img = cv2.imread(a.photo, cv2.IMREAD_COLOR)
    doc = json.loads(Path(a.map).read_text(encoding="utf-8"))
    out, mask, info = YuvalRenderEngine(timeout_s=1800).render(img, doc, a.colour)
    assert_no_bleed(img, out, mask)
    fronts, quads, cdoc = qa_fronts(img, doc)
    occ = qa_occluders(img.shape, cdoc, quads)
    rows, summ = visibility_qa(img, out, mask, fronts, occ, np.zeros(img.shape[:2], bool))
    keep, rep = worktop_band(img, cdoc, paints)          # as keep_worktop: the clipped render map
    band = keep if keep is not None else np.zeros(img.shape[:2], bool)
    scale = C["view_long_pt"] / float(max(img.shape[:2]))
    want = [s.strip() for s in a.fronts.split(",") if s.strip()]
    res = {"summary": summ, "worktop_trimmed": [t.get("id") for t in rep.get("trimmed", [])],
           "band_px_total": int(band.sum()), "fronts": {}}
    fm = dict(fronts)
    for fid in want:
        rr = next((r for r in rows if r["id"] == fid), None)
        pf = per_front(img, out, mask, fm[fid], occ, band & fm[fid], scale)
        pf["rule_row"] = {k: rr[k] for k in ("pass", "reasons", "coverage_pct", "rim_pt", "rim_dE", "holes_visible")}
        pf["band_px_in_front"] = int((band & fm[fid]).sum())
        res["fronts"][fid] = pf
    print(json.dumps(res, indent=1))
    if a.save:
        sd = Path(a.save)
        sd.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(sd / "render.png"), out)
        outl = {"fronts": {}}
        for fid in want:
            cs, _ = cv2.findContours(fm[fid].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            outl["fronts"][fid] = cv2.approxPolyDP(max(cs, key=cv2.contourArea), 1.5, True).reshape(-1, 2).tolist()
        bands = {}
        for fid in want:
            cs, _ = cv2.findContours((band & fm[fid]).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            bands[fid] = [c.reshape(-1, 2).tolist() for c in cs if len(c) >= 3]
        unc = {}
        for fid in want:
            u = (fm[fid] & ~occ & ~mask)
            cs, _ = cv2.findContours(u.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            unc[fid] = [c.reshape(-1, 2).tolist() for c in cs if len(c) >= 3]
        outl.update(band=bands, uncovered=unc, size=[int(img.shape[1]), int(img.shape[0])])
        (sd / "outlines.json").write_text(json.dumps(outl), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
