"""Rooms and devices of the panel, from rooms.yaml.

A room is an area that holds a device with the label `light`, `strip` or `plug` on the
tuya2mqtt, zigbee2mqtt or zwave bridge. Any other device stays out, so the panel cannot command it.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

import yaml

BRIDGES = ("tuya2mqtt", "zigbee2mqtt", "zwave")
KINDS = ("light", "strip", "plug")
_ID = re.compile(r"[a-z0-9_]+")
_REF = re.compile(r"[A-Za-z0-9_.-]+")
# A Z-Wave node name is matched to a node and never put in a topic, so it may hold spaces.
_NODE_NAME = re.compile(r"[^/]+")


class RegistryError(ValueError):
    """The rooms file or the device map is not valid."""


@dataclass(frozen=True)
class Device:
    """One controllable device. `id` is the `<bridge>/<name>` key of rooms.yaml."""

    id: str
    bridge: str
    name: str
    label: str
    room: str
    kind: str

    @property
    def dimmable(self) -> bool:
        return self.bridge == "tuya2mqtt" and self.kind == "light"


@dataclass(frozen=True)
class Room:
    id: str
    name: str
    icon: str
    devices: tuple[str, ...]


@dataclass(frozen=True)
class Registry:
    rooms: tuple[Room, ...] = ()
    devices: dict[str, Device] = field(default_factory=dict)
    tuya_ids: dict[str, str] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        """The part of the registry that a page may read."""
        return {
            "rooms": [
                {"id": r.id, "name": r.name, "icon": r.icon, "devices": list(r.devices)}
                for r in self.rooms
            ],
            "devices": [
                {
                    "id": d.id,
                    "name": d.label,
                    "room": d.room,
                    "kind": d.kind,
                    "dimmable": d.dimmable,
                }
                for d in self.devices.values()
            ],
        }


def parse_tuya_ids(text: str) -> dict[str, str]:
    """Read the JSON map of tuya2mqtt device names to device IDs."""
    try:
        doc = json.loads(text) if text.strip() else {}
    except json.JSONDecodeError as error:
        raise RegistryError(f"devices file is not JSON: {error}") from error
    if not isinstance(doc, dict):
        raise RegistryError("devices file must be a JSON object")
    ids = {str(k): str(v) for k, v in doc.items()}
    if not all(_REF.fullmatch(v) for v in ids.values()):
        raise RegistryError("a device ID has a character that is not allowed")
    return ids


def _items(doc: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = doc.get(key) or []
    if not isinstance(value, list) or not all(isinstance(i, dict) for i in value):
        raise RegistryError(f"{key} must be a list of mappings")
    return value


def build(rooms_text: str, tuya_ids: dict[str, str] | None = None) -> Registry:
    """Make the registry from the text of rooms.yaml."""
    try:
        doc = yaml.safe_load(rooms_text) or {}
    except yaml.YAMLError as error:
        raise RegistryError(f"rooms file is not YAML: {error}") from error
    if not isinstance(doc, dict):
        raise RegistryError("rooms file must be a mapping")
    areas = {}
    for area in _items(doc, "areas"):
        area_id = str(area.get("area_id", ""))
        if not _ID.fullmatch(area_id):
            raise RegistryError(f"area_id {area_id!r} must match ^[a-z0-9_]+$")
        areas[area_id] = area
    devices: dict[str, Device] = {}
    for item in _items(doc, "devices"):
        key = item.get("device")
        area_id = item.get("area_id")
        kinds = [k for k in KINDS if k in (item.get("labels") or [])]
        if not isinstance(key, str) or area_id not in areas or not kinds:
            continue
        bridge, _, name = key.partition("/")
        allowed = _NODE_NAME if bridge == "zwave" else _REF
        if bridge not in BRIDGES or not allowed.fullmatch(name):
            continue
        if bridge == "zwave" and kinds[0] == "strip":
            continue
        label = str(item.get("name_by_user") or name)
        devices[key] = Device(key, bridge, name, label, area_id, kinds[0])
    rooms = []
    for area_id, area in areas.items():
        members = tuple(k for k, d in devices.items() if d.room == area_id)
        if members:
            name = str(area.get("name") or area_id)
            rooms.append(Room(area_id, name, str(area.get("icon") or ""), members))
    return Registry(tuple(rooms), devices, dict(tuya_ids or {}))
