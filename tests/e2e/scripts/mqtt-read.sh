#!/usr/bin/env bash
# Publishes an empty message to each topic on stdin as a writer, and prints one "read topic" or "unread topic" line each.
# A topic is read when the broker delivers it to a reader that subscribes to all of them. Each login is an MQTTUser.
# It fails when a login fails or the writer cannot publish.
# Usage: mqtt-read.sh <reader-namespace> <reader-user> <writer-namespace> <writer-user> < topics

set -euo pipefail

login() {
  kubectl -n "$1" get secret "mqtt-user-$2" -o jsonpath="{.data.$3}" | base64 -d
}

reader=$(login "$1" "$2" username)
reader_password=$(login "$1" "$2" password)
writer=$(login "$3" "$4" username)
writer_password=$(login "$3" "$4" password)
topics=$(cat)

# The broker stores the messages of the reader's session between its two logins, so no message is missed.
# The broker accepts each subscription, and drops the messages that the reader has no grant for.
# shellcheck disable=SC2016
out=$(kubectl -n system-mqtt exec -i deploy/mosquitto -c mosquitto -- sh -c '
set -e
topics=$(cat)
reader=$1 reader_password=$2 writer=$3 writer_password=$4 id=$5
shift 5
for topic in $topics; do set -- "$@" -t "$topic"; done
subscribe() {
  mosquitto_sub -h localhost -V 5 -q 1 -i "$id" -c -x 60 -F "read %t" -u "$reader" -P "$reader_password" "$@" 2>&1 </dev/null
}
subscribe -E "$@"
for topic in $topics; do
  error=$(mosquitto_pub -h localhost -V 5 -q 1 -u "$writer" -P "$writer_password" -t "$topic" -n 2>&1 </dev/null) || true
  [ -z "$error" ] || { echo "$topic: $error"; exit 1; }
done
subscribe -W 3 "$@" || [ $? -eq 27 ]
' sh "$reader" "$reader_password" "$writer" "$writer_password" "mqtt-read-$$-$RANDOM" <<<"$topics") || {
  echo "the reader could not subscribe, or the writer could not publish: $out" >&2
  exit 1
}

while read -r topic; do
  if grep -qxF "read $topic" <<<"$out"; then echo "read $topic"; else echo "unread $topic"; fi
done <<<"$topics"
