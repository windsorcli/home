import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("mqtt_entry", os.path.join(os.path.dirname(os.path.abspath(__file__)), "mqtt-entry.py"))
mqtt_entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mqtt_entry)

DATA = {"broker": "broker.example", "port": 1883, "username": "ha", "password": "pw"}


class MqttEntryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mqtt_entry.PATH = os.path.join(tmp.name, ".storage", "core.config_entries")

    def put(self, store):
        os.makedirs(os.path.dirname(mqtt_entry.PATH), exist_ok=True)
        with open(mqtt_entry.PATH, "w") as f:
            json.dump(store, f)

    def get(self):
        with open(mqtt_entry.PATH) as f:
            return json.load(f)

    def entry(self, **data):
        return {"domain": "mqtt", "version": 2, "data": dict(DATA, **data), "modified_at": "old"}

    def test_creates_the_store_and_entry(self):
        mqtt_entry.sync(DATA)
        store = self.get()
        (entry,) = store["data"]["entries"]
        self.assertEqual(entry["domain"], "mqtt")
        self.assertEqual(entry["data"], DATA)
        self.assertEqual(entry["title"], "broker.example")
        self.assertEqual(len(entry["entry_id"]), 26)

    def test_keeps_other_entries(self):
        self.put({"version": 1, "data": {"entries": [{"domain": "other", "version": 1}]}})
        mqtt_entry.sync(DATA)
        self.assertEqual([e["domain"] for e in self.get()["data"]["entries"]], ["other", "mqtt"])

    def test_updates_a_changed_entry(self):
        self.put({"version": 1, "data": {"entries": [self.entry(password="old")]}})
        mqtt_entry.sync(DATA)
        entry = self.get()["data"]["entries"][0]
        self.assertEqual(entry["data"]["password"], "pw")
        self.assertNotEqual(entry["modified_at"], "old")

    def test_leaves_a_matching_entry_untouched(self):
        self.put({"version": 1, "data": {"entries": [self.entry()]}})
        before = os.stat(mqtt_entry.PATH).st_mtime_ns
        mqtt_entry.sync(DATA)
        self.assertEqual(os.stat(mqtt_entry.PATH).st_mtime_ns, before)
        self.assertEqual(self.get()["data"]["entries"][0]["modified_at"], "old")

    def test_refuses_an_unknown_store_version(self):
        self.put({"version": 2, "data": {"entries": []}})
        with self.assertRaises(SystemExit):
            mqtt_entry.sync(DATA)

    def test_refuses_an_unknown_entry_version(self):
        entry = self.entry()
        entry["version"] = 3
        self.put({"version": 1, "data": {"entries": [entry]}})
        with self.assertRaises(SystemExit):
            mqtt_entry.sync(DATA)

    def test_main_reads_the_environment(self):
        env = {"MQTT_HOST": "h", "MQTT_PORT": "8883", "MQTT_USERNAME": "u", "MQTT_PASSWORD": "p"}
        with mock.patch.dict(os.environ, env):
            mqtt_entry.main()
        self.assertEqual(self.get()["data"]["entries"][0]["data"], {"broker": "h", "port": 8883, "username": "u", "password": "p"})


if __name__ == "__main__":
    unittest.main()
