#!/usr/bin/env bash
# Builds the image in src/<dir>/ and sets its tag and digest in each reference outside src/.
# A reference has the form ghcr.io/windsorcli/<image>:<VERSION>@sha256:<digest>.
#
#   scripts/image.sh <dir>                 build, then write the tag and digest into each reference
#   scripts/image.sh <dir> --check         verify each reference uses VERSION and one digest; non-zero on drift (CI)
#   scripts/image.sh <dir> --tag           print the version
#   scripts/image.sh <dir> --digest        print the digest that the references pin
#   scripts/image.sh <dir> --image         print the image repository
#   scripts/image.sh <dir> --build <out>   build <out>/image.tar and print its index digest
#   scripts/image.sh <dir> --push <ref>    build and push the image to <ref>
#
# The image is ghcr.io/windsorcli/<dir>, or the name in src/<dir>/IMAGE. An image with
# src/<dir>/build-base.sh gets the base that the script builds as the build context "runtime".

set -euo pipefail

cd "$(dirname "$0")/.."

DIR="${1:?usage: $0 <dir> [--check|--tag|--digest|--image|--build <out>|--push <ref>]}"
MODE="${2:-}"
IMAGE_DIR="src/$DIR"
VERSION_FILE="$IMAGE_DIR/VERSION"
BUILDKIT_FILE=".github/buildkit.yaml"
SOURCE_URL="https://github.com/windsorcli/home"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

if [ ! -f "$IMAGE_DIR/Dockerfile" ] || [ ! -f "$VERSION_FILE" ]; then
  echo "error: $IMAGE_DIR MUST have a Dockerfile and a VERSION file" >&2
  exit 1
fi

# image_name -> the package name: the one name in IMAGE when the file exists, else DIR
image_name() {
  if [ -f "$IMAGE_DIR/IMAGE" ]; then
    local name
    name=$(tr -d '[:space:]' < "$IMAGE_DIR/IMAGE")
    if ! echo "$name" | grep -qxE '[a-z0-9][a-z0-9._-]*'; then
      echo "error: $IMAGE_DIR/IMAGE MUST hold one image name, not '$name'" >&2
      exit 1
    fi
    echo "$name"
  else
    echo "$DIR"
  fi
}

NAME=$(image_name)
IMAGE="ghcr.io/windsorcli/$NAME"
IMAGE_RE="ghcr\\.io/windsorcli/${NAME//./\\.}"

# image_tag -> the X.Y.Z in VERSION, or an error when the file has none
image_tag() {
  local version
  version=$(tr -d '[:space:]' < "$VERSION_FILE")
  if ! echo "$version" | grep -qxE '[0-9]+\.[0-9]+\.[0-9]+'; then
    echo "error: $VERSION_FILE MUST hold a version like 1.2.3, not '$version'" >&2
    exit 1
  fi
  echo "$version"
}

# ref_files -> the files outside src/ and .github/ that name IMAGE with a tag
ref_files() {
  git grep -I -l --untracked -E "${IMAGE_RE}:" -- . ':!src' ':!.github' || true
}

# refs -> each IMAGE:<tag>... token in the reference files, one for each match
refs() {
  local file
  ref_files | while read -r file; do
    grep -oE "${IMAGE_RE}:[^[:space:]\"',]*" "$file" || true
  done
}

# pinned_digest -> the one digest that the references pin, or an error when there is none or several
pinned_digest() {
  local digests
  digests=$(refs | sed -n 's/.*@\(sha256:[0-9a-f]\{64\}\)$/\1/p' | sort -u)
  if [ -z "$digests" ]; then
    echo "error: no ${IMAGE}:<tag>@sha256:<digest> reference outside src/" >&2
    exit 1
  fi
  if [ "$(echo "$digests" | wc -l)" -ne 1 ]; then
    echo "error: the references to $IMAGE pin more than one digest:" >&2
    echo "$digests" >&2
    exit 1
  fi
  echo "$digests"
}

# check -> fails unless each reference has the form IMAGE:<VERSION>@sha256:<digest> with one digest
check() {
  local want ref bad=0
  want=$(image_tag)
  if [ -z "$(refs)" ]; then
    echo "error: no ${IMAGE}:${want}@sha256:<digest> reference outside src/" >&2
    exit 1
  fi
  while read -r ref; do
    if ! echo "$ref" | grep -qE "^${IMAGE_RE}:${want//./\\.}@sha256:[0-9a-f]{64}$"; then
      echo "error: reference '$ref' is not ${IMAGE}:${want}@sha256:<digest>" >&2
      bad=1
    fi
  done < <(refs)
  [ "$bad" -eq 0 ] || { echo "Run 'task image -- $DIR' and commit the change." >&2; exit 1; }
  pinned_digest >/dev/null
  echo "Image $NAME ${want} is up to date"
}

# builder -> the name of a buildx builder that runs the BuildKit image in BUILDKIT_FILE, created when missing
builder() {
  local buildkit name
  buildkit=$(sed -n 's/^image: *\([^ ]*\).*/\1/p' "$BUILDKIT_FILE")
  name="windsorcli-$(printf '%s' "$buildkit" | sha256sum | cut -c1-12)"
  if ! docker buildx inspect "$name" >/dev/null 2>&1; then
    docker buildx create --name "$name" --driver docker-container --driver-opt "image=$buildkit" >/dev/null
  fi
  echo "$name"
}

# buildx <output> -> builds IMAGE_DIR for both platforms into the buildx output
buildx() {
  local name args=()
  name=$(builder)
  if [ -x "$IMAGE_DIR/build-base.sh" ]; then
    args+=(--build-context "runtime=$("$IMAGE_DIR/build-base.sh" "$work/base")")
  fi
  SOURCE_DATE_EPOCH=0 docker buildx build --builder "$name" \
    --platform linux/amd64,linux/arm64 --provenance=false --sbom=false \
    --build-arg "VERSION=$(image_tag)" \
    --label "org.opencontainers.image.source=$SOURCE_URL" \
    ${args[@]+"${args[@]}"} \
    --output "$1" "$IMAGE_DIR" >"$work/build.log" 2>&1 || {
    cat "$work/build.log" >&2
    exit 1
  }
}

# build <out> -> builds <out>/image.tar and prints its index digest
build() {
  mkdir -p "$1"
  buildx "type=oci,dest=$1/image.tar,rewrite-timestamp=true"
  tar -xOf "$1/image.tar" index.json | jq -r '.manifests[0].digest'
}

# write_refs -> writes the tag in VERSION and the digest of a local build into each reference
write_refs() {
  local tag digest file
  if [ -z "$(ref_files)" ]; then
    echo "error: no file outside src/ names ${IMAGE}:<tag>@sha256:<digest>; add the reference first" >&2
    exit 1
  fi
  tag=$(image_tag)
  digest=$(build "$work/out")
  ref_files | while read -r file; do
    sed -E "s#(${IMAGE_RE}):[0-9A-Za-z._-]+(@sha256:[0-9a-f]{64})?#\\1:${tag}@${digest}#g" "$file" > "$work/ref"
    cat "$work/ref" > "$file"
    echo "Set ${IMAGE}:${tag}@${digest} in $file"
  done
}

case "$MODE" in
  --tag)
    image_tag
    ;;
  --image)
    echo "$IMAGE"
    ;;
  --digest)
    pinned_digest
    ;;
  --build)
    build "${3:?usage: $0 <dir> --build <out>}"
    ;;
  --push)
    buildx "type=image,name=${3:?usage: $0 <dir> --push <ref>},push=true,rewrite-timestamp=true"
    ;;
  --check)
    check
    ;;
  "")
    write_refs
    ;;
  *)
    echo "usage: $0 <dir> [--check|--tag|--digest|--image|--build <out>|--push <ref>]" >&2
    exit 2
    ;;
esac
