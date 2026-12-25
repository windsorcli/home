import io
import json

import pytest

from panel import config, dashboards, weather


def test_config_defaults_and_overrides(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("units: metric\nmqtt: {host: b, user: u}\nair: {device: tuya2mqtt/s}\n")
    cfg = config.load(path)
    assert cfg.units == "metric" and cfg.mqtt.host == "b" and cfg.mqtt.port == 1883
    assert cfg.air_device == "tuya2mqtt/s" and cfg.dashboard == "default"


def _write(path, text):
    path.write_text(text)
    return path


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


def test_weather_clears_after_an_hour_of_failed_polls_and_returns(state, tmp_path):
    (tmp_path / "a").write_text("1")
    now = 0
    seen = []

    class Stop:
        def is_set(self):
            return len(seen) == 9

        def wait(self, seconds):
            nonlocal now
            seen.append(state.weather)
            now += seconds

    def getter(*_):
        if 0 < now < 4800:
            raise OSError("down")
        return {"temperature": now}

    path = str(tmp_path / "a")
    weather.run(state, path, path, Stop(), getter, clock=lambda: now)
    assert seen == [{"temperature": 0}] * 7 + [None, {"temperature": 4800}]


def test_config_reads_actions_and_rejects_a_bad_name(tmp_path):
    path = tmp_path / "c.yaml"
    assert config.load(_write(path, "{}")).actions == ()
    assert config.load(_write(path, "actions: [clean, dock, clean]")).actions == ("clean", "dock")
    for bad in ("actions: clean", "actions: ['a/b']", "actions: ['#']", "actions: [1]"):
        with pytest.raises(config.ConfigError):
            config.load(_write(path, bad))


def test_config_reads_meters_and_rejects_a_bad_entry(tmp_path):
    path = tmp_path / "c.yaml"
    assert config.load(_write(path, "meters: {}")).meters == {}
    cfg = config.load(_write(path, 'meters: {"washer":"tuya2mqtt/plug-1"}'))
    assert cfg.meters == {"washer": "tuya2mqtt/plug-1"}
    for bad in (
        "meters: [washer]",
        "meters: {Washer: tuya2mqtt/a}",
        "meters: {washer: zigbee2mqtt/0xabc}",
        "meters: {washer: tuya2mqtt/a/b}",
        "meters: {washer: 5}",
    ):
        with pytest.raises(config.ConfigError):
            config.load(_write(path, bad))


FORECAST = {
    "current": {
        "temperature_2m": 61.6,
        "weather_code": 3,
        "apparent_temperature": 59.2,
        "relative_humidity_2m": 72,
        "wind_speed_10m": 8.4,
        "wind_gusts_10m": 17.9,
        "uv_index": 2.35,
    },
    "hourly": {
        "temperature_2m": [61.6, 60.4, None],
        "precipitation_probability": [5, None, 40],
    },
    "daily": {
        "time": ["2026-05-06", "2026-05-07"],
        "weather_code": [61, 0],
        "temperature_2m_max": [63.1, 66.8],
        "temperature_2m_min": [50.2, 49.7],
    },
}


def test_weather_has_current_values_hours_and_days():
    assert weather.parse(FORECAST, "imperial") == {
        "temperature": 62,
        "unit": "°F",
        "label": "Cloudy",
        "icon": "cloud",
        "feels": 59,
        "wind": 8,
        "gust": 18,
        "wind_unit": "mph",
        "humidity": 72,
        "uv": 2.4,
        "hours": [[0, 62, 5], [1, 60, None]],
        "days": [["Today", 63, 50, "Rain"], ["Thu", 67, 50, "Clear"]],
    }
    metric = weather.parse(FORECAST, "metric")
    assert (metric["unit"], metric["wind_unit"]) == ("°C", "km/h")


def test_weather_without_a_forecast_keeps_the_current_values():
    doc = {"current": {"temperature_2m": 10, "weather_code": 0}}
    found = weather.parse(doc, "metric")
    assert (found["temperature"], found["label"]) == (10, "Clear")
    assert found["wind"] is None and found["hours"] is None and found["days"] is None


@pytest.mark.parametrize(("units", "wind"), [("imperial", "mph"), ("metric", "kmh")])
def test_weather_request_uses_the_configured_units(monkeypatch, units, wind):
    urls = []

    def urlopen(url, timeout):
        urls.append(url)
        return io.BytesIO(json.dumps(FORECAST).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    weather.fetch("1", "2", units)
    assert urls[0].startswith("https://api.open-meteo.com/")
    assert f"wind_speed_unit={wind}" in urls[0]
