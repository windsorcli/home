# Home

Home is a Windsor blueprint for the apps that a household runs. It uses [Core](https://github.com/windsorcli/core) as a source. Core brings up the Kubernetes platform. Home adds one opt-in facet for each app.

Home is planned. It is not ready for use. The name `home` is a working title and can change before the first public release.

Open source under [MPL 2.0](LICENSE). The licence covers the files of this repo only. Each app that Home deploys keeps its own licence. Drive Home with the [Windsor CLI](https://github.com/windsorcli/cli).

## Apps in v1

Each app is off until you turn it on in `values.yaml`.

| Facet | App | Value key |
| --- | --- | --- |
| `app-home-assistant` | [Home Assistant](https://www.home-assistant.io), with Mosquitto and Zigbee2MQTT | `home_assistant` |
| `app-jellyfin` | [Jellyfin](https://jellyfin.org) | `jellyfin` |
| `app-immich` | [Immich](https://immich.app) | `immich` |
| `app-frigate` | [Frigate](https://frigate.video) | `frigate` |

The facets are placeholders. They declare the `enabled` key of each app and no workloads yet.

To give Home Assistant another host name, such as the bare private domain, set `home_assistant.domain`. The value MUST be `dns.private_domain` or one label under it. Home Assistant also keeps `home-assistant.<dns.private_domain>`.

### Home Assistant custom integrations

To install a custom integration, add its GitHub repository and a release tag to `home_assistant.custom_components`:

```yaml
home_assistant:
  custom_components:
    - repo: make-all/tuya-local
      # renovate: datasource=github-releases depName=make-all/tuya-local package=make-all/tuya-local
      version: 2026.11.2
```

An init container downloads the source archive of each tag from GitHub. It copies each `custom_components/<domain>` directory of the archive into `/config/custom_components/<domain>` and replaces the directory that is there. If a download or an extract fails, the init container fails and Home Assistant does not start. GitHub can move a tag, so the archive of a tag can change. To fail on a changed archive, set `sha256` to the SHA-256 digest of the archive. Renovate does not update `sha256`, so update it with each new `version`.

The init container records the directories that it installs in `/config/.custom_components.json`. When you remove an entry from the list, it removes the directories of that entry. It does not change other directories, such as the ones that you install by hand or with HACS. When the list is empty, the Deployment has no init container for custom integrations, so the last directories stay. Remove them by hand.

The `# renovate:` comment above `version` lets Renovate open a PR for each new release. The repository that holds `values.yaml` MUST have a Renovate regex manager that reads the comment, such as the "Parse non-helm renovate annotations" manager in [`.github/renovate.json`](.github/renovate.json).

## What Core provides

Home does not rebuild these layers. Each app uses them.

- Storage: the `csi` layer gives the StorageClasses. An app asks for a class by name.
- Certificates: the `pki` layer gives named issuers.
- Names: the `dns` layer gives private zones, and the `gateway` layer gives an `internal` Gateway. Each app publishes an HTTPRoute to it.

## Limits at v1

- Hardware placement is manual. A user pins an app to the node that has its device, such as a Zigbee dongle or a camera decoder, with a node selector.
- No backup path exists. Photos and camera footage are data that a home cannot recreate. Each app keeps its data on a volume of its StorageClass, and nothing copies that data elsewhere.
- Remote access is not part of Home. Use your own solution.
- Storage on a NAS needs an NFS driver in Core. Until Core has one, an app uses the StorageClasses that Core already provides.
