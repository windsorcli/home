#!/usr/bin/env bash
# Fails unless the rendered zigbee2mqtt Deployment keeps the ConfigMap roll conditions and the global settings.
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

env='.spec.template.spec.containers[] | select(.name == "zigbee2mqtt").env[]'
check "[$env | select(.name == \"ZIGBEE2MQTT_CONFIG_HOMEASSISTANT_ENABLED\" and .value == \"true\")] | length" 1 \
  "the zigbee2mqtt Deployment does not enable Home Assistant discovery"
check "[$env | select(.name == \"ZIGBEE2MQTT_CONFIG_ADVANCED_LAST_SEEN\" and .value == \"\${zigbee2mqtt_last_seen:=ISO_8601}\")] | length" 1 \
  "the zigbee2mqtt Deployment does not set the last-seen format with a default"
check "[$env | select(.name == \"ZIGBEE2MQTT_CONFIG_AVAILABILITY_ENABLED\" and .value == \"\${zigbee2mqtt_availability:=true}\")] | length" 1 \
  "the zigbee2mqtt Deployment does not set availability with a default"

[ "$fail" -eq 0 ] && echo "zigbee2mqtt roll conditions hold"
exit "$fail"
