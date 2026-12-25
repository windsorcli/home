"""Device state from MQTT messages, and the snapshot that pages read."""

import json
import math
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from panel.registry import Device, Registry
from panel.trace import Trace

# The dimmable bulbs take a level from 10 to 1000, which the page shows as 1 to 100.
LEVEL_PER_PERCENT = 10

# A tunable bulb takes a color temperature from 0, the warmest, to this value.
MAX_TEMP = 1000
TEMP_KEY = "light_color_temp"

# The power topic of a metered plug is in watts.
POWER_KEY = "power"
TRACE_STEP_SECONDS = 120
TRACE_POINTS = 90

# Sensor id, label, tuya2mqtt key, unit, decimals. The keys are those of the hjjcy profile.
AIR = (
    ("co2", "CO2", "carbon_dioxide", "ppm", 0),
    ("pm25", "PM2.5", "pm2_5", "µg/m³", 0),
    ("voc", "VOC", "voc", "mg/m³", 2),
    ("co", "CO", "carbon_monoxide", "ppm", 0),
    ("temperature", "Temperature", "temperature", "°C", 1),
    ("humidity", "Humidity", "humidity", "%", 0),
    ("pm1", "PM1", "pm1_0", "µg/m³", 0),
    ("pollen", "Pollen", "pollen", "µg/m³", 0),
)

# Only some sensor models have these values, so the panel lists one after its first reading.
OPTIONAL_AIR = ("pm1", "pollen")


def _number(text: str | None) -> float | None:
    try:
        value = float(text) if text is not None else None
    except ValueError:
        return None
    return value if value is not None and math.isfinite(value) else None


class State:
    """Holds the last message of each topic that the panel reads. Thread-safe."""

    def __init__(
        self,
        registry: Registry,
        units: str = "imperial",
        air_device: str = "",
        meters: Mapping[str, str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.registry = registry
        self.units = units
        self.air_id = self._bridge_id(air_device)
        self._clock = clock
        self._meters = {name: self._bridge_id(key) for name, key in (meters or {}).items()}
        self._traces = {
            did: Trace(clock(), TRACE_STEP_SECONDS, TRACE_POINTS) for did in self._meters.values()
        }
        self.connected = False
        self.weather: dict[str, Any] | None = None
        self._lock = threading.RLock()
        self._tuya: dict[tuple[str, str], str] = {}
        self._zigbee: dict[str, dict[str, Any]] = {}
        self._zigbee_names: dict[str, str] = {}
        self._on_change: list[Any] = []

    def _bridge_id(self, key: str) -> str:
        """Return the tuya2mqtt device ID for a `tuya2mqtt/<name>` key."""
        name = key.partition("/")[2]
        return self.registry.tuya_ids.get(name, name)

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
            if not value:
                for trace in self._traces.values():
                    trace.set(None, self._clock())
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
                if parts[2] == POWER_KEY and parts[1] in self._traces:
                    self._traces[parts[1]].set(_number(text), self._clock())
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
        state = {"on": None if switch is None else switch == "ON", "brightness": percent}
        temp = self._temp(device)
        return state if temp is None else {**state, "temp": temp}

    def _temp(self, device: Device) -> int | None:
        value = _number(self._tuya.get((self.tuya_id(device), TEMP_KEY)))
        if value is None or not device.dimmable:
            return None
        return max(0, min(MAX_TEMP, round(value)))

    def supports(self, device: Device) -> list[str]:
        """The optional features of a device, from the state that it has published."""
        with self._lock:
            return [] if self._temp(device) is None else ["temp"]

    def _air_entries(self) -> list[tuple[str, str, str, str, int]]:
        return [a for a in AIR if a[0] not in OPTIONAL_AIR or (self.air_id, a[2]) in self._tuya]

    def air_specs(self) -> list[dict[str, Any]]:
        if not self.air_id:
            return []
        temp = "°F" if self.units == "imperial" else "°C"
        with self._lock:
            entries = self._air_entries()
        return [
            {"id": i, "label": label, "unit": temp if i == "temperature" else unit, "decimals": d}
            for i, label, _key, unit, d in entries
        ]

    def meter_specs(self) -> list[dict[str, Any]]:
        minutes = TRACE_STEP_SECONDS * TRACE_POINTS // 60
        return [
            {"id": name, "unit": "W", "decimals": 1, "trace_minutes": minutes}
            for name in self._meters
        ]

    def _meter(self, did: str) -> dict[str, Any]:
        return {
            "watts": _number(self._tuya.get((did, POWER_KEY))),
            "trace": self._traces[did].values(self._clock()),
        }

    def _air(self) -> dict[str, float | None]:
        values: dict[str, float | None] = {}
        for i, _label, key, _unit, _decimals in self._air_entries():
            value = _number(self._tuya.get((self.air_id, key)))
            if value is not None and i == "temperature" and self.units == "imperial":
                value = value * 9 / 5 + 32
            values[i] = value
        return values

    def snapshot(self) -> dict[str, Any]:
        """The state that a page reads: rooms, devices, air, meters, weather and the link."""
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
                if any("temp" in devices[d.id] for d in members):
                    temps = [devices[d.id]["temp"] for d in on if "temp" in devices[d.id]]
                    rooms[room.id]["temp"] = round(sum(temps) / len(temps)) if temps else None
            return {
                "mqtt": self.connected,
                "rooms": rooms,
                "devices": devices,
                "air": self._air() if self.air_id else {},
                "meters": {name: self._meter(did) for name, did in self._meters.items()},
                "weather": self.weather,
            }
