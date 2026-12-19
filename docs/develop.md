# Work on Home

This page is for a change to Home itself. To run Home in your house, see the [README](../README.md).

## Get the code and the tools

Install the tools from [Install the tools](../README.md#install-the-tools) in the README. Then get the code:

```bash
git clone https://github.com/windsorcli/home.git
cd home
```

This repo pins its other tools, such as Task, Helm, and lefthook, in `aqua.yaml`. Install [aqua](https://aquaproj.github.io), then install the tools, the Helm test plugin, and the Git hook:

```bash
brew install aquaproj/aqua/aqua uv yamllint
aqua install
helm plugin install https://github.com/helm-unittest/helm-unittest
lefthook install
```

uv runs the Python services in `src/`. The Git hook runs `task test` before each `git push` that changes a YAML file.

## Run the tests

```bash
task lint
task test
```

`task lint` runs yamllint. `task test` runs the facet tests in `contexts/_template/tests/` and the tests of each image. Some image tests run in Docker, so Docker MUST run. To run part of the tests:

| Command | What it tests |
| --- | --- |
| `task test:blueprint` | The facets, with `windsor test`. See the `windsor-test` skill for the test format. |
| `task test:harness` | The harness and the bridges that use its fake devices. |
| `task test:charts` | The charts, with `helm lint` and `helm unittest`. |

## Run the harness cluster

The `local` context of this repo makes a test cluster with simulated Tuya and Lutron devices. It needs 4 CPUs and 8 GB of memory for the VM.

```bash
windsor init local
windsor up
```

The first time, `windsor up` stops and tells you to run `windsor configure network`. That command asks for your password, because it adds a route and a DNS resolver to your computer. Run it, then run `windsor up` again.

When the cluster is ready, run the check:

```bash
task harness:check
```

The check presses a button on the simulated Lutron Pico remote. It expects the automation runner to switch on a simulated Tuya light through MQTT. [`src/harness/README.md`](../src/harness/README.md) describes the simulators.

To delete the cluster and its VM:

```bash
windsor down --destroy
```

## Open a pull request

Read [`CLAUDE.md`](../CLAUDE.md) first. It has the rules for facets, schema keys, and prose. Run `task test` before you open the pull request.
