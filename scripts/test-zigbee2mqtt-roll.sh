#!/usr/bin/env bash
# Fails unless the rendered zigbee2mqtt Deployment keeps the conditions for the Windsor ConfigMap roll.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "$root/kustomize/.render.XXXXXX")
trap 'rm -rf "$work"' EXIT

cat > "$work/kustomization.yaml" <<'YAML'
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
components:
  - ../home/install/zigbee2mqtt
  - ../home/install/zigbee2mqtt/config
YAML

deployment=$(kubectl kustomize "$work" | yq 'select(.kind == "Deployment" and .metadata.name == "zigbee2mqtt")')

fail=0
check() {
  if [ "$(echo "$deployment" | yq "$1")" != "$2" ]; then
    echo "FAIL: $3" >&2
    fail=1
  fi
}

check '[.spec.template.spec.volumes[] | select(.configMap.name == "zigbee2mqtt-config")] | length' 1 \
  "the zigbee2mqtt Deployment has no configMap volume of zigbee2mqtt-config"
check '(.metadata.annotations["windsorcli.dev/configmap-roll"] // "") != "false" and (.spec.template.metadata.annotations["windsorcli.dev/configmap-roll"] // "") != "false"' true \
  "the zigbee2mqtt Deployment sets windsorcli.dev/configmap-roll: \"false\""
check '.spec.strategy.type' Recreate \
  "the zigbee2mqtt Deployment does not use the Recreate strategy"

[ "$fail" -eq 0 ] && echo "zigbee2mqtt roll conditions hold"
exit "$fail"
