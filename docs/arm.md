# Automatic Ripping Machine

[Automatic Ripping Machine](https://github.com/automatic-ripping-machine/automatic-ripping-machine) (ARM) rips a disc that you put in an optical drive and writes the result to the Jellyfin media volume. The app is off by default.

## Design choices

**Namespace and volume.** ARM runs in the `jellyfin` namespace, because a PersistentVolumeClaim cannot leave its namespace. It mounts `jellyfin-media` at `/home/arm/media/completed`. Jellyfin mounts the same volume at `/media`.

**Same node.** `jellyfin-media` is ReadWriteOnce, so only pods on one node can mount it. `arm.node_selector` selects the node that has the drive. The ARM component also adds that selector to the Jellyfin Deployment, so both pods run on the drive node. The node needs the Intel GPU that Jellyfin requests. If you cannot use that node for Jellyfin, ARM needs another way to reach the library, such as a network share, which this app does not provide.

**Privilege.** The pod runs one privileged container. A container that is not privileged cannot open a block device, because the device cgroup blocks it, and a capability does not change that. Core exposes a device through its device plugin, but that plugin only lists USB serial devices. The `jellyfin` namespace therefore enforces Pod Security `privileged` while ARM is on, so every pod in it can run privileged. The audit and warn levels stay at `baseline`, so a violation by another pod stays visible in the audit log. A `hostPath` volume of type `BlockDevice` at `arm.device` keeps the pod in `ContainerCreating` until the node has the drive. The init container and Jellyfin keep their restricted settings.

**Scratch space.** Raw and transcoded files go to two `emptyDir` volumes on the node disk, each limited to `arm.scratch_size`. They never fill the library volume. Kubernetes evicts the pod when a scratch volume passes its limit.

**Settings.** The volume `arm-data` holds the ARM home directory, database, logs, and `arm.yaml`. An init container copies the default `arm.yaml` to the volume when the file is absent, and then writes each API key that you set.

**Web UI.** The route is `arm.<dns.private_domain>` on the internal gateway, with the certificate of that gateway. `arm.hostname` sets another name under the private domain. The ARM default login is `admin` with the password `password`. Change it at first sign-in.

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

Use your own secret references for the keys. Do not put a key in the repository. `arm.tmdb_api_key` works the same way. ARM uses a metadata key to find the title and year of a disc.

The USB id is the `vendor:product` pair that `lsusb` prints for the drive. It depends on the drive model, so this app cannot name it.

## Limits

- ARM finds a disc through udev. This app does not test that detection inside the pod. If ARM does not start on a disc, start the rip from the web UI.
- A MakeMKV rip needs the SCSI generic device of the drive, such as `/dev/sg0`. The privileged container sees every device of the node.
- The `jellyfin-media` volume has no second writer, so do not run a second ARM pod.
