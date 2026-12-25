#!/usr/bin/env python3
"""Fails when a rendered zwave export or borrower entry grants a write outside the home zone.

Usage: kubectl kustomize <dir> | yq -o=json -I0 | test-zwave-grants.py
"""

import json
import sys

API = "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/"

# Topics that no export or borrower entry may match.
MUST_NOT_MATCH = [
    "zwave/secure/5/98/0/targetMode/set",
    "zwave/secure/5/102/0/targetState/set",
    "zwave/secure/5/37/0/targetValue/set",
    "zwave/secure/5/51/0/targetColor/0/set",
    "zwave/5/37/0/targetValue/set",
    "zwave/5/98/0/targetMode/set",
    API + "setNodeLocation/set",
    API + "driverFunction/set",
    "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/broadcast/37/0/targetValue/set",
    "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/multicast/set",
]


def matches(filter_: str, topic: str) -> bool:
    f, t = filter_.split("/"), topic.split("/")
    for i, part in enumerate(f):
        if part == "#":
            return True
        if i >= len(t) or (part != "+" and part != t[i]):
            return False
    return len(f) == len(t)


def main() -> int:
    docs = [json.loads(line) for line in sys.stdin if line.strip()]
    users = [d for d in docs if d.get("kind") == "MQTTUser" and d["metadata"]["name"] == "zwave"]
    if len(users) != 1:
        print("FAIL: expected one zwave MQTTUser", file=sys.stderr)
        return 1
    exports = users[0]["spec"]["exports"]
    grants = {"exports": exports.get("publish", [])}
    for b in exports.get("borrowers", []):
        grants[f"borrower {b['namespace']}"] = b.get("publish", [])
    if "borrower automations" not in grants:
        print("FAIL: the automations borrower entry is missing", file=sys.stderr)
        return 1

    fail = 0
    for owner, filters in grants.items():
        for f in filters:
            if f == API + "getNodes/set":
                continue
            if not f.startswith("zwave/home/"):
                print(f"FAIL: {owner} has a filter outside the home zone: {f}", file=sys.stderr)
                fail = 1
            for topic in MUST_NOT_MATCH:
                if matches(f, topic):
                    print(f"FAIL: {owner} filter {f} matches {topic}", file=sys.stderr)
                    fail = 1
        if API + "getNodes/set" not in filters:
            print(f"FAIL: {owner} has no getNodes grant", file=sys.stderr)
            fail = 1
    probe = "zwave/home/5/37/0/targetValue/set"
    if not any(matches(f, probe) for f in grants["exports"]):
        print(f"FAIL: exports do not match {probe}", file=sys.stderr)
        fail = 1
    if fail == 0:
        print("zwave grants stay in the home zone")
    return fail


if __name__ == "__main__":
    sys.exit(main())
