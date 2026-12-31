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
| [SMB share](smb-share.md) | `jellyfin` | `jellyfin-media` | `/media` | The Jellyfin library, served over SMB | Only from your own copy |
| Immich | `app-immich` | `immich-library` | `/data` | Photos and videos | No |
| Immich | `app-immich` | `immich-db-1` | | Albums, people, and photo metadata, in the `immich-db` PostgreSQL cluster | No |
| Immich | `app-immich` | `immich-model-cache` | `/cache` | Machine learning models | Yes. Immich downloads them again. |
| Frigate | `frigate` | `frigate-config` | `/config` | Event database, users, and the admin password | No |
| Frigate | `frigate` | `frigate-media` | `/media/frigate` | Recordings, clips, and snapshots | No |

Flux does not delete the Home Assistant and Zigbee2MQTT claims when you turn those two apps off. The Jellyfin, ripper, Immich and Frigate claims have no such protection. See [Keep the volumes when the Kustomization changes](home-assistant.md#keep-the-volumes-when-the-kustomization-changes) for how to delete them.

## Update Jellyfin from 10.x to 12

Jellyfin 12 changes the database, so the only way back to 10.x is a restore of `jellyfin-config`. Before the update, do these steps:

1. Remove the plugins that you installed from a repository.
2. Rename any users whose names differ only in case.
3. Make sure that the config and cache volumes each have 2 GiB free. Jellyfin does not start with less.
4. Stop Jellyfin, because a copy of a running database can be corrupt. Suspend Flux first, or it starts Jellyfin again. `kubectl get kustomization -n windsor-system` shows the name of the Jellyfin Kustomization.

   ```bash
   flux suspend kustomization jellyfin-install -n windsor-system
   kubectl scale -n jellyfin deploy/jellyfin --replicas=0
   kubectl wait -n jellyfin --for=delete pod -l app=jellyfin --timeout=5m
   ```

5. Copy the volume through a temporary pod:

   ```bash
   kubectl apply -f - <<'EOF'
   apiVersion: v1
   kind: Pod
   metadata:
     name: jellyfin-backup
     namespace: jellyfin
   spec:
     securityContext:
       runAsUser: 1000
       runAsGroup: 1000
     containers:
       - name: backup
         image: docker.io/jellyfin/jellyfin:10.10.7@sha256:7ae36aab93ef9b6aaff02b37f8bb23df84bb2d7a3f6054ec8fc466072a648ce2
         command: ["sleep", "3600"]
         volumeMounts:
           - name: config
             mountPath: /config
             readOnly: true
     volumes:
       - name: config
         persistentVolumeClaim:
           claimName: jellyfin-config
   EOF
   kubectl wait -n jellyfin --for=condition=Ready pod/jellyfin-backup --timeout=5m
   kubectl exec -n jellyfin jellyfin-backup -- tar -C /config -czf - . > jellyfin-config.tar.gz
   kubectl delete pod -n jellyfin jellyfin-backup
   ```

6. Resume Flux, which starts Jellyfin again, and then update:

   ```bash
   flux resume kustomization jellyfin-install -n windsor-system
   ```

The first start migrates the database, and the pod is not ready until the migration ends. After that, run a full library scan from **Dashboard** > **Libraries** > **Scan All Libraries**. Jellyfin 12 also turns off legacy authorization and removes the `/emby` and `/mediabrowser` routes, so an old client app can stop working.

tuya2mqtt has no volume. Its device list is in `home.tuya2mqtt.devices` in `values.yaml`.

lutron2mqtt has no volume. Its hub address and fingerprint are in `home.lutron2mqtt` in `values.yaml`, and the pairing files are in the `lutron2mqtt-pairing` Secret.
