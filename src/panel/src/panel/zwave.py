"""The Z-Wave JS UI topics of the nodes in the `home` location.

A value topic carries the node number, so the panel asks the gateway for the list of nodes and
matches each `zwave/<name>` device of rooms.yaml to a node by name.
"""

import json
from dataclasses import dataclass
from typing import Any

GATEWAY = "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api/getNodes"
# Only nodes in this location accept a write through the broker.
ZONE = "home"

# Command class 38 is a dimmer, 37 a switch, and 51 a color switch.
DIMMER = "38/0"
BINARY = "37/0"
COLOR = "51/0"
DIMMER_MAX = 99
DIMMER_LAST_LEVEL = 255
# The color switch keys of the warm and cold white, and of red, green, and blue.
WHITES = ("0", "1")
RGB = ("2", "3", "4")
CHANNEL_MAX = 255

SUBSCRIBE = (
    GATEWAY,
    f"zwave/{ZONE}/+/{DIMMER}/currentValue",
    f"zwave/{ZONE}/+/{BINARY}/currentValue",
    f"zwave/{ZONE}/+/{COLOR}/currentColor/+",
)


@dataclass(frozen=True)
class Node:
    """A node and its features. `switch` is the command class that switches it, or None."""

    id: str
    switch: str | None
    white: bool
    color: bool

    def topic(self, path: str) -> str:
        return f"zwave/{ZONE}/{self.id}/{path}"


def _values(node: dict[str, Any]) -> set[tuple[str, str, str]]:
    """The `(<class>/<endpoint>, property, property key)` of each value of a node."""
    values = node.get("values")
    entries = list(values.values()) if isinstance(values, dict) else values
    return {
        (
            f"{e.get('commandClass')}/{e.get('endpoint') or 0}",
            str(e.get("property")),
            "" if e.get("propertyKey") is None else str(e["propertyKey"]),
        )
        for e in (entries if isinstance(entries, list) else [])
        if isinstance(e, dict)
    }


def parse_nodes(text: str) -> dict[str, Node] | None:
    """Read a getNodes answer as a map of node names. None when the text is not an answer."""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return None
    items = doc.get("result") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return None
    nodes = {}
    for item in items:
        if not isinstance(item, dict) or item.get("isControllerNode"):
            continue
        if item.get("id") is None or not item.get("name") or item.get("loc") != ZONE:
            continue
        values = _values(item)
        switch = next((c for c in (DIMMER, BINARY) if (c, "targetValue", "") in values), None)
        white, color = (
            all((COLOR, "targetColor", k) in values for k in keys) for keys in (WHITES, RGB)
        )
        nodes[str(item["name"])] = Node(str(item["id"]), switch, white, color)
    return nodes
