#!/usr/bin/env bash
# Packages the Helm chart in charts/<chart>/ as a reproducible OCI chart and sets its tag and digest in each pin.
# A pin is an OCIRepository outside charts/ whose url ends in /<chart>, with ref.tag and ref.digest.
#
#   scripts/chart.sh <chart>                 package, then write the version and digest into each pin
#   scripts/chart.sh <chart> --check         verify Chart.yaml and each pin; non-zero on drift (CI)
#   scripts/chart.sh <chart> --version       print the chart version
#   scripts/chart.sh <chart> --digest        print the digest that the pins use
#   scripts/chart.sh <chart> --image         print the chart repository
#   scripts/chart.sh <chart> --package <out> write the chart archive, config, and manifest to <out>; print the manifest digest
#   scripts/chart.sh <chart> --push <ref>    package and push the chart to <ref>, a registry reference with a tag
#
# The chart is ghcr.io/windsorcli/home/charts/<chart>. The archive has sorted entries, a zero time, no owner,
# and an uncompressed gzip stream, and the manifest has the Helm media types and no time annotation, so
# the digest is the same on each machine. It needs python3, yq, and jq; --push also needs oras.

set -euo pipefail

cd "$(dirname "$0")/.."

CHART="${1:?usage: $0 <chart> [--check|--version|--digest|--image|--package <out>|--push <ref>]}"
MODE="${2:-}"
CHART_DIR="charts/$CHART"
REPO="ghcr.io/windsorcli/home/charts/$CHART"
SOURCE_URL="https://github.com/windsorcli/home"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

if [ ! -f "$CHART_DIR/Chart.yaml" ]; then
  echo "error: $CHART_DIR MUST have a Chart.yaml" >&2
  exit 1
fi

# chart_field <key> -> a top-level string in Chart.yaml
chart_field() {
  yq -r ".$1 // \"\"" "$CHART_DIR/Chart.yaml"
}

# chart_version -> the X.Y.Z in Chart.yaml, or an error when it has none
chart_version() {
  local version
  version=$(chart_field version)
  if ! echo "$version" | grep -qxE '[0-9]+\.[0-9]+\.[0-9]+'; then
    echo "error: version in $CHART_DIR/Chart.yaml MUST be like 1.2.3, not '$version'" >&2
    exit 1
  fi
  echo "$version"
}

# pin_files -> the files outside charts/ with an OCIRepository url that ends in /<chart>
pin_files() {
  git grep -I -l --untracked -E "^[[:space:]]*url:[[:space:]].*oci://.*/${CHART}[[:space:]]*$" -- . ':!charts' ':!scripts' ':!.github' || true
}

# pin_value <file> <key> -> the value of ref.<key> in a pin file, without quotes
pin_value() {
  awk -v key="$2" '
    /^[[:space:]]*ref:[[:space:]]*$/ { inref = 1; next }
    inref && $1 == key ":" { v = $2; gsub(/"/, "", v); print v; exit }
    inref && /^[^[:space:]]/ { inref = 0 }
  ' "$1"
}

# pinned_digest -> the one digest that the pins use, or an error when there is none or several
pinned_digest() {
  local digests file
  digests=$(for file in $(pin_files); do pin_value "$file" digest; done | sort -u)
  if [ -z "$digests" ]; then
    echo "error: no pin for $CHART with a ref.digest outside charts/" >&2
    exit 1
  fi
  if [ "$(echo "$digests" | wc -l)" -ne 1 ]; then
    echo "error: the pins for $CHART use more than one digest:" >&2
    echo "$digests" >&2
    exit 1
  fi
  echo "$digests"
}

# check -> fails unless appVersion equals version and each pin has ref.tag equal to version and one ref.digest
check() {
  local want app file tag digest bad=0
  want=$(chart_version)
  app=$(chart_field appVersion)
  if [ "$app" != "$want" ]; then
    echo "error: appVersion '$app' in $CHART_DIR/Chart.yaml MUST equal version '$want'" >&2
    bad=1
  fi
  if [ -z "$(pin_files)" ]; then
    echo "error: no pin for $CHART outside charts/; add the OCIRepository first" >&2
    exit 1
  fi
  for file in $(pin_files); do
    tag=$(pin_value "$file" tag)
    digest=$(pin_value "$file" digest)
    if [ "$tag" != "$want" ]; then
      echo "error: ref.tag '$tag' in $file is not $want" >&2
      bad=1
    fi
    if ! echo "$digest" | grep -qxE 'sha256:[0-9a-f]{64}'; then
      echo "error: ref.digest '$digest' in $file is not sha256:<digest>" >&2
      bad=1
    fi
  done
  [ "$bad" -eq 0 ] || { echo "Run 'task chart -- $CHART' and commit the change." >&2; exit 1; }
  pinned_digest >/dev/null
  echo "Chart $CHART ${want} is up to date"
}

# archive <file> -> writes the chart archive for CHART_DIR: sorted, zero time, no owner, stored gzip
archive() {
  python3 -I - "$CHART_DIR" "$CHART" "$1" <<'PY'
import fnmatch, gzip, io, os, struct, sys, tarfile, zlib

chart_dir, name, out = sys.argv[1:4]

patterns = []
ignore = os.path.join(chart_dir, ".helmignore")
if os.path.exists(ignore):
    for line in open(ignore):
        line = line.strip()
        if line and not line.startswith("#"):
            if line.startswith("!"):
                sys.exit("error: .helmignore negation is not supported")
            patterns.append(line)

def ignored(rel):
    parts = rel.split("/")
    for pattern in patterns:
        is_dir = pattern.endswith("/")
        pattern = pattern.rstrip("/").lstrip("/")
        if is_dir:
            if any(fnmatch.fnmatchcase(part, pattern) for part in parts[:-1]):
                return True
        elif fnmatch.fnmatchcase(rel, pattern) or fnmatch.fnmatchcase(parts[-1], pattern):
            return True
        elif any(fnmatch.fnmatchcase(part, pattern) for part in parts[:-1]):
            return True
    return False

files = []
for root, dirs, names in os.walk(chart_dir):
    for entry in names:
        rel = os.path.relpath(os.path.join(root, entry), chart_dir).replace(os.sep, "/")
        if rel != ".helmignore" and not ignored(rel):
            files.append(rel)
files.sort()

raw = io.BytesIO()
with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tar:
    for rel in files:
        data = open(os.path.join(chart_dir, rel), "rb").read()
        info = tarfile.TarInfo(f"{name}/{rel}")
        info.size = len(data)
        info.mtime = 0
        info.mode = 0o644
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        tar.addfile(info, io.BytesIO(data))
data = raw.getvalue()

# Stored deflate blocks do not depend on the zlib build.
body = bytearray()
for start in range(0, len(data), 65535):
    block = data[start:start + 65535]
    final = 1 if start + 65535 >= len(data) else 0
    body += struct.pack("<BHH", final, len(block), len(block) ^ 0xFFFF) + block
header = b"\x1f\x8b\x08\x00" + struct.pack("<I", 0) + b"\x00\xff"
trailer = struct.pack("<II", zlib.crc32(data) & 0xFFFFFFFF, len(data) & 0xFFFFFFFF)
with open(out, "wb") as handle:
    handle.write(header + bytes(body) + trailer)

assert gzip.decompress(open(out, "rb").read()) == data
PY
}

# package <out> -> writes the archive, config.json, and manifest.json to <out>; prints the manifest digest
package() {
  local out="$1" version tgz config_digest layer_digest
  version=$(chart_version)
  mkdir -p "$out"
  tgz="$out/${CHART}-${version}.tgz"
  archive "$tgz"
  yq -o=json '.' "$CHART_DIR/Chart.yaml" | jq -cS . | tr -d '\n' > "$out/config.json"
  config_digest="sha256:$(shasum -a 256 "$out/config.json" | cut -d' ' -f1)"
  layer_digest="sha256:$(shasum -a 256 "$tgz" | cut -d' ' -f1)"
  jq -ncS \
    --arg cd "$config_digest" --argjson cs "$(wc -c < "$out/config.json" | tr -d ' ')" \
    --arg ld "$layer_digest" --argjson ls "$(wc -c < "$tgz" | tr -d ' ')" \
    --arg title "$CHART" --arg version "$version" --arg description "$(chart_field description)" \
    --arg source "$SOURCE_URL" '{
      schemaVersion: 2,
      mediaType: "application/vnd.oci.image.manifest.v1+json",
      config: {mediaType: "application/vnd.cncf.helm.config.v1+json", digest: $cd, size: $cs},
      layers: [{mediaType: "application/vnd.cncf.helm.chart.content.v1.tar+gzip", digest: $ld, size: $ls}],
      annotations: {
        "org.opencontainers.image.title": $title,
        "org.opencontainers.image.version": $version,
        "org.opencontainers.image.description": $description,
        "org.opencontainers.image.source": $source
      }
    }' | tr -d '\n' > "$out/manifest.json"
  echo "sha256:$(shasum -a 256 "$out/manifest.json" | cut -d' ' -f1)"
}

# push <ref> -> pushes the packaged chart to <ref> with the tag in <ref>
push() {
  local ref="$1" repo digest
  repo="${ref%:*}"
  digest=$(package "$work/push")
  oras blob push "$repo" "$work/push/config.json" >/dev/null
  oras blob push "$repo" "$work/push/${CHART}-$(chart_version).tgz" >/dev/null
  oras manifest push "$ref" "$work/push/manifest.json" >/dev/null
  echo "Pushed ${ref}@${digest}"
}

# write_pins -> writes the version and the digest of a local package into each pin
write_pins() {
  local version digest file
  if [ -z "$(pin_files)" ]; then
    echo "error: no pin for $CHART outside charts/; add the OCIRepository first" >&2
    exit 1
  fi
  version=$(chart_version)
  digest=$(package "$work/out")
  for file in $(pin_files); do
    awk -v tag="$version" -v digest="$digest" '
      /^[[:space:]]*ref:[[:space:]]*$/ { inref = 1 }
      inref && $1 == "tag:" { sub(/tag:.*/, "tag: \"" tag "\""); }
      inref && $1 == "digest:" { sub(/digest:.*/, "digest: " digest); inref = 0 }
      { print }
    ' "$file" > "$work/pin"
    cat "$work/pin" > "$file"
    echo "Set ${REPO}:${version}@${digest} in $file"
  done
}

case "$MODE" in
  --version)
    chart_version
    ;;
  --image)
    echo "$REPO"
    ;;
  --digest)
    pinned_digest
    ;;
  --package)
    package "${3:?usage: $0 <chart> --package <out>}"
    ;;
  --push)
    push "${3:?usage: $0 <chart> --push <ref>}"
    ;;
  --check)
    check
    ;;
  "")
    write_pins
    ;;
  *)
    echo "usage: $0 <chart> [--check|--version|--digest|--image|--package <out>|--push <ref>]" >&2
    exit 2
    ;;
esac
