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

The gate lists each of its clients in its own `exports.borrowers`. When Home Assistant is on, its `MQTTUser` borrows `secure-gate/home-assistant/+/set` to publish and `secure-gate/#` to subscribe. It can lock each secure device through the gate, and it can unlock or open only the devices that `home.secure_gate.unlock` grants to `home-assistant`.

`task test:secure-gate-grants` renders the home layer and fails when a client other than the gate has a filter that matches a secure write, or when a client of the gate can publish to the topic of another client. `task test:home-assistant-grants` fails when Home Assistant cannot write its own command topic or read the state of the gate.

When `mqtt.shared_roots` has `homeassistant`, the gate also publishes Home Assistant discovery for each secure device.

## Port 3000

Z-Wave JS UI has a WebSocket server on port 3000 for the `zwave_js` integration of Home Assistant. The server has no login, and it can write each value of each node. The broker grants and the unlock grants do not cover this path, so Home Assistant can unlock each Z-Wave lock and open each Z-Wave garage door through port 3000 when `home.secure_gate.unlock` is empty. A person or an automation that controls Home Assistant can do the same.

A NetworkPolicy lets only the Home Assistant pod, in the namespace `home-assistant`, reach port 3000. The web UI on port 8091 has its own login, and neither port has an Ingress or a gateway route. Refer to [Connect Home Assistant](zwave.md#connect-home-assistant).

## Not covered here

The gate lets the panel and the automation runner borrow their command topics, but their own `MQTTUser` resources do not list those filters. The panel and the routines cannot send a command to the gate.
