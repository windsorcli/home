# Secure gate

The secure gate is the only MQTT client that can write the `secure` zone of the Zigbee2MQTT and Z-Wave bridges. It runs in the namespace `secure-gate` as one Deployment. It deploys when `home.zigbee2mqtt.enabled` or `home.zwave.enabled` is `true`, and it needs `mqtt.enabled`. It has no `enabled` key.

A secure device is a lock or a garage door. A Zigbee device is secure when its friendly name is `secure/<name>` and it exposes a lock. A Z-Wave device is secure when its node location is `secure` and it has Door Lock (98) or Barrier Operator (102). The device name is the part after `secure/`, the Z-Wave node name, or the node ID when the node has no name. Two secure devices MUST NOT have the same name; the gate refuses to start when they do.

## Commands

A client publishes one command to `secure-gate/<client>/<device>/set`. The broker grants each client its own topic only, so the client name in the topic is the identity that the gate checks.

| Client | Command topic |
| --- | --- |
| Home Assistant | `secure-gate/home-assistant/<device>/set` |
| Panel | `secure-gate/panel/<device>/set` |
| An automation | `secure-gate/automations/<automation>/<device>/set` |

A lock accepts `LOCK` and `UNLOCK`. A garage door accepts `CLOSE` and `OPEN`. The gate always honors `LOCK` and `CLOSE`. It honors `UNLOCK` and `OPEN` only for a client that the context names for that device. The gate refuses an unknown payload, an unknown device, and an ungranted `UNLOCK` or `OPEN`. It does not retry a refused command.

The gate publishes the result of each command to `secure-gate/<client>/<device>/result` and writes one log line for it. It publishes the state of each device, retained, to `secure-gate/<device>/state`, and the battery level to `secure-gate/<device>/battery`. Its status is on `secure-gate/status`.

## Unlock grants

`home.secure_gate.unlock` maps a device name to the clients that can unlock or open it. The default is empty, so no client can unlock or open. There is no wildcard.

```yaml
home:
  secure_gate:
    unlock:
      front-door:
        - panel
      garage:
        - home-assistant
        - automations/arrive-home
```

A client is `home-assistant`, `panel`, or `automations/<automation>`. The schema rejects any other value.

## Broker grants

Each bridge lists the gate in `exports.borrowers`, with the filters that write its `secure` zone. The gate holds no other write on a bridge.

| Bridge | The gate publishes |
| --- | --- |
| Zigbee2MQTT | `zigbee2mqtt/secure/+/set`, `zigbee2mqtt/secure/+/get` |
| Z-Wave | `zwave/secure/+/98/+/targetMode/set`, `zwave/secure/+/102/+/targetState/set`, and the `getNodes` request that lists the nodes |

`task test:secure-gate-grants` renders the home layer and fails when a client other than the gate has a filter that matches a secure write, or when a client of the gate can publish to the topic of another client.

When `mqtt.shared_roots` has `homeassistant`, the gate also publishes Home Assistant discovery for each secure device.

## Port 3000

A client on the cluster network that can reach Z-Wave JS UI on port 3000 can use its web UI and its API, and both can write any node. The broker grants do not cover this path. Z-Wave JS UI is behind the internal gateway, so keep access to the gateway and to port 3000 limited to people who may unlock the doors.

## Not covered here

Home Assistant, the panel, and the automation runner are borrowers of the gate. The grants that let them publish to their own command topic, and their use of the gate, are separate changes.
