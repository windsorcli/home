import pytest

from panel import config, dashboards, weather


def test_config_defaults_and_overrides(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("units: metric\nmqtt: {host: b, user: u}\nair: {device: tuya2mqtt/s}\n")
    cfg = config.load(path)
    assert cfg.units == "metric" and cfg.mqtt.host == "b" and cfg.mqtt.port == 1883
    assert cfg.air_device == "tuya2mqtt/s" and cfg.dashboard == "default"


def test_config_rejects_bad_units(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("units: kelvin\n")
    with pytest.raises(config.ConfigError):
        config.load(path)


def test_discover_skips_bad_projects_and_cannot_replace_default(tmp_path):
    for name, manifest in {
        "good": "name: G\n",
        "default": "name: X\n",
        "bad": "entry: ../x\n",
        "Up": "name: U\n",
    }.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "dashboard.yaml").write_text(manifest)
        (tmp_path / name / "index.html").write_text("x")
    (tmp_path / "nomanifest").mkdir()
    found = dashboards.discover(str(tmp_path))
    assert sorted(found) == ["default", "good"]
    assert found["default"].root == dashboards.BUILTIN.resolve()


def test_weather_codes_and_poll_failure_keeps_last_value(state):
    assert weather.condition(0) == ("Clear", "sun")
    assert weather.condition(999) == ("Unknown", "cloud")
    state.set_weather({"temperature": 1})

    class Stop:
        def __init__(self):
            self.n = 0

        def is_set(self):
            self.n += 1
            return self.n > 1

        def wait(self, _):
            pass

    def boom(*_):
        raise OSError("down")

    import pathlib
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / "a").write_text("1")
        weather.run(state, d + "/a", d + "/a", Stop(), boom)
    assert state.weather == {"temperature": 1}
