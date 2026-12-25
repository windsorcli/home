# Home Automation Blueprint

The home automation blueprint contains the essentials you need to run secure web services at home, on your own hardware. Built using [Windsor](https://github.com/windsorcli/cli), it minimizes the steps and knowledge required to set up and maintain self-hosted infrastructure. You can launch this blueprint to a cluster of Raspberry Pis, mini PCs, or an existing [Proxmox](https://www.proxmox.com) or [Incus](https://linuxcontainers.org/incus/) cluster. You only need the Windsor CLI and Terraform, plus 1Password or SOPS as an optional secrets store, to launch a working Home system in an afternoon.

Included:
* [Home Assistant](https://www.home-assistant.io) and wireless protocol bridges for controlling your home's smart devices
* [Immich](https://immich.app) for storing and sharing family photos
* [Frigate](https://frigate.video) to process security video locally
* [Jellyfin](https://jellyfin.org) to stream movies and media

The home blueprint also inherits common services from [core](https://github.com/windsorcli/core), including:
- [Grafana](https://grafana.com) for monitoring dashboards
- [Keycloak](https://www.keycloak.org) identity provider
- [Mosquitto](https://mosquitto.org) MQTT broker
- 

```bash
mkdir my-home && cd my-home
git init
windsor init home --platform metal \
--blueprint oci://ghcr.io/windsorcli/home:latest
```

