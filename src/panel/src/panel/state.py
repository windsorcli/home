"""Device state from MQTT messages, and the snapshot that pages read."""

import json
import threading
from typing import Any

from panel.registry import Device, Registry

# The dimmable bulbs take a level from 10 to 1000, which the page shows as 1 to 100.
LEVEL_PER_PERCENT = 10

# Sensor id, label, tuya2mqtt key, unit, decimals. The keys are those of the hjjcy profile.
AIR = (
    ("co2", "CO2", "carbon_dioxide", "ppm", 0),
    ("pm25", "PM2.5", "pm2_5", "µg/m³", 0),
    ("voc", "VOC", "voc", "mg/m³", 2),
    ("co", "CO", "carbon_monoxide", "ppm", 0),
    ("temperature", "Temperature", "temperature", "°C", 1),
    ("humidity", "Humidity", "humidity", "%", 0),
)


def _number(text: str | None) -> float | None:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


class State:
    """Holds the last message of each topic that the panel reads. Thread-safe."""

    def __init__(self, registry: Registry, units: str = "imperial", air_device: str = "") -> None:
        self.registry = registry
        self.units = units
        self.air_id = registry.tuya_ids.get(air_device.partition("/")[2], "") if air_device else ""
        if air_device and not self.air_id:
            self.air_id = air_device.partition("/")[2]
        self.connected = False
        self.weather: dict[str, Any] | None = None
        self._lock = threading.RLock()
        self._tuya: dict[tuple[str, str], str] = {}
        self._zigbee: dict[str, dict[str, Any]] = {}
        self._zigbee_names: dict[str, str] = {}
        self._on_change: list[Any] = []

    def watch(self, callback: Any) -> None:
        """Call `callback()` after each change."""
        self._on_change.append(callback)

    def _changed(self) -> None:
        for callback in self._on_change:
            callback()

    def set_connected(self, value: bool) -> None:
        with self._lock:
            if self.connected == value:
                return
            self.connected = value
        self._changed()

    def set_weather(self, weather: dict[str, Any] | None) -> None:
        with self._lock:
            self.weather = weather
        self._changed()

    def on_message(self, topic: str, payload: bytes) -> None:
        """Take one message. A topic or payload that the panel does not read is ignored."""
        parts = topic.split("/")
        text = payload.decode("utf-8", errors="replace").strip()
        with self._lock:
            if parts[0] == "tuya2mqtt" and len(parts) == 4 and parts[3] == "state":
                self._tuya[(parts[1], parts[2])] = text
            elif topic == "zigbee2mqtt/bridge/devices":
                self._read_zigbee_devices(text)
            elif parts[0] == "zigbee2mqtt" and len(parts) == 3 and parts[1] == "home":
                try:
                    doc = json.loads(text)
                except json.JSONDecodeError:
                    return
                if not isinstance(doc, dict):
                    return
                self._zigbee[f"{parts[1]}/{parts[2]}"] = doc
            else:
                return
        self._changed()

    def _read_zigbee_devices(self, text: str) -> None:
        try:
            items = json.loads(text)
        except json.JSONDecodeError:
            return
        if isinstance(items, list):
            self._zigbee_names = {
                str(i["ieee_address"]): str(i["friendly_name"])
                for i in items
                if isinstance(i, dict) and i.get("ieee_address") and i.get("friendly_name")
            }

    def tuya_id(self, device: Device) -> str:
        return self.registry.tuya_ids.get(device.name, device.name)

    def zigbee_name(self, device: Device) -> str:
        with self._lock:
            return self._zigbee_names.get(device.name, device.name)

    def tuya_switch_keys(self, device: Device) -> list[str]:
        """The outlet keys of a power strip, from the keys that it has published."""
        did = self.tuya_id(device)
        with self._lock:
            return sorted(k for (i, k) in self._tuya if i == did and k.endswith("_switch"))

    def _device(self, device: Device) -> dict[str, Any]:
        if device.bridge == "zigbee2mqtt":
            doc = self._zigbee.get(self.zigbee_name(device))
            on = None if doc is None or "state" not in doc else str(doc["state"]).upper() == "ON"
            return {"on": on, "brightness": None}
        did = self.tuya_id(device)
        if device.kind == "strip":
            outlets = {
                k: v == "ON"
                for (i, k), v in sorted(self._tuya.items())
                if i == did and k.endswith("_switch")
            }
            return {
                "on": any(outlets.values()) if outlets else None,
                "brightness": None,
                "outlets": outlets,
            }
        switch = self._tuya.get((did, "light_switch"))
        level = _number(self._tuya.get((did, "light_brightness")))
        percent = None if level is None else max(1, min(100, round(level / LEVEL_PER_PERCENT)))
        return {"on": None if switch is None else switch == "ON", "brightness": percent}

    def air_specs(self) -> list[dict[str, Any]]:
        if not self.air_id:
            return []
        temp = "°F" if self.units == "imperial" else "°C"
        return [
            {"id": i, "label": label, "unit": temp if i == "temperature" else unit, "decimals": d}
            for i, label, _key, unit, d in AIR
        ]

    def _air(self) -> dict[str, float | None]:
        values: dict[str, float | None] = {}
        for i, _label, key, _unit, _decimals in AIR:
            value = _number(self._tuya.get((self.air_id, key)))
            if value is not None and i == "temperature" and self.units == "imperial":
                value = value * 9 / 5 + 32
            values[i] = value
        return values

    def snapshot(self) -> dict[str, Any]:
        """The state that a page reads: rooms, devices, air values, weather and the link."""
        with self._lock:
            devices = {d.id: self._device(d) for d in self.registry.devices.values()}
            rooms = {}
            for room in self.registry.rooms:
                members = [self.registry.devices[k] for k in room.devices]
                on = [d for d in members if devices[d.id]["on"]]
                levels = [
                    devices[d.id]["brightness"]
                    for d in on
                    if d.dimmable and devices[d.id]["brightness"] is not None
                ]
                rooms[room.id] = {
                    "on": bool(on),
                    "brightness": round(sum(levels) / len(levels)) if levels else None,
                }
            return {
                "mqtt": self.connected,
                "rooms": rooms,
                "devices": devices,
                "air": self._air() if self.air_id else {},
                "weather": self.weather,
            }
