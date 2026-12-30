import pytest

from secure_gate import gate
from secure_gate.devices import Device
from tests.conftest import CLIENTS

LOCK = Device("front-door", "lock", "zigbee", "front-door")
BARRIER = Device("garage", "barrier", "zwave", "5")


def registry() -> gate.Registry:
    reg = gate.Registry()
    reg.replace("zigbee", [LOCK])
    reg.replace("zwave", [BARRIER])
    return reg


def run(client: str, device: str, payload: str, unlock: dict[str, frozenset[str]]) -> gate.Decision:
    return gate.decide(registry(), unlock, gate.Command(client, device), payload.encode())


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(("device", "payload"), [("front-door", "LOCK"), ("garage", "CLOSE")])
def test_lock_and_close_need_no_grant(client: str, device: str, payload: str) -> None:
    decision = run(client, device, payload, {})
    assert decision.result == gate.OK
    assert decision.topic is not None
    assert decision.topic.endswith("/set")
    assert "/secure/" in decision.topic


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(("device", "payload"), [("front-door", "UNLOCK"), ("garage", "OPEN")])
def test_unlock_and_open_are_refused_without_a_grant(
    client: str, device: str, payload: str
) -> None:
    grants: tuple[dict[str, frozenset[str]], ...] = (
        {},
        {device: frozenset()},
        {device: frozenset({"other"})},
    )
    for unlock in grants:
        decision = run(client, device, payload, unlock)
        assert decision == gate.Decision(gate.NOT_GRANTED)


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(("device", "payload"), [("front-door", "UNLOCK"), ("garage", "OPEN")])
def test_unlock_and_open_are_sent_with_a_grant(client: str, device: str, payload: str) -> None:
    decision = run(client, device, payload, {device: frozenset({client})})
    assert decision.result == gate.OK
    assert decision.topic is not None


def test_a_grant_is_for_one_client_and_one_device() -> None:
    unlock = {"front-door": frozenset({"panel"})}
    assert run("panel", "front-door", "UNLOCK", unlock).result == gate.OK
    assert run("home-assistant", "front-door", "UNLOCK", unlock).result == gate.NOT_GRANTED
    assert run("automations/arrive-home", "front-door", "UNLOCK", unlock).result == gate.NOT_GRANTED
    assert run("panel", "garage", "OPEN", unlock).result == gate.NOT_GRANTED


@pytest.mark.parametrize("payload", ["", "lock", "TOGGLE", "LOCK ", "STOP", "{}", "x" * 100])
def test_an_unknown_payload_is_refused(payload: str) -> None:
    assert run("panel", "front-door", payload, {}).result == gate.UNKNOWN_PAYLOAD


def test_a_payload_for_the_other_kind_of_device_is_refused() -> None:
    unlock = {"front-door": frozenset({"panel"}), "garage": frozenset({"panel"})}
    assert run("panel", "front-door", "OPEN", unlock).result == gate.WRONG_PAYLOAD
    assert run("panel", "garage", "UNLOCK", unlock).result == gate.WRONG_PAYLOAD


def test_an_unknown_or_home_zone_device_is_refused() -> None:
    assert run("panel", "lamp", "LOCK", {}).result == gate.UNKNOWN_DEVICE
    assert run("panel", "home", "LOCK", {}).result == gate.UNKNOWN_DEVICE


def test_a_refusal_sends_no_bridge_message() -> None:
    assert run("panel", "front-door", "UNLOCK", {}).topic is None


def test_two_devices_with_one_name_are_refused() -> None:
    reg = gate.Registry()
    reg.replace("zigbee", [LOCK])
    with pytest.raises(gate.DuplicateDeviceError):
        reg.replace("zwave", [Device("front-door", "lock", "zwave", "7")])
    with pytest.raises(gate.DuplicateDeviceError):
        reg.replace("zwave", [BARRIER, Device("garage", "barrier", "zwave", "6")])


@pytest.mark.parametrize(
    ("topic", "client", "device"),
    [
        ("secure-gate/home-assistant/front-door/set", "home-assistant", "front-door"),
        ("secure-gate/panel/front-door/set", "panel", "front-door"),
        (
            "secure-gate/automations/arrive-home/front-door/set",
            "automations/arrive-home",
            "front-door",
        ),
    ],
)
def test_parse_topic(topic: str, client: str, device: str) -> None:
    command = gate.parse_topic(topic)
    assert command == gate.Command(client, device)
    assert command.result_topic == f"secure-gate/{client}/{device}/result"


@pytest.mark.parametrize(
    "topic",
    [
        "secure-gate/front-door/state",
        "secure-gate/other/front-door/set",
        "secure-gate/automations/front-door/set",
        "secure-gate/automations/a/b/c/set",
        "secure-gate/panel//set",
        "secure-gate/home-assistant/front-door/get",
        "zigbee2mqtt/secure/front-door/set",
    ],
)
def test_parse_topic_rejects_other_topics(topic: str) -> None:
    assert gate.parse_topic(topic) is None
