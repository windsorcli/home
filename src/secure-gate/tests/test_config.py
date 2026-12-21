from pathlib import Path

import pytest

from secure_gate import config

BASE = """
mqtt:
  host: broker.system-mqtt.svc
  user: secure-gate-secure-gate
  password_file: /run/secrets/mqtt/password
"""


def test_defaults() -> None:
    cfg = config.load_text(BASE)
    assert cfg.mqtt.port == 1883
    assert cfg.mqtt.client_id == "secure-gate"
    assert cfg.unlock == {}
    assert (cfg.zigbee, cfg.zwave, cfg.log_level) == (False, False, "info")


def test_full_file() -> None:
    cfg = config.load_text(
        BASE
        + """
zigbee: true
zwave: true
log_level: debug
unlock:
  front-door: [home-assistant, panel]
  garage: [automations/arrive-home]
"""
    )
    assert cfg.unlock["front-door"] == frozenset({"home-assistant", "panel"})
    assert cfg.unlock["garage"] == frozenset({"automations/arrive-home"})
    assert cfg.zigbee and cfg.zwave


def test_tls_changes_the_default_port() -> None:
    cfg = config.load_text(BASE.replace("mqtt:", "mqtt:\n  tls: {enabled: true}"))
    assert cfg.mqtt.tls
    assert cfg.mqtt.port == 8883


@pytest.mark.parametrize(
    "extra",
    [
        "unlock: {front-door: ['*']}",
        "unlock: {front-door: '*'}",
        "unlock: {front-door: [automations]}",
        "unlock: {front-door: [automations/a/b]}",
        "unlock: {front-door: [unknown]}",
        "unlock: {'a/b': [panel]}",
        "unlock: {'a#': [panel]}",
        "unknown: 1",
        "zigbee: yes please",
        "log_level: loud",
    ],
)
def test_a_bad_value_is_rejected(extra: str) -> None:
    with pytest.raises(config.ConfigError):
        config.load_text(BASE + extra)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "mqtt: {host: a}",
        "mqtt: {host: a, user: b, password_file: /p, password: x}",
        "mqtt: &a {host: a, user: b, password_file: /p}",
        BASE + "zigbee: true\nzigbee: false",
        "- not a mapping",
        "mqtt: {host: a, user: b, password_file: /p, tls: {ca_file: /ca}}",
    ],
)
def test_a_bad_file_is_rejected(text: str) -> None:
    with pytest.raises(config.ConfigError):
        config.load_text(text)


def test_an_error_does_not_repeat_a_secret() -> None:
    with pytest.raises(config.ConfigError) as err:
        config.load_text("mqtt: {host: a, user: b, password_file: /p, password: hunter2}")
    assert "hunter2" not in str(err.value)


def test_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(config.ConfigError):
        config.load(tmp_path / "none.yaml")


def test_discovery_defaults_on() -> None:
    assert config.load_text(BASE).discovery is True
    assert config.load_text(BASE + "discovery: false").discovery is False
