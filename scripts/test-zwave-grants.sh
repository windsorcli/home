#!/usr/bin/env bash
# Renders the zwave component and fails when a grant leaves the home zone, or when port 3000 has the wrong rule.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "$root/kustomize/.render.XXXXXX")
trap 'rm -rf "$work"' EXIT

render() {
  printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\ncomponents:\n' > "$work/kustomization.yaml"
  for c in "$@"; do echo "  - ../home/install/$c" >> "$work/kustomization.yaml"; done
  kubectl kustomize "$work"
}

render zwave zwave/websocket zwave/automations | yq -o=json -I0 | python3 -I "$root/scripts/test-zwave-grants.py"

open=$(render zwave zwave/websocket | yq 'select(.kind == "NetworkPolicy").spec.ingress[].ports[].port')
closed=$(render zwave | yq 'select(.kind == "NetworkPolicy").spec.ingress | length')
[ "$open" = 3000 ] || { echo "FAIL: the websocket component does not open port 3000" >&2; exit 1; }
[ "$closed" = 0 ] || { echo "FAIL: the zwave component opens ingress without the websocket component" >&2; exit 1; }
echo "zwave port 3000 rules hold"
