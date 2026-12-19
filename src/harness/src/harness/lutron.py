"""The Lutron simulator: the LEAP server on one port, and the control API."""

import asyncio
import hashlib
import logging
import signal
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from harness import control
from harness.fixture import CONTROL_PORT, LUTRON_PORT, PICO_ID, lutron_devices
from harness.leap_server import FakeLeapServer, ServerPki

log = logging.getLogger("harness.lutron")


def fingerprint(hub_cert_file: Path) -> str:
    """Return the SHA-256 of the DER form of the hub certificate, as `hub_fingerprint` wants."""
    cert = x509.load_pem_x509_certificate(hub_cert_file.read_bytes())
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def api(server: FakeLeapServer, loop: asyncio.AbstractEventLoop) -> control.Handler:
    """Return the control API of the hub.

    `GET /state`, `POST /zones/<n>/level` with `{"level": 0..100}`, `POST /buttons/<n>/press`,
    `POST /drop`, and `POST /reply` with `{"reply": "201 Created" | "drop" | "hang"}`.
    """
    button_ids = {number: button_id for button_id, number in server.buttons.items()}

    def on_loop(call: Any, *args: Any) -> None:
        async def wrapper() -> None:
            call(*args)

        asyncio.run_coroutine_threadsafe(wrapper(), loop).result(5)

    def handle(method: str, path: str, body: dict[str, Any]) -> tuple[int, Any]:
        parts = path.strip("/").split("/")
        if parts == ["state"] and method == "GET":
            return 200, {
                "levels": {str(z): v for z, v in server.levels.items()},
                "commands": [{"zone": z, "body": b} for z, b in server.commands],
                "connections": len(server.connections),
            }
        if method != "POST":
            raise KeyError(path)
        if parts == ["drop"]:
            on_loop(server.drop)
        elif parts == ["reply"]:
            server.command_reply = str(body["reply"])
        elif len(parts) == 3 and parts[0] == "zones" and parts[2] == "level":
            level = int(body["level"])
            if not 0 <= level <= 100:
                raise ValueError("level must be 0 to 100")
            on_loop(server.push_zone, int(parts[1]), level)
        elif len(parts) == 3 and parts[0] == "buttons" and parts[2] == "press":
            button_id = button_ids[int(parts[1])]
            on_loop(server.push_button, button_id, "Press")
            on_loop(server.push_button, button_id, "Release")
        else:
            raise KeyError(path)
        return 200, {"ok": True, "pico": PICO_ID}

    return handle


async def _serve(host: str, port: int, control_port: int, pki: ServerPki) -> None:
    server = FakeLeapServer(pki, lutron_devices(), host=host, port=port)
    await server.start()
    control.serve(api(server, asyncio.get_running_loop()), host, control_port)
    log.info("serving LEAP on port %d, control API on port %d", server.port, control_port)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    await server.close()


def run(
    host: str, pki: ServerPki, port: int = LUTRON_PORT, control_port: int = CONTROL_PORT
) -> None:
    """Serve the hub until a signal arrives."""
    asyncio.run(_serve(host, port, control_port, pki))
