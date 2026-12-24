"""T-073: build the simulator's fallback gallery ("before" + catalogue colours) on THIS PC, at $0, with the engine's own
renderer. The pictures never go into git (the folder is git-ignored) and never leave this PC: the engine serves them
only behind the demo access code (GET /api/v1/sim/{maker}/gallery…), from SIM_GALLERY_DIR.

    .venv/Scripts/python scripts/build_sim_gallery.py --out sim/gallery --maker demo --colours P110,P236,P402 \\
        "k1=<photo.jpg>|<map.json>" "k2=<photo.jpg>|<map.json>" …

Each photo: faces and people are blurred first (cloud/sim.py blur_people, the same as an uploaded photo; fail closed),
then every colour is painted with the Yuval renderer (RENDER_ENGINE=yuval; dev assets as the engine finds them) and
checked with the 0.00 % exterior-bleed assert – a render that fails it is not written. Writes
<out>/<maker>/<id>/before.jpg, <out>/<maker>/<id>/<colour code>.jpg and <out>/<maker>/manifest.json (ids and codes
only, no paths, no names). Prints ids, codes and timings only.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import cv2

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from engine.qa import assert_no_bleed  # noqa: E402
from cloud.mapdoc import validate_map  # noqa: E402
from cloud.providers import make_render_engine  # noqa: E402
from cloud.sim import GALLERY_ID, blur_people, load_makers  # noqa: E402

MAX_SIDE = 1600          # gallery pictures for a phone screen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--maker", default="demo")
    ap.add_argument("--colours", required=True, help="comma list of the maker's colour codes")
    ap.add_argument("--engine", default="yuval", choices=("yuval", "fake"))
    ap.add_argument("--timeout", type=float, default=600.0, help="seconds per render (a busy PC is slow; offline only)")
    ap.add_argument("--blur", default="people", choices=("people", "full"),
                    help="people = faces + people (as an upload); full = also printed photos, papers, screens and busy "
                         "spots (the provider blur, cloud/privacy_blur.py) for a photo with family pictures in view")
    ap.add_argument("--keep", action="store_true", help="add to the existing manifest (re-render only these ids)")
    ap.add_argument("items", nargs="+", help="id=<photo>|<map.json>")
    a = ap.parse_args(argv)
    maker = load_makers()[a.maker]
    hexes = {c["code"]: c["hex"] for c in maker["colours"]}
    codes = [c.strip() for c in a.colours.split(",") if c.strip()]
    bad = [c for c in codes if c not in hexes]
    if bad:
        print(f"unknown colour codes for {a.maker}: {bad}")
        return 2
    eng = make_render_engine(a.engine, a.timeout)
    out = Path(a.out) / a.maker
    out.mkdir(parents=True, exist_ok=True)
    kitchens = []
    if a.keep and (out / "manifest.json").is_file():
        kitchens = json.loads((out / "manifest.json").read_text(encoding="utf-8")).get("kitchens", [])
    for item in a.items:
        kid, _, rest = item.partition("=")
        photo, _, mpath = rest.partition("|")
        if not GALLERY_ID.match(kid) or not photo or not mpath:
            print(f"bad item (id=photo|map): {kid}")
            return 2
        img = cv2.imread(photo, cv2.IMREAD_COLOR)
        if img is None:
            print(f"{kid}: photo unreadable")
            return 2
        doc = validate_map(json.loads(Path(mpath).read_text(encoding="utf-8")))
        if a.blur == "full":
            from cloud.privacy_blur import blur_for_provider
            rgb, _report = blur_for_provider(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        else:
            img = blur_people(img)
        kd = out / kid
        kd.mkdir(exist_ok=True)
        s = min(1.0, MAX_SIDE / max(img.shape[:2]))
        small = lambda x: x if s >= 1.0 else cv2.resize(x, (round(x.shape[1] * s), round(x.shape[0] * s)), interpolation=cv2.INTER_AREA)  # noqa: E731
        cv2.imwrite(str(kd / "before.jpg"), small(img), [cv2.IMWRITE_JPEG_QUALITY, 88])
        variants = []
        for code in codes:
            t0 = time.time()
            res, mask, _info = eng.render(img, doc, hexes[code])
            assert_no_bleed(img, res, mask)                  # hard refusal: nothing written on a bleed
            cv2.imwrite(str(kd / f"{code}.jpg"), small(res), [cv2.IMWRITE_JPEG_QUALITY, 88])
            variants.append({"colour_code": code})
            print(f"{kid} {code} ok {time.time() - t0:.1f}s")
        kitchens = [k for k in kitchens if k.get("id") != kid] + [{"id": kid, "variants": variants}]
    (out / "manifest.json").write_text(json.dumps({"kitchens": kitchens}, indent=1), encoding="utf-8")
    print(f"gallery: {len(kitchens)} kitchens x {len(codes)} colours -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
