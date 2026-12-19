# Home

[![CI](https://github.com/windsorcli/home/actions/workflows/ci.yaml/badge.svg?branch=main)](https://github.com/windsorcli/home/actions/workflows/ci.yaml)
[![License: MPL 2.0](https://img.shields.io/badge/license-MPL%202.0-blue.svg)](LICENSE)

Home Assistant, Zigbee2MQTT, Frigate, Jellyfin, and Immich on Kubernetes, set up from one YAML file and deployed with [Windsor](https://github.com/windsorcli/cli). It also has MQTT bridges for Tuya and Lutron devices, a Python automation runner, and a touch panel for the wall.

Try it locally in Docker, then run the same config on bare metal.

There's no release yet, and settings may still change.

## What's in it

| App | What it's for | Setting |
| --- | --- | --- |
| [Home Assistant](https://www.home-assistant.io) | Dashboards, automations, and the device registry. | `home.homeassistant` |
| [Zigbee2MQTT](https://www.zigbee2mqtt.io) | Talks to Zigbee devices through a USB stick. | `home.zigbee2mqtt` |
| [tuya2mqtt](src/tuya2mqtt) | Controls Tuya Wi-Fi lights, plugs, and switches locally, without the Tuya cloud. | `home.tuya2mqtt` |
| [lutron2mqtt](src/lutron2mqtt) | Connects a Lutron Caséta hub. | `home.lutron2mqtt` |
| [Automation runner](src/automation-runner) | Automations written in Python, one container per routine. | `home.automations` |
| [Panel](src/panel) | A wall-mounted touch screen for lights and plugs, by room. | `home.panel` |
| [Frigate](https://frigate.video) | Camera recording and object detection. | `home.frigate` |
| [Jellyfin](https://jellyfin.org) | Movies, TV, and music. | `jellyfin` |
| [Immich](https://immich.app) | Photo and video backup. | `immich` |

Everything is off until you turn it on. The device apps talk to each other over MQTT, and the cluster comes with a broker.

## How it fits together

Home is built on [Windsor](https://github.com/windsorcli/cli), a command-line tool that stands up a cluster from a *blueprint*. A blueprint is a packaged set of Terraform and Kubernetes config that Windsor downloads and fills in with your settings. Two of them are involved here. [Core](https://github.com/windsorcli/core) is the cluster itself: networking, storage, certificates, DNS, and the MQTT broker. Home is the apps.

You don't clone this repo to use it. You create a repo for your settings and point Windsor at the Home blueprint. Windsor calls the settings for one cluster a *context* and keeps each one in `contexts/<name>/`. Most of the time the only file you touch is `values.yaml`.

## Getting set up

You need Windsor, Terraform, kubectl, and Docker. With [Homebrew](https://brew.sh):

```bash
brew tap windsorcli/cli && brew install windsor
brew tap hashicorp/tap && brew install hashicorp/tap/terraform
brew install kubectl
```

For Docker, install [Docker Desktop](https://www.docker.com/products/docker-desktop/), or [Colima](https://github.com/abiosoft/colima):

```bash
brew install colima docker
```

Then hook Windsor into your shell. It sets `KUBECONFIG` and a few other variables for whichever context you're in, and kubectl won't find your cluster without it. Add this to `~/.zshrc` (or `windsor hook bash` in `~/.bashrc`):

```bash
eval "$(windsor hook zsh)"
```

Open a new terminal and check it:

```bash
windsor version
```

## Try it on your laptop

This gets you a local cluster with Home Assistant on it. You don't need any hardware or smart devices.

Start with an empty Git repo:

```bash
mkdir my-home && cd my-home
git init
```

Create a context from the Home blueprint. If you use Colima, add `--vm-driver colima`:

```bash
windsor init local --blueprint oci://ghcr.io/windsorcli/home:latest
```

Turn on Home Assistant by adding this to the bottom of `contexts/local/values.yaml`:

```yaml
dns:
  private_domain: home.test
mqtt:
  enabled: true
  shared_roots:
    - homeassistant
home:
  homeassistant:
    enabled: true
```

Home Assistant needs the MQTT broker, and `homeassistant` in `shared_roots` lets devices announce themselves to it. Each app gets a name under `private_domain`.

Bring it up:

```bash
windsor up
```

The first time, it stops partway and asks you to run `windsor configure network`. That adds a route and DNS for `*.test` on your machine, so it'll ask for your password. Run it, then run `windsor up` again.

When it's done, open <https://home-assistant.home.test>. TODO: certificate warning, and how long it takes.

`kubectl get pods -A` shows everything that's running. To try another app, turn it on in `values.yaml` and run `windsor apply`. When you're finished, this deletes the cluster and undoes the network changes:

```bash
windsor down --destroy
```

## Running it at home

On real hardware, it's the same config on machines running [Talos Linux](https://www.talos.dev). Create the context with `--platform metal`, add your machines and network to `values.yaml`, and run `windsor bootstrap`. After that, `windsor apply` deploys each change.

Some apps need hardware, like a Zigbee stick for Zigbee2MQTT or an Intel GPU for Frigate. If you leave out a setting an app needs, Windsor tells you which one before it changes anything. [docs/install.md](docs/install.md) walks through the whole thing.

## Docs

- [Installing on bare metal](docs/install.md)
- [Home Assistant](docs/home-assistant.md): the database, failover when a node dies, giving other apps access, custom integrations, config files, secrets, and rooms
- [Zigbee2MQTT](docs/zigbee2mqtt.md): keeping device and group names in Git
- [Automations](docs/automations.md): writing routines in Python
- [Immich sign-in](docs/immich.md): Keycloak or another OIDC provider
- [Where each app keeps its data](docs/data.md)
- [MQTT bridge alerts](docs/mqtt-bridges.md)
- [The home layer](docs/home-layer.md): why one app that isn't ready can hold up the others

## What's missing

These depend on things Core can't do yet:

- Data lives on the nodes' local disks. There's no NAS support and no backups.
- You can only reach the apps from your home network.
- There's no UPS integration, so a power cut takes the nodes down hard.

## Contributing

Clone the repo and read [docs/develop.md](docs/develop.md). It covers the tests, and a local cluster with fake Tuya and Lutron devices for trying changes end to end.

## License

[MPL 2.0](LICENSE). Each app Home installs has its own license.
