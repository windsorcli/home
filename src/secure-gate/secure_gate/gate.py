"""The decision of the gate: refuse a command, or turn it into a bridge command."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final

from secure_gate.devices import NEEDS_GRANT, Device

BASE: Final = "secure-gate"
MAX_PAYLOAD: Final = 32

_ROUTINE_RE: Final = re.compile(r"[A-Za-z0-9_-]{1,64}")

OK: Final = "ok"
UNKNOWN_PAYLOAD: Final = "refused: unknown payload"
UNKNOWN_DEVICE: Final = "refused: unknown device"
WRONG_PAYLOAD: Final = "refused: the device does not accept this payload"
NOT_GRANTED: Final = "refused: the client has no unlock grant for this device"


class DuplicateDeviceError(Exception):
    """Two secure devices have the same name."""


@dataclass(frozen=True)
class Command:
    """A command topic that names its client and device."""

    client: str
    device: str

    @property
    def result_topic(self) -> str:
        """The topic that carries the result of the command."""
        return f"{BASE}/{self.client}/{self.device}/result"


@dataclass(frozen=True)
class Decision:
    """The result of a command and, when the gate sends it, the bridge message."""

    result: str
    topic: str | None = None
    payload: bytes | None = None


def parse_topic(topic: str) -> Command | None:
    """Return the client and device of a command topic, or None for any other topic."""
    parts = topic.split("/")
    if parts[0] != BASE or parts[-1] != "set" or "" in parts:
        return None
    if len(parts) == 4 and parts[1] in ("home-assistant", "panel"):
        return Command(parts[1], parts[2])
    if len(parts) == 5 and parts[1] == "automations" and _ROUTINE_RE.fullmatch(parts[2]):
        return Command(f"automations/{parts[2]}", parts[3])
    return None


@dataclass
class Registry:
    """The secure devices of each bridge, by device name."""

    _by_bridge: dict[str, dict[str, Device]] = field(default_factory=dict)

    def replace(self, bridge: str, devices: Iterable[Device]) -> None:
        """Set the devices of `bridge`. Raise when a name is in use twice."""
        fresh: dict[str, Device] = {}
        for device in devices:
            if device.name in fresh:
                raise DuplicateDeviceError(device.name)
            fresh[device.name] = device
        for other, known in self._by_bridge.items():
            if other != bridge and fresh.keys() & known.keys():
                raise DuplicateDeviceError(sorted(fresh.keys() & known.keys())[0])
        self._by_bridge[bridge] = fresh

    def devices(self) -> dict[str, Device]:
        """Return each device by name."""
        return {name: d for known in self._by_bridge.values() for name, d in known.items()}


def decide(
    registry: Registry,
    unlock: Mapping[str, frozenset[str]],
    command: Command,
    payload: bytes,
) -> Decision:
    """Check a command and return the bridge message to send, or the reason to refuse."""
    device = registry.devices().get(command.device)
    if device is None:
        return Decision(UNKNOWN_DEVICE)
    text = payload.decode("utf-8", "replace") if len(payload) <= MAX_PAYLOAD else ""
    if text not in NEEDS_GRANT | {"LOCK", "CLOSE"}:
        return Decision(UNKNOWN_PAYLOAD)
    if text not in device.payloads:
        return Decision(WRONG_PAYLOAD)
    if text in NEEDS_GRANT and command.client not in unlock.get(device.name, frozenset()):
        return Decision(NOT_GRANTED)
    topic, body = device.command(text)
    return Decision(OK, topic, body)
