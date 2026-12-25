# Working on Home

This is for changing Home itself. To run it, start with the [README](../README.md).

## Setup

Install the tools from [Getting set up](../README.md#getting-set-up) in the README, then clone the repo:

```bash
git clone https://github.com/windsorcli/home.git
cd home
```

The rest of the tools (Task, Helm, lefthook, and a few others) are pinned in `aqua.yaml`. Install [aqua](https://aquaproj.github.io) and run `aqua install`, then add the Helm test plugin and the Git hook:

```bash
brew install aquaproj/aqua/aqua uv yamllint
aqua install
helm plugin install https://github.com/helm-unittest/helm-unittest
lefthook install
```

uv runs the Python services in `src/`. The Git hook runs `task test` before you push a change to any YAML file.

## Tests

```bash
task lint
task test
```

`task lint` is yamllint. `task test` runs the facet tests in `contexts/_template/tests/` plus the tests for each image. Some of those run in Docker, so have it running. You can run each part separately:

| Command | What it runs |
| --- | --- |
| `task test:blueprint` | The facet tests, through `windsor test`. The `windsor-test` skill explains the format. |
| `task test:harness` | The harness and the bridge tests that use its fake devices. |
| `task test:charts` | `helm lint` and `helm unittest` on the charts. |

## A local cluster with fake devices

This repo's `local` context builds a cluster with simulated Tuya and Lutron devices, for end-to-end checks without hardware. Give Docker or Colima 4 CPUs and 8 GB of memory.

```bash
windsor init local
windsor up
```

As in the README, the first `windsor up` stops and asks you to run `windsor configure network`, which needs your password. Run it, then `windsor up` again.

Once it's up, run the Chainsaw e2e tests for the facets that the `local` context deploys:

```bash
windsor exec -- task test:e2e SELECTOR='facet in (app-home-assistant, app-tuya2mqtt, app-lutron2mqtt, app-zigbee2mqtt, app-zwave, app-secure-gate, app-panel, app-automations, test-harness)'
```

They include the harness check, which presses a button on the fake Lutron Pico remote and waits for the automation runner to turn on a fake Tuya light over MQTT. The tests of Home Assistant, the secure gate, and the panel publish to topics that the broker must allow and refuse. To run only the harness check, use `task harness:check`. [`src/harness/README.md`](../src/harness/README.md) has more on the simulators.

To tear it down:

```bash
windsor down --destroy
```

## Pull requests

Read [`CLAUDE.md`](../CLAUDE.md) before you start. It has the conventions for facets and schema keys. Run `task test` before you open a PR.
