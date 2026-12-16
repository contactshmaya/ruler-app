"""Bench check: do two versions of the server render the same pixels (image and paint mask)?

Two modes (dev only, $0, no network):
  render   python scripts/bench_identical.py render OLD_SERVER_DIR NEW_SERVER_DIR OUT_DIR
               --photos DIR --maps DIR --kitchens hp03 hp04 --colours light=#C8C4BC green=#2F4F3A
           renders each kitchen x colour with YuvalRenderEngine of both server trees (each in its own process, so the
           two trees' modules never mix), writes <k>_<tag>_{old,new}.png + _mask.npy into OUT_DIR, then compares.
  compare  python scripts/bench_identical.py compare OLD_DIR NEW_DIR --pairs hp03_light hp03_green ...
           compares <pair>_old.png / <pair>_new.png (+ _mask.npy) from two folders (or one folder twice).

Bench photos and maps are only READ from the folders given (Ruler's images / bench maps); OUT_DIR must lie outside
the repo, so no photo or render ever lands in git. Exit code 0 only when every pair is identical.
Old tree: e.g. `git archive <commit> server | tar -x -C <scratch>` (no checkout needed).
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np

_CHILD = r"""
import sys, os, json
import numpy as np, cv2
srv, photo, mapf, col, out = sys.argv[1:6]
sys.path.insert(0, srv); os.chdir(srv)
from cloud.providers import YuvalRenderEngine
from engine.qa import exterior_bleed_pct
img = cv2.imread(photo)
mp = json.load(open(mapf, encoding="utf-8"))
o, m, info = YuvalRenderEngine(timeout_s=900).render(img, mp, col)
cv2.imwrite(out + ".png", o)
np.save(out + "_mask.npy", m)
print(json.dumps({"bleed_pct": exterior_bleed_pct(img, o, m)}))
"""


def _repo_root():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _outside_repo(path):
    root, p = os.path.normcase(os.path.abspath(_repo_root())), os.path.normcase(os.path.abspath(path))
    return not (p == root or p.startswith(root + os.sep))


def compare_pair(a_png, b_png, a_mask, b_mask):
    import cv2
    a, b = cv2.imread(a_png), cv2.imread(b_png)
    if a is None or b is None:
        return {"error": "missing image"}
    r = {"image_equal": bool(a.shape == b.shape and np.array_equal(a, b))}
    if a.shape == b.shape:
        d = np.abs(a.astype(int) - b.astype(int)).max(axis=2)
        r.update(px_differ=int((d > 0).sum()), max_diff=int(d.max()))
    if os.path.exists(a_mask) and os.path.exists(b_mask):
        ma, mb = np.load(a_mask), np.load(b_mask)
        r["mask_equal"] = bool(ma.shape == mb.shape and np.array_equal(ma, mb))
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("render")
    r.add_argument("old_srv"); r.add_argument("new_srv"); r.add_argument("out_dir")
    r.add_argument("--photos", required=True); r.add_argument("--maps", required=True)
    r.add_argument("--kitchens", nargs="+", required=True)
    r.add_argument("--colours", nargs="+", default=["light=#C8C4BC", "green=#2F4F3A"])
    c = sub.add_parser("compare")
    c.add_argument("old_dir"); c.add_argument("new_dir"); c.add_argument("--pairs", nargs="+", required=True)
    a = ap.parse_args(argv)

    pairs, old_dir, new_dir = [], None, None
    if a.mode == "render":
        if not _outside_repo(a.out_dir):
            sys.exit("OUT_DIR must lie outside the repo (renders of real photos never go into git)")
        os.makedirs(a.out_dir, exist_ok=True)
        old_dir = new_dir = a.out_dir
        for k in a.kitchens:
            for tc in a.colours:
                tag, col = tc.split("=", 1)
                for lab, srv in (("old", a.old_srv), ("new", a.new_srv)):
                    res = subprocess.run([sys.executable, "-c", _CHILD, os.path.abspath(srv),
                                          os.path.join(a.photos, f"{k}.jpg"), os.path.join(a.maps, f"{k}.json"),
                                          col, os.path.join(a.out_dir, f"{k}_{tag}_{lab}")],
                                         capture_output=True, text=True)
                    if res.returncode != 0:
                        sys.exit(f"render failed: {k} {tag} {lab} (exit {res.returncode})")
                    bl = json.loads(res.stdout.strip().splitlines()[-1])["bleed_pct"]
                    print(f"rendered {k} {tag} {lab}: bleed {bl:.2f} %", flush=True)
                pairs.append(f"{k}_{tag}")
    else:
        old_dir, new_dir, pairs = a.old_dir, a.new_dir, a.pairs

    ok = True
    for p in pairs:
        res = compare_pair(os.path.join(old_dir, f"{p}_old.png"), os.path.join(new_dir, f"{p}_new.png"),
                           os.path.join(old_dir, f"{p}_old_mask.npy"), os.path.join(new_dir, f"{p}_new_mask.npy"))
        same = res.get("image_equal") and res.get("mask_equal", False)
        ok &= bool(same)
        print(f"{p}: {'IDENTICAL' if same else 'DIFFERENT'} {json.dumps(res)}", flush=True)
    print("RESULT:", "all identical" if ok else "differences found")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
