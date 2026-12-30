import json
from pathlib import Path
from typing import Any

from secure_gate.config import Config, MqttSettings
from secure_gate.devices import ZIGBEE_DEVICES_TOPIC, ZWAVE_API

CLIENTS = ("home-assistant", "panel", "automations/arrive-home")


def make_config(**kwargs: Any) -> Config:
    mqtt = MqttSettings(host="broker", user="secure-gate-secure-gate", password_file=Path("/pw"))
    return Config(mqtt=mqtt, **kwargs)


def zigbee_payload() -> bytes:
    devices = [
        {
            "friendly_name": "secure/front-door",
            "definition": {
                "exposes": [
                    {"type": "lock", "features": [{"property": "state", "type": "binary"}]},
                    {"type": "numeric", "property": "battery"},
                ]
            },
        },
        {"friendly_name": "home/lamp", "definition": {"exposes": [{"type": "light"}]}},
        {"friendly_name": "secure/sensor", "definition": {"exposes": [{"type": "numeric"}]}},
        {"friendly_name": "0x00124b0001", "definition": None},
    ]
    return json.dumps(devices).encode()


def zwave_payload() -> bytes:
    nodes = [
        {
            "id": 5,
            "name": "garage",
            "loc": "secure",
            "values": {
                "102-0-currentState": {"commandClass": 102, "endpoint": 0},
                "128-0-level": {"commandClass": 128, "endpoint": 0},
            },
        },
        {
            "id": 7,
            "name": "",
            "loc": "secure",
            "values": {"98-0-currentMode": {"commandClass": 98, "endpoint": 0}},
        },
        {"id": 9, "name": "lamp", "loc": "home", "values": {}},
        {"id": 10, "name": "hall", "values": {"98-0-currentMode": {"commandClass": 98}}},
    ]
    return json.dumps({"success": True, "result": nodes}).encode()


__all__ = [
    "CLIENTS",
    "ZIGBEE_DEVICES_TOPIC",
    "ZWAVE_API",
    "make_config",
    "zigbee_payload",
    "zwave_payload",
]
