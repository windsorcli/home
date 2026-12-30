# Panel

The panel is a small web service for a wall-mounted touch screen. It reads
device state from MQTT, serves a page that shows rooms and air quality, and
switches lights and plugs. It needs no login and holds the only MQTT
credentials in the pod, so the browser never sees them.

It replaces the Home Assistant dashboard on the kiosk. Home Assistant stays
the place to configure devices and write automations.

## Components

The panel runs as one Deployment in the `panel` namespace. A Python process
(`python3 -m panel`) does four jobs:

- It connects to the broker as the MQTT user `panel-panel` and keeps the
  device state in memory.
- It serves the dashboard files and a small HTTP API.
- It publishes the commands that the page posts, after it checks them
  against `rooms.yaml`.
- It polls Open-Meteo for the weather and the forecast when `home.panel.weather.enabled` is
  true.

The only dependencies are `paho-mqtt` and `pyyaml`. The HTTP server is the
standard library.

## Enable it

Set the keys below `home.panel` in the context values. The facet is
`app-panel`.

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Run the panel. Needs `mqtt.enabled` and `home.tuya2mqtt`, `home.zigbee2mqtt`, or `home.zwave`. |
| `client_namespace` | `kiosk` | The namespace whose pods may reach the panel. |
| `dashboard` | `default` | The dashboard that `/` opens: `default`, or a name in `dashboards`. |
| `dashboards` | none | The names of your dashboards, at most four. Each is the folder `dashboard/<name>/`. |
| `units` | `imperial` | `imperial` (°F, mph) or `metric` (°C, km/h). |
| `actions` | none | The names of the room actions that a dashboard may send. See [Room actions](#room-actions). |
| `air_device` | none | The tuya2mqtt device key of the air sensor, such as `tuya2mqtt/sensor-6a99f5`. Unset hides the air tiles. |
| `meters` | none | The metered plugs that a dashboard shows, as a map of names to tuya2mqtt device keys. See [Power meters](#power-meters). |
| `weather.enabled` | `false` | Show the current weather and the forecast. Needs a location. See [Weather](#weather). |
| `weather.location` | `home.automations.location` | Latitude and longitude. Set both. |

The image reference in `kustomize/home/install/panel/deployment.yaml` MUST
match `VERSION`. Run `task image -- panel` from a clean checkout to set the
tag and digest. The image workflow publishes and signs the image when the
change merges to `main`.

## Rooms and devices

The panel reads `rooms.yaml` from the user's project, the file that the Home
Assistant facet already uses. The facet copies it into the `home-rooms`
ConfigMap of the panel namespace.

- `areas` gives the rooms: id, name, and icon.
- `devices` maps a device key to a room and a label. The key is
  `tuya2mqtt/<name>`, `zigbee2mqtt/<ieee address>`, or `zwave/<node name>`. The panel sends a
  Zigbee command to `zigbee2mqtt/<friendly name>/set`, and the friendly name MUST start with
  `home/`. A Z-Wave node MUST have the location `home`.
- The label `light`, `strip`, or `plug` sets the kind. A device with another
  label or another bridge is ignored.

tuya2mqtt topics use the device ID, not the name. The facet writes the map of
names to IDs from `home.tuya2mqtt.devices` into the `panel-devices`
ConfigMap. The map holds no local key.

A Z-Wave value topic carries the node number, so the panel asks Z-Wave JS UI for its nodes and
matches them by name. It asks when it connects and then each minute, and it reads the answer on
`zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/getNodes`. A Z-Wave strip is ignored.

The panel builds its rooms and devices once at start. Restart it after a
change to `rooms.yaml`.

## MQTT access

The facet creates an `MQTTUser` named `panel` with these filters, and no
others. The `panel/zwave` component adds the `zwave` filters only when
`home.zwave.enabled` is `true`:

| Direction | Filters |
| --- | --- |
| Subscribe | `tuya2mqtt/+/+/state`, `zigbee2mqtt/home/+`, `zigbee2mqtt/bridge/devices`, `zwave/home/+/38/0/currentValue`, `zwave/home/+/37/0/currentValue`, `zwave/home/+/51/0/currentColor/+`, and the `getNodes` answer |
| Publish | `tuya2mqtt/+/+/set`, `zigbee2mqtt/home/+/set`, `zwave/home/+/38/0/targetValue/set`, `zwave/home/+/37/0/targetValue/set`, `zwave/home/+/51/0/targetColor/+/set`, the `getNodes` request, and `panel/action/+` when `actions` is not empty |

The panel borrows the bridge filters from the tuya2mqtt, zigbee2mqtt, and zwave users.
The facet adds the `panel` namespace to `exports.borrowers` of each bridge
user through the `tuya2mqtt/panel`, `zigbee2mqtt/panel`, and `zwave/panel` components. The
broker listeners do not change.

The panel owns `panel/action/+`. When `actions` is not empty, the
`panel/actions` component sets `topicRoots: [panel]` on the user, so the
broker accepts the publish filter without a bridge export. The component also
exports `panel/action/+` for subscribe. When `home.automations.enabled` is
`true`, the `panel/automations` component lists the namespace `automations`
under `exports.borrowers`, so a routine can set `mqtt.subscribe:
[panel/action/+]`.

The panel cannot publish to a `get` topic, a bridge request topic, or the
Home Assistant discovery root. The `getNodes` request is the one gateway API
call it has. A compromised page or a compromised panel
process can switch lights and plugs, and publish a room id to a
`panel/action/<name>` topic when `actions` is set. It can do nothing else on
the broker.

## Network access

The panel has a ClusterIP Service on port 80 and no gateway route. A
NetworkPolicy allows ingress on port 8080 only from the namespace in
`home.panel.client_namespace`. The kiosk pod opens
`http://panel.panel.svc.cluster.local`.

Egress is DNS and the broker on port 1883. The `panel/weather` component adds
port 443 to public addresses when the weather is on.

The page has no login because the network is the control. Anything in the
client namespace can switch lights. Do not put an untrusted workload in that
namespace.

## HTTP API

| Route | Method | Result |
| --- | --- | --- |
| `/healthz` | GET | `ok` |
| `/api/info` | GET | Rooms, devices, air specs, meter specs, units, the allowed actions, and the active dashboard |
| `/api/state` | GET | The current state as JSON |
| `/api/events` | GET | The same state as server-sent events. Each event is a full snapshot. |
| `/api/command` | POST | Run a command |
| `/sdk/panel.js` | GET | The browser client |
| `/d/<name>/...` | GET | The files of a dashboard |

A command is a JSON object of at most 4096 bytes with the content type
`application/json`:

```json
{"type": "room", "room": "kitchen", "on": true}
{"type": "room", "room": "kitchen", "brightness": 40}
{"type": "room", "room": "kitchen", "temp": 400}
{"type": "room", "room": "kitchen", "color": {"h": 200, "s": 80}}
{"type": "device", "device": "tuya2mqtt/bulb-6e7cfa", "on": false}
{"type": "device", "device": "tuya2mqtt/bulb-6e7cfa", "temp": 400}
{"type": "device", "device": "tuya2mqtt/strip-2a91c4", "outlet": "lantern_switch", "on": true}
{"type": "all_off"}
{"type": "action", "action": "clean", "room": "kitchen"}
```

`brightness` is 1 to 100 and also switches a bulb on. `all_off` switches off
every light and leaves strips and plugs as they are. The panel answers 400
for a malformed command, 404 for an unknown room or device, and 409 when the
target cannot take the command, such as a brightness for a plug.

`temp` is a color temperature: an integer from 0, the warmest, to 1000, the
coolest. A room command sends it only to the devices that support it, and the
panel answers 409 when the room has none. The panel sends `temp` without a
switch command, and answers 400 for `temp` with `on` or `brightness`.

`color` is an object with a hue `h` from 0 to 359 and a saturation `s` from 0
to 100, both integers. Like `temp`, it goes only to the devices that support
it, does not switch them, and does not go with `on`, `brightness`, or `temp`.

Each device in `/api/info` has a `supports` list and a `dimmable` flag:

| Device | `dimmable` | `temp` | `color` |
| --- | --- | --- | --- |
| Tuya light | Always | tuya2mqtt has published `light_color_temp` | tuya2mqtt has published `light_color` |
| Zigbee light | The definition exposes `brightness` | It exposes `color_temp` | It exposes `color_hs` or `color_xy` |
| Z-Wave light | The node has a Multilevel Switch value | The node has the Color Switch channels warm white and cold white | The node has the Color Switch channels red, green, and blue |

The panel reads the definition of a Zigbee device from
`zigbee2mqtt/bridge/devices`. A plug or a strip has neither feature.

A device with `temp` has a `temp` in the state, and so does its room. The
`temp` of a room is the average of the devices that are on, or `null` when
they are all off. A device with `color` has a `color` in the state, which is
`null` when the bulb shows white light.

`supports` and the optional air specs come from messages that the panel has
received, so they can be incomplete in the first seconds after the panel
starts. A page that keeps `/api/info` for a long time can test each device in
the state for `temp` and `color`, or read `/api/info` again after a reconnect.

A device command without `outlet` switches every outlet of a strip together.
With `outlet`, it switches one outlet of a strip. The value is an outlet key
that the strip has published, such as `lantern_switch`. `outlet` takes only
`on`: the panel answers 400 for `outlet` with `brightness`, `temp`, or
`color`, or with a room command, 404 for an outlet the strip has not published, and 409 when the
device is not a strip.

The state of a strip has an `outlets` object that maps each outlet key to
`true` or `false`, and its `on` is true when any outlet is on. The panel
builds `outlets` from the outlet keys that tuya2mqtt has published, so a key
appears after the strip first reports it. The dashboard chooses the outlet
names to show.

Commands go through a paced queue, so dragging a slider sends only the latest
value. The queue replaces a message with a later one for the same topic. Two
Zigbee messages for one bulb merge only when they set the same attributes.
A Z-Wave command that turns a dimmer off or restores its last level does not
replace a queued level.

Responses carry a Content-Security-Policy
with `connect-src 'self'`, so a dashboard can reach only this API.

## Room actions

An action asks another service to do something for a room, such as a vacuum
that cleans it. The panel holds no token for that service. It publishes one
message to the broker, and a consumer there acts on it. Set the allowed names
in `home.panel.actions`:

```yaml
home:
  panel:
    actions:
      - clean
```

A name is 1 to 40 lowercase letters, digits, `_` or `-`, and starts with a
letter or digit. The default is an empty list, which allows no action and
adds no publish filter to the broker user.

For `{"type": "action", "action": "clean", "room": "kitchen"}`, the panel
publishes this message with QoS 1 and no retain flag:

| Topic | Payload |
| --- | --- |
| `panel/action/clean` | `{"room": "kitchen"}` |

`room` is the room ID that `/api/info` lists. The panel answers 202 when it
queues the message, 400 when `action` or `room` is missing or not a string,
and 404 when the action is not in `home.panel.actions` or the room is not in
`/api/info`. A room is in `/api/info` only when `rooms.yaml` gives it at
least one device that the panel controls. `/api/info` has an `actions` list
with the allowed names, so a dashboard can show an action button only when
the deployment enables it.

The panel sends actions through the same paced queue, but it does not
coalesce them. Two messages for the same action and different rooms both go
out. A repeat of a message that is still queued goes out once. A 202 means
that the panel queued the message, not that a consumer received it or acted
on it, and the panel has no feedback channel from the consumer.

## Air quality

The panel subscribes to the state topics of `air_device` and sends these
values in the `air` object: CO2, PM2.5, VOC, CO, temperature, and humidity.
Temperature converts to °F for `imperial`. A value that the sensor has not
sent is `null`. The object also has `pm1` (PM1.0) and `pollen`, in µg/m³, after
the sensor first reports them. The set of keys that tuya2mqtt publishes depends on the
sensor model, so confirm the names against a live device after the first
apply.

## Power meters

A meter gives a dashboard the power of a metered plug, such as the plug of a
washer. Set a name for each one in `home.panel.meters`:

```yaml
home:
  panel:
    meters:
      washer: tuya2mqtt/plug-4d21b0
      dryer: tuya2mqtt/plug-90c3e7
```

A name follows the same rule as an action name. The plug needs no label in
`rooms.yaml`. A meter only reads the power. It does not switch the plug.

The state has a `meters` object with one entry for each name:

| Field | Value |
| --- | --- |
| `watts` | The last `power` value of the plug, in watts, or `null` before the first report |
| `trace` | 90 averages of two minutes each, in watts, oldest first. The last one is the step in progress. |

The trace covers three hours. An average is `null` when the panel had no
reading for that time, such as before it started or while the broker link was
down. The plug reports a change only, so the panel holds each reading until
the next one. The feed sends a snapshot when some state changes, and the trace
in a snapshot ends at the time of that snapshot.

The panel keeps the trace in memory and starts it again after a restart. It
does not decide if a machine runs or is done. A dashboard can find that from
`watts` and `trace`.

`/api/info` has a `meters` list with the `id`, `unit`, `decimals` and
`trace_minutes` of each meter.

## Weather

The state has a `weather` object, or `null` when the weather is off or the
panel has no forecast yet. The panel reads it from Open-Meteo every ten
minutes. A failed read keeps the last forecast. After one hour without a
successful read, `weather` is `null`, because the `hours` and `days` rows
count from the time of the read.

| Field | Value |
| --- | --- |
| `temperature`, `feels` | The temperature and the apparent temperature, in `unit` |
| `unit` | `°F` or `°C` |
| `label`, `icon` | The condition, such as `Rain` and `rain` |
| `wind`, `gust` | The wind speed and the gust speed, in `wind_unit` |
| `wind_unit` | `mph` or `km/h` |
| `humidity` | The relative humidity in percent |
| `uv` | The UV index, with one decimal |
| `hours` | Up to 25 rows of `[hour, temperature, rain]`. `hour` is the number of hours from the current hour, and `rain` is the chance of rain or snow in percent. |
| `days` | Up to 7 rows of `[name, high, low, label]`. The first name is `Today`, and the others are `Mon` to `Sun`. |

Each value except `temperature`, `unit`, `label`, `icon` and `wind_unit` is
`null` when Open-Meteo does not send it.

## Dashboards

A dashboard is a directory of static files with a `dashboard.yaml`:

```yaml
name: Home
entry: index.html
```

The panel serves each dashboard at `/d/<name>/`. `/` redirects to the
dashboard in `home.panel.dashboard`. The built-in `default` dashboard has the
same layout as the Home Assistant kiosk: a clock, the weather, an All lights
off button, a grid of room tiles with a toggle and a slider, and the air
tiles.

A dashboard loads the browser client and connects:

```html
<script src="/sdk/panel.js"></script>
<script>
  const panel = new Panel();
  panel.on("ready", (info) => { /* info.rooms, info.devices, info.air, info.meters, info.units */ });
  panel.on("state", (state) => { /* state.rooms, state.devices, state.air, state.meters, state.weather */ });
  panel.on("connection", (up) => { /* true while the feed is open */ });
  panel.setRoom("kitchen", true);
  panel.setRoomBrightness("kitchen", 40);
  panel.setRoomTemp("kitchen", 400);
  panel.setDevice("tuya2mqtt/bulb-6e7cfa", false);
  panel.allOff();
</script>
```

A dashboard MUST NOT load a script, style, or font from another origin, and
cannot: the policy blocks it. A dashboard cannot reach the broker, so it
cannot exceed the ACL above. The panel refuses a dotfile, the manifest, and a
path that leaves the dashboard directory.

### Add your own

Put each project in its own folder, `dashboard/<name>/`, next to `rooms.yaml`
in the user's project. Each folder has a `dashboard.yaml` at its top. List the
names in `home.panel.dashboards`, and set `home.panel.dashboard` to the one
that `/` opens:

```yaml
home:
  panel:
    dashboards: [kitchen, hallway]
    dashboard: kitchen
```

The facet copies each folder into its own ConfigMap, and the panel serves it
at `/d/<name>/`. A name has 1 to 40 characters from `a-z`, `0-9`, `_` and `-`,
and cannot be `default`.

The limits of this path:

- A ConfigMap holds at most 1 MiB, so keep each dashboard to text and small
  assets.
- The files of a dashboard sit in one folder. A ConfigMap has no
  subdirectories.
- The facet has four slots, so `dashboards` lists at most four names.
- The panel reads the file list at start. A new or removed dashboard changes
  the pod and starts a rollout. An edit to a file of a listed dashboard shows
  after Kubernetes syncs the ConfigMap, with no restart.

## Network

The base policy lets the panel reach only DNS and the MQTT broker on port
1883. Ingress comes only from `client_namespace`.

When `home.panel.weather.enabled` is true, the facet adds one more rule. It
allows TCP port 443 to any public address, and keeps `10.0.0.0/8`,
`172.16.0.0/12` and `192.168.0.0/16` blocked. A Kubernetes NetworkPolicy
cannot name a host, so the rule is wider than the one Open-Meteo call it
serves. Leave weather off if that is too broad for your network.

## High availability

When the project sets `topology: ha`, the facet adds the `panel/ha` component.
The Deployment runs two replicas on a rolling update that never drops below
two pods, spreads them across nodes, and gets a PodDisruptionBudget with
`minAvailable: 1`. There is no replica setting.

Each pod connects to the broker with its own client ID, `panel-<pod name>`.
Each pod keeps its own copy of the state. A new pod shows no Zigbee state
until the bridge sends a retained message or a device reports. A page on a pod
that stops reconnects to the other pod and gets a new snapshot. Each pod also
records its own power traces, so the trace can differ after a reconnect.

## Develop

Run the tests and lint from this directory:

```bash
uv run pytest -q
uv run ruff check .
```

`task test` from the repository root also runs them, with a format check. Start the
panel against a local broker with `uv run python -m panel <config.yaml>`.

## Not yet covered

- The screen has no sleep or wake-on-touch. That is a kiosk setting.
- Rooms with an id that differs from the Home Assistant area, such as
  `willy_s_room` and `willys_room`, show under the id in `rooms.yaml`.
- Zigbee devices show no state until the bridge publishes a retained message
  or the device reports.
