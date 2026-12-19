# Home

Home is a Windsor blueprint for the apps that a household runs. It uses [Core](https://github.com/windsorcli/core) as a source. Core brings up the Kubernetes platform. Home adds one opt-in facet for each app.

Home is planned. It is not ready for use. The name `home` is a working title and can change before the first public release.

Open source under [MPL 2.0](LICENSE). The licence covers the files of this repo only. Each app that Home deploys keeps its own licence. Drive Home with the [Windsor CLI](https://github.com/windsorcli/cli).

## Apps in v1

Each app is off until you turn it on in `values.yaml`.

| Facet | App | Value key |
| --- | --- | --- |
| `app-home-assistant` | [Home Assistant](https://www.home-assistant.io) | `home.homeassistant` |
| `app-zigbee2mqtt` | [Zigbee2MQTT](https://www.zigbee2mqtt.io) | `home.zigbee2mqtt` |
| `app-tuya2mqtt` | [tuya2mqtt](https://github.com/windsorcli/tuya2mqtt) | `home.tuya2mqtt` |
| `app-lutron2mqtt` | [lutron2mqtt](https://github.com/windsorcli/lutron2mqtt) | `home.lutron2mqtt` |
| `app-automations` | [Automation runner](https://github.com/windsorcli/mqtt-automation) | `home.automations` |
| `app-jellyfin` | [Jellyfin](https://jellyfin.org) | `jellyfin` |
| `app-immich` | [Immich](https://immich.app) | `immich` |
| `app-frigate` | [Frigate](https://frigate.video) | `home.frigate` |

Home Assistant, Zigbee2MQTT, tuya2mqtt, lutron2mqtt, Frigate and the automation runner use the MQTT broker of Core, which is off by default. Turn it on, and add the `homeassistant` topic root that Home Assistant discovery uses:

```yaml
mqtt:
  enabled: true
  shared_roots:
    - homeassistant
```

The facets are placeholders. They declare the `enabled` key of each app and no workloads yet.

### Home Assistant recorder database

When `database.postgres.enabled` is `true` in Core, Home Assistant keeps its history in a CloudNativePG `Cluster` named `home-assistant-db` instead of a SQLite file. The cluster has 3 instances on separate nodes when `topology` is `ha`, otherwise 1. Each volume is 10Gi by default (`home.homeassistant.database.size`) on the `single` StorageClass, because CloudNativePG replicates the data. Set `home.homeassistant.database.enabled` to `false` to keep SQLite.

The pod gets the URL in `HOME_ASSISTANT_DB_URL`, from the `home-assistant-db-app` Secret through the `home-assistant-db-rw` Service. When the project has no `configuration.yaml`, the `project-files` init container adds `recorder` to the one on the volume. When the project has one, add it yourself:

```yaml
recorder:
  db_url: !env_var HOME_ASSISTANT_DB_URL
```

The new database starts empty. The old history stays in `home-assistant_v2.db` on the volume and is not imported. Set `enabled` to `false` to go back to it.

`home.homeassistant.config_size` sets the size of the config volume, 5Gi by default. Home Assistant has no `storage_class` value. With `topology: ha` and the `mayastor` or `longhorn` driver, its volume uses the `replicated` class. Otherwise it uses the default class of the cluster.

To give Home Assistant another host name, such as the bare private domain, set `home.homeassistant.domain`. The value MUST be `dns.private_domain` or one label under it. Home Assistant also keeps `home-assistant.<dns.private_domain>`.

### The home layer

Home Assistant, Zigbee2MQTT, tuya2mqtt, lutron2mqtt, Frigate and the automation runner deploy in one Flux layer, `home`. Flux applies the workloads with the Kustomization `home-install` and the routes with `home-resources`. Each app keeps its own namespace.

`home-install` waits until each enabled app is ready. Thus one app that is not ready holds `home-install` not Ready. Then `home-resources` waits, and no app gets a new route. For example, a Zigbee2MQTT pod with no Zigbee dongle on its node, or a Frigate pod with no video device, holds the layer. The pod of that app is Pending or not Ready in the namespace of the app, so `kubectl get pods -n <namespace>` shows which app it is.

The apps share one timeout of 10 minutes. A manifest that the API server rejects stops the apply of all apps in the layer.

### Automations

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
- `connections.home-assistant.events` lists up to 16 Home Assistant event types that the routine can trigger on, such as `tag_scanned`. The routine MUST also have a `connections.mqtt` key.
- `connections.http` lists up to 8 external hosts that the routine can reach over HTTPS. Each entry has a `host`, a `port` (default `443`) and an optional `header`. Each `host` MUST be unique in the list, a fully qualified DNS name, and not an IP address, a name with a wildcard, or a name that ends in `.local`. The entry `host: "*"` opens HTTPS on port 443 to each public address. It MUST NOT have a `port` or a `header`.
- `connections.weather` is `{}`. A routine that imports the `weather` module needs it, and needs `home.automations.location`. Open-Meteo gives the data: the free API is for non-commercial use, and the data needs attribution.
- `resources` sets the CPU and memory requests and limits of the pod.

You can set up to 32 routines. The facet fails composition when `mqtt.enabled` is not `true`.

#### Home Assistant controls

Each routine publishes the switch `enabled` and its own `controls.number`, `controls.select` and `controls.switch` entries. The runner announces them to Home Assistant over MQTT discovery as one device for each routine. The switch `enabled` turns the routine on and off. Set `home.automations.discovery.enabled` to control the announcement. The default is `true` when `homeassistant` is in `mqtt.shared_roots`, and `false` otherwise. The facet passes the value to the chart key `discovery.enabled`, and fails composition when it is `true` and `homeassistant` is not a shared root.

#### Location

Set `home.automations.location.latitude` and `home.automations.location.longitude` to give the runner the position of the home. A routine that uses `weather` or the sun trigger needs it, and a routine that uses neither does not. The facet stores both values in the Secret `automation-location` in the namespace `automations`, and passes its name to the chart key `location.secretName`. It needs no Home Assistant. A context SHOULD set the values from its secrets. Two decimals are enough: 0.01° moves a sun event by less than 5 seconds. North and east are positive. The facet fails composition when only one of the two is set.

```yaml
home:
  automations:
    location:
      latitude: ${secret("home", "location", "latitude")}
      longitude: ${secret("home", "location", "longitude")}
```

#### External hosts and weather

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

When the runner is on, each MQTT bridge that is on (Zigbee2MQTT, tuya2mqtt and lutron2mqtt) lets the `automations` namespace read the topics of the bridge and write its command topics. A routine still needs those topics in its own `subscribe` and `publish` lists.

A `subscribe` filter on a source app stays `Ready=False` with the reason `FilterNotExported` until the `MQTTUser` of that app lists the namespace `automations` under `exports.borrowers`. The facet adds this grant for the three bridges, and for `homeassistant-events/#` when Home Assistant is on. For any other source app, add the grant to its `MQTTUser` yourself. A reader of the status topic of a routine needs `consumer: true` on its own `MQTTUser`.

#### Home Assistant events

The access driver in the Home Assistant pod publishes each event of a listed type to the MQTT topic `homeassistant-events/<event_type>`, with QoS 1 and no retain. The payload is a JSON object with the keys `event_type`, `data`, `origin` and `time_fired`. The driver removes the `context` of the event, which holds user IDs.

The driver relays only the event types of the `HomeAssistantUser` claims in the namespace `automations`. You cannot relay `state_changed` or `call_service`. The driver drops an event that is larger than 64 KiB. It publishes up to 20 events each second, with a burst of 50, and drops the events above this rate. It logs the event type and size of each dropped event, but not its data.

A routine with events also runs when Home Assistant is not running. It gets no events while Home Assistant is down.

The driver publishes through the `mqtt.publish` service of Home Assistant, so the MQTT integration of Home Assistant MUST be loaded. When `mqtt.publish` fails, the `Relay` condition of the claim is `False` with the reason `RelayUnavailable`.

#### Home Assistant token for the runner

When Home Assistant is on too, the facet adds the `HomeAssistantUser` `runner` in the namespace `automations`, which has the label `homeassistant.windsorcli.dev/clients: "true"`. The access driver puts its token in the Secret `home-assistant-user-runner`. The runner has `control` access. To give it `read` access, set `home.automations.home_assistant.access` to `read`. The routines do not read this Secret yet.

### Home Assistant access for other apps

When `home.homeassistant.enabled` is `true`, the Home Assistant pod runs an access driver. An app asks for a Home Assistant token with a `HomeAssistantUser` in its own namespace. The driver serves a claim only when its namespace has the label `homeassistant.windsorcli.dev/clients: "true"`:

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: node-red
  labels:
    homeassistant.windsorcli.dev/clients: "true"
---
apiVersion: homeassistant.windsorcli.dev/v1alpha1
kind: HomeAssistantUser
metadata:
  name: flows
  namespace: node-red
spec:
  access: read
```

Set `access` to `read` for the `system-read-only` group, or to `control` for the `system-users` group. The driver makes the Home Assistant user `windsor:<namespace>/<claim>`, which can sign in from the local network only. It puts a long-lived token for the user in the Secret `home-assistant-user-<claim>` in the namespace of the claim, with the keys `type`, `url` and `token`.

The token is valid for 365 days. The driver replaces it when fewer than 30 days are left, or when you change the annotation `homeassistant.windsorcli.dev/rotate` on the claim. The old token stays valid for 2 minutes after a replacement. When you delete a claim or remove the label from its namespace, the driver deletes the Home Assistant user. It also deletes each `windsor:*` user that no served claim owns.

The driver signs in to Home Assistant as a system admin user, `Windsor access driver`. An init container adds this user to `.storage/auth` before Home Assistant starts, and gives it a new token at each start. The user does not exist before onboarding, so the claims stay `Ready=False` with the reason `NoAdminCredential`. After you complete onboarding, restart the Home Assistant pod.

The `Ready` condition of a claim has one of these reasons: `Applied`, `NamespaceNotLabeled`, `NoAdminCredential`, `HomeAssistantUnavailable`, `UsernameTaken` or `Failed`.

A claim can also list Home Assistant event types in `spec.events`. The driver relays these types to MQTT only for a claim in the namespace `automations`. Refer to "Home Assistant events" above. A claim with events also has a `Relay` condition with one of these reasons: `Relaying`, `RelayDisconnected`, `RelayUnavailable` or `NotRelayed`.

These tokens and the driver have these risks:

- A `control` token can call each service on each entity. A thief can use it from a pod, and from the home network through the `internal` gateway.
- A `read` token can read the state of each entity. It can also call a service that has no entity target, such as `notify`.
- The token goes over the pod network as plain text.
- Any namespace with the label can get a `control` token. Only label the namespaces of apps that you trust with your home.
- The driver's ClusterRole grants `get`, `create` and `update` on Secrets in every namespace. Only the driver mounts a service account token in the Home Assistant pod.
- The driver's admin user can do all that an admin can do. Its token is only in the memory of the Home Assistant pod.

### Home Assistant custom integrations

To install a custom integration, add its GitHub repository and a release tag to `home.homeassistant.custom_components`:

```yaml
home:
  homeassistant:
    custom_components:
      - repo: make-all/tuya-local
        # renovate: datasource=github-releases depName=make-all/tuya-local package=make-all/tuya-local
        version: 2026.11.2
```

An init container downloads the source archive of each tag from GitHub. It copies each `custom_components/<domain>` directory of the archive into `/config/custom_components/<domain>` and replaces the directory that is there. If a download or an extract fails, the init container fails and Home Assistant does not start. GitHub can move a tag, so the archive of a tag can change. To fail on a changed archive, set `sha256` to the SHA-256 digest of the archive. Renovate does not update `sha256`, so update it with each new `version`.

The init container records the directories that it installs in `/config/.custom_components.json`. When you remove an entry from the list, it removes the directories of that entry. It does not change other directories, such as the ones that you install by hand or with HACS. When the list is empty, the Deployment has no init container for custom integrations, so the last directories stay. Remove them by hand.

The `# renovate:` comment above `version` lets Renovate open a PR for each new release. The repository that holds `values.yaml` MUST have a Renovate regex manager that reads the comment, such as the "Parse non-helm renovate annotations" manager in [`.github/renovate.json`](.github/renovate.json).

### Home Assistant config

The `home` folder of your project holds the config that Windsor pins for all the apps:

```text
home/
  home-assistant/   configuration.yaml, packages/, automations.yaml, scripts.yaml, scenes.yaml
  zigbee2mqtt/      devices.yaml, groups.yaml
  routines/         *.py
  rooms.yaml
```

To use another folder, set `home.config.path`. A context can set its own, such as `home/staging`. The folder MUST be in the project and MUST NOT be under `contexts/`.

At each `windsor apply`, the files that the project lists replace the same files in the app. Files that the project does not list stay as the UI wrote them.

| Project file | ConfigMap | In the pod | Rule |
| --- | --- | --- | --- |
| `home/home-assistant/packages/*.yaml` | `home-assistant-packages` | `/config/packages`, read-only | Always the project files |
| `home/home-assistant/configuration.yaml` | `home-assistant-files` | `/config/configuration.yaml` | Copied at each start when the project has it |
| `home/home-assistant/automations.yaml` | `home-assistant-files` | `/config/automations.yaml` | Copied only when the volume has none |
| `home/home-assistant/scripts.yaml` | `home-assistant-files` | `/config/scripts.yaml` | Copied only when the volume has none |
| `home/home-assistant/scenes.yaml` | `home-assistant-files` | `/config/scenes.yaml` | Copied only when the volume has none |

The `project-files` init container does the copies. Every file is optional, and a missing file gives no ConfigMap key. Each path is relative to the project root, and the [ConfigMaps reference](https://github.com/windsorcli/cli/blob/main/docs/reference/configmaps.md) gives the rules for a pattern.

The UI writes `automations.yaml`, `scripts.yaml` and `scenes.yaml`, so Home Assistant keeps the copy on the volume after the first start. A change to one of these files in the project does not replace it. To pin a file, copy it from the volume into the project, as the next section shows, and delete the file on the volume. The next start copies the project file.

When neither the project nor the volume has a `configuration.yaml`, the init container writes a default that includes `packages`, `themes` and the three UI files. When the project has a `configuration.yaml`, it MUST include the packages:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

A project `configuration.yaml` that includes `automations.yaml`, `scripts.yaml` or `scenes.yaml` works, because the init container writes a default for each of them. The file MUST also set `recorder` to `db_url: !env_var HOME_ASSISTANT_DB_URL` when `database.postgres.enabled` is `true`.

#### Copy the UI state into the project

Before you pin a UI-owned file, copy it from the volume into the project. Use a running Home Assistant pod:

```bash
kubectl -n home-assistant cp deploy/home-assistant:/config/automations.yaml home/home-assistant/automations.yaml
kubectl -n home-assistant cp deploy/home-assistant:/config/scripts.yaml home/home-assistant/scripts.yaml
kubectl -n home-assistant cp deploy/home-assistant:/config/scenes.yaml home/home-assistant/scenes.yaml
```

For Zigbee2MQTT, copy the device and group names the same way:

```bash
kubectl -n zigbee2mqtt cp deploy/zigbee2mqtt:/app/data/configuration.yaml home/zigbee2mqtt/configuration.yaml
```

Move the `devices:` and `groups:` maps of that file into `home/zigbee2mqtt/devices.yaml` and `home/zigbee2mqtt/groups.yaml`, and delete the copy.

#### Move from a stock `/config`

If your Home Assistant runs from the stock `/config` volume, copy these paths into the `home/home-assistant` folder of your project, and commit them:

- `configuration.yaml`, after you add the `packages` include
- `automations.yaml`, `scripts.yaml` and `scenes.yaml`
- the `packages` folder

Do not copy the other files of the volume. Add them to the `.gitignore` of your project:

```gitignore
home/home-assistant/.storage/
home/home-assistant/.HA_VERSION
home/home-assistant/.cloud/
home/home-assistant/home-assistant_v2.db
home/home-assistant/home-assistant_v2.db-shm
home/home-assistant/home-assistant_v2.db-wal
home/home-assistant/home-assistant.log
home/home-assistant/home-assistant.log.*
home/home-assistant/ip_bans.yaml
home/home-assistant/known_devices.yaml
home/home-assistant/tts/
home/home-assistant/deps/
home/home-assistant/secrets.yaml
```

#### Secrets

Home Assistant reads the values for `!secret` from the Secret `home-assistant-secrets` in the `home-assistant` namespace. Its key `secrets.yaml` mounts at `/config/secrets.yaml`, and Home Assistant does not start until the Secret exists. Windsor mounts the Secret only when `home.homeassistant.config.secrets` is set. Do not put `secrets.yaml` in the project folder, because a ConfigMap is plaintext. The `.gitignore` above keeps a copy of it out of Git.

Set `home.homeassistant.config.secrets` to a map of secret name to value to have Windsor create the Secret:

```yaml
home:
  homeassistant:
    config:
      secrets:
        latitude: ${secret("home", "location", "latitude")}
        longitude: ${secret("home", "location", "longitude")}
        elevation: "12"
```

Each value is a string, so quote a number. Home Assistant converts the string for `latitude`, `longitude` and `elevation`, and `elevation` MUST be a whole number.

When the value is set, Windsor overwrites a Secret of that name, including one that you made with `kubectl`. If your `blueprint.yaml` declares the same Secret, its `secrets.yaml` key wins. After you remove the value, `windsor apply --prune` or `windsor upgrade` deletes the Secret that Windsor made.

After you change a file or a secret value, run `windsor apply`. Windsor updates the ConfigMap or Secret and restarts Home Assistant.

### Rooms and device names

Put `rooms.yaml` in `home/` in your project (`home.config.path`) to name devices and group them into floors, areas and labels. Windsor creates the ConfigMap `home-rooms` from the file in the `home-assistant` namespace, and in the `automations` namespace when `home.automations.enabled` is `true`. The format and rules are in [`schemas/rooms.schema.json`](schemas/rooms.schema.json). The file is optional; without it the access driver changes nothing.

```yaml
floors:
  - floor_id: upstairs
    name: Upstairs
    level: 1
areas:
  - area_id: loft
    name: Loft
    floor_id: upstairs
labels:
  - label_id: night_light
    name: Night light
devices:
  - device: tuya2mqtt/bulb-6ec519
    name_by_user: Reading lamp
    area_id: loft
    labels: [night_light]
```

The `access-driver` sidecar applies the file to the Home Assistant floor, area, label and device registries when it starts and when the file changes. It sets only the items and fields that the file lists and never deletes. A `device` entry matches the Home Assistant device by its bridge name; an `identifier` entry (`<domain>:<id>`) matches a Home Assistant identifier. When more than one device matches, the driver sets all of them and logs a warning. The sidecar runs from the Home Assistant image, which has PyYAML. Home Assistant makes the ID of a new floor, area or label from its name, so the driver logs a warning when a new item gets an ID other than the one in the file.

To write the first file from the areas that you made in the UI, export the registries:

```bash
kubectl exec -n home-assistant deploy/home-assistant -c access-driver -- python3 /driver/driver.py rooms-export > home/rooms.yaml
```

### Zigbee2MQTT devices and groups

To keep the Zigbee2MQTT device and group names in Git, put `devices.yaml` and `groups.yaml` in `home/zigbee2mqtt` in your project. Windsor creates the ConfigMap `zigbee2mqtt-config` from the files. Each file is a map in the format of the `devices` or `groups` key of the Zigbee2MQTT `configuration.yaml`. A missing file counts as an empty map.

Before each start, an init container merges the two files into `configuration.yaml` on the Zigbee2MQTT volume. For each IEEE address or group ID in your files, each key of your entry replaces the same key on the volume. Devices, groups and keys that only the volume has stay, such as a device that you paired after the last change. The merge does not change other keys, such as the network key, and it fails if a change to one of them would occur. Before it writes, it copies the last file to `configuration.yaml.windsor-backup`. On the first start the volume has no `configuration.yaml` yet, so your names apply from the next start.

After you change a file, run `windsor apply`. Windsor updates the ConfigMap and restarts Zigbee2MQTT, so the merge runs again.

### Move the Zigbee2MQTT volume

This applies to a cluster where `home_assistant.enabled` already runs Zigbee2MQTT in the `home-assistant` namespace. Zigbee2MQTT now runs in the `zigbee2mqtt` namespace, from its own key. The volume holds the Zigbee network key and the device database. If Zigbee2MQTT starts on an empty volume, it makes a new network, and you must pair each device again. Do steps 1 to 5 before you upgrade the blueprint.

1. Tell Flux to keep the old volume claim. Without this annotation, the upgrade deletes the claim and its data.

   ```bash
   kubectl -n home-assistant annotate pvc zigbee2mqtt kustomize.toolkit.fluxcd.io/prune=disabled
   ```

2. Create the new namespace, the new claim, and a pod that receives the data. The pod runs on the node of Zigbee2MQTT, because a `single` volume stays on the node where it is first used. If you set `zigbee2mqtt.storage_class`, add the same value as `storageClassName` to the claim.

   ```bash
   NODE=$(kubectl -n home-assistant get pod -l app.kubernetes.io/name=zigbee2mqtt -o jsonpath='{.items[0].spec.nodeName}')
   IMAGE=$(kubectl -n home-assistant get deploy zigbee2mqtt -o jsonpath='{.spec.template.spec.containers[0].image}')
   kubectl create namespace zigbee2mqtt
   kubectl apply -f - <<EOF
   apiVersion: v1
   kind: PersistentVolumeClaim
   metadata:
     name: zigbee2mqtt
     namespace: zigbee2mqtt
   spec:
     accessModes: [ReadWriteOnce]
     resources:
       requests:
         storage: 1Gi
   ---
   apiVersion: v1
   kind: Pod
   metadata:
     name: zigbee2mqtt-copy
     namespace: zigbee2mqtt
   spec:
     nodeSelector:
       kubernetes.io/hostname: $NODE
     containers:
       - name: copy
         image: $IMAGE
         command: [sleep, "3600"]
         volumeMounts:
           - name: data
             mountPath: /data
     volumes:
       - name: data
         persistentVolumeClaim:
           claimName: zigbee2mqtt
   EOF
   kubectl -n zigbee2mqtt wait --for=condition=Ready pod/zigbee2mqtt-copy --timeout=5m
   ```

3. Copy the data.

   ```bash
   kubectl -n home-assistant exec deploy/zigbee2mqtt -c zigbee2mqtt -- tar -C /app/data -cf - . | kubectl -n zigbee2mqtt exec -i zigbee2mqtt-copy -- tar -C /data -xf -
   ```

4. Compare the two lists of checksums. They MUST be the same. If a file differs only because Zigbee2MQTT wrote to it, do step 3 again.

   ```bash
   kubectl -n home-assistant exec deploy/zigbee2mqtt -c zigbee2mqtt -- sh -c 'cd /app/data && sha256sum configuration.yaml database.db coordinator_backup.json'
   ```

   ```bash
   kubectl -n zigbee2mqtt exec zigbee2mqtt-copy -- sh -c 'cd /data && sha256sum configuration.yaml database.db coordinator_backup.json'
   ```

5. Delete the copy pod. Do not pair or remove devices until the upgrade is done, because the new volume does not get those changes.

   ```bash
   kubectl -n zigbee2mqtt delete pod zigbee2mqtt-copy
   ```

6. Move your values to the new keys, and upgrade:

   | Old value | New value |
   | --- | --- |
   | `home_assistant.enabled`, for Zigbee2MQTT | `home.zigbee2mqtt.enabled: true` |
   | `home_assistant.zigbee2mqtt.gateway` | `home.zigbee2mqtt.gateway` |
   | `home_assistant.zigbee2mqtt.auth_token` | `home.zigbee2mqtt.auth_token` |
   | `home_assistant.zigbee2mqtt.config.files` | `home/zigbee2mqtt/devices.yaml` and `groups.yaml`, in the folder `home.config.path` sets |
   | `home_assistant.storage_class`, for Zigbee2MQTT | `home.zigbee2mqtt.storage_class` |
   | `home_assistant.secret_rotation` | `home.zigbee2mqtt.secret_rotation` |
   | `home_assistant.secret_ttl_days` | `home.zigbee2mqtt.secret_ttl_days` |

   ```bash
   windsor apply
   ```

7. Open the Zigbee2MQTT web UI and check that your devices are there. Then delete the old claim, which you no longer need.

   ```bash
   kubectl -n home-assistant delete pvc zigbee2mqtt
   ```

### MQTT bridge alerts

When `telemetry.metrics.enabled` is not `false`, each enabled bridge adds Prometheus alerts. Each alert has the severity `critical` and fires after 5 minutes.

| Alert | Fires when |
| --- | --- |
| `Zigbee2mqttDown`, `Tuya2mqttDown`, `Lutron2mqttDown` | The Deployment of the bridge has no available replica, or does not exist |
| `Tuya2mqttDisconnected`, `Lutron2mqttDisconnected` | The bridge reports no connection to the MQTT broker |

Zigbee2MQTT exports no metric for its broker connection, so it has no `Disconnected` alert.

### Immich sign-in with OIDC

To let people sign in to Immich with a Core identity provider, set `immich.oidc.enabled` to `true`. The local password login stays, so a person who loses the provider can still sign in.

With the Keycloak that Core hosts (`identity.driver: keycloak`, the default), set `identity.enabled` to `true`. Core registers the `immich` client in the realm and writes its secret to the `immich-oidc` Secret. Do not set `immich.oidc.client_secret` in this mode.

With an external provider (`identity.driver: oidc`), register the client `immich` at the provider. Use the redirect URIs `https://<immich host>/auth/login`, `https://<immich host>/user-settings`, and `app.immich:///oauth-callback`. Then set `identity.oidc.issuer` and `immich.oidc.client_secret`. If the issuer has a private root certificate, add the root to `pki.trusted_cas`.

```yaml
identity:
  enabled: true
  driver: oidc
  oidc:
    issuer: https://keycloak.example.net/realms/platform
immich:
  oidc:
    enabled: true
    client_secret: ${secret(...)}
```

Immich reads its OAuth settings from a configuration file, so the web UI cannot change the OAuth settings. The pod needs the cluster CA and a route to the issuer URL.

Immich sets the role of a new user from the `immich_role` claim, with the value `user` or `admin`. The client that Core registers maps only the `groups` claim. To make a group an Immich admin, map `immich_role` in the realm or at your provider, for example with a mapper that sets `admin` for the members of `identity.admin_group`.

## What Core provides

Home does not rebuild these layers. Each app uses them.

- Storage: the `csi` layer gives the StorageClasses. An app asks for a class by name.
- Certificates: the `pki` layer gives named issuers.
- Names: the `dns` layer gives private zones, and the `gateway` layer gives an `internal` Gateway. Each app publishes an HTTPRoute to it.

## Limits at v0.1.0

Home v0.1.0 ships with these limits. Each limit stays until Core adds the capability.

- No NFS driver. An app cannot keep its data on a NAS. Each app uses the `single` or `replicated` StorageClass of Core, which keeps the data on the disks of the cluster nodes.
- No backup path. Nothing copies the data of an app out of the cluster, so when you lose a volume, you lose its data. The next section shows the data that a home cannot recreate.
- No remote access. Home publishes each app on the `internal` gateway only, so you can open an app only from the home network. To get access from outside, use your own solution.
- No UPS shutdown. When the power fails, the nodes stop without a clean shutdown, and an app can lose the data that it did not write to disk.

### Where each app keeps its data

Each app keeps its data on PersistentVolumeClaims in its namespace. The `storage_class` key of the app, such as `jellyfin.storage_class`, sets the StorageClass of each claim to `single` or `replicated`. When the key is unset, a claim uses the default StorageClass of the cluster.

| App | Namespace | PVC | Mount path | Data | Can you recreate it? |
| --- | --- | --- | --- | --- | --- |
| Home Assistant | `home-assistant` | `home-assistant` | `/config` | Configuration, automations, and history | No |
| Zigbee2MQTT | `zigbee2mqtt` | `zigbee2mqtt` | `/app/data` | Zigbee network settings and paired devices | No. You must pair each device again. |
| Jellyfin | `jellyfin` | `jellyfin-config` | `/config` | Users, libraries, and watch history | No |
| Jellyfin | `jellyfin` | `jellyfin-cache` | `/cache` | Transcodes and images | Yes |
| Jellyfin | `jellyfin` | `jellyfin-media` | `/media` | Media files | Only from your own copy |
| Immich | `app-immich` | `immich-library` | `/data` | Photos and videos | No |
| Immich | `app-immich` | `immich-db-1` | | Albums, people, and photo metadata, in the `immich-db` PostgreSQL cluster | No |
| Immich | `app-immich` | `immich-model-cache` | `/cache` | Machine learning models | Yes. Immich downloads them again. |
| Frigate | `frigate` | `frigate-config` | `/config` | Event database | No |
| Frigate | `frigate` | `frigate-media` | `/media/frigate` | Recordings, clips, and snapshots | No |

tuya2mqtt has no volume. Its device list is in `home.tuya2mqtt.devices` in `values.yaml`.

lutron2mqtt has no volume. Its hub address and fingerprint are in `home.lutron2mqtt` in `values.yaml`, and the pairing files are in the `lutron2mqtt-pairing` Secret.
