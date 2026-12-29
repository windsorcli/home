# Automatic Ripping Machine

[Automatic Ripping Machine](https://github.com/automatic-ripping-machine/automatic-ripping-machine) (ARM) rips a disc that you put in an optical drive and writes the result to the Jellyfin media volume. This repository calls the app the ripper, because ARM is also the name of a processor architecture. The app is off by default.

## Design choices

**Namespace and volume.** The ripper runs in the `jellyfin` namespace, because a PersistentVolumeClaim cannot leave its namespace. It mounts `jellyfin-media` at `/home/arm/media/completed`. Jellyfin mounts the same volume at `/media`.

**Where the ripper runs.** The ripper always runs on the node that runs Jellyfin. A required pod affinity on the `jellyfin` pod, with the hostname as topology key, enforces this. Both pods then use the `ReadWriteOnce` `jellyfin-media` volume, and the facet needs no shared storage and no node name. The optical drive MUST be on that node. If it is not, the ripper pod stays `Pending`, because no node offers the device and the Jellyfin node does not have it. If Jellyfin is not running, the ripper pod stays `Pending`.

To choose the node, set `jellyfin.node_selector` to labels of the node that has the drive. Both pods then run only on a node with those labels, and a change to the key restarts both:

```yaml
jellyfin:
  node_selector:
    kubernetes.io/hostname: worker-1
```

A volume of a node-local StorageClass stays on the node where it was first used, so set the selector before the first apply. An unset key lets the scheduler choose the node.

**Optical drive.** Core exposes the drive through its device plugin. In `values.yaml` of the core context, list the drive under `devices.optical`, with glob patterns for `/dev/disk/by-id/`:

```yaml
devices:
  enabled: true
  optical:
    ripper:
      block: ['usb-HL-DT-ST_DVD-ROM_*']
      generic: /dev/sg1
```

The ripper pod requests the resource `devices.windsorcli.dev/ripper`. Core advertises it only on a node where a pattern matches, and mounts the drive at `/dev/sr0` in the pod. `jellyfin.ripper.device` sets the key when it is not `ripper`. The pod runs without `privileged`, and the `jellyfin` namespace keeps Pod Security `baseline`. The ripper has no access to other devices of the node.

**Device permissions.** Talos creates the drive nodes with mode `0600` and owner `root:root`, and ARM runs as UID 1000. Before ARM starts, the ripper container gives `/dev/sr0` and `/dev/sg0` to the `cdrom` group with mode `0660`. It does this only for a node that reports SCSI type `5`, which is an optical drive. The `arm` user is a member of that group. This changes only the nodes in the pod, not the nodes of the host.

**Drive names.** The host can give the drive a name such as `sr1`, and udev reports that name to ARM. The ripper container adds both host names in the pod. For the block device, it makes a second device node with the same major and minor numbers and the `cdrom` group, because MakeMKV fails on a symlink with `Failed to open disc`. For the SCSI generic node, it links the host name to `/dev/sg0`. ARM can list `sr0` and `sr1` as two drives when the host also has another optical drive, such as the virtual CD of a VM.

**SCSI generic node.** MakeMKV reads a drive through its SCSI generic node, so set `generic` on the device. Core mounts that node at `/dev/sg0`. To find the node, list `/sys/class/block/sr0/device/scsi_generic` on the node that has the drive. The number can change after the node restarts or the drive moves. A wrong number can point at a disk. The `arm` user cannot open a node that is not an optical drive, and the container log names it. The node is still in the pod, so check the number after each change. A rip through the `sg` node is not tested.

Blu-ray rips through MakeMKV may also need the `SYS_RAWIO` capability. This is not tested. `jellyfin.ripper.raw_io` adds `SYS_RAWIO`. Pod Security `baseline` rejects that capability, so the `jellyfin` namespace then enforces `privileged`, and every pod in it can run privileged. The audit and warn levels stay at `baseline`.

**Architecture.** The pinned image is a multi-architecture index with `amd64`, `arm64`, and `arm` entries, and the init container uses the same image. The repository has no test on arm64 hardware, and nothing in this app has run on it yet.

**Scratch space.** Raw and transcoded files go to two `emptyDir` volumes on the node disk, each limited to 50Gi. They never fill the library volume. Kubernetes evicts the pod when a scratch volume passes its limit.

**Settings.** The volume `ripper-data` holds the ripper home directory, database, logs, and `arm.yaml`. An init container copies the default `arm.yaml` to the volume when the file is absent, and then writes each API key that you set. The same container gives UID and GID 1000 the ripper directories and the top directory of `jellyfin-media`, because ARM does not start without that ownership. It does not change the owner of files below them.

**Web UI.** The route is `ripper.<dns.private_domain>` on the internal gateway, with the certificate of that gateway. The ripper default login is `admin` with the password `password`. Change it at first sign-in.

## Folder layout

The ripper writes a finished movie as `Title (Year)` below the completed path. The ripper chooses the folder names under that path, and arm.yaml cannot rename them. In Jellyfin, add each library with the matching folder as its path, such as `/media/movies`. Check the folder names on the volume after the first rip.

## Turn it on

1. Connect the drive to the node that runs Jellyfin, and pin Jellyfin to it with `jellyfin.node_selector` if the cluster has more than one node. For a VM worker, pass the drive through as a USB device. In loft, add an entry to `passthrough` of the worker, as for the Zigbee dongle, with the id from `lsusb` on the NUC. List the drive under `devices.optical` in core, as above.
2. Set the values in `values.yaml`:

```yaml
jellyfin:
  enabled: true
  ripper:
    enabled: true
    makemkv_key: ${secret("ripper", "makemkv_key")}
    omdb_api_key: ${secret("ripper", "omdb_api_key")}
```

Use your own secret references for the keys. Do not put a key in the repository. `jellyfin.ripper.tmdb_api_key` works the same way. The ripper uses a metadata key to find the title and year of a disc.

The USB id is the `vendor:product` pair that `lsusb` prints for the drive. It depends on the drive model, so this app cannot name it. A bare-metal node needs no USB passthrough.

## Limits

- The ripper finds a disc through udev. This app does not test that detection inside the pod. If the ripper does not start on a disc, start the rip from the web UI.
- Nothing in this app has run against a real drive. Blu-ray through MakeMKV and a rip without `privileged` are untested.
- ARM mounts the disc to tell a video disc from a data disc, and `mount` needs `CAP_SYS_ADMIN`, which the unprivileged container lacks. A disc may then be classified as data or fail to rip. Test with a real disc before you rely on this.
- Linux drops a container capability when a process changes to a non-root user, and `allowPrivilegeEscalation: false` prevents recovery. If ARM runs MakeMKV as UID 1000, `raw_io` raises the namespace to `privileged` and MakeMKV may still lack `SYS_RAWIO`. Check `CapEff` of the MakeMKV process before you set it.
- Do not run a second ripper pod. The volume has one writer.
