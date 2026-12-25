"""T-101: the parent opens the render child's answer file with a short bounded retry on PermissionError only.

Seen under load on Windows (T-093 full suite, one bench render): `PermissionError [Errno 13]` opening
`render_ipc_*/answer.pkl` right after the child swapped it into place (likely a scanner holding the new file briefly).
The parent now tries the open up to 5 times over about 1 s, logs each retry (child pid, try, ms; never a path or
bytes) and, when every try is denied, fails with a clear RenderChildFailed. Other errors are not retried.
Synthetic only: the child target returns a fixed dict, no photo is read. $0.
"""
import builtins
import io
import os
import pickle
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import providers  # noqa: E402
from cloud.providers import RenderChildFailed, _run_child  # noqa: E402
from tests.render_children_t046 import child_ok  # noqa: E402

_real_open = builtins.open


class AnswerOpen:
    """Stand-in for open(): the parent's reads of answer.pkl run `script` (one entry per try, an exception to raise
    or None for the real open); every other open is the real one."""

    def __init__(self, script):
        self.script, self.calls = list(script), 0

    def __call__(self, file, mode="r", *a, **kw):
        if str(file).endswith("answer.pkl") and "r" in mode:
            self.calls += 1
            step = self.script.pop(0) if self.script else None
            if isinstance(step, BaseException):
                raise step
            if isinstance(step, bytes):
                return io.BytesIO(step)
        return _real_open(file, mode, *a, **kw)


def denied():
    return PermissionError(13, "Permission denied")


class TestAnswerOpenRetry(unittest.TestCase):
    def run_child(self, fake):
        with mock.patch.object(providers, "open", fake, create=True):
            return _run_child(child_ok, None, time.monotonic() + 60)

    def test_denied_twice_then_read(self):
        fake = AnswerOpen([denied(), denied()])
        with self.assertLogs("ruler.engine.render", level="WARNING") as cm:
            r = self.run_child(fake)
        self.assertEqual(r["engine"], "ok")
        self.assertEqual(fake.calls, 3)
        retries = [line for line in cm.output if "retry" in line]
        self.assertEqual(len(retries), 2)
        text = "\n".join(cm.output)
        for bad in ("answer.pkl", "render_ipc_", os.sep + "Temp", "Users"):    # ids and timings only
            self.assertNotIn(bad, text)
        self.assertRegex(retries[0], r"pid \d+")
        self.assertRegex(retries[0], r"\d+ ms")

    def test_denied_every_try_fails_clearly_after_the_bound(self):
        fake = AnswerOpen([denied() for _ in range(50)])
        t0 = time.monotonic()
        with self.assertLogs("ruler.engine.render", level="WARNING") as cm:
            with self.assertRaises(RenderChildFailed) as ctx:
                self.run_child(fake)
        took = time.monotonic() - t0
        self.assertEqual(fake.calls, 5)                                 # the bound
        self.assertLess(took, 5.0)                                      # about 1 s of waiting, never open-ended
        msg = str(ctx.exception)
        self.assertIn("PermissionError", msg)
        self.assertIn("5 tries", msg)
        self.assertNotIn("answer.pkl", msg)
        self.assertIsInstance(ctx.exception.__cause__, PermissionError)
        self.assertTrue(any("5 tries" in line for line in cm.output))

    def test_missing_file_is_not_retried(self):
        fake = AnswerOpen([FileNotFoundError(2, "No such file")])
        with self.assertRaises(FileNotFoundError):
            self.run_child(fake)
        self.assertEqual(fake.calls, 1)

    def test_corrupt_answer_is_not_retried(self):
        fake = AnswerOpen([b"not a pickle"])
        with self.assertRaises(pickle.UnpicklingError):
            self.run_child(fake)
        self.assertEqual(fake.calls, 1)

    def test_plain_read_opens_once_and_logs_nothing(self):
        fake = AnswerOpen([])
        with self.assertNoLogs("ruler.engine.render", level="WARNING"):
            r = self.run_child(fake)
        self.assertEqual(r["engine"], "ok")
        self.assertEqual(fake.calls, 1)


if __name__ == "__main__":
    unittest.main()
