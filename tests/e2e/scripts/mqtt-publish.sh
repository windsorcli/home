#!/usr/bin/env bash
# Publishes an empty message to each topic on stdin, and prints one "allowed topic" or "refused topic" line each.
# It uses the login of an MQTTUser, from inside the broker pod. It fails when the login or a publish has another error.
# Usage: mqtt-publish.sh <namespace> <mqtt-user> < topics

set -euo pipefail

namespace="$1"
secret="mqtt-user-$2"

username=$(kubectl -n "$namespace" get secret "$secret" -o jsonpath='{.data.username}' | base64 -d)
password=$(kubectl -n "$namespace" get secret "$secret" -o jsonpath='{.data.password}' | base64 -d)

# With MQTT 5 and QoS 1, the broker gives the reason for each refused publish.
# shellcheck disable=SC2016
kubectl -n system-mqtt exec -i deploy/mosquitto -c mosquitto -- sh -c '
while read -r topic; do
  if out=$(mosquitto_pub -h localhost -V 5 -q 1 -u "$1" -P "$2" -t "$topic" -n 2>&1 </dev/null) && [ -z "$out" ]; then
    echo "allowed $topic"
    continue
  fi
  case "$out" in
    *Publish*"ot authorized"*) echo "refused $topic" ;;
    *) echo "error $topic: $out"; exit 1 ;;
  esac
done
' sh "$username" "$password"
