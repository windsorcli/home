"""The checks of `harness check`: bridges, simulators, and the runner, seen through MQTT."""

import asyncio
import json
import logging
import time
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import aiomqtt

from harness.fixture import (
    DIMMER_ID,
    PICO_BUTTON,
    ROUTINE_LIGHT,
    SWITCH_ID,
    TUYA_DEVICES,
    TuyaFixture,
)

log = logging.getLogger("harness.check")

TIMEOUT = 30.0


class Broker(Protocol):
    """The MQTT side of a check."""

    async def publish(self, topic: str, payload: str) -> None:
        """Publish a message with retain off."""

    async def retained(self, topic_filter: str, settle: float = 2.0) -> dict[str, str]:
        """Return the retained messages that match the filter."""

    async def wait(self, topic: str, expected: str, timeout: float = TIMEOUT) -> bool:
        """Wait until the topic has the payload, from a retained or a new message."""


class Api(Protocol):
    """The control API of a simulator."""

    async def get(self, path: str) -> Any:
        """Read a JSON value."""

    async def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        """Send a JSON body and read the JSON answer."""


@dataclass(frozen=True)
class Settings:
    """Where the bridges publish and which simulators to ask."""

    tuya_base: str = "tuya2mqtt"
    lutron_base: str = "lutron2mqtt"
    discovery: str = "homeassistant"


@dataclass(frozen=True)
class Result:
    """The outcome of one check."""

    name: str
    error: str | None = None


class MqttBroker:
    """`Broker` on aiomqtt. Each call opens its own connection."""

    def __init__(self, host: str, port: int, user: str | None, password: str | None) -> None:
        """Keep the connection settings."""
        self._host, self._port, self._user, self._password = host, port, user, password

    def _client(self) -> aiomqtt.Client:
        return aiomqtt.Client(
            hostname=self._host, port=self._port, username=self._user, password=self._password
        )

    async def publish(self, topic: str, payload: str) -> None:
        """Publish a message with retain off."""
        async with self._client() as client:
            await client.publish(topic, payload)

    async def retained(self, topic_filter: str, settle: float = 2.0) -> dict[str, str]:
        """Return the messages that the broker sends within `settle` seconds of the subscription."""
        found: dict[str, str] = {}
        async with self._client() as client:
            await client.subscribe(topic_filter)

            async def read() -> None:
                async for message in client.messages:
                    found[str(message.topic)] = bytes(message.payload or b"").decode()

            try:
                await asyncio.wait_for(read(), settle)
            except TimeoutError:
                pass
        return found

    async def wait(self, topic: str, expected: str, timeout: float = TIMEOUT) -> bool:
        """Wait until the topic has the payload."""

        async def read() -> bool:
            async with self._client() as client:
                await client.subscribe(topic)
                async for message in client.messages:
                    if bytes(message.payload or b"").decode() == expected:
                        return True
            return False

        try:
            return await asyncio.wait_for(read(), timeout)
        except TimeoutError:
            return False


class HttpApi:
    """`Api` over HTTP with the standard library."""

    def __init__(self, base_url: str) -> None:
        """Keep the base URL, such as `http://tuya-sim:8080`."""
        self._base = base_url.rstrip("/")

    def _call(self, method: str, path: str, body: dict[str, Any] | None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310
            self._base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            return json.load(response)

    async def get(self, path: str) -> Any:
        """Read a JSON value."""
        return await asyncio.to_thread(self._call, "GET", path, None)

    async def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        """Send a JSON body and read the JSON answer."""
        return await asyncio.to_thread(self._call, "POST", path, body or {})


async def _until(condition: Callable[[], Awaitable[bool]], timeout: float = TIMEOUT) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if await condition():
            return True
        await asyncio.sleep(0.25)
    return False


def _require(condition: object, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _on(value: bool) -> str:
    return "ON" if value else "OFF"


class Checks:
    """The fixed set of checks. Each method raises `AssertionError` with a message on a failure."""

    def __init__(self, broker: Broker, tuya: Api, lutron: Api, settings: Settings) -> None:
        """Make the checks over a broker and the two control APIs."""
        self.broker, self.tuya, self.lutron, self.s = broker, tuya, lutron, settings

    async def _discovery(self, base: str, device_id: str) -> dict[str, dict[str, Any]]:
        messages = await self.broker.retained(f"{self.s.discovery}/+/{base}/+/config")
        prefix = f"/{device_id}_"
        return {
            t: json.loads(p) for t, p in messages.items() if p and prefix in t.rsplit(base, 1)[1]
        }

    async def _command_topic(self, fixture: TuyaFixture) -> tuple[str, str]:
        """Return the `set` topic and the state topic of the power switch of a device."""
        for config in (await self._discovery(self.s.tuya_base, fixture.device_id)).values():
            if "command_topic" in config and "state_topic" in config:
                return config["command_topic"], config["state_topic"]
        raise AssertionError(f"{fixture.name}: no discovery config with a command topic")

    async def devices_have_state(self) -> None:
        """Each device is available and has retained state."""
        base = self.s.tuya_base
        for fixture in TUYA_DEVICES:
            topic = f"{base}/{fixture.device_id}/availability"
            _require(await self.broker.wait(topic, "online"), f"{fixture.name}: not online")
            states = await self.broker.retained(f"{base}/{fixture.device_id}/+/state")
            _require(states, f"{fixture.name}: no retained state")
        lutron = self.s.lutron_base
        _require(await self.broker.wait(f"{lutron}/hub/availability", "online"), "hub not online")
        for device_id in (DIMMER_ID, SWITCH_ID):
            topic = f"{lutron}/{device_id}/power/state"
            _require(await self.broker.retained(topic), f"lutron {device_id}: no retained state")

    async def command_changes_simulator(self) -> None:
        """A `set` message changes the state in the simulator."""
        for fixture in TUYA_DEVICES:
            command, _ = await self._command_topic(fixture)
            for want in (True, False):
                await self.broker.publish(command, _on(want))

                async def done(want: bool = want, fixture: TuyaFixture = fixture) -> bool:
                    device = await self.tuya.get(f"/devices/{fixture.device_id}")
                    return bool(device["dps"][fixture.switch_dp]) is want

                _require(
                    await _until(done), f"{fixture.name}: {_on(want)} did not reach the device"
                )
        for want, level in ((True, 100), (False, 0)):
            await self.broker.publish(f"{self.s.lutron_base}/{DIMMER_ID}/power/set", _on(want))

            async def zone(level: int = level) -> bool:
                state = await self.lutron.get("/state")
                return int(state["levels"]["1"]) == level

            _require(await _until(zone), f"lutron dimmer: {_on(want)} did not reach the hub")

    async def simulator_changes_state(self) -> None:
        """A status push in a simulator changes the state on MQTT."""
        for fixture in TUYA_DEVICES:
            _, state = await self._command_topic(fixture)
            await self.tuya.post(
                f"/devices/{fixture.device_id}/dps", {"dps": {fixture.switch_dp: True}}
            )
            _require(await self.broker.wait(state, "ON"), f"{fixture.name}: push not on MQTT")
            await self.tuya.post(
                f"/devices/{fixture.device_id}/dps", {"dps": {fixture.switch_dp: False}}
            )
            _require(await self.broker.wait(state, "OFF"), f"{fixture.name}: push not on MQTT")
        await self.lutron.post("/zones/1/level", {"level": 70})
        topic = f"{self.s.lutron_base}/{DIMMER_ID}/brightness/state"
        _require(await self.broker.wait(topic, "70"), "lutron dimmer: zone event not on MQTT")
        await self.lutron.post("/zones/1/level", {"level": 0})

    async def discovery_configs(self) -> None:
        """Each bridge publishes a discovery config for each device."""
        for fixture in TUYA_DEVICES:
            found = await self._discovery(self.s.tuya_base, fixture.device_id)
            _require(found, f"{fixture.name}: no discovery config")
        for device_id in (DIMMER_ID, SWITCH_ID):
            found = await self._discovery(self.s.lutron_base, device_id)
            _require(found, f"lutron {device_id}: no discovery config")

    async def pico_starts_routine(self) -> None:
        """A Pico press starts the fixture routine, which switches on a Tuya light."""
        light = next(d for d in TUYA_DEVICES if d.device_id == ROUTINE_LIGHT)
        await self.tuya.post(f"/devices/{light.device_id}/dps", {"dps": {light.switch_dp: False}})
        await self.lutron.post(f"/buttons/{PICO_BUTTON}/press")

        async def lit() -> bool:
            device = await self.tuya.get(f"/devices/{light.device_id}")
            return bool(device["dps"][light.switch_dp])

        _require(await _until(lit), "the routine did not switch on the light")

    async def drop_marks_offline(self) -> None:
        """After a dropped connection, the bridge marks the device offline and connects again."""
        fixture = TUYA_DEVICES[0]
        topic = f"{self.s.tuya_base}/{fixture.device_id}/availability"
        await self.tuya.post(f"/devices/{fixture.device_id}/drop")
        _require(await self.broker.wait(topic, "offline"), f"{fixture.name}: not marked offline")
        _require(await self.broker.wait(topic, "online"), f"{fixture.name}: did not reconnect")
        hub = f"{self.s.lutron_base}/hub/availability"
        await self.lutron.post("/drop")
        _require(await self.broker.wait(hub, "offline"), "hub not marked offline")
        _require(await self.broker.wait(hub, "online"), "hub did not reconnect")

    def all(self) -> list[tuple[str, Callable[[], Awaitable[None]]]]:
        """Return the checks in run order."""
        return [
            ("devices have state", self.devices_have_state),
            ("discovery configs", self.discovery_configs),
            ("command changes the simulator", self.command_changes_simulator),
            ("simulator changes the state", self.simulator_changes_state),
            ("Pico press starts the routine", self.pico_starts_routine),
            ("drop marks offline and reconnects", self.drop_marks_offline),
        ]


async def run_checks(checks: Checks) -> list[Result]:
    """Run each check and return the results. A failure does not stop the others."""
    results = []
    for name, check in checks.all():
        try:
            await check()
            results.append(Result(name))
            log.info("PASS %s", name)
        except (AssertionError, OSError, KeyError, ValueError) as error:
            results.append(Result(name, str(error) or type(error).__name__))
            log.error("FAIL %s: %s", name, error)
    return results
