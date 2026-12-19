#!/usr/bin/env bash
# Prints a JSON array of the image directories in src/ that a change affects.
#
#   scripts/changed-images.sh --all             each image
#   scripts/changed-images.sh <base> [<head>]   the images that <base>...<head> changes (head defaults to HEAD)
#
# An image is a directory src/<dir>/ with a VERSION file and a Dockerfile. It is listed when the change
# touches src/<dir>/ or a file that names the image with a tag. A change to scripts/image.sh,
# .github/buildkit.yaml, or .github/workflows/image.yaml lists each image.

set -euo pipefail

cd "$(dirname "$0")/.."

# all_images -> each image directory, one for each line
all_images() {
  local dir
  for dir in src/*/; do
    dir="${dir%/}"
    if [ -f "$dir/VERSION" ] && [ -f "$dir/Dockerfile" ]; then
      basename "$dir"
    fi
  done
}

# image_name <dir> -> the package name of the image
image_name() {
  if [ -f "src/$1/IMAGE" ]; then
    tr -d '[:space:]' < "src/$1/IMAGE"
  else
    echo "$1"
  fi
}

# to_json -> the lines on stdin as a JSON array
to_json() {
  jq -R . | jq -sc .
}

if [ "${1:-}" = "--all" ]; then
  all_images | to_json
  exit 0
fi

base="${1:?usage: $0 --all | <base> [<head>]}"
head="${2:-HEAD}"
changed=$(git diff --name-only "$base...$head" --)

if echo "$changed" | grep -qxE 'scripts/image\.sh|\.github/buildkit\.yaml|\.github/workflows/image\.yaml'; then
  all_images | to_json
  exit 0
fi

{
  for dir in $(all_images); do
    name=$(image_name "$dir")
    if echo "$changed" | grep -q "^src/$dir/"; then
      echo "$dir"
      continue
    fi
    # A changed file outside src/ that names the image with a tag, in its state at <head>.
    while read -r file; do
      [ -n "$file" ] || continue
      case "$file" in src/*) continue ;; esac
      if git cat-file -e "$head:$file" 2>/dev/null &&
        git show "$head:$file" | grep -qE "ghcr\.io/windsorcli/${name//./\\.}:"; then
        echo "$dir"
        break
      fi
    done <<<"$changed"
  done
} | to_json
