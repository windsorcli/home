"""Device state from MQTT messages, and the snapshot that pages read."""

import colorsys
import json
import math
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from panel.registry import Device, Registry
from panel.trace import Trace
from panel.zwave import (
    CHANNEL_MAX,
    COLOR,
    DIMMER,
    DIMMER_MAX,
    GATEWAY,
    RGB,
    WHITES,
    Node,
    parse_nodes,
)

# The dimmable bulbs take a level from 10 to 1000, which the page shows as 1 to 100.
LEVEL_PER_PERCENT = 10

# A tunable bulb takes a color temperature from 0, the warmest, to this value.
MAX_TEMP = 1000
TEMP_KEY = "light_color_temp"

# A color is a hue of 0 to 359 degrees and a saturation of 0 to 100 percent.
MAX_HUE = 359
MAX_SATURATION = 100
COLOR_KEY = "light_color"
MODE_KEY = "light_mode"

# A Zigbee bulb takes a brightness from 1 to this level.
ZIGBEE_MAX_LEVEL = 254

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


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, round(value)))


def _hs(hue: float, saturation: float) -> dict[str, int]:
    return {"h": round(hue) % 360, "s": _clamp(saturation, 0, MAX_SATURATION)}


def _tuya_color(text: str | None) -> dict[str, int] | None:
    """Parse the `<hue>,<saturation>` that tuya2mqtt publishes."""
    hue, _, saturation = (text or "").partition(",")
    h, s = _number(hue), _number(saturation)
    return None if h is None or s is None else _hs(h, s)


def _xy_to_hs(x: float, y: float) -> dict[str, int]:
    """Convert a CIE xy color to hue and saturation, at full brightness."""
    big_x, big_z = x / y, (1 - x - y) / y
    linear = (
        big_x * 3.2406 - 1.5372 - big_z * 0.4986,
        -big_x * 0.9689 + 1.8758 + big_z * 0.0415,
        big_x * 0.0557 - 0.2040 + big_z * 1.0570,
    )
    top = max(*linear, 1e-9)
    rgb = [max(0.0, v / top) for v in linear]
    rgb = [12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055 for v in rgb]
    hue, saturation, _ = colorsys.rgb_to_hsv(*rgb)
    return _hs(hue * 360, saturation * 100)


def _zigbee_color(doc: Mapping[str, Any]) -> dict[str, int] | None:
    """The color of a bulb that shows one. None in color temperature mode."""
    color = doc.get("color")
    if doc.get("color_mode") not in ("hs", "xy") or not isinstance(color, dict):
        return None
    values = {k: _number(str(color.get(k))) for k in ("hue", "saturation", "x", "y")}
    if values["hue"] is not None and values["saturation"] is not None:
        return _hs(values["hue"], values["saturation"])
    if values["x"] is None or not values["y"]:
        return None
    return _xy_to_hs(values["x"], values["y"])


def _light_features(item: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The light features that a Zigbee device exposes, by name."""
    definition = item.get("definition")
    exposes = definition.get("exposes") if isinstance(definition, dict) else None
    return {
        str(f.get("name")): f
        for e in exposes or []
        if isinstance(e, dict) and e.get("type") == "light"
        for f in e.get("features") or []
        if isinstance(f, dict)
    }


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
        self.has_zwave = any(d.bridge == "zwave" for d in registry.devices.values())
        self.connected = False
        self.weather: dict[str, Any] | None = None
        self._lock = threading.RLock()
        self._tuya: dict[tuple[str, str], str] = {}
        self._zigbee: dict[str, dict[str, Any]] = {}
        self._zigbee_names: dict[str, str] = {}
        self._zigbee_lights: dict[str, dict[str, dict[str, Any]]] = {}
        self._zwave: dict[str, str] = {}
        self._zwave_nodes: dict[str, Node] = {}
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
            elif topic == GATEWAY:
                nodes = parse_nodes(text)
                if nodes is None:
                    return
                self._zwave_nodes = nodes
            elif parts[0] == "zwave" and len(parts) >= 6:
                self._zwave[topic] = text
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
        if not isinstance(items, list):
            return
        found = [i for i in items if isinstance(i, dict) and i.get("ieee_address")]
        self._zigbee_names = {
            str(i["ieee_address"]): str(i["friendly_name"]) for i in found if i.get("friendly_name")
        }
        self._zigbee_lights = {str(i["ieee_address"]): _light_features(i) for i in found}

    def tuya_id(self, device: Device) -> str:
        return self.registry.tuya_ids.get(device.name, device.name)

    def zigbee_name(self, device: Device) -> str:
        with self._lock:
            return self._zigbee_names.get(device.name, device.name)

    def zwave_node(self, device: Device) -> Node | None:
        with self._lock:
            return self._zwave_nodes.get(device.name)

    def tuya_switch_keys(self, device: Device) -> list[str]:
        """The outlet keys of a power strip, from the keys that it has published."""
        did = self.tuya_id(device)
        with self._lock:
            return sorted(k for (i, k) in self._tuya if i == did and k.endswith("_switch"))

    def _features(self, device: Device) -> dict[str, dict[str, Any]]:
        if device.bridge != "zigbee2mqtt" or device.kind != "light":
            return {}
        return self._zigbee_lights.get(device.name, {})

    def mireds(self, device: Device) -> tuple[int, int] | None:
        """The coolest and warmest color temperature of a Zigbee bulb, in mireds."""
        with self._lock:
            feature = self._features(device).get("color_temp", {})
        low, high = feature.get("value_min"), feature.get("value_max")
        if isinstance(low, int) and isinstance(high, int) and low < high:
            return low, high
        return None

    def dimmable(self, device: Device) -> bool:
        with self._lock:
            if device.bridge == "zwave":
                node = self.zwave_node(device)
                return device.kind == "light" and node is not None and node.switch == DIMMER
            return device.dimmable or "brightness" in self._features(device)

    def _zwave_number(self, node: Node, path: str) -> float | None:
        return _number(self._zwave.get(node.topic(path)))

    def _zwave_device(self, device: Device) -> dict[str, Any]:
        state: dict[str, Any] = {"on": None, "brightness": None}
        node = self.zwave_node(device)
        if node is None or node.switch is None:
            return state
        text = self._zwave.get(node.topic(f"{node.switch}/currentValue"))
        if text in ("true", "false"):
            state["on"] = text == "true"
        level = _number(text)
        if level is not None:
            state["on"] = level > 0
            if level > 0 and self.dimmable(device):
                state["brightness"] = _clamp(level * 100 / DIMMER_MAX, 1, 100)
        temp = self._temp(device)
        if temp is not None:
            state["temp"] = temp
        if "color" in self.supports(device):
            state["color"] = self._zwave_color(node)
        return state

    def _zwave_channels(self, node: Node, keys: tuple[str, ...]) -> list[float] | None:
        values = [self._zwave_number(node, f"{COLOR}/currentColor/{k}") for k in keys]
        return None if None in values else values

    def _zwave_color(self, node: Node) -> dict[str, int] | None:
        """The color of a bulb that shows one. None while a white channel is on."""
        if node.white and any(self._zwave_channels(node, WHITES) or ()):
            return None
        rgb = self._zwave_channels(node, RGB)
        if rgb is None or max(rgb) <= 0:
            return None
        hue, saturation, _ = colorsys.rgb_to_hsv(*(v / CHANNEL_MAX for v in rgb))
        return _hs(hue * 360, saturation * 100)

    def _zigbee_device(self, device: Device) -> dict[str, Any]:
        doc = self._zigbee.get(self.zigbee_name(device)) or {}
        on = str(doc["state"]).upper() == "ON" if "state" in doc else None
        state: dict[str, Any] = {"on": on, "brightness": None}
        level = _number(str(doc.get("brightness")))
        if level is not None and self.dimmable(device):
            state["brightness"] = _clamp(level * 100 / ZIGBEE_MAX_LEVEL, 1, 100)
        temp = self._temp(device)
        if temp is not None:
            state["temp"] = temp
        if "color" in self.supports(device):
            state["color"] = _zigbee_color(doc)
        return state

    def _device(self, device: Device) -> dict[str, Any]:
        if device.bridge == "zwave":
            return self._zwave_device(device)
        if device.bridge == "zigbee2mqtt":
            return self._zigbee_device(device)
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
        if temp is not None:
            state["temp"] = temp
        if "color" in self.supports(device):
            shown = self._tuya.get((did, MODE_KEY)) == "colour"
            state["color"] = _tuya_color(self._tuya.get((did, COLOR_KEY))) if shown else None
        return state

    def _temp(self, device: Device) -> int | None:
        if device.bridge == "zwave":
            node = self.zwave_node(device)
            if node is None or not node.white:
                return None
            whites = self._zwave_channels(node, WHITES)
            if whites is None or sum(whites) <= 0:
                return None
            warm, cold = whites
            return _clamp(cold * MAX_TEMP / (warm + cold), 0, MAX_TEMP)
        if device.bridge == "zigbee2mqtt":
            span = self.mireds(device)
            doc = self._zigbee.get(self.zigbee_name(device)) or {}
            mired = _number(str(doc.get("color_temp")))
            if span is None or mired is None:
                return None
            return _clamp((span[1] - mired) * MAX_TEMP / (span[1] - span[0]), 0, MAX_TEMP)
        value = _number(self._tuya.get((self.tuya_id(device), TEMP_KEY)))
        if value is None or not device.dimmable:
            return None
        return _clamp(value, 0, MAX_TEMP)

    def supports(self, device: Device) -> list[str]:
        """The optional features of a device.

        A Zigbee bulb names them in its definition, a Z-Wave bulb in its values, and a Tuya bulb
        in the state it publishes.
        """
        with self._lock:
            if device.bridge == "zwave":
                node = self.zwave_node(device)
                temp = device.kind == "light" and node is not None and node.white
                color = device.kind == "light" and node is not None and node.color
            elif device.bridge == "zigbee2mqtt":
                features = self._features(device)
                temp = self.mireds(device) is not None
                color = "color_hs" in features or "color_xy" in features
            else:
                temp = self._temp(device) is not None
                color = device.dimmable and (self.tuya_id(device), COLOR_KEY) in self._tuya
            return [name for name, found in (("temp", temp), ("color", color)) if found]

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
                    if self.dimmable(d) and devices[d.id]["brightness"] is not None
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
