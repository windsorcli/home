#!/usr/bin/env bash
# Prints the retained MQTT messages that match a topic filter, one "topic payload" line each.
# It reads the broker with the login of the harness check user, from inside a bridge pod.
# Usage: mqtt-retained.sh <namespace> <deployment> <topic-filter>

set -euo pipefail

namespace="$1"
deployment="$2"
filter="$3"

password=$(kubectl -n harness get secret mqtt-user-check -o jsonpath='{.data.password}' | base64 -d)

kubectl -n "$namespace" exec "deploy/${deployment}" -- python3 -c '
import asyncio, sys
import aiomqtt

user, password, topic_filter = sys.argv[1:4]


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
' harness-check "$password" "$filter"
