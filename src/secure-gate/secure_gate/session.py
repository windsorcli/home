"""The broker session: connect, reconnect with backoff, and run the service on each message."""

import asyncio
import contextlib
import logging
import secrets
import ssl
from collections.abc import Callable
from pathlib import Path
from typing import Final

import aiomqtt
from paho.mqtt.subscribeoptions import SubscribeOptions

from secure_gate import health
from secure_gate.config import MqttSettings
from secure_gate.gate import DuplicateDeviceError
from secure_gate.service import STATUS_TOPIC, Out, Service

log = logging.getLogger(__name__)

QOS: Final = 1
NODES_INTERVAL: Final = 300.0
MAX_PASSWORD_BYTES: Final = 1024


class CredentialError(Exception):
    """The password file or the CA file cannot be used."""


def read_password(path: Path) -> str:
    """Read the MQTT password from its file, without the final line break."""
    try:
        with path.open("rb") as f:
            data = f.read(MAX_PASSWORD_BYTES + 1)
        text = data.decode("utf-8").rstrip("\r\n")
    except (OSError, UnicodeDecodeError) as err:
        raise CredentialError(f"cannot read the password file: {type(err).__name__}") from None
    if not text or len(data) > MAX_PASSWORD_BYTES:
        raise CredentialError("the password file is empty or too large")
    return text


class Backoff:
    """Exponential backoff with jitter, between `minimum` and `maximum` seconds."""

    def __init__(self, minimum: float = 1.0, maximum: float = 60.0) -> None:
        """Start at the first attempt."""
        self._minimum = minimum
        self._maximum = maximum
        self._attempt = 0
        self._random = secrets.SystemRandom()

    def reset(self) -> None:
        """Go back to the first attempt after a successful connect."""
        self._attempt = 0

    def next(self) -> float:
        """Return the delay before the next attempt, and count the attempt."""
        ceiling = min(self._maximum, self._minimum * 2 ** min(self._attempt, 16))
        self._attempt += 1
        return self._random.uniform(self._minimum, ceiling)


def _client_args(settings: MqttSettings) -> dict[str, object]:
    args: dict[str, object] = {
        "hostname": settings.host,
        "port": settings.port,
        "identifier": settings.client_id,
        "username": settings.user,
        "password": read_password(settings.password_file),
        "protocol": aiomqtt.ProtocolVersion.V5,
        "keepalive": settings.keepalive,
        "clean_start": True,
        "will": aiomqtt.Will(STATUS_TOPIC, b"offline", qos=QOS, retain=True),
    }
    if settings.tls:
        try:
            context = ssl.create_default_context(
                cafile=str(settings.ca_file) if settings.ca_file else None
            )
        except (OSError, ssl.SSLError) as err:
            raise CredentialError(f"cannot load the CA file: {type(err).__name__}") from None
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        args["tls_context"] = context
    return args


class Session:
    """Runs a `Service` against the broker until `stop()`."""

    def __init__(
        self,
        settings: MqttSettings,
        service: Service,
        heartbeat: Path,
        *,
        backoff: Backoff | None = None,
        client_factory: Callable[..., aiomqtt.Client] = aiomqtt.Client,
    ) -> None:
        """Make a session. `run()` connects it."""
        self._settings = settings
        self._service = service
        self._heartbeat = heartbeat
        self._backoff = backoff or Backoff()
        self._client_factory = client_factory
        self._connected = False
        self._stopping = asyncio.Event()

    def stop(self) -> None:
        """Make `run()` publish `offline` and return."""
        self._stopping.set()

    async def run(self) -> None:
        """Connect and serve, and connect again with backoff, until `stop()`.

        A duplicate device name is not retried: the error ends the run.
        """
        beat = asyncio.create_task(self._beat())
        try:
            while not self._stopping.is_set():
                try:
                    await self._session()
                except DuplicateDeviceError as err:
                    log.error(
                        "two secure devices have the same name",
                        extra={"event": "duplicate_device", "device": str(err)},
                    )
                    raise
                except (aiomqtt.MqttError, CredentialError, OSError) as err:
                    log.warning(
                        "MQTT session failed",
                        extra={"event": "mqtt_disconnect", "error": type(err).__name__},
                    )
                if self._stopping.is_set():
                    return
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(self._backoff.next()):
                        await self._stopping.wait()
        finally:
            beat.cancel()
            health.remove(self._heartbeat)

    async def _beat(self) -> None:
        while True:
            health.write(self._heartbeat, mqtt_connected=self._connected)
            await asyncio.sleep(health.INTERVAL)

    async def _publish(self, client: aiomqtt.Client, outs: list[Out]) -> None:
        for out in outs:
            await client.publish(out.topic, out.payload, qos=QOS, retain=out.retain)

    async def _session(self) -> None:
        args = await asyncio.to_thread(_client_args, self._settings)
        if not self._settings.tls:
            log.warning(
                "TLS is off: the MQTT password and all messages go in plaintext",
                extra={"event": "mqtt_plaintext"},
            )
        async with self._client_factory(**args) as client:
            for topic in self._service.filters():
                if topic.endswith("/set") and topic.startswith("secure-gate/"):
                    options = SubscribeOptions(
                        qos=QOS, retainHandling=SubscribeOptions.RETAIN_DO_NOT_SEND
                    )
                    await client.subscribe(topic, options=options)
                else:
                    await client.subscribe(topic, qos=QOS)
            await self._publish(client, self._service.on_connect())
            self._connected = True
            self._backoff.reset()
            log.info("MQTT connected", extra={"event": "mqtt_connect"})
            try:
                stopped = await self._serve(client)
            finally:
                self._connected = False
            if stopped:
                await self._publish(client, [Out(STATUS_TOPIC, b"offline", True)])

    async def _serve(self, client: aiomqtt.Client) -> bool:
        """Handle messages until the session fails or `stop()`. Return True on `stop()`."""
        reader: asyncio.Task[None] = asyncio.create_task(self._read(client))
        nodes: asyncio.Task[None] = asyncio.create_task(self._refresh(client))
        stop: asyncio.Task[object] = asyncio.create_task(self._wait_stop())
        try:
            done, _ = await asyncio.wait({reader, nodes, stop}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (reader, nodes, stop):
                task.cancel()
            await asyncio.gather(reader, nodes, stop, return_exceptions=True)
        for task in done & {reader, nodes}:
            task.result()
        return stop in done

    async def _wait_stop(self) -> object:
        return await self._stopping.wait()

    async def _read(self, client: aiomqtt.Client) -> None:
        async for message in client.messages:
            payload = bytes(message.payload or b"")
            outs = self._service.handle(message.topic.value, payload, message.retain)
            await self._publish(client, outs)

    async def _refresh(self, client: aiomqtt.Client) -> None:
        while True:
            await asyncio.sleep(NODES_INTERVAL)
            await self._publish(client, self._service.refresh())
