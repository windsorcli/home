#!/usr/bin/env bash
# Prints a JSON array of the charts in charts/ that a change affects.
#
#   scripts/changed-charts.sh --all             each chart
#   scripts/changed-charts.sh <base> [<head>]   the charts that <base>...<head> changes (head defaults to HEAD)
#
# A chart is a directory charts/<chart>/ with a Chart.yaml. It is listed when the change touches
# charts/<chart>/ or a pin of the chart. A change to scripts/chart.sh or .github/workflows/chart.yaml lists each chart.

set -euo pipefail

cd "$(dirname "$0")/.."

# all_charts -> each chart directory name, one for each line
all_charts() {
  local dir
  for dir in charts/*/; do
    dir="${dir%/}"
    if [ -f "$dir/Chart.yaml" ]; then
      basename "$dir"
    fi
  done
}

# to_json -> the lines on stdin as a JSON array
to_json() {
  jq -R . | jq -sc .
}

if [ "${1:-}" = "--all" ]; then
  all_charts | to_json
  exit 0
fi

base="${1:?usage: $0 --all | <base> [<head>]}"
head="${2:-HEAD}"
changed=$(git diff --name-only "$base...$head" --)

if echo "$changed" | grep -qxE 'scripts/chart\.sh|\.github/workflows/chart\.yaml'; then
  all_charts | to_json
  exit 0
fi

{
  for chart in $(all_charts); do
    if echo "$changed" | grep -q "^charts/$chart/"; then
      echo "$chart"
      continue
    fi
    # A changed file outside charts/ with an OCIRepository url that ends in /<chart>, in its state at <head>.
    while read -r file; do
      [ -n "$file" ] || continue
      case "$file" in charts/*) continue ;; esac
      if git cat-file -e "$head:$file" 2>/dev/null &&
        git show "$head:$file" | grep -qE "^[[:space:]]*url:[[:space:]].*oci://.*/${chart}[[:space:]]*$"; then
        echo "$chart"
        break
      fi
    done <<<"$changed"
  done
} | to_json
