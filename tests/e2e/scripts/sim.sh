#!/usr/bin/env bash
# Calls the control API of a harness simulator and prints the JSON answer.
# Usage: sim.sh tuya|lutron GET|POST <path> [json-body]

set -euo pipefail

simulator="$1"
method="$2"
path="$3"
body="${4:-}"

kubectl -n harness exec "deploy/${simulator}-simulator" -- python3 -c '
import sys, urllib.request
method, path, body = sys.argv[1:4]
request = urllib.request.Request(
    "http://127.0.0.1:8080" + path,
    data=(body or "{}").encode() if method == "POST" else None,
    method=method,
    headers={"Content-Type": "application/json"},
)
sys.stdout.write(urllib.request.urlopen(request, timeout=10).read().decode())
' "$method" "$path" "$body"
