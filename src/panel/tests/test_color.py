import json

import pytest

from panel import commands, registry
from panel.outbox import Outbox
from panel.state import State

ROOMS = """
areas: [{area_id: kitchen, name: Kitchen}]
devices:
  - {device: zigbee2mqtt/0x01, area_id: kitchen, labels: [light]}
  - {device: tuya2mqtt/bulb-1, area_id: kitchen, labels: [light]}
"""
HUE = "zigbee2mqtt/0x01"
TUYA = "tuya2mqtt/bulb-1"
DEFINITION = [
    {
        "type": "light",
        "features": [
            {"name": "state"},
            {"name": "brightness"},
            {"name": "color_temp", "value_min": 153, "value_max": 500},
            {"name": "color_xy"},
        ],
    }
]


def feed(state, topic, payload):
    state.on_message(topic, payload.encode())


@pytest.fixture
def state():
    made = State(registry.build(ROOMS, {"bulb-1": "id1"}))
    device = {
        "ieee_address": "0x01",
        "friendly_name": "home/hue",
        "definition": {"exposes": DEFINITION},
    }
    feed(made, "zigbee2mqtt/bridge/devices", json.dumps([device]))
    return made


def hue(state, **doc):
    feed(state, "zigbee2mqtt/home/hue", json.dumps({"state": "ON", **doc}))
    return state.snapshot()["devices"][HUE]


def test_a_zigbee_bulb_supports_what_its_definition_exposes(state):
    device = state.registry.devices[HUE]
    assert state.dimmable(device)
    assert state.supports(device) == ["temp", "color"]


def test_zigbee_state_in_color_temp_mode(state):
    shown = hue(state, brightness=127, color_temp=500, color_mode="color_temp")
    assert shown == {"on": True, "brightness": 50, "temp": 0, "color": None}


def test_zigbee_color_from_hue_and_saturation(state):
    shown = hue(state, color_mode="hs", color={"hue": 200, "saturation": 80})
    assert shown["color"] == {"h": 200, "s": 80}


def test_zigbee_color_from_xy(state):
    shown = hue(state, color_mode="xy", color={"x": 0.64, "y": 0.33})
    assert shown["color"] == {"h": 0, "s": 100}


def test_tuya_color_shows_only_in_color_mode(state):
    device = state.registry.devices[TUYA]
    assert state.supports(device) == []
    feed(state, "tuya2mqtt/id1/light_color/state", "120,90")
    feed(state, "tuya2mqtt/id1/light_mode/state", "white")
    assert state.supports(device) == ["color"]
    assert state.snapshot()["devices"][TUYA]["color"] is None
    feed(state, "tuya2mqtt/id1/light_mode/state", "colour")
    assert state.snapshot()["devices"][TUYA]["color"] == {"h": 120, "s": 90}


def test_a_room_color_reaches_each_color_bulb(state):
    feed(state, "tuya2mqtt/id1/light_color/state", "0,0")
    plan = commands.plan(state, {"type": "room", "room": "kitchen", "color": {"h": 30, "s": 60}})
    assert plan == [
        ("zigbee2mqtt/home/hue/set", '{"color": {"hue": 30, "saturation": 60}}'),
        ("tuya2mqtt/id1/light_color/set", "30,60"),
    ]


@pytest.mark.parametrize(
    ("request_", "payload"),
    [
        ({"brightness": 50}, {"state": "ON", "brightness": 127}),
        ({"temp": 0}, {"color_temp": 500}),
        ({"temp": 1000}, {"color_temp": 153}),
    ],
)
def test_zigbee_brightness_and_temp(state, request_, payload):
    hue(state, color_temp=300)
    [(topic, sent)] = commands.plan(state, {"type": "device", "device": HUE, **request_})
    assert (topic, json.loads(sent)) == ("zigbee2mqtt/home/hue/set", payload)


@pytest.mark.parametrize(
    "extra",
    [
        {"color": {"h": 360, "s": 0}},
        {"color": {"h": 0, "s": 101}},
        {"color": {"h": 1.5, "s": 0}},
        {"color": {"h": 0}},
        {"color": "red"},
        {"color": {"h": 0, "s": 0}, "on": True},
        {"color": {"h": 0, "s": 0}, "temp": 1},
    ],
)
def test_a_bad_color_is_rejected(state, extra):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, {"type": "device", "device": HUE, **extra})
    assert error.value.status == 400


def test_the_outbox_keeps_different_zigbee_attributes_apart():
    box = Outbox(lambda topic, payload: None)
    box.put([("z/set", '{"color_temp": 200}'), ("z/set", '{"state": "ON", "brightness": 9}')])
    box.put([("z/set", '{"color_temp": 300}')])
    assert [p for _, p in box._queue.values()] == [
        '{"color_temp": 300}',
        '{"state": "ON", "brightness": 9}',
    ]
