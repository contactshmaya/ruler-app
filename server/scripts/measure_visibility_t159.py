"""T-159 step 1: measure Ruler's on-screen visibility rule on every render this PC's app server can produce at $0.

REPORT ONLY. Nothing here refuses a render or changes one; the live refusal is still only engine/qa.assert_no_bleed.

Two sources, both local, no paid call, no photo leaves the PC, no image is written:
  1. built-in scenes: the synthetic kitchen of the tests (900 x 600 and 1800 x 1200, the start-up self-test's map and
     the API tests' map) and data/synthetic-ruler (make_synthetic.py: syn1 with its agent, bench and truth maps);
  2. --tests: the render test modules are run with a recorder around YuvalRenderEngine.render, so every real Yuval
     render those tests make (synthetic scenes, and the owner's bench photos where the tests find them on this PC) is
     measured with the photo, map, array and mask the test itself rendered. Stand-in engines (a swapped `target`) are
     skipped.

    ..\\..\\ruler-app\\server\\.venv\\Scripts\\python scripts/measure_visibility_t159.py --out <json> [--tests] \\
        [--card <T-159 card .md>]

Prints and writes ids, sizes and numbers only (front ids, pt, %, dE) - never paths of photos, names or image bytes.
"""
import argparse
import inspect
import json
import sys
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from cloud import providers  # noqa: E402
from cloud.providers import YuvalRenderEngine  # noqa: E402
from cloud.visibility_report import VISIBILITY_DEFAULTS, measure, worktop_from_info  # noqa: E402
from engine.qa import BleedError, assert_no_bleed  # noqa: E402

COLOR = "#3B536B"
RENDER_TESTS = [
    "tests.test_yuval_render", "tests.test_render_selftest_t046", "tests.test_render_selftest_t049",
    "tests.test_render_t084", "tests.test_render_t086", "tests.test_render_t088", "tests.test_render_t091",
    "tests.test_render_t092", "tests.test_render_t093", "tests.test_render_t113", "tests.test_render_t113_run",
    "tests.test_render_t129_plinth_recessed", "tests.test_render_t132_panels", "tests.test_render_plinth_tone_t148",
    "tests.test_seam_gap_t128", "tests.test_sim_designs_t141", "tests.test_sim_flash_t121", "tests.test_underside_t149",
    "tests.test_worktop_band_t144", "tests.test_cloud_api", "tests.test_render_assets",
    "tests.test_render_assets_retry_t059",
]
MARK_A, MARK_B = "<!-- T159-MEASURE:BEGIN -->", "<!-- T159-MEASURE:END -->"


CUTS = ("hidden_px", "seam_gap_px", "worktop_px", "occluder_px", "edge_cut_px", "d47_clipped_px")


def cuts_of(info):
    """What the render put back to the photo inside the fronts (px), and which fronts the T-144 worktop band trimmed
    and the T-147 plinth clip clipped: ids and counts only."""
    info = info or {}
    c = {k: int(info[k]) for k in CUTS if info.get(k)}
    for k, sub in (("worktop_band", "trimmed"), ("plinth_clip", "clipped")):
        ids = [x.get("id") for x in ((info.get(k) or {}).get(sub) or []) if isinstance(x, dict)]
        if ids:
            c[f"{k}_{sub}"] = ids
    return c


def one(rec, label, img, doc, out, mask, style=None, handles=None, info=None):
    try:
        assert_no_bleed(img, out, mask)
        bleed_ok = True
    except BleedError:
        bleed_ok = False
    t0 = time.perf_counter()
    rows, summ = measure(img, doc, out, mask, worktop=worktop_from_info(info))   # T-162: the render's own band
    rec.append({"render": label, "size": [int(img.shape[1]), int(img.shape[0])], "style": style, "handles": handles,
                "bleed_pass": bleed_ok, "summary": summ, "cuts": cuts_of(info), "qa_s": round(time.perf_counter() - t0, 2),
                "fronts": [{k: r[k] for k in ("id", "pass", "reasons", "w_pt", "h_pt", "large", "coverage_pct",
                                              "rim_pt", "rim_dE", "holes_visible", "worst_hole")} for r in rows]})
    s = rec[-1]
    print(f"{label}: {summ['pass']}/{summ['fronts']} fronts pass, max rim {summ['max_rim_pt']} pt, "
          f"bleed {'pass' if bleed_ok else 'FAIL'}", flush=True)


def builtin(rec, eng):
    from cloud import render_selftest as st
    from tests.test_yuval_render import synthetic_map
    from tests.test_cloud_api import synthetic_kitchen
    from cloud.mapdoc import validate_map
    for w, h in ((900, 600), (1800, 1200)):
        img = st.kitchen(w, h)
        doc = st.kitchen_map(w)
        out, mask, info = eng.render(img, doc, st.COLOR)
        one(rec, f"selftest_kitchen_{w}x{h}", img, doc, out, mask, info=info)
    img = synthetic_kitchen(900, 600)
    doc = synthetic_map()
    out, mask, info = eng.render(img, doc, COLOR)
    one(rec, "api_tests_kitchen_900x600", img, doc, out, mask, info=info)
    syn = SERVER.parent / "data" / "synthetic-ruler"
    photo = syn / "images" / "syn1.jpg"
    if photo.is_file():
        img = cv2.imread(str(photo), cv2.IMREAD_COLOR)
        for tag, p in (("agent", "output/T7_agent_maps/syn1.json"), ("bench", "bench_d42/syn1.json"),
                       ("truth", "output/T7_render_truth/maps/syn1_best.json")):
            mp = syn / p
            if not mp.is_file():
                continue
            doc = json.loads(mp.read_text(encoding="utf-8"))
            try:
                doc = validate_map(doc)
            except Exception as e:                       # noqa: BLE001 - report, not stop
                print(f"syn1_{tag}: map not valid for the app ({type(e).__name__}), rendered as is")
            out, mask, info = eng.render(img, doc, COLOR)
            one(rec, f"synthetic_ruler_syn1_{tag}", img, doc, out, mask, info=info)


CURRENT = {"test": "?"}           # set by the TestCase.run wrapper: names renders made on another thread (self-test)


def current_test():
    for fr in inspect.stack():
        s = fr.frame.f_locals.get("self")
        if isinstance(s, unittest.TestCase):
            return s.id().replace("tests.", "")
        if fr.function == "setUpClass":
            c = fr.frame.f_locals.get("cls")
            if c is not None:
                return f"{c.__module__.replace('tests.', '')}.{c.__name__}.setUpClass"
    return CURRENT["test"] + " (render thread)"


def from_tests(rec, modules):
    orig = YuvalRenderEngine.render
    real_child = providers._run_child
    orig_run = unittest.TestCase.run
    seen = {}

    def run(self, result=None):
        CURRENT["test"] = self.id().replace("tests.", "")
        return orig_run(self, result)

    def render(self, image_bgr, map_doc, color_hex, style=None, handles=None):
        out, mask, info = orig(self, image_bgr, map_doc, color_hex, style, handles)
        # a real render only: not a swapped engine target, not a stand-in render process (patched _run_child)
        if getattr(self, "target", None) is providers._yuval_render_job and providers._run_child is real_child \
                and (info or {}).get("engine") != "stand-in":
            try:
                t = current_test()
                seen[t] = seen.get(t, 0) + 1
                one(rec, f"{t}#{seen[t]}", image_bgr, map_doc, out, mask, style, handles, info)
            except Exception as e:                       # noqa: BLE001 - the measurement never breaks a test
                print(f"measure failed in {current_test()}: {type(e).__name__}: {e}")
        return out, mask, info
    YuvalRenderEngine.render = render
    unittest.TestCase.run = run
    try:
        suite = unittest.defaultTestLoader.loadTestsFromNames(modules)
        res = unittest.TextTestRunner(verbosity=0, stream=sys.stderr).run(suite)
        return {"tests_run": res.testsRun, "failures": len(res.failures), "errors": len(res.errors),
                "skipped": len(res.skipped)}
    finally:
        YuvalRenderEngine.render = orig
        unittest.TestCase.run = orig_run


def card_section(rec, meta):
    n = len(rec)
    fail = [r for r in rec if r["summary"]["fail"]]
    passing_today = [r for r in rec if r["bleed_pass"]]
    would = [r for r in fail if r["bleed_pass"]]
    L = [MARK_A, "### Step 1 measurement (written by server/scripts/measure_visibility_t159.py)", "",
         f"- Run: {meta['when']} UTC, commit `{meta['commit']}`, {meta['seconds']} s, $0 (no paid call, no image written).",
         f"- Rule: Ruler `engine/qa.py:visibility_qa`, defaults unchanged: `{json.dumps(VISIBILITY_DEFAULTS)}`.",
         f"- Renders measured: **{n}** ({len(passing_today)} pass the bleed refusal today).",
         f"- Would be refused by the visibility rule (at least one front fails): **{len(fail)}**; of those passing "
         f"today: **{len(would)}**."]
    if meta.get("tests"):
        L.append(f"- Render tests run with the recorder: {json.dumps(meta['tests'])}.")
    L += ["", "| render | size | design | bleed | fronts pass/all | max rim pt | failing fronts (reasons) | render cuts "
          "(px put back to the photo; failing renders only) |", "|---|---|---|---|---|---|---|---|"]
    for r in rec:
        s = r["summary"]
        bad = "; ".join(f"{f['id']}: {', '.join(f['reasons'])}" for f in r["fronts"] if not f["pass"]) or "-"
        des = "/".join(x for x in (r["style"], r["handles"]) if x) or "default"
        L.append(f"| {r['render']} | {r['size'][0]}x{r['size'][1]} | {des} | {'pass' if r['bleed_pass'] else 'FAIL'} "
                 f"| {s['pass']}/{s['fronts']} | {s['max_rim_pt']} | {bad} | "
                 f"{json.dumps(r['cuts']) if s['fail'] else '-'} |")
    for r in fail:                                       # the numbers of every failing front
        L += ["", f"Failing fronts of `{r['render']}` (scale {r['summary']['scale_pt_per_px']} pt/px):", "",
              "| front | w x h pt | large | coverage % | rim pt | rim dE | visible holes | worst hole pt2 / dE | reasons |",
              "|---|---|---|---|---|---|---|---|---|"]
        for f in r["fronts"]:
            if not f["pass"]:
                L.append(f"| {f['id']} | {f['w_pt']} x {f['h_pt']} | {f['large']} | {f['coverage_pct']} | {f['rim_pt']} "
                         f"| {f['rim_dE']} | {f['holes_visible']} | {f['worst_hole']['area_pt2']} / "
                         f"{f['worst_hole']['dE']} | {'; '.join(f['reasons'])} |")
    L += ["", MARK_B]
    return "\n".join(L)


def write_card(card: Path, text: str):
    body = card.read_text(encoding="utf-8")
    if MARK_A in body and MARK_B in body:
        a, b = body.index(MARK_A), body.index(MARK_B) + len(MARK_B)
        body = body[:a] + text + body[b:]
    else:
        body = body.rstrip("\n") + "\n\n" + text + "\n"
    card.write_text(body, encoding="utf-8")


def main(argv=None) -> int:
    import datetime
    import subprocess
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="JSON results file (numbers and ids only)")
    ap.add_argument("--tests", action="store_true", help="also run the render test modules with the recorder")
    ap.add_argument("--no-builtin", action="store_true")
    ap.add_argument("--card", help="T-159 card: its measurement section is replaced with this run")
    ap.add_argument("--timeout", type=float, default=900.0)
    a = ap.parse_args(argv)
    t0 = time.time()
    rec = []
    if not a.no_builtin:
        builtin(rec, YuvalRenderEngine(timeout_s=a.timeout))
    tests = from_tests(rec, RENDER_TESTS) if a.tests else None
    commit = subprocess.run(["git", "-C", str(SERVER), "rev-parse", "--short", "HEAD"], capture_output=True,
                            text=True).stdout.strip()
    meta = {"when": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"), "commit": commit,
            "seconds": round(time.time() - t0), "tests": tests}
    Path(a.out).write_text(json.dumps({"meta": meta, "renders": rec}, indent=1), encoding="utf-8")
    fail = [r["render"] for r in rec if r["summary"]["fail"] and r["bleed_pass"]]
    print(f"TOTAL {len(rec)} renders; would be refused (pass bleed today): {len(fail)} {fail}")
    if a.card:
        write_card(Path(a.card), card_section(rec, meta))
    return 0


if __name__ == "__main__":
    np.seterr(all="ignore")
    sys.exit(main())
