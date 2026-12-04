"""Generate a fake kitchen (drawn rectangles, no customer photo) in the Ruler folder layout, for screenshots and demos.

Usage (from server/):  .venv/Scripts/python make_synthetic.py  -> ../data/synthetic-ruler/
Then run the server with RULER_DIR pointing there (run.ps1 -Synthetic).
"""
import json
from pathlib import Path

import cv2
import numpy as np

OUT = Path(__file__).resolve().parent.parent / "data" / "synthetic-ruler"


def main():
    rng = np.random.default_rng(1)
    img = np.full((1200, 1800, 3), (175, 185, 190), np.uint8)              # wall
    img[620:660] = (120, 140, 150)                                          # worktop
    doors = [(200, 140, 500, 520), (503, 140, 800, 520), (803, 140, 1100, 520), (1103, 140, 1400, 520)]
    base = [(200, 680, 600, 1060), (603, 680, 1000, 860), (603, 863, 1000, 1060), (1003, 680, 1400, 1060)]
    for x0, y0, x1, y1 in doors + base:
        img[y0:y1, x0:x1] = (225, 228, 230)
        img[y0 - 8:y0, x0:x1] = (150, 160, 165)                             # shadow line above each upper (a wrong edge)
    img = np.clip(img.astype(int) + rng.normal(0, 3, img.shape), 0, 255).astype(np.uint8)
    for d in ("images", "bench_d42", "output/T7_agent_maps", "output/T7_render_truth/maps"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(OUT / "images" / "syn1.jpg"), img)

    def L(a, b):
        return [list(map(float, a)), list(map(float, b))]
    # agent-style map: shared lines; the upper top is 8 px too high (on the shadow line) - a whole-row error
    agent = {
        "lines": {"UT": L((0, 132), (1800, 132)), "UB": L((0, 520), (1800, 520)),
                  "V0": L((200, 0), (200, 1200)), "V1": L((501.5, 0), (501.5, 1200)), "V2": L((801.5, 0), (801.5, 1200)),
                  "V3": L((1101.5, 0), (1101.5, 1200)), "V4": L((1400, 0), (1400, 1200)),
                  "BT": L((0, 683), (1800, 683)), "BB": L((0, 1060), (1800, 1060)), "BM": L((600, 861.5), (1000, 861.5)),
                  "W1": L((601.5, 600), (601.5, 1100)), "W2": L((1001.5, 600), (1001.5, 1100))},
        "fronts": [
            {"id": "U1", "kind": "door", "group": "U", "sides": ["UT", "V1", "UB", "V0"]},
            {"id": "U2", "kind": "door", "group": "U", "sides": ["UT", "V2", "UB", "V1"]},
            {"id": "U3", "kind": "door", "group": "U", "sides": ["UT", "V3", "UB", "V2"]},
            {"id": "U4", "type": "glass", "kind": "door", "group": "U", "sides": ["UT", "V4", "UB", "V3"]},
            {"id": "B1", "kind": "door", "group": "B", "sides": ["BT", "W1", "BB", "V0"]},
            {"id": "B2", "kind": "drawer", "group": "B", "sides": ["BT", "W2", "BM", "W1"]},
            {"id": "B3", "kind": "drawer", "group": "B", "sides": ["BM", "W2", "BB", "W1"]},
            {"id": "B4", "kind": "door", "group": "B", "sides": ["BT", "V4", "BB", "W2"]}],
        "config": {"synthetic": True}}
    hand = json.loads(json.dumps(agent))
    hand["lines"]["UT"] = L((0, 140), (1800, 140))
    hand["lines"]["BT"] = L((0, 680), (1800, 680))
    # best-style map: one line per front side
    from engine.quads import quads
    Q = quads(agent)
    best = {"lines": {}, "fronts": []}
    for f in agent["fronts"]:
        q = Q[f["id"]]
        names = [f"{f['id']}|{s}" for s in "TRBL"]
        for i, n in enumerate(names):
            a, b = (q[0], q[1]) if i == 0 else (q[1], q[2]) if i == 1 else (q[3], q[2]) if i == 2 else (q[0], q[3])
            best["lines"][n] = L(a.round(1), b.round(1))
        best["fronts"].append({**f, "type": f.get("type", "front"), "sides": names})
    for p, m in ((OUT / "bench_d42" / "syn1.json", hand), (OUT / "output/T7_agent_maps/syn1.json", agent),
                 (OUT / "output/T7_render_truth/maps/syn1_best.json", best)):
        p.write_text(json.dumps(m, indent=1), encoding="utf-8")
    print("written", OUT)


if __name__ == "__main__":
    main()
