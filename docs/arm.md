# Automatic Ripping Machine

[Automatic Ripping Machine](https://github.com/automatic-ripping-machine/automatic-ripping-machine) (ARM) rips a disc that you put in an optical drive and writes the result to the Jellyfin media volume. The app is off by default.

## Design choices

**Namespace and volume.** ARM runs in the `jellyfin` namespace, because a PersistentVolumeClaim cannot leave its namespace. It mounts `jellyfin-media` at `/home/arm/media/completed`. Jellyfin mounts the same volume at `/media`.

**Where ARM runs.** `jellyfin.arm.node_selector` selects the node that has the drive. What Jellyfin does depends on the access mode of the `jellyfin-media` volume, which `jellyfin.media_access_mode` sets.

- `ReadWriteOnce` (the default) lets only pods on one node mount the volume. The ARM component adds `jellyfin.arm.node_selector` to the Jellyfin Deployment, so both pods run on the drive node. That node needs the Intel GPU that Jellyfin requests.
- `ReadWriteMany` lets pods on different nodes mount the volume. The component does not touch the Jellyfin Deployment, so Jellyfin stays on a GPU worker and ARM runs on the node with the drive, such as a Raspberry Pi. The volume needs a StorageClass that supports `ReadWriteMany`, which `jellyfin.media_storage_class` names. Core has no such class yet, so you supply one, such as an NFS class from the NFS CSI driver. Do not use the Core SMB share for this: it serves clients on the LAN and gives a pod no mount.

The access mode and class of a bound claim are immutable, and the facet cannot see the cluster. Setting `jellyfin.media_access_mode` on a library that already exists makes the Flux apply of the `jellyfin` Kustomization fail until you replace the claim. To switch an existing library from `ReadWriteOnce` to `ReadWriteMany`, create the new claim, copy the media, and delete the old claim. See [Keep the volumes when the Kustomization changes](home-assistant.md#keep-the-volumes-when-the-kustomization-changes).

**Files on a shared volume.** An NFS volume ignores `fsGroup`. ARM writes as user and group 1000, the same as Jellyfin, so the NFS export MUST keep that ownership and MUST NOT squash it to another user. Check that Jellyfin reads the first rip.

**Privilege.** The pod runs one privileged container. A container that is not privileged cannot open a block device, because the device cgroup blocks it, and a capability does not change that. Core exposes a device through its device plugin, but that plugin only lists USB serial devices. The `jellyfin` namespace therefore enforces Pod Security `privileged` while ARM is on, so every pod in it can run privileged. The audit and warn levels stay at `baseline`, so a violation by another pod stays visible in the audit log. A `hostPath` volume of type `BlockDevice` at `jellyfin.arm.device` keeps the pod in `ContainerCreating` until the node has the drive. The init container and Jellyfin keep their restricted settings.

The namespace setting does not depend on the node, so a drive node on the edge changes nothing there. The privileged container sees every device of the node it runs on. On a shared drive node, such as a Raspberry Pi that runs other pods, ARM has root-equivalent access to that node. Keep the drive node for ARM, and add a taint with `jellyfin.arm.tolerations` if other pods MUST NOT run there. A node that has no drive keeps the pod in `ContainerCreating`.

**Architecture.** The pinned ARM image is a multi-architecture index with `amd64`, `arm64`, and `arm` entries, so an arm64 node pulls a matching image. The init container uses the same image. The Pi MUST have the NFS client that the storage class needs. Windsor checks none of this, and the repository has no test on a Raspberry Pi. Nothing in this app has run on arm64 hardware yet.

**Scratch space.** Raw and transcoded files go to two `emptyDir` volumes on the node disk, each limited to `jellyfin.arm.scratch_size`. They never fill the library volume. Kubernetes evicts the pod when a scratch volume passes its limit.

**Settings.** The volume `arm-data` holds the ARM home directory, database, logs, and `arm.yaml`. An init container copies the default `arm.yaml` to the volume when the file is absent, and then writes each API key that you set.

**Web UI.** The route is `arm.<dns.private_domain>` on the internal gateway, with the certificate of that gateway. `jellyfin.arm.hostname` sets another name under the private domain. The ARM default login is `admin` with the password `password`. Change it at first sign-in.

## Folder layout

ARM writes a finished movie as `Title (Year)` below the completed path. ARM chooses the folder names under that path, and arm.yaml cannot rename them. In Jellyfin, add each library with the matching ARM folder as its path, such as `/media/movies`. Check the folder names on the volume after the first rip.

## Turn it on

1. Pass the drive to one worker VM as a USB device. In loft, add an entry to `passthrough` of the worker, as for the Zigbee dongle. Find the id on the NUC with `lsusb`. The VM sees the drive as `/dev/sr0`.
2. Set the values in `values.yaml`:

```yaml
jellyfin:
  enabled: true
  arm:
    enabled: true
    node_selector:
      kubernetes.io/hostname: worker-1
    makemkv_key: ${secret("arm", "makemkv_key")}
    omdb_api_key: ${secret("arm", "omdb_api_key")}
```

Use your own secret references for the keys. Do not put a key in the repository. `jellyfin.arm.tmdb_api_key` works the same way. ARM uses a metadata key to find the title and year of a disc.

The USB id is the `vendor:product` pair that `lsusb` prints for the drive. It depends on the drive model, so this app cannot name it.

To run ARM on a node other than the Jellyfin node, such as a Raspberry Pi, share the media volume. The class name is an example. Add `jellyfin.arm.tolerations` when the Pi has a taint.

```yaml
jellyfin:
  enabled: true
  media_access_mode: ReadWriteMany
  media_storage_class: nfs
  arm:
    enabled: true
    node_selector:
      kubernetes.io/hostname: rpi-1
    tolerations:
      - key: node-role.kubernetes.io/edge
        operator: Exists
        effect: NoSchedule
```

A bare-metal Pi needs no USB passthrough. Set `jellyfin.arm.device` to the name of the drive on that node, which is `/dev/sr0` for the first drive.

## Limits

- ARM finds a disc through udev. This app does not test that detection inside the pod. If ARM does not start on a disc, start the rip from the web UI.
- A MakeMKV rip needs the SCSI generic device of the drive, such as `/dev/sg0`. The privileged container sees every device of the node.
- Do not run a second ARM pod. The volume has one ARM writer.
- With `ReadWriteMany`, the throughput of a rip to the library depends on the network between the Pi and the storage server.
