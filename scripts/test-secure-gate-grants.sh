#!/usr/bin/env bash
# Composes the home layer for each set of bridges and renders its install components in the composed order.
# Fails when a client other than the secure gate can write the secure zone, or when the gate does not get its grants.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
ctx="secure-gate-grants-$$"
work=$(mktemp -d "$root/kustomize/.render.XXXXXX")
trap 'rm -rf "$work" "$root/contexts/$ctx"' EXIT
mkdir "$root/contexts/$ctx"

# Each other MQTT client is on, so that the check covers its grants.
clients='
  homeassistant:
    enabled: true
  automations:
    enabled: true
  panel:
    enabled: true
    actions:
      - clean
  tuya2mqtt:
    enabled: true
    devices:
      - id: bf0000000000000000aaaa
        name: Fake plug
        key: fake-local-key-0001
        ip: 192.168.50.21
  lutron2mqtt:
    enabled: true
    hub_ip: 192.0.2.10
    hub_fingerprint: "0000000000000000000000000000000000000000000000000000000000000000"
    pairing:
      ca: fake-ca
      cert: fake-cert
      key: fake-key'

printf 'kind: Blueprint\napiVersion: blueprints.windsorcli.dev/v1alpha1\nmetadata:\n  name: %s\nsources:\n  - name: template\n    install: true\n' \
  "$ctx" > "$root/contexts/$ctx/blueprint.yaml"

status=0
for bridges in zigbee2mqtt zwave "zigbee2mqtt zwave"; do
  read -ra enabled <<< "$bridges"
  echo "bridges: $bridges"
  {
    printf 'platform: docker\nmqtt:\n  enabled: true\n  shared_roots:\n    - homeassistant\ndns:\n  private_domain: home.test\nhome:%s\n' "$clients"
    for b in "${enabled[@]}"; do
      printf '  %s:\n    enabled: true\n' "$b"
    done
  } > "$root/contexts/$ctx/values.yaml"

  (cd "$root" && windsor show blueprint -c "$ctx") > "$work/blueprint.yaml"
  printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\ncomponents:\n' > "$work/kustomization.yaml"
  yq '.flux[] | select(.name == "home") | .install.components[] | "  - ../home/install/" + .' "$work/blueprint.yaml" \
    >> "$work/kustomization.yaml"

  kubectl kustomize "$work" | yq -o=json -I0 | python3 -I "$root/scripts/test-secure-gate-grants.py" "${enabled[@]}" || status=1
done
exit "$status"
