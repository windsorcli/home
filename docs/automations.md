# Automations

The automation runner runs each routine in its own pod, with its own MQTT user. Turn it on and list the routines in `values.yaml`:

```yaml
mqtt:
  enabled: true
home:
  automations:
    enabled: true
    routines:
      - name: pico-dimmer
        connections:
          mqtt:
            subscribe:
              - lutron2mqtt/+/+/action
            publish:
              - zigbee2mqtt/hall_light/set
        resources:
          limits:
            memory: 256Mi
```

Put the Python code of the routines in `home/routines/*.py` in the project. The facet copies the files into the ConfigMap `automations-python` in the namespace `automations`. Do not put secrets in these files, because the ConfigMap is not encrypted.

Each routine has these keys:

- `name` is a DNS label of up to 32 characters. Each name MUST be unique. The facet fails composition when two routines share a name.
- `runtime` is `python`, the only runtime.
- `connections.mqtt.subscribe` and `connections.mqtt.publish` list the topic filters that the routine may read and write. The chart makes one `MQTTUser` for each routine from these lists.
- `connections.mqtt.rotation` sets how often the broker credentials of the routine rotate.
- `connections.home-assistant.services` lists up to 64 services as `<domain>.<service>`, such as `vacuum.clean_area`, that the routine can call. `connections.home-assistant.entities` lists up to 256 entity IDs that the routine can read and target. A routine with services gets `control` access, and a routine without gets `read` access. A `home-assistant` connection needs `home.homeassistant.enabled`, and the facet fails composition when Home Assistant is off.
- `connections.home-assistant.events` lists up to 16 Home Assistant event types that the routine can trigger on, such as `tag_scanned`. The routine MUST also have a `connections.mqtt` key.
- `connections.http` lists up to 8 external hosts that the routine can reach over HTTPS. Each entry has a `host`, a `port` (default `443`) and an optional `header`. Each `host` MUST be unique in the list, a fully qualified DNS name, and not an IP address, a name with a wildcard, or a name that ends in `.local`. The entry `host: "*"` opens HTTPS on port 443 to each public address. It MUST NOT have a `port` or a `header`.
- `connections.weather` is `{}`. A routine that imports the `weather` module needs it, and needs `home.automations.location`. Open-Meteo gives the data: the free API is for non-commercial use, and the data needs attribution.
- `resources` sets the CPU and memory requests and limits of the pod.

You can set up to 32 routines. When Home Assistant can control them, at most 28 can have a `connections.mqtt` key. The facet fails composition when `mqtt.enabled` is not `true`.

## Home Assistant controls

Each routine publishes the switch `enabled` and its own `controls.number`, `controls.select` and `controls.switch` entries. The runner announces them to Home Assistant over MQTT discovery as one device for each routine. The switch `enabled` turns the routine on and off. When discovery and `home.homeassistant.enabled` are both `true`, Home Assistant can use these topics of each routine with a `connections.mqtt` key:

- It reads `automations-<routine>/status` and `automations-<routine>/control/#`.
- It writes `automations-<routine>/control/+/set`.

The broker refuses Home Assistant all other topics of a routine, such as `automations-<routine>/state/`. An `MQTTUser` can have 64 `subscribe` filters, so Home Assistant can control at most 28 routines. The facet fails composition when there are more.

Set `home.automations.discovery.enabled` to control the announcement. The default is `true` when `homeassistant` is in `mqtt.shared_roots`, and `false` otherwise. The facet passes the value to the chart key `discovery.enabled`, and fails composition when it is `true` and `homeassistant` is not a shared root.

### When the broker refuses Home Assistant

The `homeassistant` user borrows filters from the `MQTTUser` of each routine. If one of these `MQTTUser` resources is missing or refused, the broker refuses the whole `homeassistant` user. Home Assistant then loses all of MQTT, which includes the bridges and the secure gate. The `homeassistant` user has `Ready=False` with the reason `FilterNotExported`.

This can occur when you add or change a routine, and when you upgrade the blueprint:

- After you add a routine, the broker refuses Home Assistant until Helm installs the `MQTTUser` of the routine. If the Helm upgrade fails, this continues until a later upgrade succeeds.
- If a routine has a filter in `connections.mqtt` that its source app does not grant, the broker refuses the routine and Home Assistant. This continues until you correct the filter, add the grant to the source app, or remove the routine. Before you upgrade from a version that gives Home Assistant no access to the routines, make sure that the `MQTTUser` of each routine is ready.

To find the cause, read the message of the `homeassistant` user:

```bash
kubectl -n home-assistant get mqttuser homeassistant -o jsonpath='{.status.conditions[?(@.type=="Ready")].message}'
```

The message names the first filter that has no grant, such as `automations-<routine>/status`. Check the `MQTTUser` with the name `<routine>`:

```bash
kubectl -n automations describe mqttuser <routine>
```

If it has `Ready=False`, its message gives the filter or the setting to correct. If it does not exist, or is ready but has no entry for `home-assistant` in `exports.borrowers`, check the HelmRelease `automation-runner` in the namespace `automations`.

## Location

Set `home.automations.location.latitude` and `home.automations.location.longitude` to give the runner the position of the home. A routine that uses `weather` or the sun trigger needs it, and a routine that uses neither does not. The facet stores both values in the Secret `automation-location` in the namespace `automations`, and passes its name to the chart key `location.secretName`. It needs no Home Assistant. A context SHOULD set the values from its secrets. Two decimals are enough: 0.01° moves a sun event by less than 5 seconds. North and east are positive. The facet fails composition when only one of the two is set.

```yaml
home:
  automations:
    location:
      latitude: ${secret("home", "location", "latitude")}
      longitude: ${secret("home", "location", "longitude")}
```

## Secrets that you own

Set `secrets` on a routine to the names of Secrets that you make in the namespace `automations`, such as a token for a service that the routine calls. The pod of that routine mounts each Secret read-only at `/etc/automation/secrets/<name>`, with one file for each key. Other routines do not get it. The facet passes the names to the chart key `routines[].secrets`. It reads the Secrets and never makes or changes them, so you MUST create each one yourself, and the key holds names only, never values. The mount is optional: a pod starts before its Secret exists, and a routine that needs the file fails when it reads it. A routine lists up to 16 unique names, each a DNS subdomain name. A name MUST NOT start with `mqtt-user-`, `home-assistant-user-`, `automation-` or `automations-`, because the chart and `core` use those names for credentials, and the facet fails composition on such a name.

```yaml
home:
  automations:
    enabled: true
    routines:
      - name: blinds
        secrets:
          - rooms-token
```

## External hosts and weather

A routine with an `http` or `weather` connection gets egress to the hosts that it lists. The chart limits the egress by host name with a `CiliumNetworkPolicy`, so the cluster MUST run Cilium. `core` uses Cilium on Talos. Docker Desktop and a context with `cluster.cni.driver: flannel` do not. The facet fails composition on such a cluster, unless you set `home.automations.http.egressPolicy` to `public`. Then each routine can reach each public address on the ports of its hosts, and only the SDK limits the host.

```yaml
home:
  automations:
    http:
      egressPolicy: cilium
    location:
      latitude: ${secret("home", "location", "latitude")}
      longitude: ${secret("home", "location", "longitude")}
    routines:
      - name: blinds
        connections:
          weather: {}
          http:
            - host: api.example.com
              header:
                name: Authorization
                secretName: example-api
                secretKey: value
```

A `header` has a `name` and one source. Set `value`, such as `${secret("example_key")}`, and the facet makes the Secret `automation-<routine>-<host>` in the namespace `automations`. Or set `secretName` (and `secretKey`, default `value`) for a Secret that you make in that namespace. The facet reads this Secret and never changes it. A header with both `value` and `secretName`, or with neither, fails composition. The facet fails composition when a routine lists a host twice, when a routine has `weather` and `home.automations.location` is not set, or when only one of `latitude` and `longitude` is set.

When the runner is on, each MQTT bridge that is on (Zigbee2MQTT, tuya2mqtt, lutron2mqtt and Z-Wave JS UI) lets the `automations` namespace read the topics of the bridge and write its command topics. A routine still needs those topics in its own `subscribe` and `publish` lists.

A `subscribe` filter on a source app stays `Ready=False` with the reason `FilterNotExported` until the `MQTTUser` of that app lists the namespace `automations` under `exports.borrowers`. The facet adds this grant for the three bridges, for `homeassistant-events/#` when Home Assistant is on, and for `panel/action/+` when `home.panel.actions` is set. For any other source app, add the grant to its `MQTTUser` yourself. The chart exports the status and control topics of a routine to an `MQTTUser` with `consumer: true` and, when discovery is on, to the namespace `home-assistant`.

## Home Assistant events

The access driver in the Home Assistant pod publishes each event of a listed type to the MQTT topic `homeassistant-events/<event_type>`, with QoS 1 and no retain. The payload is a JSON object with the keys `event_type`, `data`, `origin` and `time_fired`. The driver removes the `context` of the event, which holds user IDs.

The driver relays only the event types of the `HomeAssistantUser` claims in the namespace `automations`. You cannot relay `state_changed` or `call_service`. The driver drops an event that is larger than 64 KiB. It publishes up to 20 events each second, with a burst of 50, and drops the events above this rate. It logs the event type and size of each dropped event, but not its data.

A routine with events also runs when Home Assistant is not running. It gets no events while Home Assistant is down.

The driver publishes through the `mqtt.publish` service of Home Assistant, so the MQTT integration of Home Assistant MUST be loaded. When `mqtt.publish` fails, the `Relay` condition of the claim is `False` with the reason `RelayUnavailable`.

## Home Assistant token for the runner

When Home Assistant is on too, the facet adds the `HomeAssistantUser` `runner` in the namespace `automations`, which has the label `homeassistant.windsorcli.dev/clients: "true"`. The access driver puts its token in the Secret `home-assistant-user-runner`. The runner has `control` access. To give it `read` access, set `home.automations.home_assistant.access` to `read`.

A routine with a `home-assistant` connection gets its own `HomeAssistantUser` of the same name, so it does not use the `runner` user. When `home.homeassistant.enabled` is `true`, the facet sets the chart key `homeAssistantUser.create` to `true`. The chart then makes the `HomeAssistantUser` for each routine and allows egress to the Home Assistant pods on port `8123`. The access driver writes the Secret `home-assistant-user-<routine>`, and the pod mounts it at `/etc/automation/home-assistant`. The access of a routine follows its `services`, so the facet fails composition when `home.automations.home_assistant.access` is `read` and a routine lists services.
