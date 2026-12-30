import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiomqtt
import pytest

from secure_gate import session
from secure_gate.gate import DuplicateDeviceError
from secure_gate.service import Service
from tests.conftest import ZIGBEE_DEVICES_TOPIC, make_config, zigbee_payload


class FakeClient:
    instances: list["FakeClient"] = []
    fail_connects = 0

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.published: list[tuple[str, bytes, bool]] = []
        self.subscribed: list[str] = []
        self.inbox: asyncio.Queue[Any] = asyncio.Queue()
        self.messages = self._messages()

    async def _messages(self) -> Any:
        while True:
            yield await self.inbox.get()

    async def __aenter__(self) -> "FakeClient":
        if FakeClient.fail_connects:
            FakeClient.fail_connects -= 1
            raise aiomqtt.MqttError("refused")
        FakeClient.instances.append(self)
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def publish(self, topic: str, payload: bytes, qos: int = 0, retain: bool = False) -> None:
        self.published.append((topic, payload, retain))

    async def subscribe(self, topic: str, **kwargs: Any) -> None:
        self.subscribed.append(topic)


def message(topic: str, payload: bytes, retain: bool = False) -> Any:
    return SimpleNamespace(topic=SimpleNamespace(value=topic), payload=payload, retain=retain)


@pytest.fixture
def password(tmp_path: Path) -> Path:
    path = tmp_path / "password"
    path.write_text("s3cret\n")
    FakeClient.instances.clear()
    FakeClient.fail_connects = 0
    return path


def make(password: Path, tmp_path: Path) -> session.Session:
    cfg = make_config(zigbee=True)
    settings = cfg.mqtt.__class__(host=cfg.mqtt.host, user=cfg.mqtt.user, password_file=password)
    return session.Session(
        settings,
        Service(cfg),
        tmp_path / "hb",
        backoff=session.Backoff(0.01, 0.02),
        client_factory=FakeClient,  # type: ignore[arg-type]
    )


async def wait_for(check: Any) -> None:
    async with asyncio.timeout(2):
        while not check():
            await asyncio.sleep(0.01)


async def test_session_subscribes_serves_commands_and_goes_offline(
    password: Path, tmp_path: Path
) -> None:
    sess = make(password, tmp_path)
    task = asyncio.create_task(sess.run())
    await wait_for(lambda: FakeClient.instances and FakeClient.instances[0].subscribed)
    client = FakeClient.instances[0]
    assert client.kwargs["password"] == "s3cret"  # noqa: S105
    assert client.kwargs["will"].topic == "secure-gate/status"
    assert "secure-gate/+/+/set" in client.subscribed
    assert ("secure-gate/status", b"online", True) in client.published
    client.inbox.put_nowait(message(ZIGBEE_DEVICES_TOPIC, zigbee_payload(), True))
    client.inbox.put_nowait(message("secure-gate/panel/front-door/set", b"LOCK"))
    await wait_for(
        lambda: (
            ("zigbee2mqtt/secure/front-door/set", b'{"state": "LOCK"}', False) in client.published
        )
    )
    assert ("secure-gate/panel/front-door/result", b"ok", False) in client.published
    sess.stop()
    await asyncio.wait_for(task, 2)
    assert client.published[-1] == ("secure-gate/status", b"offline", True)
    assert not (tmp_path / "hb").exists()


async def test_session_reconnects_after_a_failed_connect(password: Path, tmp_path: Path) -> None:
    FakeClient.fail_connects = 2
    sess = make(password, tmp_path)
    task = asyncio.create_task(sess.run())
    await wait_for(lambda: FakeClient.instances)
    sess.stop()
    await asyncio.wait_for(task, 2)


async def test_a_duplicate_name_ends_the_run(password: Path, tmp_path: Path) -> None:
    sess = make(password, tmp_path)
    task = asyncio.create_task(sess.run())
    await wait_for(lambda: FakeClient.instances and FakeClient.instances[0].subscribed)
    payload = (
        b'[{"friendly_name": "secure/a", "definition": {"exposes": [{"type": "lock"}]}},'
        b' {"friendly_name": "secure/a", "definition": {"exposes": [{"type": "lock"}]}}]'
    )
    FakeClient.instances[0].inbox.put_nowait(message(ZIGBEE_DEVICES_TOPIC, payload, True))
    with pytest.raises(DuplicateDeviceError):
        await asyncio.wait_for(task, 2)


def test_password_file_errors(tmp_path: Path) -> None:
    with pytest.raises(session.CredentialError):
        session.read_password(tmp_path / "none")
    empty = tmp_path / "empty"
    empty.write_text("\n")
    with pytest.raises(session.CredentialError):
        session.read_password(empty)
