"""I18 straighten to perspective (vp_correct) through the editor server. Synthetic image only, no customer photos."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tempfile
# never open the folder used last on this PC (it may be the owner's own data): an empty app-data folder, no RULER_SET
os.environ.pop("RULER_SET", None)
os.environ["RULER_APP_DATA"] = tempfile.mkdtemp(prefix="ruler-app-test-")

import json  # noqa: E402

from app import straighten_lines  # noqa: E402
from engine import vp_correct  # noqa: E402


def kitchen():
    """Four light doors on a grey wall, all edges exactly vertical (x = 50, 150, 250, 350, 450)."""
    img = np.full((400, 520, 3), 90, np.uint8)
    for x0 in (50, 151, 251, 351):
        img[100:300, x0 + 1:x0 + 99] = 200
    return img


def spec(tilt):
    xs = [50, 150.5, 250.5, 350.5, 450]
    lines = {f"V{i}": [[x, 0], [x, 400]] for i, x in enumerate(xs)}
    lines["V2"] = [[250.5 - tilt, 0], [250.5 + tilt, 400]]                     # one edge drawn tilted
    lines.update({"T": [[0, 100], [520, 100]], "B": [[0, 300], [520, 300]]})
    fronts = [{"id": f"D{i}", "type": "front", "kind": "door", "sides": ["T", f"V{i + 1}", "B", f"V{i}"]} for i in range(4)]
    return {"lines": lines, "fronts": fronts}


class TestStraighten(unittest.TestCase):
    def test_tilted_edge_turned_upright(self):
        out = straighten_lines(spec(4), kitchen())
        v2 = out["V2"]
        self.assertTrue(v2["apply"], v2["action"])
        (x0, _), (x1, _) = v2["line"]
        self.assertLess(abs(x1 - x0), 8 - 3)                                    # much less tilted than before (8 px)

    def test_straight_map_left_alone(self):
        out = straighten_lines(spec(0), kitchen())
        self.assertFalse(any(e["apply"] and e["action"] != "ok" for e in out.values()))



# T-156 (D-27, rulebook a4): the editor's straighten passes the photo's handles, so a moved line never crosses one.
def kitchen_one_surface(handle=None):
    """D1 + D2 one light surface (no joint seen at x = 250), so the photo does not hold V2 in place."""
    img = kitchen()
    img[100:300, 152:350] = 200
    if handle == "near":
        img[283:288, 226:254] = 30           # a bar pull at D1's bottom right, 1-3 px from where V2 turns to
    elif handle == "far":
        img[195:200, 70:110] = 30            # a bar pull in the middle of D0, far from every line
    return img


def spec_open(t):
    """V2 drawn with its bottom 11 px right of the joint (inside the 12 px fix limit), every line on the door only."""
    s = spec(0)
    for n in ("V0", "V1", "V3", "V4"):
        s["lines"][n] = [[s["lines"][n][0][0], 100], [s["lines"][n][1][0], 300]]
    s["lines"]["V2"] = [[250.5 - t, 100], [250.5 + t, 300]]
    return s


def old_straighten(sp, img):
    """straighten_lines as before T-156 (no handle mask), for the byte-for-byte check."""
    h, w = img.shape[:2]
    new, rep = vp_correct.correct_map(sp, (w, h), img)
    out = {}
    for e in rep["lines"]:
        n, a = e["name"], e.get("action", "")
        line = e.get("suggested") if a == "suggest_unconfirmed" else new["lines"].get(n)
        out[n] = {"line": line, "action": a, "apply": a in {"fixed", "fixed_angle_only", "suggest_unconfirmed"}
                  and line is not None, "shift_px": e.get("shift_px")}
    return out


class TestStraightenHandles(unittest.TestCase):
    def test_control_without_handle_the_line_is_turned(self):
        out = straighten_lines(spec_open(11), kitchen_one_surface())
        self.assertTrue(out["V2"]["apply"], out["V2"]["action"])

    def test_line_next_to_a_handle_never_crosses_it(self):
        out = straighten_lines(spec_open(11), kitchen_one_surface("near"))
        v2 = out["V2"]
        self.assertFalse(v2["apply"], v2)
        self.assertEqual(v2["action"], "flag_handle")

    def test_no_applied_line_crosses_more_handle(self):
        from app import straighten_handles
        sp, img = spec_open(11), kitchen_one_surface("near")
        mask = straighten_handles(sp, img)
        self.assertGreater(int(mask.sum()), 0)
        for n, e in straighten_lines(sp, img).items():
            if e["apply"]:
                p, q = (np.array(x, float) for x in sp["lines"][n])
                pn, qn = (np.array(x, float) for x in e["line"])
                self.assertLessEqual(vp_correct._mask_hits(mask, pn, qn), vp_correct._mask_hits(mask, p, q), n)

    def test_lines_away_from_a_handle_unchanged_byte_for_byte(self):
        from app import straighten_handles
        sp, img = spec_open(11), kitchen_one_surface("far")
        self.assertGreater(int(straighten_handles(sp, img).sum()), 0)        # the handle is seen: the rule ran
        self.assertEqual(json.dumps(straighten_lines(sp, img), sort_keys=True),
                         json.dumps(old_straighten(sp, img), sort_keys=True))
        for t in (0, 4):
            self.assertEqual(json.dumps(straighten_lines(spec(t), kitchen()), sort_keys=True),
                             json.dumps(old_straighten(spec(t), kitchen()), sort_keys=True))


def _sig_lines(spec):
    return json.dumps(spec["lines"], sort_keys=True)


# T-156 r2 / r3: the handle detection is remembered per photo in memory; the mask always equals a fresh run.
class TestHandleCache(unittest.TestCase):
    def setUp(self):
        import app
        self.app = app
        app._handle_cache.clear()

    def counting(self):
        from unittest import mock
        return mock.patch.object(self.app, "_detect_handles", wraps=self.app._detect_handles)

    def test_cached_mask_is_byte_identical_to_a_fresh_run(self):
        sp, img = spec_open(11), kitchen_one_surface("near")
        first = self.app.straighten_handles(sp, img)
        with self.counting() as det:
            again = self.app.straighten_handles(sp, img)
            self.assertEqual(det.call_count, 0)                              # from the cache
        fresh = self.app.straighten_handles(sp, img, cache=False)
        self.assertGreater(int(fresh.sum()), 0)
        self.assertEqual(again.dtype, fresh.dtype)
        self.assertEqual(again.tobytes(), fresh.tobytes())
        self.assertEqual(first.tobytes(), fresh.tobytes())

    def test_changed_photo_misses_the_cache(self):
        sp, img = spec_open(11), kitchen_one_surface("near")
        self.app.straighten_handles(sp, img)
        img2 = img.copy()
        img2[0, 0, 0] += 1
        with self.counting() as det:
            self.app.straighten_handles(sp, img2)
            self.assertEqual(det.call_count, 1)

    def test_changed_detector_version_misses_the_cache(self):
        from unittest import mock
        sp, img = spec_open(11), kitchen_one_surface("near")
        self.app.straighten_handles(sp, img)
        with mock.patch.object(self.app, "HANDLE_DETECTOR_VERSION", "other"), self.counting() as det:
            self.app.straighten_handles(sp, img)
            self.assertEqual(det.call_count, 1)

    def test_detector_version_follows_the_detector_settings(self):
        from unittest import mock
        v = self.app._handle_detector_version()
        self.assertEqual(v, self.app.HANDLE_DETECTOR_VERSION)
        with mock.patch.object(self.app, "STRAIGHTEN_HANDLE_PACK", {"handles": {"enabled": False}}):
            self.assertNotEqual(self.app._handle_detector_version(), v)

    def test_line_dragged_onto_the_joint_still_sees_the_handle(self):
        # Vera r2: map opened with the bottom line 11-12 px too high (the pull then sits on the detector's edge ring and
        # is not found), then dragged down to the joint. The cache must not keep the empty first look.
        img = kitchen_one_surface("near")
        for gap in (11, 12):
            self.app._handle_cache.clear()
            first = spec_open(11)
            first["lines"]["B"] = [[0, 300 - gap], [520, 300 - gap]]
            self.app.straighten_handles(first, img)
            v2 = straighten_lines(spec_open(11), img)["V2"]
            self.assertFalse(v2["apply"], (gap, v2))
            self.assertEqual(v2["action"], "flag_handle")

    def test_random_edits_cached_mask_equals_a_fresh_run(self):
        rng = np.random.default_rng(156)
        for sp0, img in ((spec_open(11), kitchen_one_surface("near")), (spec(4), kitchen()),
                         (spec_open(0), kitchen_one_surface("far"))):
            self.app._handle_cache.clear()
            seen, sp = [sp0], json.loads(json.dumps(sp0))
            for step in range(12):
                if step and rng.random() < 0.25:
                    sp = json.loads(json.dumps(seen[rng.integers(len(seen))]))      # back to an earlier map
                else:
                    n = sorted(sp["lines"])[rng.integers(len(sp["lines"]))]
                    i = int(rng.integers(2))
                    d = rng.uniform(-15, 15, 2) * ([1, 0.2] if n.startswith("V") else [0.2, 1])
                    sp["lines"][n][i] = [round(float(sp["lines"][n][i][0] + d[0]), 1),
                                         round(float(sp["lines"][n][i][1] + d[1]), 1)]
                    seen.append(json.loads(json.dumps(sp)))
                cached = self.app.straighten_handles(sp, img)
                fresh = self.app.straighten_handles(sp, img, cache=False)
                self.assertEqual(cached.dtype, fresh.dtype)
                self.assertEqual(cached.tobytes(), fresh.tobytes(), (step, sp["lines"]))

    def test_an_edit_detects_again_exactly_the_fronts_it_touched(self):
        from unittest import mock
        from engine import masks
        sp, img = spec_open(11), kitchen_one_surface("near")
        with mock.patch.object(masks, "handle_mask", wraps=masks.handle_mask) as hm:
            self.app.straighten_handles(sp, img)
            self.assertEqual(hm.call_count, 4)
            self.app.straighten_handles(sp, img)
            self.assertEqual(hm.call_count, 4)                                   # same map: stored mask
            moved = json.loads(json.dumps(sp))
            moved["lines"]["V3"][1][0] += 0.1                                    # 0.1 px is a change too
            self.app.straighten_handles(moved, img)
            self.assertEqual(hm.call_count, 6)                                   # D2 and D3 only

    def test_closing_a_photos_map_frees_its_handles(self):
        import inspect
        sp, img = spec_open(11), kitchen_one_surface("near")
        self.app.straighten_handles(sp, img, kitchen="a")
        self.assertGreater(self.app.handle_cache_bytes(), 0)
        self.app.forget_handles(keep_kitchen="a")
        self.assertEqual(len(self.app._handle_cache), 1)
        self.app.forget_handles(keep_kitchen="b")                               # the editor opened photo b's map
        self.assertEqual((len(self.app._handle_cache), self.app.handle_cache_bytes()), (0, 0))
        self.assertIn("forget_handles(keep_kitchen=k)", inspect.getsource(self.app.get_map))
        self.assertIn("forget_handles()", inspect.getsource(self.app.open_set))

    def test_memory_budget_and_photo_cap(self):
        from unittest import mock
        sp, img = spec_open(11), kitchen_one_surface("near")
        with mock.patch.object(self.app, "HANDLE_CACHE_BYTES", 1):
            m = self.app.straighten_handles(sp, img)
            self.assertEqual(self.app.handle_cache_bytes(), 0)
        self.assertEqual(m.tobytes(), self.app.straighten_handles(sp, img, cache=False).tobytes())
        imgs = [kitchen_one_surface("near") for _ in range(self.app.HANDLE_CACHE_PHOTOS + 2)]
        for i, im in enumerate(imgs):
            im[0, 0, 0] = i
            self.app.straighten_handles(sp, im)
        self.assertEqual(len(self.app._handle_cache), self.app.HANDLE_CACHE_PHOTOS)
        self.assertLessEqual(self.app.HANDLE_CACHE_BYTES, 150 * 2 ** 20)

    def slow_detect(self, started, delay=0.6):
        """_detect_handles that signals its start and takes `delay` s (a re-warm in progress)."""
        import time as _t
        real, calls = self.app._detect_handles, []

        def slow(spec, img, memo_ent=None):
            calls.append(_sig_lines(spec))
            started.set()
            _t.sleep(delay)
            return real(spec, img, memo_ent)
        return slow, calls

    def test_straighten_pressed_during_a_rewarm_waits_and_uses_that_mask(self):
        import threading
        from unittest import mock
        sp, img = spec_open(11), kitchen_one_surface("near")
        started = threading.Event()
        slow, calls = self.slow_detect(started)
        with mock.patch.object(self.app, "_detect_handles", slow), mock.patch.object(self.app, "_image", lambda k: img):
            self.app.queue_warm("k", sp)                                         # the editor just saved this map
            self.assertTrue(started.wait(5))
            v2 = straighten_lines(sp, img)["V2"]                                 # pressed while it builds
            self.assertTrue(self.app.wait_warm_idle(10))
        self.assertEqual(len(calls), 1)                                          # waited, then used the warm's mask
        self.assertEqual(v2["action"], "flag_handle")
        self.assertEqual(self.app.straighten_handles(sp, img).tobytes(),
                         self.app.straighten_handles(sp, img, cache=False).tobytes())

    def test_straighten_never_uses_a_mask_built_for_another_map(self):
        import threading
        from unittest import mock
        img = kitchen_one_surface("near")
        older = spec_open(11)
        older["lines"]["B"] = [[0, 289], [520, 289]]                             # Vera's map: B 11 px high
        started = threading.Event()
        slow, calls = self.slow_detect(started)
        with mock.patch.object(self.app, "_detect_handles", slow), mock.patch.object(self.app, "_image", lambda k: img):
            self.app.queue_warm("k", older)                                      # a re-warm of the older map runs ...
            self.assertTrue(started.wait(5))
            v2 = straighten_lines(spec_open(11), img)["V2"]                      # ... B was dragged to the joint
            self.assertTrue(self.app.wait_warm_idle(10))
        self.assertEqual(len(calls), 2)                                          # its own build, not the older mask
        self.assertFalse(v2["apply"], v2)
        self.assertEqual(v2["action"], "flag_handle")

    def test_saves_in_a_burst_build_only_the_newest_map(self):
        import threading
        from unittest import mock
        img = kitchen_one_surface("near")
        maps = []
        for dy in (0, 1, 2, 3):
            m = spec_open(11)
            m["lines"]["T"] = [[0, 100 + dy], [520, 100 + dy]]
            maps.append(m)
        started = threading.Event()
        slow, calls = self.slow_detect(started, 0.4)
        with mock.patch.object(self.app, "_detect_handles", slow), mock.patch.object(self.app, "_image", lambda k: img):
            self.app.queue_warm("k", maps[0])
            self.assertTrue(started.wait(5))
            for m in maps[1:]:
                self.app.queue_warm("k", m)
            self.assertTrue(self.app.wait_warm_idle(10))
        self.assertEqual(calls, [_sig_lines(maps[0]), _sig_lines(maps[3])])

    def test_save_and_open_queue_a_rewarm(self):
        import inspect
        self.assertIn("queue_warm(k, body.map)", inspect.getsource(self.app.save_map))
        self.assertIn("queue_warm(k, m)", inspect.getsource(self.app.get_map))

    def test_opening_another_photo_never_waits_on_a_running_build(self):
        import tempfile as _tf
        import threading
        import time as _t
        from pathlib import Path as _P
        from unittest import mock
        img = kitchen_one_surface("near")
        d = _P(_tf.mkdtemp(prefix="t156-"))
        (d / "B.json").write_text(json.dumps(spec_open(11)), encoding="utf-8")
        fake_set = self.app.Set(d, d, {"hand": str(d / "{k}.json")}, d / "edits", writable_maps=True)
        started = threading.Event()
        slow, calls = self.slow_detect(started, 1.0)                            # A's build takes 1 s
        with mock.patch.object(self.app, "_detect_handles", slow), mock.patch.object(self.app, "_image", lambda k: img), \
                mock.patch.object(self.app, "HANDLE_WARM", False), mock.patch.object(self.app, "cur", lambda: fake_set), \
                mock.patch.object(self.app, "_check_k", lambda k: k):
            threading.Thread(target=self.app.straighten_handles, args=(spec_open(11), img),
                             kwargs={"kitchen": "A"}, daemon=True).start()
            self.assertTrue(started.wait(5))
            t0 = _t.perf_counter()
            m = self.app.get_map("B", "hand")                                    # the editor opens photo B
            dt = _t.perf_counter() - t0
            t1 = _t.perf_counter()
            self.app.forget_handles()                                            # ... or another set
            dt2 = _t.perf_counter() - t1
            self.assertTrue(self.app.wait_warm_idle(10))
            _t.sleep(1.2)
        self.assertEqual(m["lines"]["V2"], spec_open(11)["lines"]["V2"])
        self.assertLess(dt, 0.1)
        self.assertLess(dt2, 0.1)
        self.assertEqual(len(self.app._handle_cache), 0)                         # A's late result is dropped

    def test_a_background_build_of_a_closed_photo_stops_early(self):
        import threading
        import time as _t
        from unittest import mock
        from engine import masks
        img = kitchen_one_surface("near")
        real = masks.handle_mask
        started = threading.Event()

        def slow_hm(*a, **kw):
            started.set()
            _t.sleep(0.3)
            return real(*a, **kw)
        with mock.patch.object(masks, "handle_mask", slow_hm), mock.patch.object(self.app, "_image", lambda k: img):
            self.app.queue_warm("A", spec_open(11))                              # 4 fronts x 0.3 s
            self.assertTrue(started.wait(5))
            t0 = _t.perf_counter()
            self.app.forget_handles(keep_kitchen="B")
            self.assertTrue(self.app.wait_warm_idle(10))
            dt = _t.perf_counter() - t0
        self.assertLess(dt, 0.7)                                                 # stopped at the next front
        self.assertEqual(len(self.app._handle_cache), 0)

    def test_straighten_with_the_cache_keeps_the_handle_rule(self):
        sp, img = spec_open(11), kitchen_one_surface("near")
        for _ in range(2):
            self.assertEqual(straighten_lines(sp, img)["V2"]["action"], "flag_handle")

if __name__ == "__main__":
    unittest.main()
