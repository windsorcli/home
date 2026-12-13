import importlib.util
import os
import tempfile
import unittest
from unittest import mock

here = os.path.dirname(os.path.abspath(__file__))


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(here, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rooms = load("rooms")
driver = load("driver")

SAMPLE = """\
floors:
  - floor_id: upstairs
    name: Upstairs
    level: 1
areas:
  - area_id: loft  # the attic
    name: Loft
    floor_id: upstairs
    icon: mdi:sofa
    aliases: [Attic, "Top: floor"]
labels:
  - label_id: night_light
    name: Night light
    color: indigo
devices:
  - device: tuya2mqtt/bulb-6ec519
    name_by_user: Reading lamp
    area_id: loft
    labels: [night_light]
  - identifier: hue:00178801
    area_id: null
"""


class FakeAdmin:
    """Models the floor, area, label, and device registries."""

    def __init__(self):
        self.registries = {"floor": [], "area": [], "label": []}
        self.devices = []
        self.calls = []

    def command(self, kind, **fields):
        self.calls.append((kind, fields))
        parts = kind.split("/")
        if parts[1] == "device_registry":
            if parts[2] == "list":
                return self.devices
            device = next(d for d in self.devices if d["id"] == fields["device_id"])
            device.update({k: v for k, v in fields.items() if k != "device_id"})
            return device
        name = parts[1].replace("_registry", "")
        rows, id_field = self.registries[name], name + "_id"
        if parts[2] == "list":
            return rows
        if parts[2] == "create":
            row = dict(fields, **{id_field: fields["name"].lower().replace(" ", "_")})
            rows.append(row)
            return row
        row = next(r for r in rows if r[id_field] == fields[id_field])
        row.update(fields)
        return row

    def updates(self):
        return [c for c in self.calls if c[0].endswith("/update")]


def device(did, name, identifier, **extra):
    return dict({"id": did, "name": name, "identifiers": [["mqtt", identifier]]}, **extra)


class ParseTest(unittest.TestCase):
    def test_reads_the_sample(self):
        data = rooms.load(SAMPLE)
        self.assertEqual(data["floors"][0], {"floor_id": "upstairs", "name": "Upstairs", "level": 1})
        self.assertEqual(data["areas"][0]["aliases"], ["Attic", "Top: floor"])
        self.assertEqual(data["areas"][0]["icon"], "mdi:sofa")
        self.assertIsNone(data["devices"][1]["area_id"])

    def test_reads_json(self):
        self.assertEqual(rooms.load('{"floors": [{"floor_id": "a", "name": "A"}]}')["floors"][0]["name"], "A")

    def test_rejects_a_bad_id(self):
        with self.assertRaises(rooms.RoomsError):
            rooms.load("areas:\n  - area_id: Loft\n    name: Loft\n")

    def test_rejects_an_unknown_field(self):
        with self.assertRaises(rooms.RoomsError):
            rooms.load("labels:\n  - label_id: a\n    name: A\n    shade: red\n")

    def test_rejects_a_repeated_device_and_a_repeated_name(self):
        with self.assertRaises(rooms.RoomsError):
            rooms.load("devices:\n  - device: a/b\n  - device: a/b\n")
        with self.assertRaises(rooms.RoomsError):
            rooms.load("devices:\n  - device: a/b\n    name_by_user: X\n  - device: a/c\n    name_by_user: X\n")

    def test_rejects_a_device_with_both_keys(self):
        with self.assertRaises(rooms.RoomsError):
            rooms.load("devices:\n  - device: a/b\n    identifier: c:d\n")

    def test_dump_round_trips(self):
        data = rooms.load(SAMPLE)
        self.assertEqual(rooms.load(rooms.dump(data)), data)

    def test_dump_quotes_ambiguous_strings(self):
        data = {"labels": [{"label_id": "a", "name": "true"}, {"label_id": "b", "name": "12"}, {"label_id": "c", "name": "x: y"}]}
        self.assertEqual(rooms.load(rooms.dump(data)), data)


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.admin = FakeAdmin()
        self.log = mock.Mock()

    def apply(self, text=SAMPLE):
        return rooms.Rooms(self.admin, self.log).apply(rooms.load(text))

    def test_creates_the_missing_items_and_sets_the_device(self):
        self.admin.devices = [device("d1", "bulb-6ec519", "tuya2mqtt_eb41"), device("d2", "Hub", "hue:x")]
        self.admin.devices[1]["identifiers"] = [["hue", "00178801"]]
        self.admin.devices[1]["area_id"] = "kitchen"
        self.assertEqual(self.apply(), 0)
        self.assertEqual([r["name"] for r in self.admin.registries["floor"]], ["Upstairs"])
        self.assertEqual(self.admin.registries["label"][0]["color"], "indigo")
        self.assertEqual(self.admin.devices[0]["name_by_user"], "Reading lamp")
        self.assertEqual(self.admin.devices[0]["labels"], ["night_light"])
        self.assertIsNone(self.admin.devices[1]["area_id"])

    def test_a_second_apply_changes_nothing(self):
        self.admin.devices = [device("d1", "bulb-6ec519", "tuya2mqtt_eb41")]
        self.apply()
        self.admin.calls.clear()
        self.apply()
        self.assertEqual([c for c in self.admin.calls if not c[0].endswith("/list")], [])

    def test_changes_only_the_fields_the_file_lists(self):
        self.admin.registries["area"] = [{"area_id": "loft", "name": "Old", "picture": "x.png", "floor_id": None}]
        self.apply("areas:\n  - area_id: loft\n    name: Loft\n")
        self.assertEqual(self.admin.updates(), [("config/area_registry/update", {"area_id": "loft", "name": "Loft"})])

    def test_never_deletes_and_leaves_unlisted_items(self):
        self.admin.registries["label"] = [{"label_id": "keep", "name": "Keep"}]
        self.admin.devices = [device("d9", "other", "tuya2mqtt_zz", name_by_user="Mine")]
        self.apply()
        self.assertEqual(self.admin.devices[0]["name_by_user"], "Mine")
        self.assertTrue(any(r["label_id"] == "keep" for r in self.admin.registries["label"]))
        self.assertFalse([c for c in self.admin.calls if "delete" in c[0]])

    def test_sets_every_match_and_warns(self):
        self.admin.devices = [device("d1", "bulb-6ec519", "tuya2mqtt_a"), device("d2", "bulb-6ec519", "tuya2mqtt_b")]
        self.apply()
        self.assertEqual([d["name_by_user"] for d in self.admin.devices], ["Reading lamp"] * 2)
        self.assertTrue(any("matches 2 devices" in c.args[0] and "d1" in c.args[0] and "d2" in c.args[0] for c in self.log.call_args_list))

    def test_reports_a_device_with_no_match(self):
        self.assertEqual(self.apply("devices:\n  - device: tuya2mqtt/nope\n    area_id: loft\n"), 1)

    def test_matches_a_lutron_name_with_spaces(self):
        self.admin.devices = [device("d1", "Loft Pico", "lutron2mqtt_12")]
        self.apply("devices:\n  - device: lutron2mqtt/Loft Pico\n    name_by_user: Remote\n")
        self.assertEqual(self.admin.devices[0]["name_by_user"], "Remote")

    def test_a_device_key_needs_the_right_bridge(self):
        self.admin.devices = [device("d1", "bulb-6ec519", "lutron2mqtt_a")]
        self.assertEqual(self.apply("devices:\n  - device: tuya2mqtt/bulb-6ec519\n    area_id: loft\n"), 1)

    def test_matches_an_existing_area_by_name_and_warns_about_the_id(self):
        self.admin.registries["area"] = [{"area_id": "attic", "name": "loft"}]
        self.apply("areas:\n  - area_id: loft\n    name: Loft\n    icon: mdi:sofa\n")
        self.assertEqual(self.admin.registries["area"][0]["icon"], "mdi:sofa")
        self.assertEqual(len(self.admin.registries["area"]), 1)


class ExportTest(unittest.TestCase):
    def test_writes_a_file_that_applies_back_to_the_same_state(self):
        admin = FakeAdmin()
        admin.registries["floor"] = [{"floor_id": "upstairs", "name": "Upstairs", "level": 1, "icon": None, "aliases": []}]
        admin.registries["area"] = [{"area_id": "loft", "name": "Loft", "floor_id": "upstairs", "aliases": ["Attic"], "labels": [], "picture": "p"}]
        admin.registries["label"] = [{"label_id": "night_light", "name": "Night light", "color": "indigo", "icon": None, "description": None}]
        admin.devices = [
            device("d1", "bulb-6ec519", "tuya2mqtt_eb41", name_by_user="Reading lamp", area_id="loft", labels=["night_light"]),
            device("d2", "plain", "tuya2mqtt_cc"),
            {"id": "d3", "name": "Hub", "identifiers": [["hue", "00178801"]], "area_id": "loft"},
        ]
        data = rooms.export(admin)
        self.assertEqual(data["floors"], [{"floor_id": "upstairs", "name": "Upstairs", "level": 1}])
        self.assertEqual(data["areas"][0], {"area_id": "loft", "name": "Loft", "floor_id": "upstairs", "aliases": ["Attic"]})
        self.assertEqual(
            data["devices"],
            [
                {"identifier": "hue:00178801", "area_id": "loft"},
                {"device": "tuya2mqtt/bulb-6ec519", "name_by_user": "Reading lamp", "area_id": "loft", "labels": ["night_light"]},
            ],
        )
        self.assertEqual(rooms.load(rooms.dump(data)), data)

    def test_driver_command_prints_the_file(self):
        admin = FakeAdmin()
        admin.registries["label"] = [{"label_id": "a", "name": "A"}]

        class Ha:
            def admin(self):
                return admin_cm

        class Cm:
            def __enter__(self):
                return admin

            def __exit__(self, *_):
                pass

        admin_cm = Cm()
        with mock.patch("sys.stdout") as out:
            driver.rooms_export(Ha())
        self.assertEqual("".join(c.args[0] for c in out.write.call_args_list), "labels:\n- label_id: a\n  name: A\n")

    def test_main_exits_0_on_success_and_1_on_failure(self):
        with mock.patch.object(driver, "rooms_export"), mock.patch.object(driver, "Api"), mock.patch("sys.argv", ["driver.py", "rooms-export"]):
            self.assertEqual(driver.main(), 0)
        failure = mock.patch.object(driver, "rooms_export", side_effect=driver.HomeAssistantUnavailable("down"))
        with failure, mock.patch.object(driver, "Api"), mock.patch("sys.argv", ["driver.py", "rooms-export"]), mock.patch("sys.stderr"):
            self.assertEqual(driver.main(), 1)
        with mock.patch.object(driver, "Api"), mock.patch("sys.argv", ["driver.py", "other"]), mock.patch("sys.stderr"):
            self.assertEqual(driver.main(), 2)


class DriverSyncTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "rooms.yaml")
        self.admin = FakeAdmin()
        self.driver = driver.Driver(None, None, rooms_path=self.path)
        mock.patch.object(driver, "log").start()
        self.addCleanup(mock.patch.stopall)

    def write(self, text):
        with open(self.path, "w") as f:
            f.write(text)

    def test_does_nothing_without_the_file(self):
        self.assertFalse(self.driver.sync_rooms(self.admin))
        self.assertEqual(self.admin.calls, [])

    def test_applies_once_and_again_after_a_change(self):
        self.write("labels:\n  - label_id: a\n    name: A\n")
        self.driver.sync_rooms(self.admin)
        count = len(self.admin.calls)
        self.driver.sync_rooms(self.admin)
        self.assertEqual(len(self.admin.calls), count)
        self.write("labels:\n  - label_id: a\n    name: B\n")
        self.driver.sync_rooms(self.admin)
        self.assertEqual(self.admin.registries["label"][0]["name"], "B")

    def test_an_invalid_file_changes_nothing(self):
        self.write("areas:\n  - area_id: BAD\n    name: x\n")
        self.assertFalse(self.driver.sync_rooms(self.admin))
        self.assertEqual(self.admin.calls, [])

    def test_retries_when_home_assistant_refuses(self):
        self.write("labels:\n  - label_id: a\n    name: A\n")
        with mock.patch.object(self.admin, "command", side_effect=driver.Refused("config/label_registry/list")):
            self.assertTrue(self.driver.sync_rooms(self.admin))
        self.assertFalse(self.driver.sync_rooms(self.admin))
        self.assertEqual(len(self.admin.registries["label"]), 1)

    def test_applies_again_while_a_device_has_no_match(self):
        self.write("devices:\n  - device: tuya2mqtt/new\n    area_id: loft\n")
        self.driver.sync_rooms(self.admin)
        self.admin.devices = [device("d1", "new", "tuya2mqtt_a")]
        self.driver.sync_rooms(self.admin)
        self.assertEqual(self.admin.devices[0]["area_id"], "loft")


if __name__ == "__main__":
    unittest.main()
