# Install Home on your own machines

This page builds a cluster on machines in your house and turns on the apps. Do the [laptop steps in the README](../README.md#run-home-on-your-laptop) first, so you have the tools and know how a context works.

## What you need

- One or more machines for the cluster, such as small PCs. Each one starts from [Talos Linux](https://www.talos.dev). Talos has no shell; Windsor sends each machine its configuration over the network.
- A fixed IP address for each machine, and a range of free addresses on the same network for the apps.
- A domain name for the apps, such as `home.example.com`. It only has to resolve inside your network.
- The hardware of each app that you want, as the table in [Turn on the apps](#turn-on-the-apps) shows.

## Start the machines

Download a Talos image from the [Talos Image Factory](https://factory.talos.dev). Write it to a USB stick and start each machine from it. Talos then waits for its configuration. Give each machine a fixed address on your router.

## Make the context

Make a Git repo for your settings and a context for the cluster:

```bash
mkdir my-home && cd my-home
git init
windsor init home --platform metal --blueprint oci://ghcr.io/windsorcli/home:latest
```

Windsor writes `contexts/home/blueprint.yaml`, which gets Core and Home from the GitHub container registry, and `contexts/home/values.yaml`.

## Describe the cluster

Add the machines and the network to `contexts/home/values.yaml`. This example has one machine at `192.168.1.11`:

```yaml
cluster:
  endpoint: https://192.168.1.11:6443
  controlplanes:
    nodes:
      controlplane-1:
        node: 192.168.1.11
network:
  loadbalancer_ips:
    start: 192.168.1.60
    end: 192.168.1.69
gateway:
  internal:
    ip: 192.168.1.70
dns:
  private_domain: home.example.com
```

`cluster.endpoint` is the address of the Kubernetes API. With one machine, it is the address of that machine. `loadbalancer_ips` is a range of free addresses that the cluster gives to its services. `gateway.internal.ip` is the address where the apps are, and it MUST be outside that range. Each app gets a name under `private_domain`, such as `home-assistant.home.example.com`. In the DNS server of your network, make each name under that domain resolve to the gateway address, for example with a wildcard record.

For more machines, add `controlplane-2`, `controlplane-3`, and so on, or add machines under `cluster.workers.nodes`. The Core schema, [`contexts/_template/schema.yaml`](https://github.com/windsorcli/core/blob/main/contexts/_template/schema.yaml), has each setting.

## Turn on the apps

Turn on the MQTT broker of Core, then the apps that you want:

```yaml
mqtt:
  enabled: true
  shared_roots:
    - homeassistant
home:
  homeassistant:
    enabled: true
  zigbee2mqtt:
    enabled: true
jellyfin:
  enabled: true
```

The MQTT broker is off by default. Home Assistant, Zigbee2MQTT, tuya2mqtt, lutron2mqtt, the panel, Frigate, and the automation runner use it. The `homeassistant` topic root lets the device apps announce each device to Home Assistant.

Some apps need hardware or more settings:

| App | Needs |
| --- | --- |
| Zigbee2MQTT | A Zigbee USB adapter on a node. Set `devices.enabled` and a `devices.serial.zigbee` key in Core. |
| tuya2mqtt | The ID, local key, and address of each device, in `home.tuya2mqtt.devices`. |
| lutron2mqtt | `home.lutron2mqtt.hub_ip`, `hub_fingerprint`, and the pairing files `ca`, `cert`, and `key` of your Lutron hub. |
| Automation runner | Your routines, in `home.automations.routines`. See [Automations](automations.md). |
| Panel | tuya2mqtt or Zigbee2MQTT, so that it has devices to show. |
| Frigate | An Intel GPU on a node. Set `devices.enabled` and add `intel` to `devices.gpu.drivers` in Core. |
| Immich | `database.postgres.enabled` in Core. For sign-in with OIDC, see [Immich sign-in](immich.md). |

When a setting is missing, Windsor stops before it changes anything, and its message names the setting. To see the full result without applying it, run:

```bash
windsor show blueprint
```

## Build the cluster

```bash
windsor bootstrap
```

`windsor bootstrap` sends Talos its configuration, makes the cluster, and installs Core and Home. It waits until each part is ready. After each later change to `values.yaml`, run:

```bash
windsor apply
```

## What Core gives the apps

Home does not set up these parts. Each app uses the ones that Core makes:

- Storage. Each app asks for a StorageClass by name, `single` or `replicated`. [Where each app keeps its data](data.md) lists each volume.
- Certificates. Core runs the issuers that sign the HTTPS certificates of the apps.
- Names. Core runs DNS for `private_domain`, and each app with a web page adds a route to the `internal` gateway.
- MQTT. Core runs the broker that the device apps connect to.
