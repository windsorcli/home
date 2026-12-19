"""Current weather from Open-Meteo."""

import json
import logging
import threading
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from panel.state import State

logger = logging.getLogger("panel")

URL = "https://api.open-meteo.com/v1/forecast"
INTERVAL_SECONDS = 600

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


def fetch(latitude: str, longitude: str, units: str) -> dict[str, Any]:
    query = urllib.parse.urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,weather_code",
            "temperature_unit": "fahrenheit" if units == "imperial" else "celsius",
        }
    )
    with urllib.request.urlopen(f"{URL}?{query}", timeout=10) as response:
        current = json.load(response)["current"]
    label, icon = condition(int(current["weather_code"]))
    unit = "°F" if units == "imperial" else "°C"
    return {
        "temperature": round(float(current["temperature_2m"])),
        "unit": unit,
        "label": label,
        "icon": icon,
    }


def run(
    state: State,
    latitude_file: str,
    longitude_file: str,
    stop: threading.Event,
    getter: Callable[[str, str, str], dict[str, Any]] = fetch,
) -> None:
    """Poll until `stop` is set. A failed poll keeps the last value and logs one line."""
    latitude = Path(latitude_file).read_text().strip()
    longitude = Path(longitude_file).read_text().strip()
    while not stop.is_set():
        try:
            state.set_weather(getter(latitude, longitude, state.units))
        except (OSError, ValueError, KeyError) as error:
            logger.warning("weather poll failed: %s", type(error).__name__)
        stop.wait(INTERVAL_SECONDS)
