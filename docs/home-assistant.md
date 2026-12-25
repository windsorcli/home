# Home Assistant

## Home Assistant recorder database

When `database.postgres.enabled` is `true` in Core, Home Assistant keeps its history in a CloudNativePG `Cluster` named `home-assistant-db` instead of a SQLite file. The cluster has 3 instances on separate nodes when `topology` is `ha`, otherwise 1. Each volume is 10Gi by default (`home.homeassistant.database.size`) on the `single` StorageClass, because CloudNativePG replicates the data. Set `home.homeassistant.database.enabled` to `false` to keep SQLite.

The pod gets the URL in `HOME_ASSISTANT_DB_URL`, from the `home-assistant-db-app` Secret through the `home-assistant-db-rw` Service. When the project has no `configuration.yaml`, the `project-files` init container adds `recorder` to the one on the volume. When the project has one, add it yourself:

```yaml
recorder:
  db_url: !env_var HOME_ASSISTANT_DB_URL
```

The new database starts empty. The old history stays in `home-assistant_v2.db` on the volume and is not imported. Set `enabled` to `false` to go back to it.

`home.homeassistant.config_size` sets the size of the config volume, 5Gi by default. Home Assistant has no `storage_class` value. With `topology: ha` and the `mayastor` or `longhorn` driver, its volume uses the `replicated` class. Otherwise it uses the default class of the cluster.

To give Home Assistant another host name, such as the bare private domain, set `home.homeassistant.domain`. The value MUST be `dns.private_domain` or one label under it. Home Assistant also keeps `home-assistant.<dns.private_domain>`.

## Failover after a node failure

Home Assistant runs as one pod with a `ReadWriteOnce` config volume. When its node fails, Kubernetes marks the node `not-ready` or `unreachable`, waits `home.homeassistant.failover_seconds` (30 by default), then evicts the pod. The scheduler starts a new pod on another node. Home Assistant is unavailable from the node failure until the new pod is ready, which takes the toleration, the node monitor grace period (40 s by default in kube-controller-manager), and the volume move below.

The `ReadWriteOnce` volume can attach to one node. The new pod waits until the volume is detached from the failed node. With the `replicated` StorageClass (`topology: ha` and the `mayastor` or `longhorn` driver), the driver can attach another replica, so the pod starts without the 6-minute wait below. With a single-replica class, the data lives on the failed node, so the pod stays `Pending` until that node returns.

For a node that stays down, the attach-detach controller waits 6 minutes before it force-detaches the volume. To skip the wait, confirm that the node is off and add the out-of-service taint:

```bash
kubectl taint nodes <node> node.kubernetes.io/out-of-service=nodeshutdown:NoExecute
```

Kubernetes then deletes the pods on the node and detaches their volumes at once. Remove the taint after the node rejoins.

A lower `failover_seconds` moves the pod sooner but also evicts it after a short network loss.

## Home Assistant access for other apps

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

A claim can also list Home Assistant event types in `spec.events`. The driver relays these types to MQTT only for a claim in the namespace `automations`. Refer to [Home Assistant events](automations.md#home-assistant-events). A claim with events also has a `Relay` condition with one of these reasons: `Relaying`, `RelayDisconnected`, `RelayUnavailable` or `NotRelayed`.

These tokens and the driver have these risks:

- A `control` token can call each service on each entity. A thief can use it from a pod, and from the home network through the `internal` gateway.
- A `read` token can read the state of each entity. It can also call a service that has no entity target, such as `notify`.
- The token goes over the pod network as plain text.
- Any namespace with the label can get a `control` token. Only label the namespaces of apps that you trust with your home.
- The driver's ClusterRole grants `get`, `create` and `update` on Secrets in every namespace. Only the driver mounts a service account token in the Home Assistant pod.
- The driver's admin user can do all that an admin can do. Its token is only in the memory of the Home Assistant pod.

## Home Assistant access to MQTT

Home Assistant signs in to the broker as the `MQTTUser` named `homeassistant`. It reads and writes `homeassistant/#` for discovery, and it writes `homeassistant-events/#`. It borrows the topics of the bridges, Frigate and the secure gate, and the status and controls of the routines. [Home Assistant grants](mqtt-bridges.md#home-assistant-grants) lists the filters for each app.

Home Assistant has no grant for the room actions of the panel, `panel/action/<name>`. Use a routine for them.

The `homeassistant` user has `consumer: false`, so the `exports.subscribe` and `exports.publish` lists of an `MQTTUser` do not give it access. This includes each `MQTTUser` that you add yourself. To let Home Assistant use the topics of another app, change two resources:

1. In the `MQTTUser` of the app, add an entry with the namespace `home-assistant` to `exports.borrowers`. List the filters in its `subscribe` and `publish`.
2. Patch the `homeassistant` user to add the same filters to its own `subscribe` and `publish`.

Do not add a filter to the `homeassistant` user before the app has the entry, because the broker refuses the whole user when one filter has no grant.

An `MQTTUser` can have 64 `subscribe` filters. Your filters, the filters of the apps and the filters of the routines use the same 64:

- Home Assistant uses 1 for `homeassistant/#`, and 1 for each bridge, Frigate and the secure gate that is on. This is 7 when all of them are on.
- Each routine that Home Assistant can control uses 2. Windsor adds them for 4 routines at a time, so 1 to 4 routines use 8 filters, and 25 to 28 routines use 56.

With all the apps on, you can add 49 filters when you have 1 to 4 routines, but only 1 when you have 25 to 28. The facet does not count the filters that you add, so composition passes when the total is more than 64. The Kubernetes API then refuses the `homeassistant` user, and the apply of the `home` layer fails. To make room, remove enough routines to use one block of 4 less, or set `home.automations.discovery.enabled` to `false`, which removes the routine filters.

## Keep the volumes when the Kustomization changes

The `home-assistant` and `zigbee2mqtt` claims and their Namespaces have the annotation `kustomize.toolkit.fluxcd.io/prune: disabled`. Flux never deletes an object with this annotation, even when it leaves the inventory of a Kustomization. The Namespaces need it too, because deleting a Namespace deletes the claims in it. The volumes have the reclaim policy `Delete`, so a deleted claim also deletes the Home Assistant state and the Zigbee2MQTT network key. The Mosquitto volume is in `core`, which MUST set the same annotation.

### Upgrade a cluster that has `home-assistant-resources`

An older blueprint put the claims in the Kustomization `home-assistant-resources`, and a live cluster moved them to `home-assistant-install`. The current home layer compiles to `home-install` and `home-resources`, so use the names that `kubectl get kustomization -n windsor-system` shows on your cluster. On a cluster that still has the old Kustomization, do these steps before `windsor upgrade`:

1. Annotate each claim, so that the prune of the old Kustomization keeps it.

   ```bash
   kubectl -n home-assistant annotate pvc home-assistant kustomize.toolkit.fluxcd.io/prune=disabled
   kubectl -n zigbee2mqtt annotate pvc zigbee2mqtt kustomize.toolkit.fluxcd.io/prune=disabled
   ```

   Annotate the Namespaces `home-assistant` and `zigbee2mqtt` the same way. If Mosquitto has a claim in your cluster, annotate it and its Namespace too.

2. Run `windsor apply kustomize` and check that the Kustomization that owns the claims is Ready. It is `home-assistant-install` on a cluster with the old names, or `home-install` with the current layer. It takes over each object of the old inventory and keeps the same volumes. Check that the label `kustomize.toolkit.fluxcd.io/name` of each claim names that Kustomization, with `kubectl -n home-assistant get pvc home-assistant --show-labels`. `windsor apply kustomize` does not prune a Kustomization, so `home-assistant-resources` stays with `Ready=False`.

3. Run `windsor upgrade`, or delete `home-assistant-resources` by hand. Check that each claim is still there and `Bound`.

Move each context patch from `contexts/<name>/patches/home-assistant-resources/` to `contexts/<name>/patches/home-assistant-install/`. Flux ignores a patch in the old folder after the objects move.

### Delete the data on purpose

Set `home.homeassistant.enabled` to `false`, or remove the app from the context, and Flux prunes the workloads but not the annotated Namespaces and claims. The data stays. To delete it, run these commands after you apply the change:

```bash
kubectl delete namespace home-assistant
kubectl delete namespace zigbee2mqtt
```

This deletes each object in the Namespaces, such as the Secrets and the recorder database, and you cannot recover the data. Delete only the claims instead with `kubectl -n <namespace> delete pvc <name>`. When you turn the app on again before you delete a claim, the new pod mounts the old data. These steps are not tested on a cluster.

## Home Assistant custom integrations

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

The `# renovate:` comment above `version` lets Renovate open a PR for each new release. The repository that holds `values.yaml` MUST have a Renovate regex manager that reads the comment, such as the "Parse non-helm renovate annotations" manager in [`.github/renovate.json`](../.github/renovate.json).

## Home Assistant config

The `home` folder of your project holds the config that Windsor pins for all the apps:

```text
home/
  home-assistant/   configuration.yaml, packages/, dashboards/, automations.yaml, scripts.yaml, scenes.yaml
  zigbee2mqtt/      devices.yaml, groups.yaml
  routines/         *.py
  rooms.yaml
```

To use another folder, set `home.config.path`. A context can set its own, such as `home/staging`. The folder MUST be in the project and MUST NOT be under `contexts/`.

At each `windsor apply`, the files that the project lists replace the same files in the app. Files that the project does not list stay as the UI wrote them.

| Project file | ConfigMap | In the pod | Rule |
| --- | --- | --- | --- |
| `home/home-assistant/packages/*.yaml` | `home-assistant-packages` | `/config/packages`, read-only | Always the project files |
| `home/home-assistant/dashboards/*.yaml` | `home-assistant-dashboards` | `/config/dashboards`, read-only | Always the project files |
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

### Dashboards

Put a YAML dashboard in `home/home-assistant/dashboards/`, such as `home.yaml`. A project with no dashboards deploys with an empty ConfigMap. Register each file under `lovelace: dashboards:` in the project `configuration.yaml`, with a `filename` relative to `/config`:

```yaml
lovelace:
  dashboards:
    dashboard-home:
      mode: yaml
      title: Home
      icon: mdi:home
      show_in_sidebar: true
      filename: dashboards/home.yaml
```

The key of each dashboard MUST contain a hyphen.

### Copy the UI state into the project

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

### Move from a stock `/config`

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

### Secrets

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

## Rooms and device names

Put `rooms.yaml` in `home/` in your project (`home.config.path`) to name devices and group them into floors, areas and labels. Windsor creates the ConfigMap `home-rooms` from the file in the `home-assistant` namespace, and in the `automations` namespace when `home.automations.enabled` is `true`. The format and rules are in [`schemas/rooms.schema.json`](../schemas/rooms.schema.json). The file is optional; without it the access driver changes nothing.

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
