# Where each app keeps its data

Each app keeps its data on PersistentVolumeClaims in its namespace. The `storage_class` key of the app, such as `jellyfin.storage_class`, sets the StorageClass of each claim to `single` or `replicated`. When the key is unset, a claim uses the default StorageClass of the cluster.

Jellyfin has two more keys for its `jellyfin-media` volume. `jellyfin.media_size` sets the size as a Kubernetes quantity, such as `100Gi`, and an unset key keeps `500Gi`. `jellyfin.media_storage_class` sets the StorageClass to any class name, such as `bulk`, and the other Jellyfin claims stay on `jellyfin.storage_class`. A claim keeps its class after creation, so set both keys before the first apply.

| App | Namespace | PVC | Mount path | Data | Can you recreate it? |
| --- | --- | --- | --- | --- | --- |
| Home Assistant | `home-assistant` | `home-assistant` | `/config` | Configuration, automations, and history | No |
| Zigbee2MQTT | `zigbee2mqtt` | `zigbee2mqtt` | `/app/data` | Zigbee network settings and paired devices | No. You must pair each device again. |
| Jellyfin | `jellyfin` | `jellyfin-config` | `/config` | Users, libraries, and watch history | No |
| Jellyfin | `jellyfin` | `jellyfin-cache` | `/cache` | Transcodes and images | Yes |
| Jellyfin | `jellyfin` | `jellyfin-media` | `/media` | Media files | Only from your own copy |
| Ripper | `jellyfin` | `ripper-data` | `/home/arm`, `/etc/arm/config` | The ripper database, settings, and logs | No |
| Ripper | `jellyfin` | `jellyfin-media` | `/home/arm/media/completed` | Finished rips, in the Jellyfin library | Only from your own copy |
| Immich | `app-immich` | `immich-library` | `/data` | Photos and videos | No |
| Immich | `app-immich` | `immich-db-1` | | Albums, people, and photo metadata, in the `immich-db` PostgreSQL cluster | No |
| Immich | `app-immich` | `immich-model-cache` | `/cache` | Machine learning models | Yes. Immich downloads them again. |
| Frigate | `frigate` | `frigate-config` | `/config` | Event database, users, and the admin password | No |
| Frigate | `frigate` | `frigate-media` | `/media/frigate` | Recordings, clips, and snapshots | No |

Flux does not delete the Home Assistant and Zigbee2MQTT claims when you turn those two apps off. The Jellyfin, ripper, Immich and Frigate claims have no such protection. See [Keep the volumes when the Kustomization changes](home-assistant.md#keep-the-volumes-when-the-kustomization-changes) for how to delete them.

tuya2mqtt has no volume. Its device list is in `home.tuya2mqtt.devices` in `values.yaml`.

lutron2mqtt has no volume. Its hub address and fingerprint are in `home.lutron2mqtt` in `values.yaml`, and the pairing files are in the `lutron2mqtt-pairing` Secret.
