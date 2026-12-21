"""The gate service: turns each incoming MQTT message into the messages to publish.

The service holds no connection. `handle` takes a message and returns what to publish, so
the same code runs in the broker session and in tests.
"""

import json
import logging
import re
from typing import Final, NamedTuple

from secure_gate import devices, gate
from secure_gate.config import Config
from secure_gate.devices import Device

log = logging.getLogger(__name__)

STATUS_TOPIC: Final = f"{gate.BASE}/status"
DISCOVERY_TOPIC: Final = "homeassistant"
_OBJECT_ID_RE: Final = re.compile(r"[^A-Za-z0-9_-]")


class Out(NamedTuple):
    """A message to publish."""

    topic: str
    payload: bytes
    retain: bool


def _object_id(name: str) -> str:
    return _OBJECT_ID_RE.sub("_", name)


def _discovery_topic(component: str, device: Device, suffix: str = "") -> str:
    return f"{DISCOVERY_TOPIC}/{component}/{gate.BASE}/{_object_id(device.name)}{suffix}/config"


def discovery(device: Device) -> list[Out]:
    """Return the Home Assistant discovery messages of a device."""
    name = device.name
    base = {
        "name": None,
        "unique_id": f"{gate.BASE}-{_object_id(name)}",
        "command_topic": f"{gate.BASE}/home-assistant/{name}/set",
        "state_topic": f"{gate.BASE}/{name}/state",
        "availability_topic": STATUS_TOPIC,
        "device": {"identifiers": [f"{gate.BASE}-{_object_id(name)}"], "name": name},
    }
    if device.kind == "lock":
        doc = {
            **base,
            "payload_lock": "LOCK",
            "payload_unlock": "UNLOCK",
            "state_locked": "LOCKED",
            "state_unlocked": "UNLOCKED",
            "state_jammed": "JAMMED",
        }
        outs = [Out(_discovery_topic("lock", device), json.dumps(doc).encode(), True)]
    else:
        doc = {
            **base,
            "device_class": "garage",
            "payload_close": "CLOSE",
            "payload_open": "OPEN",
            "state_open": "open",
            "state_opening": "opening",
            "state_closed": "closed",
            "state_closing": "closing",
        }
        outs = [Out(_discovery_topic("cover", device), json.dumps(doc).encode(), True)]
    if device.battery:
        battery = {
            "name": "Battery",
            "unique_id": f"{gate.BASE}-{_object_id(name)}-battery",
            "state_topic": f"{gate.BASE}/{name}/battery",
            "availability_topic": STATUS_TOPIC,
            "device_class": "battery",
            "unit_of_measurement": "%",
            "entity_category": "diagnostic",
            "device": base["device"],
        }
        outs.append(
            Out(_discovery_topic("sensor", device, "-battery"), json.dumps(battery).encode(), True)
        )
    return outs


def _cleared(device: Device) -> list[Out]:
    """Return the messages that remove the retained topics of a device."""
    component = "lock" if device.kind == "lock" else "cover"
    topics = [
        _discovery_topic(component, device),
        _discovery_topic("sensor", device, "-battery"),
        f"{gate.BASE}/{device.name}/state",
        f"{gate.BASE}/{device.name}/battery",
    ]
    return [Out(topic, b"", True) for topic in topics]


class Service:
    """The state and the rules of one gate."""

    def __init__(self, cfg: Config) -> None:
        """Make a gate that watches the bridges that `cfg` enables."""
        self._cfg = cfg
        self._registry = gate.Registry()
        self._raw: dict[str, bytes] = {}
        self._sent: dict[str, bytes] = {}
        self._known: dict[str, Device] = {}

    def filters(self) -> list[str]:
        """Return the topic filters to subscribe to."""
        filters = [f"{gate.BASE}/+/+/set", f"{gate.BASE}/automations/+/+/set"]
        if self._cfg.zigbee:
            filters += [devices.ZIGBEE_DEVICES_TOPIC, f"{devices.ZIGBEE_BASE}/secure/+"]
        if self._cfg.zwave:
            base = f"{devices.ZWAVE_BASE}/secure/+"
            filters += [
                devices.ZWAVE_API,
                f"{base}/{devices.DOOR_LOCK}/+/currentMode",
                f"{base}/{devices.BARRIER}/+/currentState",
                f"{base}/{devices.BATTERY}/+/level",
            ]
        return filters

    def on_connect(self) -> list[Out]:
        """Return the messages to publish after each connect."""
        self._sent.clear()
        outs = [Out(STATUS_TOPIC, b"online", True)]
        if self._cfg.zwave:
            outs.append(Out(devices.ZWAVE_API_REQUEST, b'{"args": []}', False))
        return outs

    def refresh(self) -> list[Out]:
        """Return the message that asks the Z-Wave bridge for its nodes again."""
        if not self._cfg.zwave:
            return []
        return [Out(devices.ZWAVE_API_REQUEST, b'{"args": []}', False)]

    def handle(self, topic: str, payload: bytes, retain: bool) -> list[Out]:
        """Return the messages to publish for one incoming message."""
        command = gate.parse_topic(topic)
        if command is not None:
            return self._command(command, payload, retain)
        if self._cfg.zigbee and topic == devices.ZIGBEE_DEVICES_TOPIC:
            self._registry.replace("zigbee", devices.zigbee_devices(payload))
            return self._sync()
        if self._cfg.zwave and topic == devices.ZWAVE_API:
            self._registry.replace("zwave", devices.zwave_devices(payload))
            return self._sync()
        self._raw[topic] = payload
        return self._states(topic)

    def _command(self, command: gate.Command, payload: bytes, retain: bool) -> list[Out]:
        if retain:
            log.warning("dropped a retained command", extra={"event": "command_dropped"})
            return []
        decision = gate.decide(self._registry, self._cfg.unlock, command, payload)
        log.info(
            "command",
            extra={
                "event": "command",
                "client": command.client,
                "device": command.device,
                "payload": payload.decode("utf-8", "replace"),
                "result": decision.result,
            },
        )
        outs = [Out(command.result_topic, decision.result.encode(), False)]
        if decision.topic is not None and decision.payload is not None:
            outs.append(Out(decision.topic, decision.payload, False))
        return outs

    def _sync(self) -> list[Out]:
        """Publish discovery for new devices, clear the removed ones, and publish all states."""
        current = self._registry.devices()
        outs: list[Out] = []
        for name, device in self._known.items():
            if name not in current or current[name] != device:
                outs += _cleared(device) if self._cfg.discovery else []
        for name, device in current.items():
            if self._known.get(name) != device:
                outs += discovery(device) if self._cfg.discovery else []
        self._known = current
        self._sent.clear()
        for topic in list(self._raw):
            outs += self._states(topic)
        return outs

    def _states(self, topic: str) -> list[Out]:
        outs: list[Out] = []
        payload = self._raw[topic]
        for device in self._known.values():
            state = device.state(topic, payload)
            if state is not None:
                outs += self._once(f"{gate.BASE}/{device.name}/state", state)
            level = device.battery_level(topic, payload)
            if level is not None:
                outs += self._once(f"{gate.BASE}/{device.name}/battery", str(level))
        return outs

    def _once(self, topic: str, value: str) -> list[Out]:
        data = value.encode()
        if self._sent.get(topic) == data:
            return []
        self._sent[topic] = data
        return [Out(topic, data, True)]
