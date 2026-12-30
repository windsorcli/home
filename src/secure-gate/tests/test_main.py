from pathlib import Path

import pytest

from secure_gate import __main__ as main_module
from secure_gate import health


def test_bad_config_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("nope: 1")
    assert main_module.main(["run", "--config", str(path)]) == 2
    assert "not a setting" in capsys.readouterr().err


def test_health_reads_the_heartbeat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "hb"
    monkeypatch.setattr(health, "default_path", lambda: path)
    assert main_module.main(["health", "--live"]) == 1
    health.write(path, mqtt_connected=True)
    assert main_module.main(["health", "--live"]) == 0
    assert main_module.main(["health", "--ready"]) == 0


def test_version_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECURE_GATE_VERSION", "1.2.3")
    assert main_module.version() == "1.2.3"
