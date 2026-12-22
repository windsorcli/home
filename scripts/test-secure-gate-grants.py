#!/usr/bin/env python3
"""Fails when a rendered MQTTUser other than the secure gate can write the secure zone.

Usage: kubectl kustomize <dir> | yq -o=json -I0 | test-secure-gate-grants.py <bridge>...
Each argument names a bridge that the render deploys: zigbee2mqtt or zwave.
"""

import json
import sys

ZWAVE_API = "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/"
BRIDGES = ("zigbee2mqtt", "zwave")
GATE = "secure-gate"

# Topics that only the gate may write.
SECURE_WRITES = [
    "zigbee2mqtt/secure/lock/set",
    "zigbee2mqtt/secure/lock/get",
    "zigbee2mqtt/0x00124b0000000000/set",
    "zigbee2mqtt/5/set",
    "zigbee2mqtt/bridge/request/device/rename",
    "zwave/secure/5/98/0/targetMode/set",
    "zwave/secure/5/102/0/targetState/set",
    "zwave/secure/5/37/0/targetValue/set",
    "zwave/5/98/0/targetMode/set",
    ZWAVE_API + "setNodeLocation/set",
    ZWAVE_API + "driverFunction/set",
]

# Topics that the gate must write, and nothing else in the secure zone.
GATE_BRIDGE_WRITES = [
    "zigbee2mqtt/secure/lock/set",
    "zigbee2mqtt/secure/lock/get",
    "zwave/secure/5/98/0/targetMode/set",
    "zwave/secure/5/102/0/targetState/set",
    ZWAVE_API + "getNodes/set",
]

# Topics that the gate must not write.
GATE_MUST_NOT_WRITE = [
    "zigbee2mqtt/home/lamp/set",
    "zigbee2mqtt/bridge/request/device/rename",
    "zigbee2mqtt/0x00124b0000000000/set",
    "zwave/home/5/37/0/targetValue/set",
    "zwave/secure/5/37/0/targetValue/set",
    "zwave/secure/5/98/0/targetMode/get",
    ZWAVE_API + "setNodeLocation/set",
    ZWAVE_API + "driverFunction/set",
]

CLIENT_TOPIC = {
    "home-assistant": "secure-gate/home-assistant/front-door/set",
    "panel": "secure-gate/panel/front-door/set",
    "automations": "secure-gate/automations/arrive-home/front-door/set",
}
# A client may write only its own command topic below the gate root.
GATE_ROOT_PROBES = [
    "secure-gate/status",
    "secure-gate/front-door/state",
    "secure-gate/panel/front-door/result",
    "secure-gate/other/front-door/set",
    "secure-gate/panel/front-door/set/extra",
    "homeassistant/lock/secure-gate/front-door/config",
]


def matches(filter_: str, topic: str) -> bool:
    f, t = filter_.split("/"), topic.split("/")
    for i, part in enumerate(f):
        if part == "#":
            return True
        if i >= len(t) or (part != "+" and part != t[i]):
            return False
    return len(f) == len(t)


def any_match(filters: list[str], topic: str) -> str | None:
    return next((f for f in filters if matches(f, topic)), None)


def main() -> int:
    enabled = sys.argv[1:]
    if not enabled or any(b not in BRIDGES for b in enabled):
        print(f"usage: test-secure-gate-grants.py <bridge>..., where each bridge is one of {BRIDGES}", file=sys.stderr)
        return 2
    docs = [json.loads(line) for line in sys.stdin if line.strip()]
    users = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "MQTTUser"}
    errors: list[str] = []

    for name in (*enabled, GATE):
        if name not in users:
            errors.append(f"the {name} MQTTUser is missing")
    for name in BRIDGES:
        if name not in enabled and name in users:
            errors.append(f"the {name} MQTTUser is present, but {name} is not on")
    if errors:
        return report(errors)

    # The gate user has no filter below the root of a bridge that is not on.
    gate_spec = users[GATE]["spec"]
    for bridge in BRIDGES:
        if bridge in enabled:
            continue
        for f in gate_spec.get("subscribe", []) + gate_spec.get("publish", []):
            if f.split("/")[0] == bridge:
                errors.append(f"the gate user has the filter {f}, but {bridge} is not on")

    # No filter of an export, a borrower entry, or a client user matches a secure write.
    for name, user in users.items():
        spec = user["spec"]
        exports = spec.get("exports", {})
        grants: dict[str, list[str]] = {}
        if name not in BRIDGES and name != GATE:
            grants["publish"] = spec.get("publish", [])
        if name in BRIDGES:
            grants["exports.publish"] = exports.get("publish", [])
            for b in exports.get("borrowers", []):
                if b["namespace"] != GATE:
                    grants[f"borrower {b['namespace']}"] = b.get("publish", [])
        for owner, filters in grants.items():
            for topic in SECURE_WRITES:
                hit = any_match(filters, topic)
                if hit and not (hit.endswith("getNodes/set") and topic.endswith("getNodes/set")):
                    errors.append(f"{name} {owner} filter {hit} matches {topic}")

    # The bridges give the gate, and no one else, the secure writes.
    for bridge in enabled:
        entries = [
            b
            for b in users[bridge]["spec"].get("exports", {}).get("borrowers", [])
            if b["namespace"] == GATE
        ]
        if len(entries) != 1:
            errors.append(f"{bridge} has {len(entries)} borrower entries for {GATE}, want 1")
            continue
        filters = entries[0].get("publish", [])
        for topic in GATE_BRIDGE_WRITES:
            if topic.startswith(bridge) and not any_match(filters, topic):
                errors.append(f"{bridge} gate entry does not match {topic}")
        for topic in GATE_MUST_NOT_WRITE:
            if topic.startswith(bridge) and any_match(filters, topic):
                errors.append(f"{bridge} gate entry filter {any_match(filters, topic)} matches {topic}")
        if "zigbee2mqtt/#" not in entries[0].get("subscribe", []) and bridge == "zigbee2mqtt":
            errors.append("zigbee2mqtt gate entry does not subscribe zigbee2mqtt/#")
        if "zwave/#" not in entries[0].get("subscribe", []) and bridge == "zwave":
            errors.append("zwave gate entry does not subscribe zwave/#")
        # The broker rejects the gate user when one of its filters is not in the export of the bridge.
        for kind in ("subscribe", "publish"):
            for f in gate_spec.get(kind, []):
                if f.split("/")[0] == bridge and f not in entries[0].get(kind, []):
                    errors.append(f"the gate user {kind} filter {f} is not in the {bridge} gate entry")

    # The gate user lists the same writes as borrowed filters, and no other.
    gate_publish = users[GATE]["spec"].get("publish", [])
    for topic in GATE_BRIDGE_WRITES:
        if topic.split("/")[0] in enabled and not any_match(gate_publish, topic):
            errors.append(f"the gate user does not publish {topic}")
    for topic in GATE_MUST_NOT_WRITE:
        if any_match(gate_publish, topic):
            errors.append(f"the gate user filter {any_match(gate_publish, topic)} matches {topic}")

    # Each client namespace writes its own command topic and nothing else below the gate root.
    entries = {b["namespace"]: b for b in users[GATE]["spec"]["exports"].get("borrowers", [])}
    if set(entries) != set(CLIENT_TOPIC):
        errors.append(f"the gate has client entries {sorted(entries)}, want {sorted(CLIENT_TOPIC)}")
    for ns, entry in entries.items():
        filters = entry.get("publish", [])
        if ns in CLIENT_TOPIC and not any_match(filters, CLIENT_TOPIC[ns]):
            errors.append(f"the {ns} gate entry does not match {CLIENT_TOPIC[ns]}")
        others = [t for n, t in CLIENT_TOPIC.items() if n != ns]
        for topic in others + GATE_ROOT_PROBES:
            if any_match(filters, topic):
                errors.append(f"the {ns} gate entry filter {any_match(filters, topic)} matches {topic}")

    # The client users list no filter below the gate root that they do not borrow.
    for name in ("homeassistant", "panel"):
        user = users.get(name)
        if user is None:
            continue
        for f in user["spec"].get("publish", []):
            if f.startswith("secure-gate/") and not f.startswith(f"secure-gate/{ 'home-assistant' if name == 'homeassistant' else name }/"):
                errors.append(f"{name} publishes {f}")

    return report(errors)


def report(errors: list[str]) -> int:
    for e in errors:
        print(f"FAIL: {e}", file=sys.stderr)
    if not errors:
        print("only the secure gate can write the secure zone")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
