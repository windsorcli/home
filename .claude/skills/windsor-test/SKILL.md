---
name: windsor-test
description: Write, run, and fix tests. Covers Windsor blueprint (facet) .test.yaml files and Chainsaw e2e tests in tests/e2e/.
---

# Windsor Test

## Apply when
- Adding or modifying facets in `contexts/_template/facets/`
- Adding or modifying test cases in `contexts/_template/tests/`
- A test is failing and needs diagnosis and fixing
- Asked to verify a feature is tested
- A change needs a test of what runs on a cluster

## Running tests

```bash
task test             # all tests except the charts
task test:charts      # helm unittest; needs the helm-unittest plugin
task test:blueprint   # windsor test — all .test.yaml files
task test:e2e LEG=local                    # Chainsaw tests of a CI leg, on the current cluster
task test:e2e SELECTOR=facet=app-panel     # one facet
```

## Which test to write

| What the test checks | Test |
|---|---|
| What a facet composes: Kustomizations, components, substitutions | `.test.yaml` in `contexts/_template/tests/` |
| What a cluster does: applied objects, status, a Job, MQTT or HTTP behavior | Chainsaw test in `tests/e2e/` |
| Code that runs with no cluster, such as a script or a PrometheusRule | A unit test for the native runner of that code (see below) |

Do not add a shell test script.

A task only starts test runners. Add the runner of a new test group to `task test`, not to a new task. Do not put a test file list, a loop over test files, or an assertion in `Taskfile.yaml`. Name a new test so that its runner finds it:

| Code | Test file | Runner |
|---|---|---|
| A Python ConfigMap script | `test_<name>.py` next to the script | `unittest` discovery in the pinned image |
| A `.cjs` ConfigMap script | `test/<name>.test.cjs` next to the script | `node --test` in the pinned image |
| A `src/` project | `src/<dir>/tests/test_<name>.py` | `pytest` |
| A chart | `charts/<chart>/tests/*.yaml` | `helm unittest` |
| A PrometheusRule | `prometheus-rule.test.yaml` next to the rule | `promtool` |

A new directory of Python script tests needs an `__init__.py`, or discovery skips it.

## Chainsaw tests

Each facet has one test, `tests/e2e/<facet>/chainsaw-test.yaml`, with the label `facet: <facet>`. List a new facet in `tests/e2e/legs.yaml`, or no CI job runs its test. `task lint:legs` checks both.

Use native steps: `apply`, `create`, `assert`, `error`, and `wait`. Use `script` or `command` only when no native step can make the check, such as an exec into a pod. Read a live object into a template with `x_k8s_get`, as `tests/e2e/test-harness/chainsaw-test.yaml` does.

## Blueprint test file structure

Location: `contexts/_template/tests/<facet-name>.test.yaml`

```yaml
# <facet-name>.yaml facet tests
# One-line description of what this facet covers.

x-defaults:
  network: &default-network
    cidr_block: 10.5.0.0/16
    loadbalancer_driver: kube-vip
    loadbalancer_mode: arp
    loadbalancer_ips:
      start: "10.5.1.10"
      end: "10.5.1.100"

  cluster: &default-cluster
    driver: talos
    controlplanes:
      nodes:
        controlplane-1:
          endpoint: 10.5.0.10:50000
          node: 10.5.0.10
          hostname: controlplane-1
    workers:
      volumes:
        - /var/mnt/local

cases:
  - name: descriptive name of what this case proves
    values:
      provider: metal
      # ... blueprint values
    expect:
      kustomize:
        - name: kustomization-name
          path: some/path
          dependsOn:
            - other-kustomization
          components:
            - component-name
          timeout: 10m
          interval: 5m
    exclude:
      kustomize:
        - name: should-not-appear
```

## Writing good test cases

- **Minimal case first**: test the simplest enabled config, assert only what this facet produces
- **Cover conditions**: one case per meaningful branch (enabled, disabled, each conditional component)
- **Use anchors**: define `&default-network` and `&default-cluster` in `x-defaults` and reference with `*default-network`
- **Name cases clearly**: describe the scenario, not the implementation ("docker desktop uses nodeport" not "test case 3")
- **`expect`**: asserts exact match — every listed field must match, extra fields in output are fine
- **`exclude`**: asserts the named entry is absent from output — use to verify `when:` guards work
- **`terraformOutputs`**: include when the facet uses compute/workstation outputs (docker platform cases often need this)

## Common test patterns

### Testing a conditional component
```yaml
- name: private DNS enables coredns component
  values:
    provider: metal
    addons:
      private_dns:
        enabled: true
  expect:
    kustomize:
      - name: gateway-resources
        components:
          - nginx
          - nginx/coredns   # appears when private_dns enabled
          - nginx/web
```

### Testing a disabled feature
```yaml
- name: excludes gateway when disabled
  values:
    provider: metal
    gateway:
      enabled: false
  exclude:
    kustomize:
      - name: gateway-resources
```

### Testing docker-desktop nodeport selection
```yaml
- name: docker desktop uses nodeport
  values:
    platform: docker
    workstation:
      enabled: true
      runtime: docker-desktop
  terraformOutputs:
    compute:
      controlplanes:
        - endpoint: 10.5.0.10:6443
          node: 10.5.0.10
          hostname: controlplane-1
      workers: []
    workstation:
      registries: {}
  expect:
    kustomize:
      - name: gateway-resources
        components:
          - nginx/nodeport
```

## Diagnosing failures

`windsor test` reports the failing case name and the field mismatch. Common root causes:

| Symptom | Likely cause |
|---------|-------------|
| Component present but not expected | `when:` condition evaluates true unexpectedly |
| Component absent but expected | Expression bug (`??` default wrong, `==` mismatch) |
| Wrong `path` | Facet kustomize entry has wrong path string |
| Entire kustomization missing | `when:` guard blocks it; check effective values |
| Wrong component order | Components are order-sensitive; match facet order in test |

After fixing a facet, always run `task test:blueprint` to confirm. Fix and re-run until clean.
