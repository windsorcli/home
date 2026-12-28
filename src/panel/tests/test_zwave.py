import json

import pytest

from panel import commands, registry
from panel.state import State
from panel.zwave import GATEWAY

ROOMS = """
areas: [{area_id: den, name: Den}]
devices:
  - {device: zwave/Paper Lantern, area_id: den, labels: [light]}
"""
LANTERN = "zwave/Paper Lantern"


def value(command_class, prop, key=None):
    return {"commandClass": command_class, "endpoint": 0, "property": prop, "propertyKey": key}


def node(node_id=7, loc="home", white=True, color=False):
    values = [value(38, "targetValue")]
    if white:
        values += [value(51, "targetColor", 0), value(51, "targetColor", 1)]
    if color:
        values += [value(51, "targetColor", k) for k in (2, 3, 4)]
    return {"id": node_id, "name": "Paper Lantern", "loc": loc, "values": values}


def feed(state, topic, payload):
    state.on_message(topic, payload.encode())


def with_node(**kwargs):
    made = State(registry.build(ROOMS))
    feed(made, GATEWAY, json.dumps({"success": True, "result": [node(**kwargs)]}))
    return made


@pytest.fixture
def state():
    return with_node()


def shown(state):
    return state.snapshot()["devices"][LANTERN]


def test_a_node_name_may_hold_spaces(state):
    assert LANTERN in state.registry.devices


def test_state_follows_the_value_topics_of_the_node(state):
    feed(state, "zwave/home/7/38/0/currentValue", "99")
    feed(state, "zwave/home/7/51/0/currentColor/0", "255")
    feed(state, "zwave/home/7/51/0/currentColor/1", "0")
    assert shown(state) == {"on": True, "brightness": 100, "temp": 0}


def test_a_level_of_zero_is_off(state):
    feed(state, "zwave/home/7/38/0/currentValue", "0")
    assert shown(state) == {"on": False, "brightness": None}


def test_supports_follow_the_values_of_the_node(state):
    device = state.registry.devices[LANTERN]
    assert state.dimmable(device)
    assert state.supports(device) == ["temp"]
    assert with_node(white=False).supports(device) == []


@pytest.mark.parametrize(
    ("request_", "messages"),
    [
        ({"on": True}, [("zwave/home/7/38/0/targetValue/set", "255")]),
        ({"on": False}, [("zwave/home/7/38/0/targetValue/set", "0")]),
        ({"brightness": 100}, [("zwave/home/7/38/0/targetValue/set", "99")]),
        (
            {"temp": 1000},
            [
                ("zwave/home/7/51/0/targetColor/0/set", "0"),
                ("zwave/home/7/51/0/targetColor/1/set", "255"),
            ],
        ),
    ],
)
def test_commands(state, request_, messages):
    command = {"type": "device", "device": LANTERN, **request_}
    assert commands.plan(state, command) == messages


def test_a_node_outside_the_home_location_takes_no_command():
    with pytest.raises(commands.CommandError):
        commands.plan(with_node(loc="secure"), {"type": "device", "device": LANTERN, "on": True})


def channels(state, *values):
    for key, level in enumerate(values):
        feed(state, f"zwave/home/7/51/0/currentColor/{key}", str(level))


def sets(*values, first=0):
    return [
        (f"zwave/home/7/51/0/targetColor/{key}/set", str(level))
        for key, level in enumerate(values, first)
    ]


def test_a_node_with_red_green_and_blue_takes_a_color():
    made = with_node(color=True)
    assert made.supports(made.registry.devices[LANTERN]) == ["temp", "color"]
    command = {"type": "device", "device": LANTERN, "color": {"h": 120, "s": 100}}
    assert commands.plan(made, command) == [*sets(0, 255, 0, first=2), *sets(0, 0)]


def test_warmth_turns_the_color_channels_off():
    made = with_node(color=True)
    command = {"type": "device", "device": LANTERN, "temp": 0}
    assert commands.plan(made, command) == [*sets(255, 0), *sets(0, 0, 0, first=2)]


def test_a_color_node_reports_its_color_until_a_white_is_on():
    made = with_node(color=True)
    channels(made, 0, 0, 0, 0, 255)
    assert shown(made)["color"] == {"h": 240, "s": 100}
    assert "temp" not in shown(made)
    channels(made, 255, 0, 0, 0, 0)
    assert shown(made)["color"] is None
    assert shown(made)["temp"] == 0
