import asyncio
import json
from pathlib import Path

import pytest

from automation_runner import devices, mqtt, resolver, triggers
from automation_runner.testing import Message, run_routine

API = "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/getNodes"


def _values(*ids: str) -> dict[str, dict[str, object]]:
    found: dict[str, dict[str, object]] = {}
    for item in ids:
        parts = item.split("-")
        value: dict[str, object] = {
            "id": item,
            "commandClass": int(parts[0]),
            "endpoint": int(parts[1]),
            "property": parts[2],
        }
        if len(parts) > 3:
            value["propertyKey"] = int(parts[3])
        found[item] = value
    return found


NODES = {
    "success": True,
    "message": "Success zwave api call",
    "result": [
        {"id": 1, "name": "Stick", "isControllerNode": True, "values": {}},
        {
            "id": 5,
            "name": "Desk Bulb",
            "loc": "home",
            "values": _values(
                "38-0-currentValue",
                "38-0-targetValue",
                "51-0-targetColor-0",
                "51-0-targetColor-1",
            ),
        },
        {
            "id": 6,
            "name": "Hall Plug",
            "loc": "home",
            "values": _values("37-0-currentValue", "37-0-targetValue"),
        },
        {"id": 7, "name": "", "values": {}},
        {"id": 8, "name": "Sensor", "loc": "home", "values": _values("49-0-Air temperature")},
        {"id": 9, "name": "Unplaced Bulb", "values": _values("38-0-targetValue")},
        {"id": 10, "name": "Front Lock", "loc": "secure", "values": _values("98-0-targetMode")},
    ],
}


@pytest.fixture
def registry(tmp_path: Path) -> triggers.Registry:
    rooms = tmp_path / "rooms.yaml"
    rooms.write_text(
        "areas:\n  - area_id: office\n    name: Office\n"
        "labels:\n  - label_id: reading\n    name: Reading\n"
        "devices:\n  - device: zwave/Desk Bulb\n    area_id: office\n    labels: [reading]\n"
    )
    triggers.current = triggers.Registry(("zwave/#",), rooms)
    triggers.current.resolver.update("zwave", json.dumps(NODES).encode())
    return triggers.current


def sink(registry: triggers.Registry) -> list[tuple[str, object]]:
    sent: list[tuple[str, object]] = []

    async def publisher(topic: str, payload: object, retain: bool) -> bool:
        sent.append((topic, payload))
        return True

    registry.publisher = publisher
    return sent


def test_the_answer_topic_is_the_device_list() -> None:
    assert resolver.Resolver.topic("zwave") == API
    assert resolver.Resolver(("zwave/#",)).bridge_of(API) == "zwave"
    assert resolver.Resolver(("tuya2mqtt/#",)).bridge_of(API) is None


def test_the_device_list_skips_the_controller_and_nodes_with_no_name_or_location(
    registry: triggers.Registry,
) -> None:
    found = devices.find(bridge="zwave")
    assert [(d.id, d.name) for d in found] == [
        ("5", "Desk Bulb"),
        ("6", "Hall Plug"),
        ("8", "Sensor"),
        ("10", "Front Lock"),
    ]
    assert [d.zone for d in found] == ["home", "home", "home", "secure"]
    assert found[0].area_id == "office"
    assert found[0].labels == ("reading",)
    assert found[2].exposes == ()


def test_the_location_is_not_the_area(registry: triggers.Registry) -> None:
    assert devices.ref("zwave/Hall Plug").resolve().area_id is None
    assert devices.ref("zwave/Hall Plug").resolve().zone == "home"


def test_a_node_with_no_location_has_no_device(registry: triggers.Registry) -> None:
    with pytest.raises(devices.DeviceError, match="matches no device"):
        devices.ref("zwave/Unplaced Bulb").resolve()


@pytest.fixture(autouse=True)
def _fresh_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resolver, "_warned_zwave", set())


def test_a_location_other_than_home_or_secure_has_no_device() -> None:
    nodes = [{"id": 2, "name": "A", "loc": "a/b"}, {"id": 3, "name": "B", "loc": "+"}]
    nodes += [{"id": 4, "name": "C", "loc": " home"}, {"id": 5, "name": "D", "loc": "Garden Room"}]
    nodes += [{"id": 6, "name": "E", "loc": "kitchen"}, {"id": 7, "name": "F", "loc": "Home"}]
    assert resolver.parse_bridge_devices(json.dumps(nodes).encode(), "zwave") == []


def test_a_node_outside_both_zones_gets_one_warning_for_each_location(
    caplog: pytest.LogCaptureFixture,
) -> None:
    raw = json.dumps([{"id": 9, "name": "Lamp", "loc": "Garden Room"}]).encode()
    with caplog.at_level("WARNING", logger="runtime"):
        resolver.parse_bridge_devices(raw, "zwave")
        resolver.parse_bridge_devices(raw, "zwave")
    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "node 9" in message and "'Garden Room'" in message
    assert "set the location to home or secure" in message
    moved = json.dumps([{"id": 9, "name": "Lamp", "loc": "Hall"}]).encode()
    with caplog.at_level("WARNING", logger="runtime"):
        resolver.parse_bridge_devices(moved, "zwave")
    assert len(caplog.records) == 2


def test_a_node_in_a_zone_gets_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    raw = json.dumps([{"id": 9, "name": "Lamp", "loc": "home"}]).encode()
    with caplog.at_level("WARNING", logger="runtime"):
        found = resolver.parse_bridge_devices(raw, "zwave")
    assert [d.zone for d in found] == ["home"] and not caplog.records


def test_a_secure_node_publishes_below_its_zone(registry: triggers.Registry) -> None:
    sent = sink(registry)
    ref = devices.ref("zwave/Front Lock")
    assert ref.resolve().zone == "secure"
    asyncio.run(ref.publish("98/0/targetMode", 0))
    assert sent == [("zwave/secure/10/98/0/targetMode/set", 0)]


def test_on_ignores_a_message_in_another_zone(registry: triggers.Registry) -> None:
    seen: list[object] = []

    async def record(event: mqtt.Message) -> None:
        seen.append(event.payload)

    devices.on(devices.ref("zwave/Desk Bulb"), "state")(record)
    deliver(
        registry.subscriptions[0].handler,
        [("zwave/secure/5/38/0/currentValue", 40), ("zwave/home/5/38/0/currentValue", 40)],
    )
    assert seen == ["ON"]


def test_a_bare_list_is_also_read() -> None:
    items = resolver.parse_bridge_devices(json.dumps(NODES["result"]).encode(), "zwave")
    assert [item.id for item in items] == ["5", "6", "8", "10"]


def test_selects_by_area_and_label(registry: triggers.Registry) -> None:
    assert [d.id for d in devices.in_area("office").devices()] == ["5"]
    assert [d.id for d in devices.with_label("reading").devices()] == ["5"]


def test_dimmer_light_sets_the_node_id_topics(registry: triggers.Registry) -> None:
    sent = sink(registry)
    ref = devices.ref("Desk Bulb")
    assert asyncio.run(ref.light(brightness=50))
    assert asyncio.run(ref.light(state="ON"))
    assert asyncio.run(ref.light(state="OFF"))
    assert asyncio.run(ref.light(brightness=0))
    assert asyncio.run(ref.light(brightness=100))
    assert sent == [
        ("zwave/home/5/38/0/targetValue/set", 50),
        ("zwave/home/5/38/0/targetValue/set", 255),
        ("zwave/home/5/38/0/targetValue/set", 0),
        ("zwave/home/5/38/0/targetValue/set", 0),
        ("zwave/home/5/38/0/targetValue/set", 99),
    ]


def test_color_temperature_mixes_the_white_channels(registry: triggers.Registry) -> None:
    sent = sink(registry)
    ref = devices.ref("Desk Bulb")
    assert asyncio.run(ref.light(color_temp=2700))
    assert asyncio.run(ref.light(color_temp=6500))
    assert asyncio.run(ref.light(color_temp=4600))
    assert sent == [
        ("zwave/home/5/51/0/targetColor/0/set", 255),
        ("zwave/home/5/51/0/targetColor/1/set", 0),
        ("zwave/home/5/51/0/targetColor/0/set", 0),
        ("zwave/home/5/51/0/targetColor/1/set", 255),
        ("zwave/home/5/51/0/targetColor/0/set", 128),
        ("zwave/home/5/51/0/targetColor/1/set", 128),
    ]


def test_a_binary_switch_gets_a_boolean(registry: triggers.Registry) -> None:
    sent = sink(registry)
    ref = devices.ref("Hall Plug")
    assert asyncio.run(ref.light(state="ON"))
    assert asyncio.run(ref.light(brightness=40))
    assert asyncio.run(ref.light(state="OFF"))
    assert sent == [
        ("zwave/home/6/37/0/targetValue/set", True),
        ("zwave/home/6/37/0/targetValue/set", True),
        ("zwave/home/6/37/0/targetValue/set", False),
    ]


def test_a_node_with_no_switch_is_an_error_for_a_ref_and_skipped_for_a_group(
    registry: triggers.Registry,
) -> None:
    sent = sink(registry)
    with pytest.raises(ValueError, match="no light or switch"):
        asyncio.run(devices.ref("Sensor").light(state="ON"))
    assert asyncio.run(devices.select(bridge="zwave").light(state="OFF")) == []
    assert sent == [
        ("zwave/home/5/38/0/targetValue/set", 0),
        ("zwave/home/6/37/0/targetValue/set", False),
    ]


def test_publish_takes_a_value_path(registry: triggers.Registry) -> None:
    sent = sink(registry)
    ref = devices.ref("zwave/Desk Bulb")
    assert ref.topic("38/0/targetValue") == "zwave/home/5/38/0/targetValue/set"
    assert ref.topic("38/0/currentValue", "state") == "zwave/home/5/38/0/currentValue"
    assert asyncio.run(ref.publish("38/0/targetValue", 30))
    assert sent == [("zwave/home/5/38/0/targetValue/set", 30)]
    with pytest.raises(ValueError):
        ref.topic("38//targetValue")


def deliver(handle: object, messages: list[tuple[str, object]]) -> None:
    async def go() -> None:
        for topic, payload in messages:
            raw = json.dumps(payload).encode()
            await handle(mqtt.Message(topic, payload, raw, True))  # type: ignore[operator]

    asyncio.run(go())


def test_on_state_reads_both_switch_types_and_ignores_other_nodes(
    registry: triggers.Registry,
) -> None:
    seen: list[object] = []

    async def record(event: mqtt.Message) -> None:
        seen.append(event.payload)

    devices.on(devices.select(area="office"), "state")(record)
    assert [s.topic_filter for s in registry.subscriptions] == [
        "zwave/+/+/38/0/currentValue",
        "zwave/+/+/37/0/currentValue",
    ]
    handler = registry.subscriptions[0].handler
    deliver(
        handler,
        [
            ("zwave/home/5/38/0/currentValue", 0),
            ("zwave/home/5/38/0/currentValue", 0),
            ("zwave/home/5/38/0/currentValue", 40),
            ("zwave/home/6/37/0/currentValue", True),
        ],
    )
    assert seen == ["OFF", "ON"]


def test_on_brightness_scales_to_a_percent(registry: triggers.Registry) -> None:
    seen: list[object] = []

    async def record(event: mqtt.Message) -> None:
        seen.append(event.payload)

    devices.on(devices.ref("Desk Bulb"), "brightness")(record)
    deliver(
        registry.subscriptions[0].handler,
        [("zwave/home/5/38/0/currentValue", 99), ("zwave/home/5/38/0/currentValue", 50)],
    )
    assert seen == [100, 51]


def test_on_a_raw_value_path(registry: triggers.Registry) -> None:
    seen: list[object] = []

    async def record(event: mqtt.Message) -> None:
        seen.append(event.payload)

    devices.on(devices.ref("Sensor"), "49/0/Air temperature")(record)
    assert [s.topic_filter for s in registry.subscriptions] == ["zwave/+/+/49/0/Air temperature"]
    deliver(registry.subscriptions[0].handler, [("zwave/home/8/49/0/Air temperature", 21.5)])
    assert seen == [21.5]


def test_on_refuses_an_undeclared_filter() -> None:
    triggers.current = triggers.Registry(("tuya2mqtt/#",), None)

    async def record(event: mqtt.Message) -> None:
        return None

    with pytest.raises(triggers.RegistrationError, match="zwave/\\+/\\+/38/0/currentValue"):
        devices.on(devices.ref("zwave/Desk Bulb"), "state")(record)


def test_on_refuses_a_value_path_for_another_bridge() -> None:
    triggers.current = triggers.Registry(("tuya2mqtt/#",), None)

    async def record(event: mqtt.Message) -> None:
        return None

    with pytest.raises(triggers.RegistrationError, match="one topic level"):
        devices.on(devices.ref("tuya2mqtt/Plug"), "a/b")(record)


ROUTINE = """
from automation_runner import devices, mqtt

@mqtt.on("zwave/home/+/+/+/currentValue")
async def changed(event):
    await devices.in_area("office").light(brightness=20, color_temp=3000)
"""


def test_run_routine_reads_the_get_nodes_answer(tmp_path: Path) -> None:
    routine = tmp_path / "desk.py"
    routine.write_text(ROUTINE)
    rooms = tmp_path / "rooms.yaml"
    rooms.write_text(
        "areas:\n  - area_id: office\n    name: Office\n"
        "devices:\n  - device: zwave/Desk Bulb\n    area_id: office\n"
    )
    result = run_routine(
        routine,
        [
            Message(API, json.dumps(NODES)),
            Message("zwave/home/5/38/0/currentValue", "99"),
        ],
        subscribe=("zwave/#",),
        publish=("zwave/home/+/+/+/targetValue/set", "zwave/home/+/+/+/targetColor/+/set"),
        rooms=rooms,
    )
    assert result.errors == []
    assert [(p.topic, p.payload) for p in result.published] == [
        ("zwave/home/5/38/0/targetValue/set", 20),
        ("zwave/home/5/51/0/targetColor/0/set", 235),
        ("zwave/home/5/51/0/targetColor/1/set", 20),
    ]
