# Automatic Ripping Machine

[Automatic Ripping Machine](https://github.com/automatic-ripping-machine/automatic-ripping-machine) (ARM) rips a disc that you put in an optical drive and writes the result to the Jellyfin media volume. This repository calls the app the ripper, because ARM is also the name of a processor architecture. The app is off by default.

## Design choices

**Namespace and volume.** The ripper runs in the `jellyfin` namespace, because a PersistentVolumeClaim cannot leave its namespace. It mounts `jellyfin-media` at `/home/arm/media/completed`. Jellyfin mounts the same volume at `/media`.

**Where the ripper runs.** `jellyfin.ripper.node` is the hostname of the node that has the drive. What Jellyfin does depends on `jellyfin.media_storage_class`.

- Unset (the default), the `jellyfin-media` volume is `ReadWriteOnce`, so only pods on one node mount it. The ripper component pins the Jellyfin Deployment to `jellyfin.ripper.node` too, so both pods run on the drive node. That node needs the Intel GPU that Jellyfin requests.
- Set, the volume is `ReadWriteMany` with that StorageClass. The component does not touch the Jellyfin Deployment, so Jellyfin stays on a GPU worker and the ripper runs on the node with the drive, such as a Raspberry Pi. Core has no `ReadWriteMany` class yet, so you supply one, such as an NFS class from the NFS CSI driver. Do not use the Core SMB share for this: it serves clients on the LAN and gives a pod no mount.

A bound claim keeps its access mode and class, and the facet cannot see the cluster. Setting `jellyfin.media_storage_class` on a library that already exists makes the Flux apply of the `jellyfin` Kustomization fail until you replace the claim. To switch an existing library to `ReadWriteMany`, create the new claim, copy the media, and delete the old claim. See [Keep the volumes when the Kustomization changes](home-assistant.md#keep-the-volumes-when-the-kustomization-changes).

**Files on a shared volume.** An NFS volume ignores `fsGroup`. The ripper writes as user and group 1000, the same as Jellyfin, so the NFS export MUST keep that ownership and MUST NOT squash it to another user. Check that Jellyfin reads the first rip.

**Privilege.** The pod runs one privileged container. A container that is not privileged cannot open a block device, because the device cgroup blocks it, and a capability does not change that. Core exposes a device through its device plugin, but that plugin only lists USB serial devices. The `jellyfin` namespace therefore enforces Pod Security `privileged` while the ripper is on, so every pod in it can run privileged. The audit and warn levels stay at `baseline`, so a violation by another pod stays visible in the audit log. A `hostPath` volume of type `BlockDevice` at `/dev/sr0` keeps the pod in `ContainerCreating` until the node has the drive. The init container and Jellyfin keep their restricted settings.

The namespace setting does not depend on the node, so a drive node on the edge changes nothing there. The privileged container sees every device of the node it runs on. On a shared drive node, such as a Raspberry Pi that runs other pods, the ripper has root-equivalent access to that node. Keep the drive node for the ripper. If other pods MUST NOT run there, taint the node, and set `jellyfin.ripper.edge_node` when the taint is `node-role.kubernetes.io/edge:NoSchedule`. A node that has no drive keeps the pod in `ContainerCreating`.

**Architecture.** The pinned image is a multi-architecture index with `amd64`, `arm64`, and `arm` entries, so an arm64 node pulls a matching image. The init container uses the same image. The Pi MUST have the NFS client that the storage class needs. Windsor checks none of this, and the repository has no test on a Raspberry Pi. Nothing in this app has run on arm64 hardware yet.

**Scratch space.** Raw and transcoded files go to two `emptyDir` volumes on the node disk, each limited to 50Gi. They never fill the library volume. Kubernetes evicts the pod when a scratch volume passes its limit.

**Settings.** The volume `ripper-data` holds the ripper home directory, database, logs, and `arm.yaml`. An init container copies the default `arm.yaml` to the volume when the file is absent, and then writes each API key that you set.

**Web UI.** The route is `ripper.<dns.private_domain>` on the internal gateway, with the certificate of that gateway. The ripper default login is `admin` with the password `password`. Change it at first sign-in.

## Folder layout

The ripper writes a finished movie as `Title (Year)` below the completed path. The ripper chooses the folder names under that path, and arm.yaml cannot rename them. In Jellyfin, add each library with the matching folder as its path, such as `/media/movies`. Check the folder names on the volume after the first rip.

## Turn it on

1. Pass the drive to one worker VM as a USB device. In loft, add an entry to `passthrough` of the worker, as for the Zigbee dongle. Find the id on the NUC with `lsusb`. The VM sees the drive as `/dev/sr0`.
2. Set the values in `values.yaml`:

```yaml
jellyfin:
  enabled: true
  ripper:
    enabled: true
    node: worker-1
    makemkv_key: ${secret("ripper", "makemkv_key")}
    omdb_api_key: ${secret("ripper", "omdb_api_key")}
```

Use your own secret references for the keys. Do not put a key in the repository. `jellyfin.ripper.tmdb_api_key` works the same way. The ripper uses a metadata key to find the title and year of a disc.

The USB id is the `vendor:product` pair that `lsusb` prints for the drive. It depends on the drive model, so this app cannot name it.

To run the ripper on a node other than the Jellyfin node, such as a Raspberry Pi, share the media volume. The class name is an example. Set `edge_node` when the Pi has the edge taint.

```yaml
jellyfin:
  enabled: true
  media_storage_class: nfs
  ripper:
    enabled: true
    node: rpi-1
    edge_node: true
```

A bare-metal Pi needs no USB passthrough. The drive MUST be the first optical drive of the node, which is `/dev/sr0`.

## Limits

- The ripper finds a disc through udev. This app does not test that detection inside the pod. If the ripper does not start on a disc, start the rip from the web UI.
- A MakeMKV rip needs the SCSI generic device of the drive, such as `/dev/sg0`. The privileged container sees every device of the node.
- Do not run a second ripper pod. The volume has one writer.
- With a shared volume, the throughput of a rip to the library depends on the network between the Pi and the storage server.
