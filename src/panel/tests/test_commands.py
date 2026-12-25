import pytest

from panel import commands


def test_room_off_reaches_each_device_through_its_bridge(state):
    state.on_message(
        "zigbee2mqtt/bridge/devices",
        b'[{"ieee_address": "0xabc", "friendly_name": "home/neon"}]',
    )
    messages = commands.plan(state, {"type": "room", "room": "living_room", "on": False})
    assert ("tuya2mqtt/id1/light_switch/set", "OFF") in messages
    assert ("tuya2mqtt/id2/light_switch/set", "OFF") in messages
    assert ("zigbee2mqtt/home/neon/set", '{"state": "OFF"}') in messages


def test_brightness_scales_and_switches_on(state):
    messages = commands.plan(
        state, {"type": "device", "device": "tuya2mqtt/bulb-1", "brightness": 50}
    )
    assert messages == [
        ("tuya2mqtt/id1/light_brightness/set", "500"),
        ("tuya2mqtt/id1/light_switch/set", "ON"),
    ]


def test_strip_uses_outlets_it_has_published(state):
    state.on_message("tuya2mqtt/id3/outlet_1_switch/state", b"ON")
    messages = commands.plan(state, {"type": "room", "room": "laundry_room", "on": False})
    assert messages == [("tuya2mqtt/id3/outlet_1_switch/set", "OFF")]


def test_strip_without_known_outlets_is_a_conflict(state):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, {"type": "room", "room": "laundry_room", "on": True})
    assert error.value.status == 409


def test_all_off_switches_lights_only(state):
    topics = [t for t, _ in commands.plan(state, {"type": "all_off"})]
    assert sorted(topics) == ["tuya2mqtt/id1/light_switch/set", "tuya2mqtt/id2/light_switch/set"]


@pytest.mark.parametrize(
    "request_",
    [
        None,
        [],
        {"type": "nope"},
        {"type": "room", "room": "living_room"},
        {"type": "room", "room": "living_room", "on": "yes"},
        {"type": "device", "device": "tuya2mqtt/bulb-1", "brightness": 0},
        {"type": "device", "device": "tuya2mqtt/bulb-1", "brightness": 101},
        {"type": "device", "device": "tuya2mqtt/bulb-1", "brightness": True},
    ],
)
def test_bad_requests_are_rejected(state, request_):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, request_)
    assert error.value.status == 400


@pytest.mark.parametrize(
    "request_",
    [
        {"type": "room", "room": "hallway", "on": True},
        {"type": "device", "device": "tuya2mqtt/sensor-1", "on": True},
        {"type": "device", "device": "tuya2mqtt/#", "on": True},
        {"type": "device", "device": ["x"], "on": True},
    ],
)
def test_targets_outside_the_registry_are_not_found(state, request_):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, request_)
    assert error.value.status == 404


def test_brightness_on_plug_is_a_conflict(state):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, {"type": "device", "device": "zigbee2mqtt/0xabc", "brightness": 40})
    assert error.value.status == 409


def test_every_planned_topic_is_a_set_topic_of_a_bridge(state):
    requests = [
        {"type": "all_off"},
        {"type": "room", "room": "living_room", "on": True},
        {"type": "room", "room": "living_room", "brightness": 30},
    ]
    for request in requests:
        for topic, _ in commands.plan(state, request):
            assert topic.endswith("/set")
            assert topic.split("/")[0] in ("tuya2mqtt", "zigbee2mqtt")


def test_outlet_switches_one_outlet_of_a_strip(state):
    state.on_message("tuya2mqtt/id3/outlet_1_switch/state", b"ON")
    state.on_message("tuya2mqtt/id3/outlet_2_switch/state", b"ON")
    messages = commands.plan(
        state,
        {"type": "device", "device": "tuya2mqtt/plug-1", "outlet": "outlet_2_switch", "on": False},
    )
    assert messages == [("tuya2mqtt/id3/outlet_2_switch/set", "OFF")]


@pytest.mark.parametrize(
    ("request_", "status"),
    [
        (
            {"type": "device", "device": "tuya2mqtt/plug-1", "outlet": "nope_switch", "on": True},
            404,
        ),
        (
            {
                "type": "device",
                "device": "tuya2mqtt/bulb-1",
                "outlet": "outlet_1_switch",
                "on": True,
            },
            409,
        ),
        (
            {
                "type": "device",
                "device": "tuya2mqtt/plug-1",
                "outlet": "outlet_1_switch",
                "brightness": 5,
            },
            400,
        ),
        ({"type": "room", "room": "laundry_room", "outlet": "outlet_1_switch", "on": True}, 400),
    ],
)
def test_outlet_errors(state, request_, status):
    state.on_message("tuya2mqtt/id3/outlet_1_switch/state", b"ON")
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, request_)
    assert error.value.status == status


def test_action_publishes_the_room_to_a_fixed_topic(state):
    messages = commands.plan(
        state, {"type": "action", "action": "clean", "room": "living_room"}, ["clean"]
    )
    assert messages == [("panel/action/clean", '{"room": "living_room"}')]


@pytest.mark.parametrize(
    ("request_", "status"),
    [
        ({"type": "action", "action": "dock", "room": "living_room"}, 404),
        ({"type": "action", "action": "clean#", "room": "living_room"}, 404),
        ({"type": "action", "action": "clean", "room": "attic"}, 404),
        ({"type": "action", "action": "clean"}, 400),
        ({"type": "action", "room": "living_room"}, 400),
        ({"type": "action", "action": ["clean"], "room": "living_room"}, 400),
    ],
)
def test_action_must_be_allowed_and_name_a_room(state, request_, status):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, request_, ["clean"])
    assert error.value.status == status


def test_no_action_is_allowed_by_default(state):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, {"type": "action", "action": "clean", "room": "living_room"})
    assert error.value.status == 404


def test_temp_reaches_only_the_bulbs_that_support_it(state):
    state.on_message("tuya2mqtt/id1/light_color_temp/state", b"0")
    messages = commands.plan(state, {"type": "room", "room": "living_room", "temp": 1000})
    assert messages == [("tuya2mqtt/id1/light_color_temp/set", "1000")]
    messages = commands.plan(state, {"type": "device", "device": "tuya2mqtt/bulb-1", "temp": 0})
    assert messages == [("tuya2mqtt/id1/light_color_temp/set", "0")]


@pytest.mark.parametrize("temp", [-1, 1001, 400.5, "400", True, None])
def test_bad_temp_is_rejected(state, temp):
    state.on_message("tuya2mqtt/id1/light_color_temp/state", b"0")
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, {"type": "device", "device": "tuya2mqtt/bulb-1", "temp": temp})
    assert error.value.status == 400


@pytest.mark.parametrize("extra", [{"on": True}, {"brightness": 5}, {"outlet": "outlet_1_switch"}])
def test_temp_does_not_go_with_another_value(state, extra):
    state.on_message("tuya2mqtt/id1/light_color_temp/state", b"0")
    request = {"type": "device", "device": "tuya2mqtt/bulb-1", "temp": 400, **extra}
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, request)
    assert error.value.status == 400


@pytest.mark.parametrize(
    "target",
    [{"type": "device", "device": "tuya2mqtt/bulb-1"}, {"type": "room", "room": "laundry_room"}],
)
def test_temp_without_support_is_a_conflict(state, target):
    with pytest.raises(commands.CommandError) as error:
        commands.plan(state, {**target, "temp": 400})
    assert error.value.status == 409
