# MQTT bridges

## Alerts

When `telemetry.metrics.enabled` is not `false`, each enabled bridge adds Prometheus alerts. Each alert has the severity `critical` and fires after 5 minutes.

| Alert | Fires when |
| --- | --- |
| `Zigbee2mqttDown`, `Tuya2mqttDown`, `Lutron2mqttDown` | The Deployment of the bridge has no available replica, or does not exist |
| `Tuya2mqttDisconnected`, `Lutron2mqttDisconnected` | The bridge reports no connection to the MQTT broker |

Zigbee2MQTT exports no metric for its broker connection, so it has no `Disconnected` alert.

## Home Assistant grants

When `home.homeassistant.enabled` is `true`, each enabled app in this table lists the namespace `home-assistant` in the `exports.borrowers` of its `MQTTUser`. The `homeassistant` user has the same filters in its own `subscribe` and `publish` lists.

| App | Home Assistant reads | Home Assistant writes |
| --- | --- | --- |
| Zigbee2MQTT | `zigbee2mqtt/#` | `zigbee2mqtt/home/+/set`, `zigbee2mqtt/home/+/get`, `zigbee2mqtt/home/+/set/+`, `zigbee2mqtt/home/+/+/set` |
| Z-Wave JS UI | `zwave/#` | `zwave/home/+/+/+/+/set`, `zwave/home/+/+/+/+/+/set`, and the `getNodes` request |
| tuya2mqtt | `tuya2mqtt/#` | `tuya2mqtt/+/+/set` |
| lutron2mqtt | `lutron2mqtt/#` | `lutron2mqtt/+/+/set` |
| Frigate | `frigate/#` | None |
| Secure gate | `secure-gate/#` | `secure-gate/home-assistant/+/set` |
| Automation runner, for each routine | `automations-<routine>/status`, `automations-<routine>/control/#` | `automations-<routine>/control/+/set` |

The automation runner lists `home-assistant` only for a routine with a `connections.mqtt` key, and only when [discovery](automations.md#home-assistant-controls) is on.

Over MQTT, Home Assistant cannot write a device in the `secure` zone, a device with no zone, or a management topic such as `zigbee2mqtt/bridge/request/`. It sends commands for locks and garage doors to the [secure gate](secure-gate.md).

Zigbee2MQTT discovery gives Home Assistant the topic `zigbee2mqtt/home/<name>/set/<property>` for thermostat setpoints and modes, fan modes and cover tilt. For a device with more than one endpoint, such as a two-gang switch, the topic has the endpoint before `set`: `zigbee2mqtt/home/<name>/<endpoint>/set`. Routines and the panel cannot write these topics. They put the property in the payload of `zigbee2mqtt/home/<name>/set`.

The broker refuses `zigbee2mqtt/home/<name>/<endpoint>/set/<property>` from Home Assistant. Discovery uses this topic for a property of one endpoint, such as a thermostat with two endpoints.

If one filter of the `homeassistant` user has no matching entry on a ready `MQTTUser`, the broker refuses the whole user, and Home Assistant loses MQTT. The user then has `Ready=False` with the reason `FilterNotExported`. For this reason, each filter comes from a component that Windsor adds only when its app is on. The e2e test `tests/e2e/app-home-assistant` signs in to the broker of the local cluster as `homeassistant`, publishes to allowed and refused topics, and checks which topics of a routine and the panel it can read.
