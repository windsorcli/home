# MQTT bridge alerts

When `telemetry.metrics.enabled` is not `false`, each enabled bridge adds Prometheus alerts. Each alert has the severity `critical` and fires after 5 minutes.

| Alert | Fires when |
| --- | --- |
| `Zigbee2mqttDown`, `Tuya2mqttDown`, `Lutron2mqttDown` | The Deployment of the bridge has no available replica, or does not exist |
| `Tuya2mqttDisconnected`, `Lutron2mqttDisconnected` | The bridge reports no connection to the MQTT broker |

Zigbee2MQTT exports no metric for its broker connection, so it has no `Disconnected` alert.
