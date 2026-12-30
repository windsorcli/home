"""The broker connection."""

import logging
import socket
from pathlib import Path

import paho.mqtt.client as mqtt

from panel.config import Mqtt
from panel.state import State
from panel.zwave import GATEWAY
from panel.zwave import SUBSCRIBE as ZWAVE_SUBSCRIBE

logger = logging.getLogger("panel")

# State only. The panel reads no other topic of a bridge.
SUBSCRIBE = (
    "tuya2mqtt/+/+/state",
    "zigbee2mqtt/home/+",
    "zigbee2mqtt/bridge/devices",
    *ZWAVE_SUBSCRIBE,
)


class Link:
    """Connects to the broker, feeds messages to the state, and publishes commands."""

    def __init__(self, config: Mqtt, state: State) -> None:
        self._state = state
        secret = Path(config.dir)

        def read(key: str, fallback: str) -> str:
            path = secret / key
            return path.read_text().strip() if path.is_file() else fallback

        host = read("host", config.host)
        port = int(read("port", str(config.port or 1883)))
        user = read("username", config.user)
        password = read("password", "")
        self._address = (host, port)
        # A replica has its own client ID, so the broker keeps every connection.
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=f"{config.client_id}-{socket.gethostname()}"
        )
        if user:
            self._client.username_pw_set(user, password)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)

    def start(self) -> None:
        self._client.connect_async(*self._address, keepalive=30)
        self._client.loop_start()

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def publish(self, topic: str, payload: str) -> None:
        self._client.publish(topic, payload, qos=1, retain=False)

    def request_nodes(self) -> None:
        """Ask the Z-Wave gateway for its nodes. It answers on the subscribed API topic."""
        self.publish(f"{GATEWAY}/set", '{"args": []}')

    def _on_connect(self, client, _userdata, _flags, reason, _properties) -> None:  # type: ignore[no-untyped-def]
        if reason.is_failure:
            logger.error("broker refused the connection: %s", reason)
            return
        client.subscribe([(topic, 1) for topic in SUBSCRIBE])
        if self._state.has_zwave:
            self.request_nodes()
        self._state.set_connected(True)
        logger.info("connected to the broker")

    def _on_disconnect(self, _client, _userdata, _flags, reason, _properties) -> None:  # type: ignore[no-untyped-def]
        self._state.set_connected(False)
        logger.warning("disconnected from the broker: %s", reason)

    def _on_message(self, _client, _userdata, message) -> None:  # type: ignore[no-untyped-def]
        self._state.on_message(message.topic, bytes(message.payload))
