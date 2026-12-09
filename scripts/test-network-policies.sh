#!/usr/bin/env bash
# Tests the Home Assistant NetworkPolicy by rendering the component with kustomize and checking it with yq.
set -euo pipefail

dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
mkdir -p "$dir/stack"
cp -R kustomize/home/install/home-assistant "$dir/component"
cat > "$dir/stack/kustomization.yaml" <<'KUSTOMIZATION'
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
components:
  - ../component
KUSTOMIZATION

policy=$(kustomize build "$dir/stack" | yq 'select(.kind == "NetworkPolicy" and .metadata.name == "home-assistant")')

fail=0
check() {
  local name=$1 expr=$2 want=$3 got
  got=$(echo "$policy" | yq "$expr")
  if [ "$got" != "$want" ]; then
    echo "FAIL: $name: got '$got', want '$want'"
    fail=1
  else
    echo "ok: $name"
  fi
}

check "namespace" '.metadata.namespace' 'home-assistant'
check "pod selector" '.spec.podSelector.matchLabels."app.kubernetes.io/name"' 'home-assistant'
check "policy types" '.spec.policyTypes | join(",")' 'Ingress'
check "one ingress rule" '.spec.ingress | length' '1'
check "peer count" '.spec.ingress[0].from | length' '2'
check "gateway namespace" '.spec.ingress[0].from[0].namespaceSelector.matchLabels."kubernetes.io/metadata.name"' 'system-gateway'
check "gateway has no pod selector" '.spec.ingress[0].from[0].podSelector // "none"' 'none'
check "routine namespace" '.spec.ingress[0].from[1].namespaceSelector.matchLabels."kubernetes.io/metadata.name"' 'automations'
check "routine pod label" '.spec.ingress[0].from[1].podSelector.matchLabels."app.kubernetes.io/name"' 'automation-runner'
check "ports" '.spec.ingress[0].ports | map(.protocol + ":" + (.port | tostring)) | join(",")' 'TCP:8123'

exit $fail
