import importlib.util
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "bootstrap", os.path.join(os.path.dirname(os.path.abspath(__file__)), "bootstrap.py")
)
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def store(users=None, refresh_tokens=None, credentials=None, version=1):
    return {
        "version": version,
        "minor_version": 1,
        "key": "auth",
        "data": {
            "users": users if users is not None else [{"id": "owner", "name": "Owner", "is_owner": True, "system_generated": False}],
            "groups": [{"id": "system-admin"}],
            "credentials": credentials or [{"id": "c1", "user_id": "owner"}],
            "refresh_tokens": refresh_tokens or [{"id": "t1", "user_id": "owner", "token": "keep"}],
        },
    }


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.auth = os.path.join(self.dir, "auth")
        self.token = os.path.join(self.dir, "refresh-token")
        mock.patch.object(bootstrap, "log").start()
        self.addCleanup(mock.patch.stopall)

    def write(self, content):
        with open(self.auth, "w") as f:
            json.dump(content, f)

    def read(self):
        with open(self.auth) as f:
            return json.load(f)

    def run_bootstrap(self):
        return bootstrap.bootstrap(self.auth, self.token, 1000, NOW)

    def driver_user(self, data):
        return [u for u in data["users"] if u["name"] == bootstrap.USER_NAME]

    def test_adds_a_system_admin_with_one_refresh_token(self):
        self.write(store())
        self.assertTrue(self.run_bootstrap())
        data = self.read()["data"]
        (user,) = self.driver_user(data)
        self.assertEqual(user["group_ids"], ["system-admin"])
        self.assertTrue(user["system_generated"])
        self.assertFalse(user["is_owner"])
        self.assertTrue(user["local_only"])
        tokens = [t for t in data["refresh_tokens"] if t["user_id"] == user["id"]]
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0]["token_type"], "system")
        self.assertIsNone(tokens[0]["client_id"])
        datetime.fromisoformat(tokens[0]["created_at"])
        with open(self.token) as f:
            self.assertEqual(f.read(), tokens[0]["token"])
        self.assertEqual(stat.S_IMODE(os.stat(self.token).st_mode), 0o400)
        self.assertEqual(stat.S_IMODE(os.stat(self.auth).st_mode), 0o600)
        self.assertIn({"id": "t1", "user_id": "owner", "token": "keep"}, data["refresh_tokens"])

    def test_replaces_the_token_on_each_run(self):
        self.write(store())
        self.run_bootstrap()
        with open(self.token) as f:
            first = f.read()
        self.run_bootstrap()
        data = self.read()["data"]
        (user,) = self.driver_user(data)
        tokens = [t["token"] for t in data["refresh_tokens"] if t["user_id"] == user["id"]]
        with open(self.token) as f:
            self.assertEqual(tokens, [f.read()])
        self.assertNotEqual(tokens, [first])

    def test_skips_before_onboarding(self):
        self.assertFalse(self.run_bootstrap())
        self.assertFalse(os.path.exists(self.auth))
        self.assertFalse(os.path.exists(self.token))

    def test_skips_a_store_with_no_person_user(self):
        self.write(store(users=[{"id": "s", "name": "Supervisor", "system_generated": True}]))
        self.assertFalse(self.run_bootstrap())
        self.assertEqual(self.read(), store(users=[{"id": "s", "name": "Supervisor", "system_generated": True}]))

    def test_skips_an_unknown_version(self):
        self.write(store(version=2))
        self.assertFalse(self.run_bootstrap())
        self.assertEqual(self.read()["version"], 2)

    def test_removes_a_stale_token_file_when_it_skips(self):
        with open(self.token, "w") as f:
            f.write("stale")
        self.write(store(version=2))
        self.run_bootstrap()
        self.assertFalse(os.path.exists(self.token))

    def test_main_exits_zero_on_a_broken_store(self):
        with open(self.auth, "w") as f:
            f.write("{not json")
        env = {"AUTH_PATH": self.auth, "TOKEN_PATH": self.token}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(bootstrap.main(), 0)
        self.assertFalse(os.path.exists(self.token))


if __name__ == "__main__":
    unittest.main()
