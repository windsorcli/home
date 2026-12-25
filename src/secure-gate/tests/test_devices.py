import json

from secure_gate import devices
from secure_gate.devices import Device
from tests.conftest import zigbee_payload, zwave_payload

ZB = Device("front-door", "lock", "zigbee", "front-door", battery=True)
ZW_LOCK = Device("lock", "lock", "zwave", "7")
ZW_BARRIER = Device("garage", "barrier", "zwave", "5", battery=True)


def test_zigbee_discovery_takes_secure_locks_only() -> None:
    assert devices.zigbee_devices(zigbee_payload()) == [ZB]


def test_zwave_discovery_takes_secure_nodes_with_a_lock_or_barrier() -> None:
    found = devices.zwave_devices(zwave_payload())
    assert found == [
        Device("garage", "barrier", "zwave", "5", 0, True),
        Device("7", "lock", "zwave", "7", 0, False),
    ]


def test_discovery_ignores_bad_payloads() -> None:
    for payload in (b"", b"{}", b"[1]", b'{"success": false, "result": []}', b'{"result": 1}'):
        assert devices.zigbee_devices(payload) == []
        assert devices.zwave_devices(payload) == []


def test_zwave_discovery_skips_a_name_with_a_topic_character() -> None:
    node = {"id": 1, "name": "a/b", "loc": "secure", "values": [{"commandClass": 98}]}
    payload = json.dumps({"success": True, "result": [node]}).encode()
    assert devices.zwave_devices(payload) == []


def test_zigbee_commands() -> None:
    assert ZB.command("LOCK") == ("zigbee2mqtt/secure/front-door/set", b'{"state": "LOCK"}')
    assert ZB.command("UNLOCK")[1] == b'{"state": "UNLOCK"}'


def test_zwave_commands() -> None:
    assert ZW_LOCK.command("LOCK") == ("zwave/secure/7/98/0/targetMode/set", b"255")
    assert ZW_LOCK.command("UNLOCK") == ("zwave/secure/7/98/0/targetMode/set", b"0")
    assert ZW_BARRIER.command("CLOSE") == ("zwave/secure/5/102/0/targetState/set", b"0")
    assert ZW_BARRIER.command("OPEN") == ("zwave/secure/5/102/0/targetState/set", b"255")


def test_zigbee_state() -> None:
    topic = "zigbee2mqtt/secure/front-door"
    assert ZB.state(topic, b'{"lock_state": "locked", "state": "LOCK"}') == "LOCKED"
    assert ZB.state(topic, b'{"lock_state": "unlocked"}') == "UNLOCKED"
    assert ZB.state(topic, b'{"lock_state": "not_fully_locked"}') == "JAMMED"
    assert ZB.state(topic, b'{"state": "UNLOCK"}') == "UNLOCKED"
    assert ZB.state(topic, b'{"state": 3}') is None
    assert ZB.state(topic, b"nope") is None
    assert ZB.state("zigbee2mqtt/secure/other", b'{"state": "LOCK"}') is None


def test_zwave_state() -> None:
    lock = "zwave/secure/7/98/0/currentMode"
    assert ZW_LOCK.state(lock, b'{"time": 1, "value": 255}') == "LOCKED"
    assert ZW_LOCK.state(lock, b'{"value": 0}') == "UNLOCKED"
    assert ZW_LOCK.state(lock, b"254") == "JAMMED"
    assert ZW_LOCK.state(lock, b'{"value": null}') is None
    barrier = "zwave/secure/5/102/0/currentState"
    for value, state in ((0, "closed"), (255, "open"), (252, "closing"), (254, "opening")):
        assert ZW_BARRIER.state(barrier, str(value).encode()) == state


def test_battery_level() -> None:
    assert ZB.battery_level("zigbee2mqtt/secure/front-door", b'{"battery": 87}') == 87
    assert ZB.battery_level("zigbee2mqtt/secure/front-door", b"{}") is None
    assert ZW_BARRIER.battery_level("zwave/secure/5/128/0/level", b'{"value": 250}') == 100
    assert ZW_LOCK.battery_level("zwave/secure/7/128/0/level", b'{"value": 5}') is None
