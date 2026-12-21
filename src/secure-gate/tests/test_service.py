import json

import pytest

from secure_gate.gate import DuplicateDeviceError
from secure_gate.service import Out, Service
from tests.conftest import (
    ZIGBEE_DEVICES_TOPIC,
    ZWAVE_API,
    make_config,
    zigbee_payload,
    zwave_payload,
)


def topics(outs: list[Out]) -> list[str]:
    return [o.topic for o in outs]


def service(unlock: dict[str, frozenset[str]] | None = None) -> Service:
    svc = Service(make_config(zigbee=True, zwave=True, unlock=unlock or {}))
    svc.handle(ZIGBEE_DEVICES_TOPIC, zigbee_payload(), True)
    svc.handle(ZWAVE_API, zwave_payload(), False)
    return svc


def test_filters_follow_the_enabled_bridges() -> None:
    both = Service(make_config(zigbee=True, zwave=True)).filters()
    assert "secure-gate/+/+/set" in both
    assert "secure-gate/automations/+/+/set" in both
    assert "zigbee2mqtt/bridge/devices" in both
    assert "zwave/secure/+/98/+/currentMode" in both
    zigbee = Service(make_config(zigbee=True)).filters()
    assert not any(f.startswith("zwave") for f in zigbee)
    zwave = Service(make_config(zwave=True)).filters()
    assert not any(f.startswith("zigbee2mqtt") for f in zwave)


def test_connect_marks_the_gate_online_and_asks_for_the_nodes() -> None:
    outs = Service(make_config(zwave=True)).on_connect()
    assert outs[0] == Out("secure-gate/status", b"online", True)
    assert outs[1].topic == "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/getNodes/set"
    assert [o.topic for o in Service(make_config(zigbee=True)).on_connect()] == [
        "secure-gate/status"
    ]


def test_discovery_publishes_each_entity() -> None:
    svc = Service(make_config(zigbee=True, zwave=True))
    outs = svc.handle(ZIGBEE_DEVICES_TOPIC, zigbee_payload(), True)
    outs += svc.handle(ZWAVE_API, zwave_payload(), False)
    assert topics(outs) == [
        "homeassistant/lock/secure-gate/front-door/config",
        "homeassistant/sensor/secure-gate/front-door-battery/config",
        "homeassistant/cover/secure-gate/garage/config",
        "homeassistant/sensor/secure-gate/garage-battery/config",
        "homeassistant/lock/secure-gate/7/config",
    ]
    lock = json.loads(outs[0].payload)
    assert lock["command_topic"] == "secure-gate/home-assistant/front-door/set"
    assert lock["state_topic"] == "secure-gate/front-door/state"
    assert (lock["payload_lock"], lock["payload_unlock"]) == ("LOCK", "UNLOCK")
    cover = json.loads(outs[2].payload)
    assert cover["device_class"] == "garage"
    assert (cover["payload_close"], cover["payload_open"]) == ("CLOSE", "OPEN")
    assert all(o.retain for o in outs)


def test_state_is_published_retained_once() -> None:
    svc = service()
    topic = "zigbee2mqtt/secure/front-door"
    first = svc.handle(topic, b'{"lock_state": "locked", "battery": 80}', False)
    assert first == [
        Out("secure-gate/front-door/state", b"LOCKED", True),
        Out("secure-gate/front-door/battery", b"80", True),
    ]
    assert svc.handle(topic, b'{"lock_state": "locked", "battery": 80}', False) == []
    again = svc.handle(topic, b'{"lock_state": "unlocked", "battery": 80}', False)
    assert again == [Out("secure-gate/front-door/state", b"UNLOCKED", True)]


def test_state_that_comes_before_the_device_list_is_published_with_the_list() -> None:
    svc = Service(make_config(zigbee=True))
    assert svc.handle("zigbee2mqtt/secure/front-door", b'{"lock_state": "locked"}', True) == []
    outs = svc.handle(ZIGBEE_DEVICES_TOPIC, zigbee_payload(), True)
    assert Out("secure-gate/front-door/state", b"LOCKED", True) in outs


def test_a_removed_device_is_cleared() -> None:
    svc = service()
    outs = svc.handle(ZIGBEE_DEVICES_TOPIC, b"[]", True)
    assert Out("homeassistant/lock/secure-gate/front-door/config", b"", True) in outs
    assert Out("secure-gate/front-door/state", b"", True) in outs
    assert (
        svc.handle("secure-gate/panel/front-door/set", b"LOCK", False)[0].payload
        == b"refused: unknown device"
    )


def test_lock_goes_to_the_bridge_and_the_result_to_the_client() -> None:
    outs = service().handle("secure-gate/panel/front-door/set", b"LOCK", False)
    assert outs == [
        Out("secure-gate/panel/front-door/result", b"ok", False),
        Out("zigbee2mqtt/secure/front-door/set", b'{"state": "LOCK"}', False),
    ]


def test_unlock_needs_the_grant_of_the_client_in_the_topic() -> None:
    svc = service({"garage": frozenset({"automations/arrive-home"})})
    ok = svc.handle("secure-gate/automations/arrive-home/garage/set", b"OPEN", False)
    assert ok == [
        Out("secure-gate/automations/arrive-home/garage/result", b"ok", False),
        Out("zwave/secure/5/102/0/targetState/set", b"255", False),
    ]
    other = svc.handle("secure-gate/automations/other/garage/set", b"OPEN", False)
    assert [o.topic for o in other] == ["secure-gate/automations/other/garage/result"]
    assert other[0].payload.startswith(b"refused")
    assert svc.handle("secure-gate/panel/garage/set", b"OPEN", False)[0].payload.startswith(
        b"refused"
    )


def test_a_retained_command_is_dropped() -> None:
    assert service().handle("secure-gate/panel/front-door/set", b"LOCK", True) == []


def test_a_duplicate_name_stops_the_gate() -> None:
    svc = service()
    node = {"id": 8, "name": "front-door", "loc": "secure", "values": [{"commandClass": 98}]}
    with pytest.raises(DuplicateDeviceError):
        svc.handle(ZWAVE_API, json.dumps({"success": True, "result": [node]}).encode(), False)


def test_a_disabled_bridge_is_ignored() -> None:
    svc = Service(make_config(zwave=True))
    assert svc.handle(ZIGBEE_DEVICES_TOPIC, zigbee_payload(), True) == []
    assert svc.handle("secure-gate/panel/front-door/set", b"LOCK", False)[0].payload.startswith(
        b"refused"
    )


def test_discovery_can_be_turned_off() -> None:
    svc = Service(make_config(zigbee=True, discovery=False))
    outs = svc.handle(ZIGBEE_DEVICES_TOPIC, zigbee_payload(), True)
    assert outs == []
    assert svc.handle("secure-gate/panel/front-door/set", b"LOCK", False)[0].payload == b"ok"
