#!/usr/bin/env bash
# Fails when a container env value in the home install layer is not a string after Flux substitution.
# Flux writes each object to YAML again before it substitutes, so a quoted "${var:=true}" becomes the boolean true.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "$root/kustomize/.render.XXXXXX")
trap 'rm -rf "$work"' EXIT

# flux build substitutes only when postBuild.substitute has a key; each other variable takes its default.
cat > "$work/flux-kustomization.yaml" <<'YAML'
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: home-install
  namespace: flux-system
spec:
  interval: 5m
  path: ./home
  prune: true
  sourceRef:
    kind: GitRepository
    name: home
  postBuild:
    substitute:
      test_env_strings: "on"
YAML

# Each env value that is set and is not a string, as <kind>/<name> <container> <env name>: <value>.
not_strings=$(cat <<'YQ'
select(.kind != null) |
(.kind + "/" + .metadata.name) as $obj |
.. | select(type == "!!map" and has("containers")) |
((.containers // []) + (.initContainers // []))[] |
.name as $container |
(.env // [])[] |
select(has("value") and .value != null and (.value | tag) != "!!str") |
$obj + " " + $container + " " + .name + ": " + (.value | tostring)
YQ
)

# Renders the given components of the home install layer and checks their env values.
fail=0
check() {
  local name=$1
  shift
  {
    echo "apiVersion: kustomize.config.k8s.io/v1beta1"
    echo "kind: Kustomization"
    echo "components:"
    for component in "$@"; do
      echo "  - ../home/install/$component"
    done
  } > "$work/kustomization.yaml"

  local rendered bad
  if ! rendered=$(flux build kustomization home-install --namespace flux-system --path "$work" \
    --kustomization-file "$work/flux-kustomization.yaml" --dry-run 2>&1); then
    echo "FAIL: flux build of $name: $rendered" >&2
    fail=1
    return
  fi

  bad=$(echo "$rendered" | yq -N "$not_strings")
  if [ -n "$bad" ]; then
    while IFS= read -r line; do
      echo "FAIL: $name env value is not a string: $line" >&2
    done <<< "$bad"
    fail=1
  fi
}

cd "$root/kustomize/home/install"
apps=()
for app in */; do
  [ -f "$app/kustomization.yaml" ] && apps+=("${app%/}")
done

# A component that its parent lists in components: is in the render already.
# A facet picks one storage variant per app, so each variant renders in its own pass.
single=()
replicated=()
for kustomization in $(find "${apps[@]}" -mindepth 2 -name kustomization.yaml | sort); do
  component=$(dirname "$kustomization")
  if yq -e ".components // [] | contains([\"$(basename "$component")\"])" \
    "$(dirname "$component")/kustomization.yaml" >/dev/null 2>&1; then
    continue
  fi
  case "$component" in
    */storage/replicated) replicated+=("$component") ;;
    */storage/single) single+=("$component") ;;
    *) single+=("$component") replicated+=("$component") ;;
  esac
done

# The apps alone give the default env values; each component that a facet adds can patch env.
check "the apps" "${apps[@]}"
check "the apps with single storage" "${apps[@]}" ${single[@]+"${single[@]}"}
check "the apps with replicated storage" "${apps[@]}" ${replicated[@]+"${replicated[@]}"}

[ "$fail" -eq 0 ] && echo "home install env values are strings"
exit "$fail"
