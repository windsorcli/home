# Home

Home is a Windsor blueprint for the apps that a household runs. It uses [Core](https://github.com/windsorcli/core) as a source. Core brings up the Kubernetes platform. Home adds one opt-in facet for each app.

Home is planned. It is not ready for use. The name `home` is a working title and can change before the first public release.

Open source under [MPL 2.0](LICENSE). The licence covers the files of this repo only. Each app that Home deploys keeps its own licence. Drive Home with the [Windsor CLI](https://github.com/windsorcli/cli).

## Apps in v1

Each app is off until you turn it on in `values.yaml`.

| Facet | App | Value key |
| --- | --- | --- |
| `app-home-assistant` | [Home Assistant](https://www.home-assistant.io), with Mosquitto and Zigbee2MQTT | `home_assistant` |
| `app-jellyfin` | [Jellyfin](https://jellyfin.org) | `jellyfin` |
| `app-immich` | [Immich](https://immich.app) | `immich` |
| `app-frigate` | [Frigate](https://frigate.video) | `frigate` |

The facets are placeholders. They declare the `enabled` key of each app and no workloads yet.

To give Home Assistant another host name, such as the bare private domain, set `home_assistant.domain`. The value MUST be `dns.private_domain` or one label under it. Home Assistant also keeps `home-assistant.<dns.private_domain>`.

### Home Assistant custom integrations

To install a custom integration, add its GitHub repository and a release tag to `home_assistant.custom_components`:

```yaml
home_assistant:
  custom_components:
    - repo: make-all/tuya-local
      # renovate: datasource=github-releases depName=make-all/tuya-local package=make-all/tuya-local
      version: 2026.11.2
```

An init container downloads the source archive of each tag from GitHub. It copies each `custom_components/<domain>` directory of the archive into `/config/custom_components/<domain>` and replaces the directory that is there. If a download or an extract fails, the init container fails and Home Assistant does not start. GitHub can move a tag, so the archive of a tag can change. To fail on a changed archive, set `sha256` to the SHA-256 digest of the archive. Renovate does not update `sha256`, so update it with each new `version`.

The init container records the directories that it installs in `/config/.custom_components.json`. When you remove an entry from the list, it removes the directories of that entry. It does not change other directories, such as the ones that you install by hand or with HACS. When the list is empty, the Deployment has no init container for custom integrations, so the last directories stay. Remove them by hand.

The `# renovate:` comment above `version` lets Renovate open a PR for each new release. The repository that holds `values.yaml` MUST have a Renovate regex manager that reads the comment, such as the "Parse non-helm renovate annotations" manager in [`.github/renovate.json`](.github/renovate.json).

### Home Assistant config

To keep the Home Assistant config in Git, set `home_assistant.config.enabled` to `true`. Then add a kustomization of your own that creates these objects in the `home-assistant` namespace:

| Kind | Name | Key | Mount |
| --- | --- | --- | --- |
| ConfigMap | `home-assistant-config` | `configuration.yaml` | `/config/configuration.yaml` |
| Secret | `home-assistant-secrets` | `secrets.yaml` | `/config/secrets.yaml` |
| ConfigMap | `home-assistant-packages` | one file for each package | `/config/packages` |

The ConfigMap and the Secret are required, and Home Assistant does not start until both exist. The packages ConfigMap is optional. Each mount is read-only, so changes from the UI to these files fail. The other files on the volume, such as `.storage`, stay.

Home Assistant reads the files only at start. To restart it when a file changes, set `home_assistant.config.checksum` to a hash of the files. Each new value restarts the pod.

### Zigbee2MQTT devices and groups

To keep the Zigbee2MQTT device and group names in Git, set `home_assistant.zigbee2mqtt.config.enabled` to `true`. Then add a kustomization of your own that creates the ConfigMap `zigbee2mqtt-config` in the `home-assistant` namespace, with the keys `devices.yaml` and `groups.yaml`. Each file is a map in the format of the `devices` or `groups` key of the Zigbee2MQTT `configuration.yaml`. A missing key counts as an empty map.

Before each start, an init container merges the two files into `configuration.yaml` on the Zigbee2MQTT volume. For each IEEE address or group ID in your files, each key of your entry replaces the same key on the volume. Devices, groups and keys that only the volume has stay, such as a device that you paired after the last change. The merge does not change other keys, such as the network key, and it fails if a change to one of them would occur. Before it writes, it copies the last file to `configuration.yaml.windsor-backup`. On the first start the volume has no `configuration.yaml` yet, so your names apply from the next start.

To merge again when a file changes, set `home_assistant.zigbee2mqtt.config.checksum` to a hash of the files. Each new value restarts the pod.

### Immich sign-in with OIDC

To let people sign in to Immich with a Core identity provider, set `immich.oidc.enabled` to `true`. The local password login stays, so a person who loses the provider can still sign in.

With the Keycloak that Core hosts (`identity.driver: keycloak`, the default), set `identity.enabled` to `true`. A Job in the `immich` namespace creates the `immich` client in the realm and writes its secret to the `immich-oidc` Secret. The Job does not change a client that exists. If you delete the client in Keycloak, run the Job again. Do not set `immich.oidc.client_secret` in this mode.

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

Immich sets the role of a new user from the `immich_role` claim, with the value `user` or `admin`. The Job maps only the `groups` claim. To make a group an Immich admin, map `immich_role` in the realm or at your provider, for example with a mapper that sets `admin` for the members of `identity.admin_group`.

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
| Zigbee2MQTT | `home-assistant` | `zigbee2mqtt` | `/app/data` | Zigbee network settings and paired devices | No. You must pair each device again. |
| Mosquitto | `home-assistant` | `mosquitto` | `/mosquitto/data` | Retained MQTT messages | Yes. The clients publish them again. |
| Jellyfin | `jellyfin` | `jellyfin-config` | `/config` | Users, libraries, and watch history | No |
| Jellyfin | `jellyfin` | `jellyfin-cache` | `/cache` | Transcodes and images | Yes |
| Jellyfin | `jellyfin` | `jellyfin-media` | `/media` | Media files | Only from your own copy |
| Immich | `app-immich` | `immich-library` | `/data` | Photos and videos | No |
| Immich | `app-immich` | `immich-db-1` | | Albums, people, and photo metadata, in the `immich-db` PostgreSQL cluster | No |
| Immich | `app-immich` | `immich-model-cache` | `/cache` | Machine learning models | Yes. Immich downloads them again. |
| Frigate | `frigate` | `frigate-config` | `/config` | Event database | No |
| Frigate | `frigate` | `frigate-media` | `/media/frigate` | Recordings, clips, and snapshots | No |

tuya2mqtt has no volume. Its device list is in `home_assistant.tuya2mqtt.devices` in `values.yaml`.
