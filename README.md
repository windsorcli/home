# Home

[![CI](https://github.com/windsorcli/home/actions/workflows/ci.yaml/badge.svg?branch=main)](https://github.com/windsorcli/home/actions/workflows/ci.yaml)
[![License: MPL 2.0](https://img.shields.io/badge/license-MPL%202.0-blue.svg)](LICENSE)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/windsorcli/home/badge)](https://scorecard.dev/viewer/?uri=github.com/windsorcli/home)

Home is a [Windsor](https://github.com/windsorcli/cli) blueprint for the apps that a household runs. It uses [Core](https://github.com/windsorcli/core) as a source: Core brings up the Kubernetes platform, and Home adds one opt-in facet for each app.

Home is not ready for use yet. The name `home` is a working title and can change before the first public release.

## Apps

Each app is off until you turn it on in `values.yaml`.

| App | Value key |
| --- | --- |
| [Home Assistant](https://www.home-assistant.io) | `home.homeassistant` |
| [Zigbee2MQTT](https://www.zigbee2mqtt.io) | `home.zigbee2mqtt` |
| [Z-Wave JS UI](docs/zwave.md) | `home.zwave` |
| [tuya2mqtt](src/tuya2mqtt) | `home.tuya2mqtt` |
| [lutron2mqtt](src/lutron2mqtt) | `home.lutron2mqtt` |
| [Automation runner](src/automation-runner) | `home.automations` |
| [Frigate](docs/frigate.md) | `home.frigate` |
| [Jellyfin](https://jellyfin.org) | `jellyfin` |
| [Automatic Ripping Machine](docs/ripper.md) | `jellyfin.ripper` |
| [SMB share for the Jellyfin media](docs/smb-share.md) | `jellyfin.share` |
| [Immich](https://immich.app) | `immich` |

## Run it locally

The committed `local` context runs Home Assistant, the tuya2mqtt and lutron2mqtt bridges, the secure gate, the panel, and the automation runner against simulated Tuya and Lutron devices. It needs no hardware. Zigbee2MQTT and Z-Wave run no pod, because the context has no radio stick, but their MQTT users and grants are in the cluster. You need the [Windsor CLI](https://github.com/windsorcli/cli), [Terraform](https://developer.hashicorp.com/terraform/install), [Task](https://taskfile.dev), and Docker or [Colima](https://github.com/abiosoft/colima). The cluster asks for 4 CPUs and 8 GB of memory.

```bash
git clone https://github.com/windsorcli/home && cd home
```

```bash
windsor init local
```

```bash
windsor up
```

`windsor up` cannot use `sudo`, so it skips the host route and the DNS resolver for the cluster and prints a command at the end. Run it, and give your password when it asks:

```bash
windsor configure network
```

Then run the Chainsaw e2e tests of the facets that the local context deploys. They include the harness checks, which press a button on the simulated Lutron Pico remote and expect the runner to switch on a simulated Tuya light through MQTT. The tests of the bridges, Home Assistant, the secure gate, and the panel compare the MQTT grants of each app with the expected filters:

```bash
windsor exec -- task test:e2e LEG=local
```

`task harness:check` runs the harness checks alone.

`windsor down --destroy` removes the cluster. [`src/harness`](src/harness/README.md) describes the simulators and the fake devices.

## Run it on a real system

Home runs on a Core cluster, such as [Talos](https://www.talos.dev) on hardware or VMs on your home network. Zigbee2MQTT needs a Zigbee USB adapter on a node. Frigate decodes video on an Intel GPU when a node has one, and on the CPU otherwise.

1. In your own Git repository, make a context for the cluster:

   ```bash
   windsor init <context> --platform metal
   ```

2. In `contexts/<context>/blueprint.yaml`, add Core and Home as sources:

   ```yaml
   sources:
   - name: core
     url: oci://ghcr.io/windsorcli/core:latest
     install: true
   - name: home
     url: oci://ghcr.io/windsorcli/home:latest
     install: true
   ```

3. In `contexts/<context>/values.yaml`, turn on the MQTT broker of Core and the apps that you want. Each app with a web UI publishes a route on the `internal` gateway, so set `dns.private_domain` too:

   ```yaml
   dns:
     private_domain: home.example.com
   mqtt:
     enabled: true
     shared_roots:
       - homeassistant
   home:
     homeassistant:
       enabled: true
     zigbee2mqtt:
       enabled: true
   ```

   Home Assistant, Zigbee2MQTT, tuya2mqtt, lutron2mqtt, Frigate, and the automation runner use the MQTT broker of Core, which is off by default. Home Assistant discovery uses the `homeassistant` topic root. Zigbee2MQTT also needs `devices.enabled` and a `devices.serial.zigbee` key in Core. When a required value is missing, the facet stops with a message that names the value to set. For Frigate to use an Intel GPU, set `devices.enabled` and add `intel` to `devices.gpu.drivers`, for the cluster or for a node.

4. Bring up the cluster with `windsor bootstrap`. After each change, run `windsor apply`.

## What Core provides

Home does not rebuild these layers. Each app uses them.

- Storage: the `csi` layer gives the StorageClasses. An app asks for a class by name.
- Certificates: the `pki` layer gives named issuers.
- Names: the `dns` layer gives private zones, and the `gateway` layer gives an `internal` Gateway. Each app publishes an HTTPRoute to it.

## Limits at v0.1.0

Each limit stays until Core adds the capability.

- No NFS driver. An app cannot keep its data on a NAS. Each app uses the `single` or `replicated` StorageClass of Core, which keeps the data on the disks of the cluster nodes.
- No backup path. Nothing copies the data of an app out of the cluster, so when you lose a volume, you lose its data. [Where each app keeps its data](docs/data.md) lists the data that a home cannot recreate.
- No remote access. Home publishes each app on the `internal` gateway only, so you can open an app only from the home network. To get access from outside, use your own solution.
- No UPS shutdown. When the power fails, the nodes stop without a clean shutdown, and an app can lose the data that it did not write to disk.

## Docs

- [Home Assistant](docs/home-assistant.md): the recorder database, the failover after a node failure, tokens for other apps, custom integrations, config files, secrets, and rooms.
- [Automations](docs/automations.md): routines, their connections, location, and Home Assistant events.
- [Zigbee2MQTT](docs/zigbee2mqtt.md): device and group names in Git, and the move of the volume to its own namespace.
- [MQTT bridges](docs/mqtt-bridges.md): the Prometheus alerts of each bridge, and the MQTT topics that Home Assistant can use.
- [Frigate cameras and sign-in](docs/frigate.md): camera passwords, two Reolink examples, and the admin password.
- [Immich sign-in with OIDC](docs/immich.md): sign-in with the Keycloak of Core or an external provider.
- [The home layer](docs/home-layer.md): how the apps share one Flux layer, and why one app can hold the others.
- [Where each app keeps its data](docs/data.md): the volume, namespace, and path of each app.

## License

[Mozilla Public License 2.0](LICENSE). The licence covers the files of this repo only. Each app that Home deploys keeps its own licence.
