"""T-023: two jobs writing the first files of one photo at the same time (the as-is preview and "align fronts") must
both succeed. LocalDiskStorage._p used Path.resolve(), which on Windows could return another spelling of a folder that
another thread was creating at that moment → ValueError("bad storage path") → the job failed with SERVER_ERROR
(seen 34 / 300 tries with two threads, 2026-12-19). $0, no images.
"""
import os
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.storage import LocalDiskStorage  # noqa: E402


class TestLocalStorageRace(unittest.TestCase):
    def test_paths_are_built_without_asking_the_disk(self):
        tmp = tempfile.TemporaryDirectory(prefix="ruler-race-")
        self.addCleanup(tmp.cleanup)
        st = LocalDiskStorage(tmp.name)
        owner = str(uuid.uuid4())
        with mock.patch.object(Path, "resolve", side_effect=AssertionError("resolve called")):
            st.put("renders", owner, "p1/ph1/render-a.jpg", b"x")
            self.assertEqual(st.get("renders", owner, "p1/ph1/render-a.jpg"), b"x")
        for bad in ("../x", "/abs", "p/../../x", "", "p//x", "C:/x", "p\\x"):
            with self.assertRaises(ValueError):
                st.put("renders", owner, bad, b"x")

    def test_two_threads_write_into_a_new_folder(self):
        errors = []
        tmp = tempfile.TemporaryDirectory(prefix="ruler-race-")      # one folder, removed after the test
        self.addCleanup(tmp.cleanup)
        for i in range(150):
            st = LocalDiskStorage(os.path.join(tmp.name, str(i)))
            owner, a, b = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
            bar = threading.Barrier(2)

            def put(n):
                bar.wait()
                try:
                    st.put("renders", owner, f"{a}/{b}/render-{n}.jpg", b"x" * 100)
                except Exception as e:                       # noqa: BLE001 – counted below
                    errors.append(repr(e))
            ts = [threading.Thread(target=put, args=(n,)) for n in range(2)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            for n in range(2):
                self.assertEqual(st.get("renders", owner, f"{a}/{b}/render-{n}.jpg"), b"x" * 100)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
