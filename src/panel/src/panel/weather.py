"""Current weather and forecast from Open-Meteo."""

import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from panel.state import State

logger = logging.getLogger("panel")

URL = "https://api.open-meteo.com/v1/forecast"
INTERVAL_SECONDS = 600
MAX_AGE_SECONDS = 3600
FORECAST_HOURS = 25
FORECAST_DAYS = 7

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# WMO weather codes grouped to a label and an icon name of the default dashboard.
_CODES = (
    ({0}, "Clear", "sun"),
    ({1, 2}, "Partly cloudy", "cloud-sun"),
    ({3}, "Cloudy", "cloud"),
    ({45, 48}, "Fog", "fog"),
    ({51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}, "Rain", "rain"),
    ({71, 73, 75, 77, 85, 86}, "Snow", "snow"),
    ({95, 96, 99}, "Thunderstorm", "storm"),
)


def condition(code: int) -> tuple[str, str]:
    """Return the label and the icon name for a WMO weather code."""
    for codes, label, icon in _CODES:
        if code in codes:
            return label, icon
    return "Unknown", "cloud"


def _round(value: Any, digits: int | None = None) -> float | None:
    return None if value is None else round(float(value), digits)


def parse(doc: dict[str, Any], units: str) -> dict[str, Any]:
    """Return the weather that a page reads. A value that Open-Meteo leaves out is None."""
    current = doc["current"]
    label, icon = condition(int(current["weather_code"]))
    imperial = units == "imperial"
    return {
        "temperature": round(float(current["temperature_2m"])),
        "unit": "°F" if imperial else "°C",
        "label": label,
        "icon": icon,
        "feels": _round(current.get("apparent_temperature")),
        "wind": _round(current.get("wind_speed_10m")),
        "gust": _round(current.get("wind_gusts_10m")),
        "wind_unit": "mph" if imperial else "km/h",
        "humidity": _round(current.get("relative_humidity_2m")),
        "uv": _round(current.get("uv_index"), 1),
        "hours": _hours(doc.get("hourly") or {}),
        "days": _days(doc.get("daily") or {}),
    }


def _hours(hourly: dict[str, Any]) -> list[list[Any]] | None:
    """Return `[hours from now, temperature, rain %]` rows. The first hour is the current one."""
    temperatures = hourly.get("temperature_2m") or []
    rain = hourly.get("precipitation_probability") or [None] * len(temperatures)
    rows = zip(temperatures, rain, strict=True)
    return [[i, _round(t), _round(r)] for i, (t, r) in enumerate(rows) if t is not None] or None


def _days(daily: dict[str, Any]) -> list[list[Any]] | None:
    """Return `[name, high, low, label]` rows. The first day is today."""
    if not daily:
        return None
    rows = zip(
        daily["time"],
        daily["temperature_2m_max"],
        daily["temperature_2m_min"],
        daily["weather_code"],
        strict=True,
    )
    return [
        [
            _DAYS[date.fromisoformat(day).weekday()] if i else "Today",
            _round(high),
            _round(low),
            condition(int(code))[0],
        ]
        for i, (day, high, low, code) in enumerate(rows)
        if None not in (high, low, code)
    ] or None


def fetch(latitude: str, longitude: str, units: str) -> dict[str, Any]:
    imperial = units == "imperial"
    query = urllib.parse.urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,weather_code,apparent_temperature,relative_humidity_2m,"
            "wind_speed_10m,wind_gusts_10m,uv_index",
            "hourly": "temperature_2m,precipitation_probability",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min",
            "forecast_hours": FORECAST_HOURS,
            "forecast_days": FORECAST_DAYS,
            "timezone": "auto",
            "temperature_unit": "fahrenheit" if imperial else "celsius",
            "wind_speed_unit": "mph" if imperial else "kmh",
        }
    )
    with urllib.request.urlopen(f"{URL}?{query}", timeout=10) as response:
        return parse(json.load(response), units)


def run(
    state: State,
    latitude_file: str,
    longitude_file: str,
    stop: threading.Event,
    getter: Callable[[str, str, str], dict[str, Any]] = fetch,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Poll until `stop` is set. A failed poll logs one line and keeps the last value.

    The forecast rows count from the time of the poll, so a value older than
    `MAX_AGE_SECONDS` is cleared.
    """
    latitude = Path(latitude_file).read_text().strip()
    longitude = Path(longitude_file).read_text().strip()
    updated = clock()
    while not stop.is_set():
        try:
            state.set_weather(getter(latitude, longitude, state.units))
            updated = clock()
        except (OSError, ValueError, KeyError, TypeError) as error:
            logger.warning("weather poll failed: %s", type(error).__name__)
            if state.weather is not None and clock() - updated > MAX_AGE_SECONDS:
                state.set_weather(None)
        stop.wait(INTERVAL_SECONDS)
