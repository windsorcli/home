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


def node(node_id=7, loc="home", white=True):
    values = [value(38, "targetValue")]
    if white:
        values += [value(51, "targetColor", 0), value(51, "targetColor", 1)]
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
