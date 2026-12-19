import pytest

from panel import registry


def test_rooms_hold_only_controllable_devices(reg):
    assert [r.id for r in reg.rooms] == ["living_room", "laundry_room"]
    assert set(reg.devices) == {
        "tuya2mqtt/bulb-1",
        "tuya2mqtt/bulb-2",
        "zigbee2mqtt/0xabc",
        "tuya2mqtt/plug-1",
    }


def test_public_view_has_no_bridge_ids(reg):
    text = str(reg.public())
    assert "id1" not in text
    assert reg.public()["devices"][0]["dimmable"] is True


def test_only_tuya_lights_dim(reg):
    assert not reg.devices["zigbee2mqtt/0xabc"].dimmable
    assert not reg.devices["tuya2mqtt/plug-1"].dimmable


def test_bad_area_id_is_rejected():
    with pytest.raises(registry.RegistryError):
        registry.build("areas: [{area_id: 'Bad Id'}]")


def test_topic_unsafe_name_is_skipped():
    text = """
areas: [{area_id: a, name: A}]
devices: [{device: "tuya2mqtt/x/#", area_id: a, labels: [light]}]
"""
    assert registry.build(text).devices == {}


def test_tuya_ids_must_be_json_object():
    with pytest.raises(registry.RegistryError):
        registry.parse_tuya_ids("[1]")
    with pytest.raises(registry.RegistryError):
        registry.parse_tuya_ids('{"a": "x/#"}')
    assert registry.parse_tuya_ids("") == {}
