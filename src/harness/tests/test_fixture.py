import ipaddress
import re

from harness.fixture import LUTRON_IP, TUYA_DEVICES, lutron_devices

SEGMENT = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def test_tuya_devices_have_valid_ids_and_16_character_keys() -> None:
    for device in TUYA_DEVICES:
        assert SEGMENT.fullmatch(device.device_id)
        assert len(device.key) == 16


def test_tuya_devices_are_unique() -> None:
    for field in ("device_id", "key", "ip", "port"):
        values = [getattr(d, field) for d in TUYA_DEVICES]
        assert len(set(values)) == len(values), field


def test_addresses_are_in_the_static_service_band() -> None:
    low, high = ipaddress.IPv4Address("10.96.0.200"), ipaddress.IPv4Address("10.96.0.215")
    for ip in [*(d.ip for d in TUYA_DEVICES), LUTRON_IP]:
        assert low <= ipaddress.IPv4Address(ip) <= high


def test_tuya_fixture_matches_the_adr_table() -> None:
    table = {d.name: (d.profile, d.version) for d in TUYA_DEVICES}
    assert table == {
        "light-1": ("dj_light", "3.3"),
        "light-2": ("dj_light", "3.5"),
        "plug": ("cz_socket", "3.4"),
        "switch": ("kg_switch", "3.3"),
    }


def test_each_switch_dp_is_in_the_device_dps() -> None:
    for device in TUYA_DEVICES:
        assert device.switch_dp in device.dps


def test_lutron_fixture_has_a_dimmer_a_switch_and_a_pico() -> None:
    types = sorted(d.type for d in lutron_devices())
    assert types == ["Pico3ButtonRaiseLower", "SmartBridge", "WallDimmer", "WallSwitch"]
