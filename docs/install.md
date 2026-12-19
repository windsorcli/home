# Installing on your own machines

This is the real setup: a cluster on machines in your house. If you haven't yet, do the [laptop walkthrough](../README.md#try-it-on-your-laptop) first. It gets your tools installed and shows you how a context works.

## What you'll need

- One or more machines for the cluster. Small PCs work well. They'll run [Talos Linux](https://www.talos.dev), which has no shell or SSH; Windsor sends each machine its config over the network.
- A fixed IP for each machine, plus a handful of free addresses on the same network for the apps.
- A domain for the apps, like `home.example.com`. It only has to resolve inside your network.
- Whatever hardware your apps need. There's a table [further down](#turn-on-your-apps).

## Boot the machines into Talos

Grab an image from the [Talos Image Factory](https://factory.talos.dev), write it to a USB stick, and boot each machine from it. Talos comes up and waits for a config. Give each machine a fixed address on your router while you're at it.

## Create the context

Same as on the laptop, with `--platform metal`:

```bash
mkdir my-home && cd my-home
git init
windsor init home --platform metal --blueprint oci://ghcr.io/windsorcli/home:latest
```

## Describe your cluster

Add your machines and network to `contexts/home/values.yaml`. Here's a single machine at `192.168.1.11`:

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

`cluster.endpoint` is where the Kubernetes API lives; with one machine, that's just the machine. The cluster hands out addresses from `loadbalancer_ips` to its services. The apps all sit behind `gateway.internal.ip`, which has to be outside that range. Each app gets a name under `private_domain`, like `home-assistant.home.example.com`, so set up your DNS to send names under that domain to the gateway address. A wildcard record does it.

More machines? Add `controlplane-2` and up, or put them under `cluster.workers.nodes`. Every cluster setting is in Core's [schema](https://github.com/windsorcli/core/blob/main/contexts/_template/schema.yaml).

## Turn on your apps

Turn on MQTT, then whichever apps you want:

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

The MQTT broker is off by default, and most of the home apps need it. `homeassistant` in `shared_roots` is what lets Zigbee2MQTT and the bridges announce their devices to Home Assistant.

Some apps need hardware or more settings:

| App | What it needs |
| --- | --- |
| Zigbee2MQTT | A Zigbee USB stick plugged into one of the machines. Turn on `devices.enabled` and add a `devices.serial.zigbee` entry for it. |
| tuya2mqtt | The ID, local key, and IP of each device, in `home.tuya2mqtt.devices`. |
| lutron2mqtt | Your hub's address and fingerprint (`hub_ip`, `hub_fingerprint`), and the `ca`, `cert`, and `key` you get when you pair with it. |
| Automation runner | Your routines, in `home.automations.routines`. See [Automations](automations.md). |
| Panel | tuya2mqtt or Zigbee2MQTT, so it has something to show. |
| Frigate | An Intel GPU on one of the machines. Turn on `devices.enabled` and add `intel` to `devices.gpu.drivers`. |
| Immich | A Postgres database: set `database.postgres.enabled`. For OIDC sign-in, see [Immich sign-in](immich.md). |

If you miss something, Windsor stops before it changes anything and tells you which setting is missing. You can check the config without applying it:

```bash
windsor show blueprint
```

## Build it

```bash
windsor bootstrap
```

This sends Talos its config, builds the cluster, and installs Core and Home, waiting on each piece until it's ready. From then on, change `values.yaml` and run:

```bash
windsor apply
```

## What Core handles

Home leans on Core for the plumbing:

- Storage. Apps ask for a `single` or `replicated` StorageClass. [Where each app keeps its data](data.md) lists every volume.
- HTTPS. Core runs the certificate issuers that sign each app's certificate.
- DNS. Core serves `private_domain`, and each app with a web UI gets a route on the `internal` gateway.
- MQTT. Core runs the broker the device apps connect to.
