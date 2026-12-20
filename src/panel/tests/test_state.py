import json


def feed(state, topic, payload):
    state.on_message(topic, payload.encode())


def test_room_state_and_brightness(state):
    feed(state, "tuya2mqtt/id1/light_switch/state", "ON")
    feed(state, "tuya2mqtt/id1/light_brightness/state", "500")
    feed(state, "tuya2mqtt/id2/light_switch/state", "OFF")
    snap = state.snapshot()
    assert snap["rooms"]["living_room"] == {"on": True, "brightness": 50}
    assert snap["devices"]["tuya2mqtt/bulb-2"]["on"] is False
    assert snap["rooms"]["laundry_room"]["on"] is False


def test_unknown_state_is_none(state):
    assert state.snapshot()["devices"]["tuya2mqtt/bulb-1"]["on"] is None


def test_strip_is_on_when_any_outlet_is_on(state):
    feed(state, "tuya2mqtt/id3/outlet_1_switch/state", "OFF")
    feed(state, "tuya2mqtt/id3/outlet_2_switch/state", "ON")
    assert state.snapshot()["rooms"]["laundry_room"]["on"] is True
    assert state.tuya_switch_keys(state.registry.devices["tuya2mqtt/plug-1"]) == [
        "outlet_1_switch",
        "outlet_2_switch",
    ]


def test_zigbee_state_by_friendly_name(state):
    feed(
        state,
        "zigbee2mqtt/bridge/devices",
        json.dumps([{"ieee_address": "0xabc", "friendly_name": "home/neon"}]),
    )
    feed(state, "zigbee2mqtt/home/neon", json.dumps({"state": "ON"}))
    assert state.snapshot()["devices"]["zigbee2mqtt/0xabc"]["on"] is True


def test_zigbee_state_outside_the_home_zone_is_ignored(state):
    feed(
        state,
        "zigbee2mqtt/bridge/devices",
        json.dumps([{"ieee_address": "0xabc", "friendly_name": "secure/neon"}]),
    )
    feed(state, "zigbee2mqtt/secure/neon", json.dumps({"state": "ON"}))
    assert state.snapshot()["devices"]["zigbee2mqtt/0xabc"]["on"] is None


def test_air_converts_temperature_to_fahrenheit(state):
    feed(state, "tuya2mqtt/id4/temperature/state", "20")
    feed(state, "tuya2mqtt/id4/carbon_dioxide/state", "612")
    air = state.snapshot()["air"]
    assert air["temperature"] == 68
    assert air["co2"] == 612
    assert air["pm25"] is None
    assert {s["id"]: s["unit"] for s in state.air_specs()}["temperature"] == "°F"


def test_bad_messages_are_ignored(state):
    feed(state, "zigbee2mqtt/home/neon", "not json")
    feed(state, "tuya2mqtt/id4/temperature/state", "n/a")
    feed(state, "other/topic", "x")
    assert state.snapshot()["air"]["temperature"] is None


def test_watchers_run_on_change(state):
    calls = []
    state.watch(lambda: calls.append(1))
    feed(state, "tuya2mqtt/id1/light_switch/state", "ON")
    state.set_connected(True)
    state.set_connected(True)
    assert len(calls) == 2


def test_strip_reports_each_outlet(state):
    feed(state, "tuya2mqtt/id3/outlet_1_switch/state", "OFF")
    feed(state, "tuya2mqtt/id3/outlet_2_switch/state", "ON")
    device = state.snapshot()["devices"]["tuya2mqtt/plug-1"]
    assert device["outlets"] == {"outlet_1_switch": False, "outlet_2_switch": True}
