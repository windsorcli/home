"""The YAML config file that `--config` names.

The file is untrusted input. The loader reads at most `MAX_FILE_BYTES`, parses with the
safe YAML loader, and rejects anchors, aliases, duplicate keys, unknown keys, and values
of the wrong type. The file holds no secret value: the MQTT password is a `password_file`
path. Error messages name the setting and never repeat its value.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, cast

import yaml

DEFAULT_PATH: Final = Path("/run/config/secure-gate.yaml")
MAX_FILE_BYTES: Final = 64 * 1024
MAX_YAML_EVENTS: Final = 2_000
MAX_YAML_DEPTH: Final = 6
MAX_TEXT: Final = 1024
LOG_LEVELS: Final = ("debug", "info", "warning", "error")

DEVICE_RE: Final = re.compile(r"[^\x00-\x1f\x7f/+#]{1,128}")
CLIENT_RE: Final = re.compile(r"home-assistant|panel|automations/[A-Za-z0-9_-]{1,64}")
_CONTROL_RE: Final = re.compile(r"[\x00-\x1f\x7f]")
_SECRET_NAMES: Final = frozenset({"password", "pass", "key", "token", "secret"})


class ConfigError(ValueError):
    """The config file cannot be read or is not valid."""


@dataclass(frozen=True)
class MqttSettings:
    """The `mqtt.*` settings."""

    host: str
    user: str
    password_file: Path
    port: int = 1883
    client_id: str = "secure-gate"
    tls: bool = False
    ca_file: Path | None = None
    keepalive: int = 60


@dataclass(frozen=True)
class Config:
    """The validated config file."""

    mqtt: MqttSettings
    unlock: dict[str, frozenset[str]] = field(default_factory=dict)
    zigbee: bool = False
    zwave: bool = False
    discovery: bool = True
    log_level: str = "info"


def load(path: Path) -> Config:
    """Read and validate the config file at `path`."""
    try:
        with path.open("rb") as f:
            data = f.read(MAX_FILE_BYTES + 1)
    except OSError as err:
        raise ConfigError(f"cannot read the config file {path}: {type(err).__name__}") from None
    return load_text(data)


def load_text(data: str | bytes) -> Config:
    """Parse and validate the text of a config file."""
    if isinstance(data, bytes):
        if len(data) > MAX_FILE_BYTES:
            raise ConfigError(f"the config file is larger than {MAX_FILE_BYTES} bytes")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ConfigError("the config file is not UTF-8") from None
    else:
        text = data
    if len(text.encode("utf-8", "surrogatepass")) > MAX_FILE_BYTES:
        raise ConfigError(f"the config file is larger than {MAX_FILE_BYTES} bytes")
    return _build(_section(_parse_yaml(text), "the config file"))


def _parse_yaml(text: str) -> object:
    try:
        _check_events(text)
        _check_keys(yaml.compose(text, Loader=yaml.SafeLoader))
        return yaml.safe_load(text)
    except ConfigError:
        raise
    except (yaml.YAMLError, ValueError, RecursionError) as err:
        raise ConfigError(f"the config file is not valid YAML: {type(err).__name__}") from None


def _check_events(text: str) -> None:
    depth = 0
    for count, event in enumerate(yaml.parse(text, Loader=yaml.SafeLoader), 1):
        if count > MAX_YAML_EVENTS:
            raise ConfigError("the config file has too many YAML nodes")
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None:
            raise ConfigError("the config file must not use YAML anchors or aliases")
        if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
            depth += 1
            if depth > MAX_YAML_DEPTH:
                raise ConfigError("the config file nests too deeply")
        elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            depth -= 1


def _check_keys(node: yaml.Node | None) -> None:
    if isinstance(node, yaml.MappingNode):
        seen: set[str] = set()
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode):
                raise ConfigError("a key in the config file must be text")
            if key.value in seen:
                raise ConfigError(f"the config file has the key {_name(key.value)} more than once")
            seen.add(key.value)
            _check_keys(value)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            _check_keys(item)


def _name(key: object) -> str:
    text = str(key)
    return repr(text if len(text) <= 64 else text[:64] + "...")


def _section(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise ConfigError(f"{where} must be a mapping with text keys")
    return cast(dict[str, object], value)


def _only(doc: dict[str, object], allowed: tuple[str, ...], prefix: str) -> None:
    for key in doc:
        if key in allowed:
            continue
        where = _name(prefix + key)
        if key.lower() in _SECRET_NAMES:
            raise ConfigError(
                f"{where} is not a setting: put each secret in a file and set its *_file path"
            )
        raise ConfigError(f"{where} is not a setting")


def _bool(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false")
    return value


def _port(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 65536:
        raise ConfigError(f"{where} must be an integer from 1 to 65535")
    return value


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_TEXT:
        raise ConfigError(f"{where} must be text of 1 to {MAX_TEXT} characters")
    if _CONTROL_RE.search(value):
        raise ConfigError(f"{where} must not have a control character")
    return value


def _mqtt(doc: dict[str, object]) -> MqttSettings:
    _only(doc, ("host", "port", "user", "password_file", "client_id", "tls"), "mqtt.")
    for key in ("host", "user", "password_file"):
        if key not in doc:
            raise ConfigError(f"mqtt.{key} is required")
    tls = _section(doc.get("tls", {}), "mqtt.tls")
    _only(tls, ("enabled", "ca_file"), "mqtt.tls.")
    enabled = _bool(tls.get("enabled", False), "mqtt.tls.enabled")
    ca_file = tls.get("ca_file")
    if ca_file is not None and not enabled:
        raise ConfigError("mqtt.tls.ca_file needs mqtt.tls.enabled: true")
    return MqttSettings(
        host=_text(doc["host"], "mqtt.host"),
        port=_port(doc.get("port", 8883 if enabled else 1883), "mqtt.port"),
        user=_text(doc["user"], "mqtt.user"),
        password_file=Path(_text(doc["password_file"], "mqtt.password_file")),
        client_id=_text(doc.get("client_id", "secure-gate"), "mqtt.client_id"),
        tls=enabled,
        ca_file=None if ca_file is None else Path(_text(ca_file, "mqtt.tls.ca_file")),
    )


def _unlock(value: object) -> dict[str, frozenset[str]]:
    grants: dict[str, frozenset[str]] = {}
    for device, clients in _section(value, "unlock").items():
        if not DEVICE_RE.fullmatch(device):
            raise ConfigError(f"unlock has the invalid device name {_name(device)}")
        if not isinstance(clients, list) or not all(isinstance(c, str) for c in clients):
            raise ConfigError(f"unlock.{device} must be a list of clients")
        for client in clients:
            if not CLIENT_RE.fullmatch(client):
                raise ConfigError(
                    f"unlock.{device} has the client {_name(client)}: use home-assistant, "
                    "panel, or automations/<routine>"
                )
        grants[device] = frozenset(clients)
    return grants


def _build(doc: dict[str, object]) -> Config:
    _only(doc, ("mqtt", "unlock", "zigbee", "zwave", "discovery", "log_level"), "")
    if "mqtt" not in doc:
        raise ConfigError("mqtt.host is required")
    level = doc.get("log_level", "info")
    if not isinstance(level, str) or level not in LOG_LEVELS:
        raise ConfigError(f"log_level must be one of {', '.join(LOG_LEVELS)}")
    return Config(
        mqtt=_mqtt(_section(doc["mqtt"], "mqtt")),
        unlock=_unlock(doc.get("unlock", {})),
        zigbee=_bool(doc.get("zigbee", False), "zigbee"),
        zwave=_bool(doc.get("zwave", False), "zwave"),
        discovery=_bool(doc.get("discovery", True), "discovery"),
        log_level=level,
    )
