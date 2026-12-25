"""The settings file of the panel."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ACTION_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
METER_NAME = ACTION_NAME
METER_DEVICE = re.compile(r"tuya2mqtt/[A-Za-z0-9_.-]+")


class ConfigError(ValueError):
    """The settings file is not valid."""


@dataclass(frozen=True)
class Mqtt:
    """Broker settings. `dir` is the mounted mqtt-user Secret with host, port, username, password."""

    dir: str = "/run/secrets/mqtt"
    host: str = ""
    port: int = 1883
    user: str = ""
    client_id: str = "panel"


@dataclass(frozen=True)
class Weather:
    enabled: bool = False
    latitude_file: str = ""
    longitude_file: str = ""


@dataclass(frozen=True)
class Config:
    """Settings. Every path is a file or directory that the pod mounts."""

    mqtt: Mqtt = field(default_factory=Mqtt)
    listen_host: str = "0.0.0.0"
    listen_port: int = 8080
    rooms_file: str = "/etc/panel/rooms/rooms.yaml"
    devices_file: str = "/etc/panel/devices/devices.json"
    custom_dir: str = "/etc/panel/dashboards"
    dashboard: str = "default"
    units: str = "imperial"
    air_device: str = ""
    weather: Weather = field(default_factory=Weather)
    publish_rate: float = 20.0
    actions: tuple[str, ...] = ()
    meters: dict[str, str] = field(default_factory=dict)


def _section(doc: dict[str, Any], key: str) -> dict[str, Any]:
    value = doc.get(key) or {}
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a mapping")
    return value


def load(path: Path) -> Config:
    """Read the settings file at `path`. A missing key keeps its default."""
    try:
        doc = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    if not isinstance(doc, dict):
        raise ConfigError("the file must be a mapping")
    base = Config()
    units = str(doc.get("units", base.units))
    if units not in ("imperial", "metric"):
        raise ConfigError("units must be imperial or metric")
    mqtt = Mqtt(
        **{k: v for k, v in _section(doc, "mqtt").items() if k in Mqtt.__dataclass_fields__}
    )
    weather = Weather(
        **{k: v for k, v in _section(doc, "weather").items() if k in Weather.__dataclass_fields__}
    )
    raw = doc.get("actions") or []
    if not isinstance(raw, list) or not all(
        isinstance(a, str) and ACTION_NAME.fullmatch(a) for a in raw
    ):
        raise ConfigError("actions must be a list of names of lowercase letters, digits, _ and -")
    meters = _section(doc, "meters")
    if not all(
        isinstance(name, str)
        and METER_NAME.fullmatch(name)
        and isinstance(device, str)
        and METER_DEVICE.fullmatch(device)
        for name, device in meters.items()
    ):
        raise ConfigError(
            "meters must map names of lowercase letters, digits, _ and - to tuya2mqtt/<name>"
        )
    return Config(
        mqtt=mqtt,
        listen_host=str(doc.get("listen_host", base.listen_host)),
        listen_port=int(doc.get("listen_port", base.listen_port)),
        rooms_file=str(doc.get("rooms_file", base.rooms_file)),
        devices_file=str(doc.get("devices_file", base.devices_file)),
        custom_dir=str(doc.get("custom_dir", base.custom_dir)),
        dashboard=str(doc.get("dashboard", base.dashboard)),
        units=units,
        air_device=str(_section(doc, "air").get("device", "")),
        weather=weather,
        publish_rate=float(doc.get("publish_rate", base.publish_rate)),
        actions=tuple(dict.fromkeys(raw)),
        meters=dict(meters),
    )
