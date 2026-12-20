#!/usr/bin/env bash
# Prints the retained MQTT messages that match a topic filter, one "topic payload" line each.
# It runs in a bridge pod, with the MQTT login of the bridge.
# Usage: mqtt-retained.sh <namespace> <deployment> <mqtt-user> <topic-filter>

set -euo pipefail

namespace="$1"
deployment="$2"
user="$3"
filter="$4"

kubectl -n "$namespace" exec -i "deploy/${deployment}" -- python3 - "$user" "$filter" <<'PY'
import asyncio, sys
import aiomqtt

user, topic_filter = sys.argv[1:3]
password = open("/run/secrets/mqtt/password").read().strip()


async def main():
    async with aiomqtt.Client("broker.system-mqtt.svc", 1883, username=user, password=password) as client:
        await client.subscribe(topic_filter)
        try:
            async with asyncio.timeout(3):
                async for message in client.messages:
                    print(message.topic, bytes(message.payload or b"").decode())
        except TimeoutError:
            pass


asyncio.run(main())
PY
