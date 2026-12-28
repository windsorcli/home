"""No Zigbee2MQTT grant reaches a bridge request, and only secure-gate reaches the secure zone."""

import asyncio
import json
from pathlib import Path

import pytest
import yaml

from automation_runner import devices, triggers

ROOT = Path(__file__).resolve().parents[3]
ZIGBEE = ROOT / "kustomize" / "home" / "install" / "zigbee2mqtt"

# A secure device, an IEEE address, a group ID, and a bridge request.
FORBIDDEN_TOPICS = (
    "zigbee2mqtt/secure/lock/set",
    "zigbee2mqtt/secure/lock/get",
    "zigbee2mqtt/0x00124b0000000000/set",
    "zigbee2mqtt/5/set",
    "zigbee2mqtt/bridge/request/device/rename",
    "zigbee2mqtt/bridge/request/permit_join",
)
# A device in the home zone.
HOME_TOPIC = "zigbee2mqtt/home/bulb/set"
GATE = "secure-gate borrower secure-gate"
SECURE_ZONE = "zigbee2mqtt/secure/"
GATE_FILTERS = ["zigbee2mqtt/secure/+/get", "zigbee2mqtt/secure/+/set"]


def _matches(topic_filter: str, topic: str) -> bool:
    filter_parts, topic_parts = topic_filter.split("/"), topic.split("/")
    for i, part in enumerate(filter_parts):
        if part == "#":
            return True
        if i >= len(topic_parts) or (part != "+" and part != topic_parts[i]):
            return False
    return len(filter_parts) == len(topic_parts)


def _publish_filters() -> list[tuple[str, str]]:
    found = []
    exports = {}
    for doc in yaml.safe_load_all((ZIGBEE / "mqtt-user.yaml").read_text()):
        if doc and doc.get("kind") == "MQTTUser":
            exports = doc["spec"]["exports"]
    found += [("exports", f) for f in exports.get("publish", [])]
    found += [("exports", f) for b in exports.get("borrowers", []) for f in b.get("publish", [])]
    for component in sorted(ZIGBEE.glob("*/kustomization.yaml")):
        for patch in yaml.safe_load(component.read_text()).get("patches", []):
            ops = yaml.safe_load(patch.get("patch", "")) if isinstance(patch, dict) else None
            # A strategic merge patch replaces the borrowers list, so it must not set exports.
            if isinstance(ops, dict):
                assert "exports" not in ops.get("spec", {}), f"{component.parent.name} sets exports"
            for op in ops if isinstance(ops, list) else []:
                value = op.get("value")
                if isinstance(value, dict) and "namespace" in value:
                    where = f"{component.parent.name} borrower {value['namespace']}"
                    found += [(where, f) for f in value.get("publish", [])]
    return found


def test_the_exports_and_each_borrower_entry_publish_filters() -> None:
    sources = {source.split(" ")[0] for source, _ in _publish_filters()}
    assert {"exports", "automations", "panel"} <= sources


def test_the_secure_gate_publishes_only_to_secure_device_commands() -> None:
    assert sorted(f for source, f in _publish_filters() if source == GATE) == GATE_FILTERS


@pytest.mark.parametrize("topic", FORBIDDEN_TOPICS)
def test_no_publish_filter_matches_a_secure_or_management_topic(topic: str) -> None:
    for source, topic_filter in _publish_filters():
        if source == GATE and topic.startswith(SECURE_ZONE):
            continue
        assert not _matches(topic_filter, topic), f"{source}: {topic_filter} matches {topic}"


def test_publish_filters_cover_the_home_zone() -> None:
    assert any(_matches(f, HOME_TOPIC) for _, f in _publish_filters())


def test_no_publish_filter_is_a_wildcard_or_names_a_request() -> None:
    for source, topic_filter in _publish_filters():
        assert not topic_filter.endswith("#"), f"{source}: {topic_filter}"
        assert "/request/" not in topic_filter, f"{source}: {topic_filter}"
        zone = SECURE_ZONE if source == GATE else "zigbee2mqtt/home/"
        assert topic_filter.startswith(zone), f"{source}: {topic_filter}"


IEEE = "0x00124b0023b88a5b"


def test_the_runner_sends_zigbee_commands_to_topics_that_the_grants_allow() -> None:
    sent: list[str] = []

    async def publisher(topic: str, payload: object, retain: bool) -> bool:
        sent.append(topic)
        return True

    triggers.current = triggers.Registry(("zigbee2mqtt/#",), None)
    triggers.current.publisher = publisher
    listing = [{"ieee_address": IEEE, "friendly_name": "home/plug-b88a5b", "type": "Router"}]
    triggers.current.resolver.update("zigbee2mqtt", json.dumps(listing).encode())
    for name in (f"zigbee2mqtt/{IEEE}", "zigbee2mqtt/home/plug-b88a5b"):
        ref = devices.ref(name)
        sent += [ref.topic("state"), ref.topic("state", "get")]
        assert asyncio.run(ref.publish("state", "ON"))
        assert asyncio.run(devices.select(bridge="zigbee2mqtt").publish("state", "ON")) == []
    assert len(sent) == 8
    assert not any(IEEE in topic for topic in sent)
    for topic in sent:
        assert any(_matches(f, topic) for _, f in _publish_filters()), topic
