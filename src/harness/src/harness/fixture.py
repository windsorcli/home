"""The fixed devices of the simulators, with fake ids, keys, and addresses."""

from dataclasses import dataclass
from typing import Any

from harness.leap_server import FakeDevice

CONTROL_PORT = 8080
TUYA_PORT = 6668
LUTRON_PORT = 8081
LUTRON_IP = "10.96.0.210"
BASE_PORT = 6701


@dataclass(frozen=True)
class TuyaFixture:
    """One simulated Tuya device. `switch_dp` is the DP that the power switch uses."""

    name: str
    device_id: str
    key: str
    ip: str
    version: str
    product_id: str
    profile: str
    port: int
    switch_dp: str
    dps: dict[str, Any]


TUYA_DEVICES: tuple[TuyaFixture, ...] = (
    TuyaFixture(
        "light-1",
        "harness-light-1",
        "harnessfakekey01",
        "10.96.0.200",
        "3.3",
        "harnessproduct01",
        "dj_light",
        BASE_PORT,
        "20",
        {"20": False, "22": 500},
    ),
    TuyaFixture(
        "light-2",
        "harness-light-2",
        "harnessfakekey02",
        "10.96.0.201",
        "3.5",
        "harnessproduct02",
        "dj_light",
        BASE_PORT + 1,
        "20",
        {"20": False, "22": 500},
    ),
    TuyaFixture(
        "plug",
        "harness-plug",
        "harnessfakekey03",
        "10.96.0.202",
        "3.4",
        "harnessproduct03",
        "cz_socket",
        BASE_PORT + 2,
        "1",
        {"1": False, "18": 0, "19": 0, "20": 2300},
    ),
    TuyaFixture(
        "switch",
        "harness-switch",
        "harnessfakekey04",
        "10.96.0.203",
        "3.3",
        "harnessproduct04",
        "kg_switch",
        BASE_PORT + 3,
        "1",
        {"1": False},
    ),
)

# LEAP ids of the Lutron fixture. A Pico press must make the fixture routine switch on ROUTINE_LIGHT.
DIMMER_ID = "2"
SWITCH_ID = "3"
PICO_ID = "4"
PICO_BUTTON = 2
ROUTINE_LIGHT = "harness-light-1"


def lutron_devices() -> list[FakeDevice]:
    """Return a dimmer, a switch, and a Pico remote."""
    return [
        FakeDevice("1", "SmartBridge", "Smart Bridge"),
        FakeDevice(DIMMER_ID, "WallDimmer", "Main Lights", zone=1, area=3),
        FakeDevice(SWITCH_ID, "WallSwitch", "Porch", zone=2),
        FakeDevice(PICO_ID, "Pico3ButtonRaiseLower", "Remote", area=3, button_group=5),
    ]
