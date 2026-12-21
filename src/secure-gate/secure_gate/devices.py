"""Secure devices on the two bridges: how to find them, command them, and read their state.

A Zigbee device is a Zigbee2MQTT device with a friendly name `secure/<name>` and an expose
of type `lock`. A Z-Wave device is a node with the location `secure` and Door Lock (98) or
Barrier Operator (102). The device name is the Zigbee name after `secure/`, or the Z-Wave
node name, or the node ID when the node has no name.
"""

import json
from dataclasses import dataclass
from typing import Final, Literal

from secure_gate.config import DEVICE_RE

ZIGBEE_BASE: Final = "zigbee2mqtt"
ZIGBEE_DEVICES_TOPIC: Final = f"{ZIGBEE_BASE}/bridge/devices"
ZWAVE_BASE: Final = "zwave"
ZWAVE_API: Final = f"{ZWAVE_BASE}/_CLIENTS/ZWAVE_GATEWAY-zwave/api/getNodes"
ZWAVE_API_REQUEST: Final = f"{ZWAVE_API}/set"

DOOR_LOCK: Final = 98
BARRIER: Final = 102
BATTERY: Final = 128

Kind = Literal["lock", "barrier"]

LOCK_PAYLOADS: Final = ("LOCK", "UNLOCK")
BARRIER_PAYLOADS: Final = ("CLOSE", "OPEN")
NEEDS_GRANT: Final = frozenset({"UNLOCK", "OPEN"})

_ZWAVE_COMMANDS: Final = {"LOCK": 255, "UNLOCK": 0, "CLOSE": 0, "OPEN": 255}
_LOCK_STATES: Final = {255: "LOCKED", 254: "JAMMED"}
_BARRIER_STATES: Final = {0: "closed", 252: "closing", 254: "opening"}
_ZIGBEE_LOCK_STATES: Final = {
    "locked": "LOCKED",
    "unlocked": "UNLOCKED",
    "not_fully_locked": "JAMMED",
}


@dataclass(frozen=True)
class Device:
    """A secure device that the gate can command."""

    name: str
    kind: Kind
    bridge: Literal["zigbee", "zwave"]
    node: str
    endpoint: int = 0
    battery: bool = False

    @property
    def payloads(self) -> tuple[str, ...]:
        """The payloads that the device accepts."""
        return LOCK_PAYLOADS if self.kind == "lock" else BARRIER_PAYLOADS

    @property
    def state_topic(self) -> str:
        """The topic of the bridge that carries the state of the device."""
        if self.bridge == "zigbee":
            return f"{ZIGBEE_BASE}/secure/{self.node}"
        cc, prop = (DOOR_LOCK, "currentMode") if self.kind == "lock" else (BARRIER, "currentState")
        return f"{ZWAVE_BASE}/secure/{self.node}/{cc}/{self.endpoint}/{prop}"

    @property
    def battery_topic(self) -> str | None:
        """The Z-Wave topic of the battery level, or None."""
        if self.bridge == "zwave" and self.battery:
            return f"{ZWAVE_BASE}/secure/{self.node}/{BATTERY}/0/level"
        return None

    def command(self, payload: str) -> tuple[str, bytes]:
        """Return the bridge topic and payload for a gate payload that the device accepts."""
        if self.bridge == "zigbee":
            body = json.dumps({"state": payload})
            return f"{ZIGBEE_BASE}/secure/{self.node}/set", body.encode()
        prop = "targetMode" if self.kind == "lock" else "targetState"
        cc = DOOR_LOCK if self.kind == "lock" else BARRIER
        topic = f"{ZWAVE_BASE}/secure/{self.node}/{cc}/{self.endpoint}/{prop}/set"
        return topic, str(_ZWAVE_COMMANDS[payload]).encode()

    def state(self, topic: str, payload: bytes) -> str | None:
        """Return the gate state that a message on `state_topic` says, or None."""
        if topic != self.state_topic:
            return None
        if self.bridge == "zigbee":
            doc = _json_object(payload)
            if doc is None:
                return None
            lock_state, state = doc.get("lock_state"), doc.get("state")
            if isinstance(lock_state, str) and lock_state in _ZIGBEE_LOCK_STATES:
                return _ZIGBEE_LOCK_STATES[lock_state]
            return (
                {"LOCK": "LOCKED", "UNLOCK": "UNLOCKED"}.get(state)
                if isinstance(state, str)
                else None
            )
        value = zwave_value(payload)
        if value is None:
            return None
        if self.kind == "lock":
            return _LOCK_STATES.get(value, "UNLOCKED")
        return _BARRIER_STATES.get(value, "open")

    def battery_level(self, topic: str, payload: bytes) -> int | None:
        """Return the battery level that a message says, or None."""
        if self.bridge == "zigbee":
            if topic != self.state_topic or not self.battery:
                return None
            level = (_json_object(payload) or {}).get("battery")
        else:
            if topic != self.battery_topic:
                return None
            level = zwave_value(payload)
        if isinstance(level, bool) or not isinstance(level, (int, float)):
            return None
        return max(0, min(100, int(level)))


def _json_object(payload: bytes) -> dict[str, object] | None:
    try:
        doc = json.loads(payload)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def zwave_value(payload: bytes) -> int | None:
    """Return the number in a Z-Wave JS UI value payload: `{"value": n}` or a bare number."""
    try:
        doc = json.loads(payload)
    except ValueError:
        return None
    if isinstance(doc, dict):
        doc = doc.get("value")
    if isinstance(doc, bool) or not isinstance(doc, (int, float)):
        return None
    return int(doc)


def _exposes(items: object) -> list[dict[str, object]]:
    """Return each expose in a Zigbee2MQTT expose list, with its nested features."""
    found: list[dict[str, object]] = []
    if not isinstance(items, list):
        return found
    for item in items:
        if isinstance(item, dict):
            found.append(item)
            found.extend(_exposes(item.get("features")))
    return found


def zigbee_devices(payload: bytes) -> list[Device]:
    """Return the secure lock devices in a `bridge/devices` message."""
    try:
        doc = json.loads(payload)
    except ValueError:
        return []
    devices: list[Device] = []
    for entry in doc if isinstance(doc, list) else []:
        if not isinstance(entry, dict):
            continue
        friendly = entry.get("friendly_name")
        if not isinstance(friendly, str) or not friendly.startswith("secure/"):
            continue
        name = friendly.removeprefix("secure/")
        definition = entry.get("definition")
        exposes = _exposes(definition.get("exposes") if isinstance(definition, dict) else None)
        if not DEVICE_RE.fullmatch(name) or not any(e.get("type") == "lock" for e in exposes):
            continue
        battery = any(e.get("property") == "battery" for e in exposes)
        devices.append(Device(name, "lock", "zigbee", name, battery=battery))
    return devices


def zwave_devices(payload: bytes) -> list[Device]:
    """Return the secure lock and barrier devices in a `getNodes` response."""
    try:
        doc = json.loads(payload)
    except ValueError:
        return []
    nodes = doc.get("result") if isinstance(doc, dict) and doc.get("success") else None
    devices: list[Device] = []
    for node in nodes if isinstance(nodes, list) else []:
        if not isinstance(node, dict) or node.get("loc") != "secure":
            continue
        node_id = node.get("id")
        if isinstance(node_id, bool) or not isinstance(node_id, int):
            continue
        given = node.get("name")
        name = given if isinstance(given, str) and given else str(node_id)
        if not DEVICE_RE.fullmatch(name):
            continue
        values = node.get("values")
        entries = list(values.values()) if isinstance(values, dict) else values
        seen = {
            (v.get("commandClass"), v.get("endpoint", 0))
            for v in entries or []
            if isinstance(v, dict)
        }
        battery = any(cc == BATTERY for cc, _ in seen)
        endpoints = sorted(e for cc, e in seen if cc == DOOR_LOCK and isinstance(e, int))
        if endpoints:
            devices.append(Device(name, "lock", "zwave", str(node_id), endpoints[0], battery))
            continue
        endpoints = sorted(e for cc, e in seen if cc == BARRIER and isinstance(e, int))
        if endpoints:
            devices.append(Device(name, "barrier", "zwave", str(node_id), endpoints[0], battery))
    return devices
