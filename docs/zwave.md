# Z-Wave JS UI

Z-Wave JS UI is an opt-in app. Set `home.zwave.enabled` to `true` to run it. It needs `mqtt.enabled`. It runs in the namespace `zwave` as one Deployment with the `Recreate` strategy and a volume for its store.

| Key | Default | Effect |
| --- | --- | --- |
| `home.zwave.enabled` | `false` | Deploys Z-Wave JS UI. |
| `home.zwave.keys_secret` | `zwave-keys` | Name of the Secret that you make with the network keys. |
| `home.zwave.admin_password` | generated | Password of the `admin` user for the first start. |
| `home.zwave.secret_ttl_days` | `0` | Days before the generated session secret regenerates. |
| `home.zwave.secret_rotation` | unset | A new value regenerates the generated session secret. |

The volume uses the `replicated` StorageClass when the cluster has one: `cluster.storage.driver` is `mayastor`, or it is `longhorn` and `topology` is `ha`. Otherwise it uses `single`.

An existing volume keeps its StorageClass, because Kubernetes does not allow a change to `storageClassName` on a claim. If the cluster has a replicated class and the volume was made as `single`, the Flux apply of the `home` layer fails. Before you upgrade, back up the Z-Wave JS UI store (`/usr/src/app/store`) and the Secret that `home.zwave.keys_secret` names. Then delete the `zwave` claim and let Flux make it again as `replicated`, and restore the store.

## Expose the Z-Wave stick

`home` does not discover hardware. `core` does, through `devices` (ADR 0032). In your `core` values, set `devices.enabled` to `true` and add the key `devices.serial.zwave` for the stick. When `devices.enabled` is `true`, the Deployment requests the resource `devices.windsorcli.dev/zwave` and sets `ZWAVE_PORT` to `/dev/zwave`, so Z-Wave JS UI opens the stick without a setting in the web UI. The pod runs on the node that has the stick.

When `devices.enabled` is not set, as in the `local` context, the Deployment has no device request and no serial port. Z-Wave JS UI starts and shows its web UI, and its Z-Wave driver stays off.

## Make the network keys

The S0 and S2 network keys protect the devices that you include. If the keys change, each included device stops working until you include it again. For this reason you own the keys: `home` reads the Secret that `home.zwave.keys_secret` names, and never makes or changes it. A reinstall of the app keeps the network, because the Secret is yours.

You MUST create the Secret in the namespace `zwave` before you set `home.zwave.enabled` to `true`. The Deployment is part of the shared `home` Flux Kustomization, so a pod that cannot start keeps that Kustomization unready until the 10m health check fails, and it holds back the other home apps. The pod cannot start without the Secret. Until the Secret exists, the pod has the status `CreateContainerConfigError`. It does not make keys of its own. The Secret MUST have these four keys, each with 32 hexadecimal characters:

- `S0_Legacy`
- `S2_Unauthenticated`
- `S2_Authenticated`
- `S2_AccessControl`

Make the Secret from random values, and keep a copy of them in your password manager. Do not put the values in the repository.

```bash
kubectl create namespace zwave
kubectl -n zwave create secret generic zwave-keys \
  --from-literal=S0_Legacy="$(openssl rand -hex 16)" \
  --from-literal=S2_Unauthenticated="$(openssl rand -hex 16)" \
  --from-literal=S2_Authenticated="$(openssl rand -hex 16)" \
  --from-literal=S2_AccessControl="$(openssl rand -hex 16)"
```

If you restore a network from a backup, use the keys of that network. The name of the Secret MUST NOT be `zwave-admin` or `zwave-session`, and it MUST NOT start with `mqtt-user-`. Composition fails for these names.

## Sign in

The web UI requires a login. Windsor makes two Secrets in the namespace `zwave`:

- `zwave-admin` has the key `password`. It is the value of `home.zwave.admin_password`, or a generated password when you leave that key unset.
- `zwave-session` has the key `secret`. Z-Wave JS UI signs its sessions with it. Windsor generates it.

The web UI has no Ingress and no HTTPRoute. Reach it with a port-forward, and sign in as `admin`:

```bash
kubectl -n zwave port-forward svc/zwave 8091:8091
```

Z-Wave JS UI reads the admin password on the first start only, when it has no users. A later change to the Secret does not change the password. Change the password in the web UI, in Settings, Users. The generated Secrets hold no other credential, and the network keys are not in them.

A seed step runs before each start. It keeps the login on, and it sets the MQTT connection to the broker with the user `zwave`, which has its own topic root `zwave`. On a new settings file it also sets the gateway to publish plain values on topics by node ID below the node location, such as `zwave/home/5/38/0/currentValue`. The seed keeps the gateway values of an existing file. For routines, set the value payload to Just value, and turn off node names in topics. Locations stay in topics, because they carry the zone. If you turn the login off in the web UI, the next start turns it on again. The seed does not change other settings.

## Include devices

Include each device with S2 when it supports S2. Use S0 only for a device that has no S2. S0 has a weaker key exchange, and its messages are larger and slower. Use the Authenticated class for a device with a DSK, such as a lock, and the Unauthenticated class for a device without one.

## Place nodes in zones

A placement check runs in the `placement` container of the `zwave` pod. It uses the `zwave` MQTT user. It asks Z-Wave JS UI for the node list when it starts, every 5 minutes, and after a node is added or interviewed. Z-Wave JS UI sends those events only when `sendEvents` is on.

The check skips the controller and each node that is not ready. It sets the location of each other node with `setNodeLocation`:

- A node with a Door Lock (98), User Code (99), Barrier Operator (102), Entry Control (111), or Lock (118) value goes to `secure`. A node that you list in `home.zwave.secure_nodes` by ID or name also goes to `secure`.
- A node whose location is not `home` or `secure`, such as no location or a room name, and that has no such value goes to `home`. The check does not read the location as a room.
- A node in `secure` MUST NOT move to `home`. Move it with the Z-Wave JS UI.

A node with no location matches no grant, so a new lock is closed until the check places it. A lock that is already in `home` is open, because Basic (32) `targetValue` is writable on every `home` node. The check moves such a lock to `secure` and logs an ERROR. The old topics stay writable until you restart Z-Wave JS UI, so restart it when the log asks.

Each move is a WARN line with the node ID, the old and new location, and the cause. A node that moves from a location other than `home` has no grant on its old topics, so it needs no restart.

### Upgrade from a store with room locations

A Z-Wave JS UI store from before the zones can have a room name as the location of a node, such as `Garden Room`. After the upgrade, the check moves each such node to `home`, or to `secure` when it has a secure value. The room name is gone from the location, so set the room of the node in `rooms.yaml`.

## Connect Home Assistant

Home Assistant reads Z-Wave devices through the `zwave_js` integration. It does not use MQTT discovery, so the seed turns Home Assistant discovery off in Z-Wave JS UI.

1. In Home Assistant, go to Settings, Devices and services, Add integration, and choose Z-Wave.
2. Clear the option to use the Z-Wave JS add-on, and enter the URL `ws://zwave.zwave.svc:3000`.

The `home.zwave` key does not add the integration, because the Home Assistant facet does not wire other integrations. The WebSocket server on port 3000 has no login, and it skips the broker ACL. Home Assistant can write each value of each node through it, also the locks and garage openers in the `secure` zone. A NetworkPolicy lets only the Home Assistant pod, in the namespace `home-assistant`, reach it, and the Service has no Ingress. The pod can reach only DNS and the MQTT broker. The port is open by default, because Home Assistant gets its Z-Wave entities through it.

Home Assistant can thus unlock each Z-Wave lock with no entry in `home.secure_gate.unlock`. Its MQTT user has fewer rights: it writes only nodes in the `home` zone, and it commands a secure device through the [secure gate](secure-gate.md).

## Control a Z-Wave light from a routine

When `home.automations.enabled` is true, the `automations` namespace can read `zwave/#` and write the `targetValue` and `targetColor` topics of nodes in the `home` zone. A routine MUST list those topics in its own `subscribe` and `publish` lists:

```yaml
subscribe:
  - zwave/#
publish:
  - zwave/home/+/+/+/targetValue/set
  - zwave/home/+/+/+/targetColor/set
  - zwave/home/+/+/+/targetColor/+/set
  - zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/getNodes/set
```

The zone is the node location in Z-Wave JS UI. Set each node location to `home` or `secure`. The seed turns on locations in topics, so a node with location `home` has the topics `zwave/home/<node>/<class>/<endpoint>/<property>`. A node with no location, or with another location, matches no write grant until the placement check moves it. Routines and Home Assistant cannot write it before then. The export has no filter for `zwave/secure/`, for `broadcast/` or `multicast/` driver calls, or for a driver call under `api/` other than `getNodes`. The class level is a wildcard, so a new class that uses `targetValue` or `targetColor` needs no change in `home`. Door Lock (98) and Barrier Operator (102) use other properties, so a routine cannot write them on a `home` node.

The seed also turns on gateway events, which Z-Wave JS UI sends on `zwave/_EVENTS/`.

Z-Wave JS UI publishes no list of devices. The runner asks for the node list with the `getNodes` request when it starts, and again every 5 minutes. The reply on `zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/getNodes` gives the node ID, name and location. The runner skips the controller and each node that has no name. It gives a device only to a node with the location `home` or `secure`. For any other node it logs one warning for each node and location, which asks you to set the location to `home` or `secure`. It sends and reads each value of a node on `zwave/<location>/<node>/<class>/<endpoint>/<property>`, so the zone of the node is in each topic.

A rooms file selects a Z-Wave node as `zwave/<node name>`:

```yaml
devices:
  - device: zwave/Desk Bulb
    area_id: office
    labels: [reading]
```

The runner does not use the location as an area. A node has an area only when the rooms file gives it one with `area_id`. The routine then uses the node like any other light:

```python
await devices.in_area("office").light(brightness=20, color_temp=3000)
```

The runner supports these command classes: Multilevel Switch (a dimmer), Binary Switch (an on and off switch), and Color Switch for the warm and cold white channels. It maps a color temperature from 2700 K to 6500 K onto the two white channels for every bulb. A bulb with another range gets skewed levels. `devices.on(ref, "state")` and `devices.on(ref, "brightness")` read the current value of the switch.

## What a real stick proves

The `local` context runs this app without a stick. A stick on a node is the only way to check these items:

- The pod finds `/dev/zwave` and the driver starts with the keys from the Secret.
- A device includes with S2, and Home Assistant shows it through the WebSocket URL.
- A reinstall of the app with the same Secret keeps the included devices.
- The reply to `getNodes` lists the nodes with the fields that the runner reads, and a routine can select a node by area and label.
- A dimmer, a switch and a bulb with warm and cold white channels take the values that the runner sends, and the runner reads the changes back.
