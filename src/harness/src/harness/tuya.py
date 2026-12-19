"""The Tuya simulator: one listener for each fixture device, and the control API."""

import logging
import signal
import threading
from typing import Any

from harness import control
from harness.fixture import CONTROL_PORT, TUYA_DEVICES, TuyaFixture
from harness.tuya_protocol import FakeTuyaDevice

log = logging.getLogger("harness.tuya")


def make_devices(host: str) -> dict[str, FakeTuyaDevice]:
    """Make a fake for each fixture device. Each listens on its own port."""
    return {
        d.device_id: FakeTuyaDevice(d.device_id, d.key, d.version, d.dps, host=host, port=d.port)
        for d in TUYA_DEVICES
    }


def _view(fixture: TuyaFixture, device: FakeTuyaDevice) -> dict[str, Any]:
    return {
        "id": fixture.device_id,
        "version": fixture.version,
        "dps": dict(device.dps),
        "connections": device.connections,
        "controls": list(device.controls),
        "online": device.online,
        "frozen": device.silent,
    }


def api(devices: dict[str, FakeTuyaDevice]) -> control.Handler:
    """Return the control API of the devices.

    `GET /devices`, `GET /devices/<id>`, `POST /devices/<id>/dps` with `{"dps": {...}}`,
    and `POST /devices/<id>/drop`, `/freeze`, and `/thaw`.
    """
    fixtures = {d.device_id: d for d in TUYA_DEVICES}

    def handle(method: str, path: str, body: dict[str, Any]) -> tuple[int, Any]:
        parts = path.strip("/").split("/")
        if parts == ["devices"] and method == "GET":
            return 200, [_view(fixtures[i], d) for i, d in devices.items()]
        if parts[0] != "devices" or len(parts) not in (2, 3):
            raise KeyError(path)
        device = devices[parts[1]]
        if len(parts) == 2 and method == "GET":
            return 200, _view(fixtures[parts[1]], device)
        if len(parts) == 3 and method == "POST":
            action = parts[2]
            if action == "dps":
                dps = body["dps"]
                if not isinstance(dps, dict):
                    raise ValueError("dps must be an object")
                device.push({str(k): v for k, v in dps.items()})
            elif action == "drop":
                device.drop()
            elif action == "freeze":
                device.freeze()
            elif action == "thaw":
                device.silent = False
            else:
                raise KeyError(path)
            return 200, _view(fixtures[parts[1]], device)
        raise KeyError(path)

    return handle


def run(host: str, control_port: int = CONTROL_PORT) -> None:
    """Start the devices and the control API, and wait for a signal."""
    devices = make_devices(host)
    for device in devices.values():
        device.start()
    control.serve(api(devices), host, control_port)
    log.info("serving %d Tuya devices, control API on port %d", len(devices), control_port)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    stop.wait()
    for device in devices.values():
        device.stop()
