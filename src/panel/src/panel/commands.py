"""Turn a page command into MQTT messages.

A command names a room or a device of the registry. Anything else is an error, so a page
cannot write to a topic that the registry does not list.
"""

import colorsys
import json
from collections.abc import Sequence
from typing import Any

from panel.registry import Device
from panel.state import (
    COLOR_KEY,
    LEVEL_PER_PERCENT,
    MAX_HUE,
    MAX_SATURATION,
    MAX_TEMP,
    TEMP_KEY,
    ZIGBEE_MAX_LEVEL,
    State,
)
from panel.zwave import (
    CHANNEL_MAX,
    COLOR,
    DIMMER,
    DIMMER_LAST_LEVEL,
    DIMMER_MAX,
    RGB,
    WHITES,
)


class CommandError(ValueError):
    """The command is not valid. `status` is the HTTP status for it."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


Message = tuple[str, str]


def _percent(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 1 <= value <= 100:
        raise CommandError("brightness must be a number from 1 to 100")
    return round(value)


def _temp_value(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_TEMP:
        raise CommandError(f"temp must be an integer from 0 to {MAX_TEMP}")
    return value


def _color_value(value: Any) -> tuple[int, int]:
    limits = {"h": MAX_HUE, "s": MAX_SATURATION}
    if (
        not isinstance(value, dict)
        or set(value) != set(limits)
        or not all(type(value[k]) is int and 0 <= value[k] <= top for k, top in limits.items())
    ):
        raise CommandError(f"color must have h from 0 to {MAX_HUE} and s from 0 to 100")
    return value["h"], value["s"]


def _zigbee_set(state: State, device: Device, payload: dict[str, Any]) -> list[Message]:
    return [(f"zigbee2mqtt/{state.zigbee_name(device)}/set", json.dumps(payload))]


def _zwave_set(state: State, device: Device, path: str, value: int | bool) -> list[Message]:
    node = state.zwave_node(device)
    return [] if node is None else [(node.topic(f"{path}/set"), json.dumps(value))]


def _zwave_channels(
    state: State, device: Device, keys: Sequence[str], values: Sequence[int]
) -> list[Message]:
    return [
        message
        for key, value in zip(keys, values, strict=True)
        for message in _zwave_set(state, device, f"{COLOR}/targetColor/{key}", value)
    ]


def _zwave_switch(state: State, device: Device, on: bool) -> list[Message]:
    node = state.zwave_node(device)
    if node is None or node.switch is None:
        return []
    value: int | bool = on
    if node.switch == DIMMER:
        value = DIMMER_LAST_LEVEL if on else 0
    return _zwave_set(state, device, f"{node.switch}/targetValue", value)


def _switch(state: State, device: Device, on: bool, outlet: str | None = None) -> list[Message]:
    word = "ON" if on else "OFF"
    if outlet is not None:
        if device.kind != "strip":
            raise CommandError("only a power strip has outlets", 409)
        if outlet not in state.tuya_switch_keys(device):
            raise CommandError("unknown outlet", 404)
        return [(f"tuya2mqtt/{state.tuya_id(device)}/{outlet}/set", word)]
    if device.bridge == "zigbee2mqtt":
        return _zigbee_set(state, device, {"state": word})
    if device.bridge == "zwave":
        return _zwave_switch(state, device, on)
    did = state.tuya_id(device)
    if device.kind == "strip":
        return [(f"tuya2mqtt/{did}/{key}/set", word) for key in state.tuya_switch_keys(device)]
    return [(f"tuya2mqtt/{did}/light_switch/set", word)]


def _brightness(state: State, device: Device, percent: int) -> list[Message]:
    if not state.dimmable(device):
        return []
    if device.bridge == "zigbee2mqtt":
        level = max(1, round(percent * ZIGBEE_MAX_LEVEL / 100))
        return _zigbee_set(state, device, {"state": "ON", "brightness": level})
    if device.bridge == "zwave":
        level = max(1, round(percent * DIMMER_MAX / 100))
        return _zwave_set(state, device, f"{DIMMER}/targetValue", level)
    did = state.tuya_id(device)
    return [
        (f"tuya2mqtt/{did}/light_brightness/set", str(percent * LEVEL_PER_PERCENT)),
        (f"tuya2mqtt/{did}/light_switch/set", "ON"),
    ]


def _temp(state: State, device: Device, value: int) -> list[Message]:
    if "temp" not in state.supports(device):
        return []
    if device.bridge == "zigbee2mqtt":
        low, high = state.mireds(device)
        mired = round(high - value * (high - low) / MAX_TEMP)
        return _zigbee_set(state, device, {"color_temp": mired})
    if device.bridge == "zwave":
        cold = round(CHANNEL_MAX * value / MAX_TEMP)
        messages = _zwave_channels(state, device, WHITES, (CHANNEL_MAX - cold, cold))
        if state.zwave_node(device).color:
            messages += _zwave_channels(state, device, RGB, (0, 0, 0))
        return messages
    return [(f"tuya2mqtt/{state.tuya_id(device)}/{TEMP_KEY}/set", str(value))]


def _color(state: State, device: Device, hue: int, saturation: int) -> list[Message]:
    if "color" not in state.supports(device):
        return []
    if device.bridge == "zigbee2mqtt":
        return _zigbee_set(state, device, {"color": {"hue": hue, "saturation": saturation}})
    if device.bridge == "zwave":
        rgb = colorsys.hsv_to_rgb(hue / 360, saturation / 100, 1)
        messages = _zwave_channels(state, device, RGB, [round(v * CHANNEL_MAX) for v in rgb])
        if state.zwave_node(device).white:
            messages += _zwave_channels(state, device, WHITES, (0, 0))
        return messages
    topic = f"tuya2mqtt/{state.tuya_id(device)}/{COLOR_KEY}/set"
    return [(topic, f"{hue},{saturation}")]


def _on(request: dict[str, Any]) -> bool:
    if not isinstance(request.get("on"), bool):
        raise CommandError("on must be true or false")
    return request["on"]


def action_topic(name: str) -> str:
    return f"panel/action/{name}"


def plan(state: State, request: Any, actions: Sequence[str] = ()) -> list[Message]:
    """Return the messages for `request`, or raise CommandError.

    Types: room and device (with on, brightness, temp or color),
    all_off, which switches off the lights and leaves strips and plugs as they are, and
    action (action, room), which sends the room to `panel/action/<action>` for an action
    in `actions`. A brightness also switches the bulb on. A temp or a color does not, and it
    goes only to the devices that support it.
    """
    if not isinstance(request, dict):
        raise CommandError("the command must be a JSON object")
    registry = state.registry
    kind = request.get("type")
    if kind == "all_off":
        lights = [d for d in registry.devices.values() if d.kind == "light"]
        return [m for d in lights for m in _switch(state, d, False)]
    if kind == "action":
        name, wanted = request.get("action"), request.get("room")
        if not isinstance(name, str) or not isinstance(wanted, str):
            raise CommandError("action and room must be strings")
        if name not in actions:
            raise CommandError("unknown action", 404)
        if not any(r.id == wanted for r in registry.rooms):
            raise CommandError("unknown room", 404)
        return [(action_topic(name), json.dumps({"room": wanted}))]
    if kind == "room":
        wanted = request.get("room")
        room = next((r for r in registry.rooms if r.id == wanted), None)
        if room is None:
            raise CommandError("unknown room", 404)
        devices = [registry.devices[k] for k in room.devices]
    elif kind == "device":
        key = request.get("device")
        found = registry.devices.get(key) if isinstance(key, str) else None
        if found is None:
            raise CommandError("unknown device", 404)
        devices = [found]
    else:
        raise CommandError("type must be room, device, all_off or action")
    outlet = request.get("outlet")
    if outlet is not None:
        values = {"brightness", "temp", "color"} & set(request)
        if kind != "device" or not isinstance(outlet, str) or values:
            raise CommandError("outlet is a string that goes with a device and on")
        return _switch(state, devices[0], _on(request), outlet)
    if "color" in request:
        if {"brightness", "on", "temp"} & set(request):
            raise CommandError("color does not go with on, brightness or temp")
        hue, saturation = _color_value(request["color"])
        messages = [m for d in devices for m in _color(state, d, hue, saturation)]
    elif "temp" in request:
        if {"brightness", "on"} & set(request):
            raise CommandError("temp does not go with on or brightness")
        temp = _temp_value(request["temp"])
        messages = [m for d in devices for m in _temp(state, d, temp)]
    elif "brightness" in request:
        percent = _percent(request["brightness"])
        messages = [m for d in devices for m in _brightness(state, d, percent)]
    else:
        on = _on(request)
        messages = [m for d in devices for m in _switch(state, d, on)]
    if not messages:
        raise CommandError("the target cannot take this command", 409)
    return messages
