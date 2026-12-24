"""T-087: /api/v1/health reports the deployed commit (short sha of RAILWAY_GIT_COMMIT_SHA) or "unknown"; no login."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

from cloud.api import COMMIT_ENV, deployed_commit  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402

SHA = "b6670e3a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f"     # 40 hex


class TestDeployedCommit(unittest.TestCase):
    def test_set(self):
        self.assertEqual(deployed_commit({COMMIT_ENV: SHA}), "b6670e3")

    def test_short_sha_of_seven(self):
        self.assertEqual(deployed_commit({COMMIT_ENV: "b6670e3"}), "b6670e3")

    def test_unset(self):
        self.assertEqual(deployed_commit({}), "unknown")

    def test_malformed(self):
        for v in ("", "b6670e", "not-a-sha", "b6670e3 ", " b6670e3", "b6670e3\n", "g6670e3", SHA + "0",
                  "b6670e3;rm", "SECRET_VALUE_1234567"):
            with self.subTest(v=v):
                self.assertEqual(deployed_commit({COMMIT_ENV: v}), "unknown")

    def test_only_this_variable_is_read(self):
        self.assertEqual(deployed_commit({"RAILWAY_GIT_COMMIT": SHA, "GIT_SHA": SHA}), "unknown")


class TestHealthCommit(ApiCase):
    def health(self):
        self.make()
        r = TestClient(self.app).get("/api/v1/health")          # no login
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_set(self):
        with mock.patch.dict(os.environ, {COMMIT_ENV: SHA}):
            h = self.health()
        self.assertEqual(h["commit"], "b6670e3")
        self.assertNotIn(SHA, str(h))

    def test_unset(self):
        env = {k: v for k, v in os.environ.items() if k != COMMIT_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.health()["commit"], "unknown")

    def test_malformed_never_echoed(self):
        for v in ("not-a-sha-but-a-secret", SHA * 2):
            with self.subTest(v=v[:12]), mock.patch.dict(os.environ, {COMMIT_ENV: v}):
                h = self.health()
                self.assertEqual(h["commit"], "unknown")
                self.assertNotIn(v[:10], str(h))


if __name__ == "__main__":
    unittest.main()
