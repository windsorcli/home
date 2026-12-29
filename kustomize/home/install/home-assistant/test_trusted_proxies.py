import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("trusted_proxies", os.path.join(os.path.dirname(os.path.abspath(__file__)), "trusted-proxies.py"))
trusted_proxies = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trusted_proxies)


class TrustedProxiesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        trusted_proxies.PATH = os.path.join(tmp.name, ".storage", "http")

    def run_main(self, value):
        with mock.patch.dict(os.environ, {"TRUSTED_PROXIES": value}):
            trusted_proxies.main()
        with open(trusted_proxies.PATH) as f:
            return json.load(f)

    def test_creates_the_store_with_the_proxies(self):
        store = self.run_main("10.244.0.0/16, 192.168.1.5")
        stable = store["data"]["stable"]
        self.assertEqual(stable["trusted_proxies"], ["10.244.0.0/16", "192.168.1.5/32"])
        self.assertTrue(stable["use_x_forwarded_for"])
        self.assertEqual(stable["server_port"], 8123)
        self.assertEqual(store["key"], "http")

    def test_empty_list_turns_forwarding_off(self):
        stable = self.run_main(" , ")["data"]["stable"]
        self.assertEqual(stable["trusted_proxies"], [])
        self.assertFalse(stable["use_x_forwarded_for"])

    def test_keeps_other_keys_and_updates_both_slots(self):
        os.makedirs(os.path.dirname(trusted_proxies.PATH))
        with open(trusted_proxies.PATH, "w") as f:
            json.dump({"version": 3, "data": {"stable": {"server_port": 9000}, "pending": {"server_port": 9001}}}, f)
        data = self.run_main("10.0.0.0/8")["data"]
        self.assertEqual(data["stable"]["server_port"], 9000)
        self.assertEqual(data["pending"]["trusted_proxies"], ["10.0.0.0/8"])

    def test_rejects_an_invalid_network(self):
        with mock.patch.dict(os.environ, {"TRUSTED_PROXIES": "not-a-network"}):
            with self.assertRaises(ValueError):
                trusted_proxies.main()
        self.assertFalse(os.path.exists(trusted_proxies.PATH))


if __name__ == "__main__":
    unittest.main()
