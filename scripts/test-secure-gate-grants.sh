#!/usr/bin/env bash
# Renders each MQTT client of the home layer and fails when a client other than the secure gate can write the secure zone.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "$root/kustomize/.render.XXXXXX")
trap 'rm -rf "$work"' EXIT

printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\ncomponents:\n' > "$work/kustomization.yaml"
for c in \
  zigbee2mqtt zigbee2mqtt/automations zigbee2mqtt/panel \
  zwave zwave/automations \
  tuya2mqtt lutron2mqtt panel home-assistant \
  secure-gate secure-gate/zigbee2mqtt secure-gate/zwave secure-gate/discovery; do
  echo "  - ../home/install/$c" >> "$work/kustomization.yaml"
done

kubectl kustomize "$work" | yq -o=json -I0 | python3 -I "$root/scripts/test-secure-gate-grants.py"
