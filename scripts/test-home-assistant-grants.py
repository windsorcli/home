#!/usr/bin/env python3
"""Fails when the broker would refuse the Home Assistant MQTTUser, or when its grants are too wide.

Usage: kubectl kustomize <dir> | yq -o=json -I0 | test-home-assistant-grants.py <app>...
Each argument is a key below home that the render enables, such as homeassistant or zwave.
"""

import json
import sys

NAMESPACE = "home-assistant"
ZWAVE_API = "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/"

# The filters that Home Assistant borrows from each owner, as (subscribe, publish).
BORROWED = {
    "zigbee2mqtt": (
        ["zigbee2mqtt/#"],
        [
            "zigbee2mqtt/home/+/set",
            "zigbee2mqtt/home/+/get",
            "zigbee2mqtt/home/+/set/+",
            "zigbee2mqtt/home/+/+/set",
        ],
    ),
    "zwave": (
        ["zwave/#"],
        ["zwave/home/+/+/+/+/set", "zwave/home/+/+/+/+/+/set", ZWAVE_API + "getNodes/set"],
    ),
    "tuya2mqtt": (["tuya2mqtt/#"], ["tuya2mqtt/+/+/set"]),
    "lutron2mqtt": (["lutron2mqtt/#"], ["lutron2mqtt/+/+/set"]),
    "frigate": (["frigate/#"], []),
    "secure-gate": (["secure-gate/#"], ["secure-gate/home-assistant/+/set"]),
}
# The filters that Home Assistant has in each render.
OWN = (["homeassistant/#"], ["homeassistant/#", "homeassistant-events/#"])
OWN_ROOTS = {"homeassistant", "homeassistant-events"}

MUST_NOT_WRITE = [
    "zigbee2mqtt/secure/lock/set",
    "zigbee2mqtt/secure/lock/get",
    "zigbee2mqtt/secure/lock/set/state",
    "zigbee2mqtt/secure/lock/1/set",
    "zigbee2mqtt/secure/lock/1/set/state",
    "zigbee2mqtt/0x00124b0000000000/set",
    "zigbee2mqtt/0x00124b0000000000/set/state",
    "zigbee2mqtt/0x00124b0000000000/1/set",
    "zigbee2mqtt/0x00124b0000000000/1/set/state",
    "zigbee2mqtt/5/set",
    "zigbee2mqtt/bridge/request/device/rename",
    "zigbee2mqtt/bridge/request/permit_join",
    "zwave/secure/5/98/0/targetMode/set",
    "zwave/secure/5/102/0/targetState/set",
    "zwave/5/37/0/targetValue/set",
    "zwave/5/98/0/targetMode/set",
    ZWAVE_API + "setNodeLocation/set",
    ZWAVE_API + "driverFunction/set",
    "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/broadcast/37/0/targetValue/set",
    "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/multicast/set",
    "secure-gate/panel/front-door/set",
    "secure-gate/automations/arrive-home/front-door/set",
    "secure-gate/other/front-door/set",
    "secure-gate/front-door/state",
    "secure-gate/status",
]
# Command topics from Zigbee2MQTT discovery that Home Assistant must write.
ZIGBEE_WRITES = [
    "zigbee2mqtt/home/lamp/set",
    "zigbee2mqtt/home/thermostat/set/occupied_heating_setpoint",
    "zigbee2mqtt/home/switch/left/set",
]
GATE_WRITE = "secure-gate/home-assistant/front-door/set"
GATE_READS = ["secure-gate/front-door/state", "secure-gate/home-assistant/front-door/result"]


def covers(grant: str, topic: str) -> bool:
    """True when the grant filter allows every topic that the topic filter matches, as the broker driver decides."""
    g, t = grant.split("/"), topic.split("/")
    for i, part in enumerate(g):
        if part == "#":
            return True
        if i >= len(t) or t[i] == "#" or (part != "+" and part != t[i]):
            return False
    return len(g) == len(t)


def main() -> int:
    apps = sys.argv[1:]
    docs = [json.loads(line) for line in sys.stdin if line.strip()]
    users = {d["metadata"]["name"]: d["spec"] for d in docs if d.get("kind") == "MQTTUser"}
    owners = [a for a in apps if a in BORROWED]
    if "zigbee2mqtt" in apps or "zwave" in apps:
        owners.append("secure-gate")

    errors: list[str] = []
    for owner in BORROWED:
        if (owner in users) != (owner in owners):
            errors.append(f"the {owner} MQTTUser is {'present' if owner in users else 'missing'}")
    if ("homeassistant" in users) != ("homeassistant" in apps):
        errors.append(f"the homeassistant MQTTUser is {'present' if 'homeassistant' in users else 'missing'}")
    if errors:
        return report(errors)

    entries: dict[str, dict] = {}
    for owner, spec in users.items():
        borrowers = spec.get("exports", {}).get("borrowers", [])
        namespaces = [b["namespace"] for b in borrowers]
        if len(namespaces) != len(set(namespaces)):
            errors.append(f"{owner} has two borrower entries for one namespace: {namespaces}")
        entries.update({owner: b for b in borrowers if b["namespace"] == NAMESPACE})

    # The gate always has the entry, because it knows each of its clients.
    if "homeassistant" not in apps:
        errors += [f"{o} grants {NAMESPACE}, but Home Assistant is off" for o in entries if o != "secure-gate"]
        return report(errors)

    ha = users["homeassistant"]
    if ha.get("consumer", False):
        errors.append("homeassistant is a consumer, so it cannot borrow a filter")
    if "automations" in apps and {"namespace": "automations", "subscribe": ["homeassistant-events/#"]} not in ha.get(
        "exports", {}
    ).get("borrowers", []):
        errors.append("homeassistant does not let automations read homeassistant-events/#")

    for i, kind in enumerate(("subscribe", "publish")):
        filters = ha.get(kind, [])
        want = OWN[i] + [f for o in owners for f in BORROWED[o][i]]
        if sorted(filters) != sorted(want):
            errors.append(f"homeassistant {kind} filters are {sorted(filters)}, want {sorted(want)}")
        # One filter without a grant makes the broker refuse the whole user.
        for f in filters:
            grants = [g for e in entries.values() for g in e.get(kind, [])]
            if f.split("/")[0] not in OWN_ROOTS and not any(covers(g, f) for g in grants):
                errors.append(f"no owner lets {NAMESPACE} {kind} {f}")

    for topic in MUST_NOT_WRITE:
        errors += [f"homeassistant filter {f} matches {topic}" for f in ha.get("publish", []) if covers(f, topic)]
        for owner, entry in entries.items():
            hits = [f for f in entry.get("publish", []) if covers(f, topic)]
            errors += [f"the {owner} entry filter {f} matches {topic}" for f in hits]

    if "zigbee2mqtt" in owners:
        for topic in ZIGBEE_WRITES:
            if not any(covers(f, topic) for f in ha.get("publish", [])):
                errors.append(f"homeassistant cannot write {topic}")

    if "secure-gate" in owners:
        if not any(covers(f, GATE_WRITE) for f in ha.get("publish", [])):
            errors.append(f"homeassistant cannot write {GATE_WRITE}")
        for topic in GATE_READS:
            if not any(covers(f, topic) for f in ha.get("subscribe", [])):
                errors.append(f"homeassistant cannot read {topic}")

    return report(errors)


def report(errors: list[str]) -> int:
    for e in errors:
        print(f"FAIL: {e}", file=sys.stderr)
    if not errors:
        print("the Home Assistant grants hold")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
