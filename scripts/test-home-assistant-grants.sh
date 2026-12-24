#!/usr/bin/env bash
# Composes the home layer for each set of apps and renders its install components in the composed order.
# Fails when the broker would refuse Home Assistant, or when Home Assistant can write a topic outside its grants.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
ctx="home-assistant-grants-$$"
work=$(mktemp -d "$root/kustomize/.render.XXXXXX")
trap 'rm -rf "$work" "$root/contexts/$ctx"' EXIT
mkdir "$root/contexts/$ctx"

printf 'kind: Blueprint\napiVersion: blueprints.windsorcli.dev/v1alpha1\nmetadata:\n  name: %s\nsources:\n  - name: template\n    install: true\n' \
  "$ctx" > "$root/contexts/$ctx/blueprint.yaml"

# Prints the values that an app needs in addition to its enabled key.
app_values() {
  case "$1" in
    panel)
      printf '    actions:\n      - clean\n' ;;
    tuya2mqtt)
      printf '    devices:\n      - id: bf0000000000000000aaaa\n        name: Fake plug\n        key: fake-local-key-0001\n        ip: 192.0.2.21\n' ;;
    lutron2mqtt)
      printf '    hub_ip: 192.0.2.10\n    hub_fingerprint: "%064d"\n    pairing:\n      ca: fake-ca\n      cert: fake-cert\n      key: fake-key\n' 0 ;;
  esac
}

# The panel needs a bridge, so it is on only in the sets with every app.
others=(zigbee2mqtt zwave tuya2mqtt lutron2mqtt frigate automations)
all=$(IFS=,; echo "${others[*]}")
status=0
for apps in homeassistant "${others[@]/#/homeassistant,}" "homeassistant,panel,$all" "panel,$all"; do
  IFS=, read -ra enabled <<< "$apps"
  echo "apps: ${enabled[*]}"
  {
    printf 'platform: docker\nmqtt:\n  enabled: true\n  shared_roots:\n    - homeassistant\ndns:\n  private_domain: home.test\nhome:\n'
    for app in "${enabled[@]}"; do
      printf '  %s:\n    enabled: true\n' "$app"
      app_values "$app"
    done
  } > "$root/contexts/$ctx/values.yaml"

  (cd "$root" && windsor show blueprint -c "$ctx") > "$work/blueprint.yaml"
  printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\ncomponents:\n' > "$work/kustomization.yaml"
  yq '.flux[] | select(.name == "home") | .install.components[] | "  - ../home/install/" + .' "$work/blueprint.yaml" \
    >> "$work/kustomization.yaml"

  kubectl kustomize "$work" | yq -o=json -I0 | python3 -I "$root/scripts/test-home-assistant-grants.py" "${enabled[@]}" || status=1
done
exit "$status"
