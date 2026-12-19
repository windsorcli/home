# Home

[![CI](https://github.com/windsorcli/home/actions/workflows/ci.yaml/badge.svg?branch=main)](https://github.com/windsorcli/home/actions/workflows/ci.yaml)
[![License: MPL 2.0](https://img.shields.io/badge/license-MPL%202.0-blue.svg)](LICENSE)

Home sets up Home Assistant, Zigbee2MQTT, Frigate, Jellyfin, and Immich on a Kubernetes cluster in your house. You pick the apps in one YAML file, and `windsor up` builds the cluster and installs them. You can try it on your laptop in Docker before you put it on real hardware.

Home is early work. It has no release yet, its settings can change, and the name is a working title.

## The apps

Each app is off until you turn it on.

| App | What it does | Setting |
| --- | --- | --- |
| [Home Assistant](https://www.home-assistant.io) | The hub for your devices, rooms, and dashboards. | `home.homeassistant` |
| [Zigbee2MQTT](https://www.zigbee2mqtt.io) | Connects Zigbee devices through a USB adapter. | `home.zigbee2mqtt` |
| [tuya2mqtt](src/tuya2mqtt) | Controls Tuya Wi-Fi lights, plugs, and switches over your own network. | `home.tuya2mqtt` |
| [lutron2mqtt](src/lutron2mqtt) | Connects a Lutron Caséta hub. | `home.lutron2mqtt` |
| [Automation runner](src/automation-runner) | Runs automations that you write in Python, each in its own container. | `home.automations` |
| [Panel](src/panel) | Shows rooms on a wall-mounted touch screen and switches lights and plugs. | `home.panel` |
| [Frigate](https://frigate.video) | Records your cameras and detects people and objects. | `home.frigate` |
| [Jellyfin](https://jellyfin.org) | Plays your films, shows, and music. | `jellyfin` |
| [Immich](https://immich.app) | Keeps your photos and videos. | `immich` |

The device apps talk to each other through an MQTT broker, which comes with the cluster.

## How it works

Home is a set of files that a tool called [Windsor](https://github.com/windsorcli/cli) reads. You do not clone this repo to use it.

Windsor is a command-line tool that builds a cluster from a *blueprint*. A blueprint is a versioned package of Terraform and Kubernetes files. Windsor downloads it, fills in your settings, and applies the result. Home uses two blueprints:

- [Core](https://github.com/windsorcli/core) gives the cluster itself: Kubernetes, networking, storage, certificates, DNS, and the MQTT broker.
- Home adds the apps to a Core cluster.

Your settings live in your own Git repo. Windsor calls the settings for one cluster a *context*, and keeps each one in a folder, `contexts/<name>/`. Two files there matter. `blueprint.yaml` says which Core and Home to use, and `values.yaml` says which apps to turn on.

```mermaid
flowchart LR
  repo["Your repo<br/>contexts/local/values.yaml"] --> windsor["windsor up"]
  core["Core blueprint"] --> windsor
  home["Home blueprint"] --> windsor
  windsor --> cluster["Your cluster<br/>Home Assistant, Zigbee2MQTT, ..."]
```

## Install the tools

These steps use [Homebrew](https://brew.sh) on macOS or Linux. You need Windsor, Terraform, kubectl, and a container runtime: [Docker Desktop](https://www.docker.com/products/docker-desktop/) or [Colima](https://github.com/abiosoft/colima).

```bash
brew tap windsorcli/cli && brew install windsor
brew tap hashicorp/tap && brew install hashicorp/tap/terraform
brew install kubectl
```

If you do not use Docker Desktop, install Colima and the Docker CLI:

```bash
brew install colima docker
```

Windsor sets `KUBECONFIG` and other variables for the context that you work in. Add its hook to your shell, so that `kubectl` finds the cluster. For zsh, add this line to `~/.zshrc`, then open a new terminal:

```bash
eval "$(windsor hook zsh)"
```

For bash, use `windsor hook bash` in `~/.bashrc`. Check the install:

```bash
windsor version
```

## Run Home on your laptop

This makes a small cluster in Docker with Home Assistant on it. It needs no hardware and no smart devices.

Make a new folder for your settings. Windsor works only in a Git repo:

```bash
mkdir my-home && cd my-home
git init
```

Make a context named `local` from the Home blueprint. With Colima, add `--vm-driver colima`:

```bash
windsor init local --blueprint oci://ghcr.io/windsorcli/home:latest
```

Open `contexts/local/values.yaml` and add these lines below the ones that are there:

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

`private_domain` gives each app a name, so Home Assistant is at `home-assistant.home.test`. `mqtt` turns on the broker, and `homeassistant` lets the device apps announce themselves to Home Assistant.

Build the cluster:

```bash
windsor up
```

The first time, `windsor up` stops and asks you to run this command. It adds a network route and a DNS entry for `*.test` to your computer, so it asks for your password:

```bash
windsor configure network
```

Then run `windsor up` again. It takes about TODO minutes. When it is done, open <https://home-assistant.home.test>. TODO: certificate warning. You see the Home Assistant welcome page.

To see what runs in the cluster:

```bash
kubectl get pods -A
```

To remove the cluster and the network settings:

```bash
windsor down --destroy
```

To try another app, turn it on in `values.yaml` and run `windsor apply`. Some apps need hardware or more settings, as the next section shows.

## Run Home on your own machines

For real use, Home runs on machines in your house, such as small PCs with [Talos Linux](https://www.talos.dev). Core sets up the cluster. Home adds the same apps as on the laptop. The steps are the same as above, with three changes:

1. Make the context with `--platform metal`:

   ```bash
   windsor init home --platform metal --blueprint oci://ghcr.io/windsorcli/home:latest
   ```

2. In `values.yaml`, describe your machines and network for Core, then turn on the apps that you want.
3. Build the cluster with `windsor bootstrap`. After each later change, run `windsor apply`.

Some apps need hardware or more settings. When a setting is missing, Windsor stops and names it.

| App | Needs |
| --- | --- |
| Zigbee2MQTT | A Zigbee USB adapter on a node, and `devices.serial.zigbee` in Core. |
| tuya2mqtt | The ID, key, and address of each device, in `home.tuya2mqtt.devices`. |
| lutron2mqtt | The address and pairing files of your Lutron hub. |
| Panel | tuya2mqtt or Zigbee2MQTT. |
| Frigate | An Intel GPU on a node, and `intel` in `devices.gpu.drivers` in Core. |
| Immich | `database.postgres.enabled` in Core. |

[Install Home on your own machines](docs/install.md) has the full steps.

## Docs

Set up:

- [Install Home on your own machines](docs/install.md): machines, network, and the settings of each app.
- [Home Assistant](docs/home-assistant.md): the database, the failover after a node failure, access for other apps, custom integrations, config files, secrets, and rooms.
- [Zigbee2MQTT](docs/zigbee2mqtt.md): device and group names in Git.
- [Automations](docs/automations.md): write routines and give them access to MQTT, Home Assistant, and the web.
- [Immich sign-in](docs/immich.md): sign in with Keycloak or another OIDC provider.

Run:

- [Where each app keeps its data](docs/data.md)
- [MQTT bridge alerts](docs/mqtt-bridges.md)
- [The home layer](docs/home-layer.md): why one app that is not ready can stop the others.

## Known limits

Core does not have these parts yet:

- Data stays on the disks of the cluster nodes. Home cannot keep it on a NAS, and nothing backs it up.
- You can open the apps only from your home network.
- When the power fails, the nodes stop without a clean shutdown.

## Contribute

To work on Home itself, clone this repo. [Work on Home](docs/develop.md) shows how to run the tests and a local cluster with simulated Tuya and Lutron devices.

## License

[Mozilla Public License 2.0](LICENSE). The license covers the files of this repo. Each app that Home installs keeps its own license.
