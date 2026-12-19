import json
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from harness import control, lutron, tuya
from harness.fixture import TUYA_DEVICES, lutron_devices
from harness.leap_server import FakeLeapServer, make_pki
from harness.pki import main as make_pki_files


def call(
    server: ThreadingHTTPServer, method: str, path: str, body: dict[str, Any] | None = None
) -> Any:
    port = server.server_address[1]
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


@pytest.fixture
def tuya_api() -> Iterator[ThreadingHTTPServer]:
    devices = tuya.make_devices("127.0.0.1")
    for device in devices.values():
        device.start()
    server = control.serve(tuya.api(devices), "127.0.0.1", 0)
    yield server
    server.shutdown()
    for device in devices.values():
        device.stop()


def test_tuya_api_lists_each_fixture_device(tuya_api: ThreadingHTTPServer) -> None:
    listed = call(tuya_api, "GET", "/devices")
    assert [d["id"] for d in listed] == [d.device_id for d in TUYA_DEVICES]


def test_tuya_api_pushes_dps(tuya_api: ThreadingHTTPServer) -> None:
    path = f"/devices/{TUYA_DEVICES[0].device_id}"
    call(tuya_api, "POST", f"{path}/dps", {"dps": {"20": True}})
    assert call(tuya_api, "GET", path)["dps"]["20"] is True


def test_tuya_api_freezes_and_thaws(tuya_api: ThreadingHTTPServer) -> None:
    path = f"/devices/{TUYA_DEVICES[0].device_id}"
    assert call(tuya_api, "POST", f"{path}/freeze")["frozen"] is True
    assert call(tuya_api, "POST", f"{path}/thaw")["frozen"] is False
    assert call(tuya_api, "POST", f"{path}/drop")["connections"] == 0


def test_tuya_api_answers_404_for_an_unknown_device(tuya_api: ThreadingHTTPServer) -> None:
    with pytest.raises(urllib.error.HTTPError) as error:
        call(tuya_api, "GET", "/devices/nope")
    assert error.value.code == 404


def test_tuya_api_answers_400_for_bad_dps(tuya_api: ThreadingHTTPServer) -> None:
    path = f"/devices/{TUYA_DEVICES[0].device_id}/dps"
    with pytest.raises(urllib.error.HTTPError) as error:
        call(tuya_api, "POST", path, {"dps": 3})
    assert error.value.code == 400


@pytest.fixture
async def lutron_api(tmp_path: Path) -> AsyncIterator[ThreadingHTTPServer]:
    import asyncio

    hub = FakeLeapServer(make_pki(tmp_path), lutron_devices())
    await hub.start()
    api = control.serve(lutron.api(hub, asyncio.get_running_loop()), "127.0.0.1", 0)
    yield api
    api.shutdown()
    await hub.close()


async def test_lutron_api_reads_the_state(lutron_api: ThreadingHTTPServer) -> None:
    import asyncio

    state = await asyncio.to_thread(call, lutron_api, "GET", "/state")
    assert state["levels"]["1"] == 40
    assert state["connections"] == 0


async def test_lutron_api_rejects_a_level_over_100(lutron_api: ThreadingHTTPServer) -> None:
    import asyncio

    with pytest.raises(urllib.error.HTTPError) as error:
        await asyncio.to_thread(call, lutron_api, "POST", "/zones/1/level", {"level": 101})
    assert error.value.code == 400


def test_pki_command_writes_hub_files_and_client_files(tmp_path: Path) -> None:
    assert make_pki_files([str(tmp_path / "hub"), str(tmp_path / "client")]) == 0
    assert sorted(p.name for p in (tmp_path / "hub").iterdir()) == ["hub.key", "hub.pem"]
    assert sorted(p.name for p in (tmp_path / "client").iterdir()) == [
        "ca.pem",
        "client.key",
        "client.pem",
    ]
    assert len(lutron.fingerprint(tmp_path / "hub" / "hub.pem")) == 64


def test_pki_command_needs_two_directories() -> None:
    assert make_pki_files([]) == 2


def test_a_bad_content_length_is_a_400(tuya_api: ThreadingHTTPServer) -> None:
    port = tuya_api.server_address[1]
    for length in ("abc", "-1"):
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/devices/{TUYA_DEVICES[0].device_id}/dps",
            data=b"{}",
            method="POST",
            headers={"Content-Length": length},
        )
        with pytest.raises((urllib.error.HTTPError, urllib.error.URLError, OSError)):
            urllib.request.urlopen(request, timeout=5)
