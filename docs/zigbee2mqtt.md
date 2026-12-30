# Zigbee2MQTT

## Zigbee2MQTT devices and groups

To keep the Zigbee2MQTT device and group names in Git, put `devices.yaml` and `groups.yaml` in `home/zigbee2mqtt` in your project. Windsor creates the ConfigMap `zigbee2mqtt-config` from the files. Each file is a map in the format of the `devices` or `groups` key of the Zigbee2MQTT `configuration.yaml`. A missing file counts as an empty map.

Before each start, an init container merges the two files into `configuration.yaml` on the Zigbee2MQTT volume. For each IEEE address or group ID in your files, each key of your entry replaces the same key on the volume. Devices, groups and keys that only the volume has stay, such as a device that you paired after the last change. The merge does not change other keys, such as the network key, and it fails if a change to one of them would occur. Before it writes, it copies the last file to `configuration.yaml.windsor-backup`. On the first start the volume has no `configuration.yaml` yet, so your names apply from the next start.

Each device name MUST be `home/<name>` or `secure/<name>`, where `<name>` has no `/`. Each group name MUST be `home/<name>`. The zone is the first level of the topic after `zigbee2mqtt/`, and the MQTT broker grants clients access by zone. Routines, the panel, and Home Assistant can write `zigbee2mqtt/home/<name>/set`. Routines and Home Assistant can also write `zigbee2mqtt/home/<name>/get`, and Home Assistant can write [the topics with a property or an endpoint](mqtt-bridges.md#home-assistant-grants). None of these clients can write the `secure` zone, a device that has only its IEEE address as a name, or the `zigbee2mqtt/bridge/request/` topics that change the Zigbee network. Put a lock, a garage door opener, an alarm panel, or a keypad in `secure`; put every other device in `home`. If a name in `devices.yaml` or `groups.yaml` breaks these rules, the merge fails and Zigbee2MQTT does not start.

When you upgrade, rename every device and group in `devices.yaml` and `groups.yaml` before you apply, or Zigbee2MQTT does not start. The merge renames only the devices that your files list. A device that exists only on the volume keeps its old name, and routines and the panel cannot control it. List each such device in `devices.yaml` with its IEEE address and a `home/` or `secure/` name.

After you change a file, run `windsor apply`. Windsor updates the ConfigMap and restarts Zigbee2MQTT, so the merge runs again.

## Place devices in zones

A placement check runs in the `placement` container of the `zigbee2mqtt` pod. It uses the `zigbee2mqtt` MQTT user. It reads `zigbee2mqtt/bridge/devices` each time Zigbee2MQTT publishes it, which happens after a join, an interview, and a rename.

The check skips the coordinator, each device with an unfinished interview, and each device that Zigbee2MQTT has no definition for, because the check cannot read its capabilities. It renames each other device with `homeassistant_rename` off:

- A device with a `lock` expose or a `pin_code` expose goes to `secure/<name>`, even when its name starts with `home/`. A device with a model that you list in `home.zigbee2mqtt.secure_models` also goes to `secure`.
- A device that has no zone and no such expose goes to `home/<name>`. A device with no name yet gets its IEEE address as the name.
- A device in `secure` MUST NOT move to `home`. Rename it in the Zigbee2MQTT web UI.

A device that moves to `secure` also leaves each group, and Zigbee2MQTT stops its Home Assistant discovery. Each move is a WARN line with the device, the old and new name, and the cause.

## Zigbee2MQTT global settings

The Deployment sets the global settings that Home Assistant discovery needs as `ZIGBEE2MQTT_CONFIG_*` environment variables, which take precedence over `configuration.yaml`. It always sets `homeassistant.enabled` to `true` and `advanced.last_seen` to `ISO_8601`, so each device appears in Home Assistant with a timestamp it can read. It also sets `availability.enabled` to `true`, so Zigbee2MQTT publishes the online or offline state of each device, and Home Assistant shows a device that Zigbee2MQTT cannot reach as unavailable. The channel, PAN ID and network key stay in `configuration.yaml` on the volume.

An install whose `configuration.yaml` turns off `homeassistant.enabled` or `availability.enabled` turns it on after you upgrade, because the variable overrides the file. To keep it off, patch the Deployment in your context.

A context that patches these variables into the Deployment can remove the patch.

## Move the Zigbee2MQTT volume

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
