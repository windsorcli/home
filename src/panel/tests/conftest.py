from pathlib import Path

import pytest

from panel import registry
from panel.state import State

TUYA_IDS = {"bulb-1": "id1", "bulb-2": "id2", "plug-1": "id3", "sensor-1": "id4"}


@pytest.fixture
def reg():
    text = (Path(__file__).parent / "rooms.yaml").read_text()
    return registry.build(text, TUYA_IDS)


@pytest.fixture
def state(reg):
    return State(reg, "imperial", "tuya2mqtt/sensor-1")
