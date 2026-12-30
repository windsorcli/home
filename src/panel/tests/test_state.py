import json

from panel.state import TRACE_POINTS, TRACE_STEP_SECONDS, State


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


def test_temp_shows_only_for_a_bulb_that_reports_it(state):
    feed(state, "tuya2mqtt/id1/light_switch/state", "ON")
    feed(state, "tuya2mqtt/id1/light_color_temp/state", "400")
    feed(state, "tuya2mqtt/id2/light_switch/state", "ON")
    snap = state.snapshot()
    assert snap["devices"]["tuya2mqtt/bulb-1"]["temp"] == 400
    assert "temp" not in snap["devices"]["tuya2mqtt/bulb-2"]
    assert snap["rooms"]["living_room"]["temp"] == 400
    assert "temp" not in snap["rooms"]["laundry_room"]
    devices = state.registry.devices
    assert state.supports(devices["tuya2mqtt/bulb-1"]) == ["temp"]
    assert state.supports(devices["tuya2mqtt/bulb-2"]) == []


def test_room_temp_is_the_average_of_the_bulbs_that_are_on(state):
    for did, temp in (("id1", "200"), ("id2", "600")):
        feed(state, f"tuya2mqtt/{did}/light_color_temp/state", temp)
    assert state.snapshot()["rooms"]["living_room"]["temp"] is None
    for did in ("id1", "id2"):
        feed(state, f"tuya2mqtt/{did}/light_switch/state", "ON")
    assert state.snapshot()["rooms"]["living_room"]["temp"] == 400


def test_pm1_and_pollen_show_only_after_the_sensor_reports_them(state):
    assert not {"pm1", "pollen"} & set(state.snapshot()["air"])
    feed(state, "tuya2mqtt/id4/pm1_0/state", "7")
    assert state.snapshot()["air"]["pm1"] == 7
    assert "pollen" not in state.snapshot()["air"]
    feed(state, "tuya2mqtt/id4/pollen/state", "3")
    assert [s["id"] for s in state.air_specs()][-2:] == ["pm1", "pollen"]


def test_meter_reports_watts_and_a_trace(reg):
    now = [0.0]
    state = State(reg, meters={"washer": "tuya2mqtt/plug-9"}, clock=lambda: now[0])
    unknown = state.snapshot()["meters"]["washer"]
    assert unknown == {"watts": None, "trace": [None] * TRACE_POINTS}
    feed(state, "tuya2mqtt/plug-9/power/state", "412.5")
    now[0] = TRACE_STEP_SECONDS
    feed(state, "tuya2mqtt/plug-9/power/state", "0.0")
    meter = state.snapshot()["meters"]["washer"]
    assert meter["watts"] == 0
    assert meter["trace"][-2:] == [412.5, 0]
    assert len(meter["trace"]) == TRACE_POINTS
    assert "tuya2mqtt/plug-9" not in state.snapshot()["devices"]


def test_meter_uses_the_device_id_of_a_named_device(reg):
    state = State(reg, meters={"washer": "tuya2mqtt/plug-1"})
    feed(state, "tuya2mqtt/id3/power/state", "5.5")
    assert state.snapshot()["meters"]["washer"]["watts"] == 5.5


def test_meter_trace_has_a_gap_while_the_broker_link_is_down(reg):
    now = [0.0]
    state = State(reg, meters={"washer": "tuya2mqtt/plug-9"}, clock=lambda: now[0])
    state.set_connected(True)
    feed(state, "tuya2mqtt/plug-9/power/state", "10")
    now[0] = TRACE_STEP_SECONDS
    state.set_connected(False)
    now[0] = 2 * TRACE_STEP_SECONDS
    state.set_connected(True)
    feed(state, "tuya2mqtt/plug-9/power/state", "20")
    assert state.snapshot()["meters"]["washer"]["trace"][-3:] == [10, None, 20]


def test_a_value_that_is_not_a_finite_number_counts_as_unknown(reg):
    state = State(reg, meters={"washer": "tuya2mqtt/plug-9"})
    feed(state, "tuya2mqtt/id1/light_color_temp/state", "nan")
    feed(state, "tuya2mqtt/plug-9/power/state", "inf")
    snap = state.snapshot()
    assert "temp" not in snap["devices"]["tuya2mqtt/bulb-1"]
    assert snap["meters"]["washer"]["watts"] is None
