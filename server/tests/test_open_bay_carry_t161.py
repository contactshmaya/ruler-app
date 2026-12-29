"""T-161 (Vera on T-160): how the carpenter's open-space answers carry over a re-run of the auto map.
(1) "open" carries only to a bay with essentially the same span: both x edges within OPEN_BAY_SAME_VIEW_PT (3.0) view
pt of the old ones, a view pt = the photo's long side / 1366 photo px (bounds inclusive);
(2) a "front" answer never carries: a re-run that still flags the bay has no front there, so the question comes back;
(3) a bay that split or merged (overlaps more than one bay on the other side) gets no carried answer.
Flag only: the hints' `answer` is the only thing that can change. Synthetic quads only."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.plinths import OPEN_BAY_SAME_VIEW_PT, carry_open_bay_answers  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402
from tests.test_plinths_live_t085 import ScriptedProvider, agent_map  # noqa: E402
from tests.test_engine_sync_t029 import kitchen_with_handles  # noqa: E402

LONG = 1366          # a 1366 px long side: 1 view pt = 1 photo px, tolerance = 3.0 px


def q(x0, x1, y0=200.0, y1=300.0):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def old_map(*bays):
    return {"open_bay_hints": [dict({"id": f"OB{i + 1}", "quad": q(a, b)}, **({"answer": ans} if ans else {}))
                               for i, (a, b, ans) in enumerate(bays)]}


def new_map(*spans):
    return {"lines": {}, "fronts": [], "open_bay_hints": [{"id": f"OB{i + 1}", "quad": q(a, b)}
                                                          for i, (a, b) in enumerate(spans)]}


def answers(doc):
    return [h.get("answer") for h in doc["open_bay_hints"]]


class TestSameSpan(unittest.TestCase):
    def test_tolerance_is_3_view_pt(self):
        self.assertEqual(OPEN_BAY_SAME_VIEW_PT, 3.0)

    def test_edges_at_and_just_past_the_tolerance(self):
        old = old_map((100.0, 300.0, "open"))
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 300.0)), LONG)), ["open"])
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((103.0, 297.0)), LONG)), ["open"])   # 3.0: kept
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((97.0, 303.0)), LONG)), ["open"])    # 3.0 out
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((103.1, 300.0)), LONG)), [None])     # left 3.1
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 296.9)), LONG)), [None])     # right 3.1

    def test_narrower_bay_inside_a_dismissed_one_is_asked_again(self):      # Vera (a)
        old = old_map((100.0, 300.0, "open"))
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 220.0)), LONG)), [None])
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((150.0, 250.0)), LONG)), [None])

    def test_tolerance_scales_with_the_photo(self):          # 4032 px long side: 3 view pt = 8.86 px
        old = old_map((100.0, 300.0, "open"))
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((108.8, 300.0)), 4032)), ["open"])
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((108.9, 300.0)), 4032)), [None])

    def test_only_the_answer_changes(self):
        old = old_map((100.0, 300.0, "open"))
        new = new_map((101.0, 299.0))
        before = copy.deepcopy(new)
        out = carry_open_bay_answers(old, new, LONG)
        self.assertEqual(new, before)                                          # input not changed
        self.assertEqual({k: v for k, v in out.items() if k != "open_bay_hints"},
                         {k: v for k, v in before.items() if k != "open_bay_hints"})
        self.assertEqual([{k: v for k, v in h.items() if k != "answer"} for h in out["open_bay_hints"]],
                         before["open_bay_hints"])


class TestFrontAnswerDropped(unittest.TestCase):
    def test_front_answer_not_carried(self):                                   # Vera (b)
        old = old_map((100.0, 300.0, "front"))
        new = new_map((100.0, 300.0))
        self.assertIs(carry_open_bay_answers(old, new, LONG), new)
        self.assertEqual(answers(new), [None])

    def test_front_next_to_open(self):
        old = old_map((100.0, 300.0, "front"), (500.0, 600.0, "open"))
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 300.0), (500.0, 600.0)), LONG)),
                         [None, "open"])


class TestSplitMerge(unittest.TestCase):
    def test_split_bay_asked_again(self):
        old = old_map((100.0, 300.0, "open"))
        # the old bay is now two bays (a front mapped in the middle): neither keeps both edges
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 190.0), (210.0, 300.0)), LONG)),
                         [None, None])
        # a sliver split off within the tolerance: the big piece matches the edges but the old bay is now two bays
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 298.0), (298.5, 300.0)), LONG)),
                         [None, None])

    def test_merged_bays_asked_again(self):
        old = old_map((100.0, 200.0, "open"), (200.5, 300.0, "open"))
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 300.0)), LONG)), [None])
        # one old bay matches the new one's edges within the tolerance, but a second old bay lies inside it too
        old2 = old_map((100.0, 297.5, "open"), (297.8, 300.0, None))
        self.assertEqual(answers(carry_open_bay_answers(old2, new_map((100.0, 300.0)), LONG)), [None])

    def test_neighbours_that_only_touch_still_carry(self):
        old = old_map((100.0, 200.0, "open"), (200.0, 300.0, "open"))
        self.assertEqual(answers(carry_open_bay_answers(old, new_map((100.0, 200.0), (200.0, 300.0)), LONG)),
                         ["open", "open"])


class FrontStep:
    """The real step's output shape: one open-bay hint on the agent's map, same place every run."""
    def apply(self, doc, img):
        return dict(doc, open_bay_hints=[{"id": "OB1", "plinth": "PL1", "kind": "end", "quad": q(100.0, 160.0)}]), \
            {"added": [], "kept": None}


class TestFrontInTheJob(ApiCase):
    def test_front_answer_comes_back_after_a_rerun(self):
        img = kitchen_with_handles()
        self.make(provider=ScriptedProvider(agent_map(img)))
        self.app.state.runner.plinth_step = FrontStep()
        ph = self.photo(img=img, allow_small=True)["photo_id"]

        def run():
            r = self.auto_map(ph)
            self.assertEqual(r.status_code, 202, r.content)
            self.drain()
            return self.a.get(f"/api/v1/photos/{ph}/map").json()
        mv = run()
        m = copy.deepcopy(mv["map"])
        m["open_bay_hints"][0]["answer"] = "front"                   # "I'll draw it", but no front drawn
        r = self.a.put(f"/api/v1/photos/{ph}/map", json={"map": m, "base_version": mv["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        rerun = run()["map"]
        self.assertNotIn("answer", rerun["open_bay_hints"][0])       # the question is back


if __name__ == "__main__":
    unittest.main()
