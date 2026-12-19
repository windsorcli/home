import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from harness import check
from harness.check import Checks, Settings, run_checks
from harness.fixture import (
    DIMMER_ID,
    PICO_BUTTON,
    ROUTINE_LIGHT,
    SWITCH_ID,
    TUYA_DEVICES,
)

S = Settings()


class Sim:
    """A bridge and two simulators that work, as one `Broker` and two `Api` objects."""

    def __init__(self, *, drop_commands: bool = False) -> None:
        self.dps = {d.device_id: dict(d.dps) for d in TUYA_DEVICES}
        self.fixtures = {d.device_id: d for d in TUYA_DEVICES}
        self.levels = {"1": 40, "2": 0}
        self.history: dict[str, list[str]] = {}
        self.drop_commands = drop_commands
        for d in TUYA_DEVICES:
            self._set(f"{S.tuya_base}/{d.device_id}/availability", "online")
            self._set(f"{S.tuya_base}/{d.device_id}/switch/state", "OFF")
        self._set(f"{S.lutron_base}/hub/availability", "online")
        for device_id in (DIMMER_ID, SWITCH_ID):
            self._set(f"{S.lutron_base}/{device_id}/power/state", "OFF")

    def _set(self, topic: str, payload: str) -> None:
        self.history.setdefault(topic, []).append(payload)

    def _last(self, topic: str) -> str:
        return self.history[topic][-1]

    @staticmethod
    def _match(topic: str, topic_filter: str) -> bool:
        parts, filt = topic.split("/"), topic_filter.split("/")
        return len(parts) == len(filt) and all(
            f in ("+", p) for f, p in zip(filt, parts, strict=True)
        )

    async def retained(self, topic_filter: str, settle: float = 2.0) -> dict[str, str]:
        found = {t: h[-1] for t, h in self.history.items() if self._match(t, topic_filter)}
        for d in TUYA_DEVICES:
            node = f"{d.device_id}_switch"
            topic = f"{S.discovery}/switch/{S.tuya_base}/{node}/config"
            config = {
                "command_topic": f"{S.tuya_base}/{d.device_id}/switch/set",
                "state_topic": f"{S.tuya_base}/{d.device_id}/switch/state",
            }
            if self._match(topic, topic_filter):
                found[topic] = json.dumps(config)
        for device_id in (DIMMER_ID, SWITCH_ID):
            topic = f"{S.discovery}/switch/{S.lutron_base}/{device_id}_power/config"
            if self._match(topic, topic_filter):
                found[topic] = "{}"
        return found

    async def wait(self, topic: str, expected: str, timeout: float = 0) -> bool:
        return expected in self.history.get(topic, [])

    async def publish(self, topic: str, payload: str) -> None:
        if self.drop_commands:
            return
        for device_id, d in self.fixtures.items():
            if topic == f"{S.tuya_base}/{device_id}/switch/set":
                self.dps[device_id][d.switch_dp] = payload == "ON"
        if topic == f"{S.lutron_base}/{DIMMER_ID}/power/set":
            self.levels["1"] = 100 if payload == "ON" else 0

    async def get(self, path: str) -> Any:
        if path == "/state":
            return {"levels": self.levels}
        device_id = path.rsplit("/", 1)[1]
        return {"dps": self.dps[device_id]}

    async def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        parts, body = path.strip("/").split("/"), body or {}
        if parts == ["drop"]:
            self._bounce(f"{S.lutron_base}/hub/availability")
        elif parts[0] == "devices" and parts[2] == "dps":
            self._push(parts[1], body["dps"])
        elif parts[0] == "devices" and parts[2] == "drop":
            self._bounce(f"{S.tuya_base}/{parts[1]}/availability")
        elif parts[0] == "zones":
            self.levels[parts[1]] = body["level"]
            self._set(f"{S.lutron_base}/{DIMMER_ID}/brightness/state", str(body["level"]))
        elif parts[0] == "buttons" and int(parts[1]) == PICO_BUTTON:
            self.dps[ROUTINE_LIGHT][self.fixtures[ROUTINE_LIGHT].switch_dp] = True
        return {}

    def _bounce(self, topic: str) -> None:
        self._set(topic, "offline")
        self._set(topic, "online")

    def _push(self, device_id: str, dps: dict[str, Any]) -> None:
        self.dps[device_id].update(dps)
        switch_dp = self.fixtures[device_id].switch_dp
        if switch_dp in dps:
            self._set(f"{S.tuya_base}/{device_id}/switch/state", "ON" if dps[switch_dp] else "OFF")


async def test_every_check_passes_against_a_working_system() -> None:
    sim = Sim()
    results = await run_checks(Checks(sim, sim, sim, S))
    assert [r.error for r in results] == [None] * 6


async def test_a_bridge_that_ignores_commands_fails_the_command_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = check._until

    async def quick(condition: Callable[[], Awaitable[bool]], timeout: float = 0.2) -> bool:
        return await real(condition, timeout)

    monkeypatch.setattr(check, "_until", quick)
    sim = Sim(drop_commands=True)
    results = {r.name: r.error for r in await run_checks(Checks(sim, sim, sim, S))}
    assert results["command changes the simulator"] is not None
    assert results["devices have state"] is None
