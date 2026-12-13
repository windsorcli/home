"""Reads, applies, and exports rooms.yaml: Home Assistant floors, areas, labels, and device names."""

import json
import re

ID = re.compile(r"^[a-z0-9_]+$")
BRIDGES = ("tuya2mqtt", "lutron2mqtt", "zigbee2mqtt")
FIELDS = {
    "floors": ("floor_id", "name", "level", "icon", "aliases"),
    "areas": ("area_id", "name", "floor_id", "icon", "aliases", "labels"),
    "labels": ("label_id", "name", "icon", "color", "description"),
}
DEVICE_FIELDS = ("device", "identifier", "name_by_user", "area_id", "labels")
LISTS = ("aliases", "labels")
REGISTRIES = {"floors": "floor", "areas": "area", "labels": "label"}
PLAIN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_ ./:-]*$")
NUMBER = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


class RoomsError(Exception):
    pass


# YAML subset: block sequences of mappings, scalars, flow lists, comments. JSON also parses.
def scalar(text):
    text = text.strip()
    if text[:1] == '"':
        try:
            return json.loads(text)
        except ValueError:
            raise RoomsError("bad quoted string: %s" % text)
    if text[:1] == "'":
        if len(text) < 2 or text[-1] != "'":
            raise RoomsError("bad quoted string: %s" % text)
        return text[1:-1].replace("''", "'")
    if text in ("null", "~", ""):
        return None
    if text in ("true", "false"):
        return text == "true"
    if re.match(r"^[-+]?\d+$", text):
        return int(text)
    if NUMBER.match(text):
        return float(text)
    return text


def split_flow(text):
    items, depth, quote, current = [], 0, None, ""
    for ch in text:
        if quote:
            current += ch
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            current += ch
        elif ch == "," and depth == 0:
            items.append(current)
            current = ""
        else:
            current += ch
    if quote:
        raise RoomsError("unterminated quote in: %s" % text)
    if current.strip():
        items.append(current)
    return items


def value(text):
    text = text.strip()
    if text.startswith("["):
        if not text.endswith("]"):
            raise RoomsError("unterminated list: %s" % text)
        return [scalar(item) for item in split_flow(text[1:-1])]
    return scalar(text)


def strip_comment(line):
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def parse(text):
    """Returns the mapping in text, a JSON object or the YAML subset of rooms.yaml."""
    if text.lstrip().startswith("{"):
        try:
            return json.loads(text)
        except ValueError as e:
            raise RoomsError("invalid JSON: %s" % e)
    result, section, item = {}, None, None
    for number, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw).rstrip()
        if not line.strip():
            continue
        if "\t" in line[: len(line) - len(line.lstrip())]:
            raise RoomsError("line %d: tabs cannot indent" % number)
        indent = len(line) - len(line.lstrip())
        body = line.strip()
        if indent == 0:
            key, sep, rest = body.partition(":")
            if not sep or rest.strip():
                if rest.strip() in ("[]",):
                    result[key.strip()] = []
                    section = None
                    continue
                raise RoomsError("line %d: expected a top-level key such as floors:" % number)
            section = result.setdefault(key.strip(), [])
            item = None
            continue
        if section is None:
            raise RoomsError("line %d: indented text outside a list" % number)
        if body.startswith("- ") or body == "-":
            item = {}
            section.append(item)
            body = body[1:].strip()
            if not body:
                continue
        elif item is None:
            raise RoomsError("line %d: expected a list item" % number)
        key, sep, rest = body.partition(":")
        if not sep:
            raise RoomsError("line %d: expected key: value" % number)
        if key.strip() in item:
            raise RoomsError("line %d: duplicate key %s" % (number, key.strip()))
        item[key.strip()] = value(rest)
    return result


def validate(data):
    """Raises RoomsError for each rule of rooms.schema.json that data breaks."""
    if not isinstance(data, dict):
        raise RoomsError("rooms.yaml must be a mapping")
    extra = set(data) - set(FIELDS) - {"devices"}
    if extra:
        raise RoomsError("unknown top-level key %s" % sorted(extra)[0])
    for section, fields in dict(FIELDS, devices=DEVICE_FIELDS).items():
        items = data.get(section) or []
        if not isinstance(items, list):
            raise RoomsError("%s must be a list" % section)
        seen = set()
        for entry in items:
            if not isinstance(entry, dict):
                raise RoomsError("each item of %s must be a mapping" % section)
            unknown = set(entry) - set(fields)
            if unknown:
                raise RoomsError("%s: unknown field %s" % (section, sorted(unknown)[0]))
            for field in LISTS:
                if field in entry and not (isinstance(entry[field], list) and all(isinstance(v, str) for v in entry[field])):
                    raise RoomsError("%s: %s must be a list of strings" % (section, field))
            if section == "devices":
                if ("device" in entry) == ("identifier" in entry):
                    raise RoomsError("devices: each entry needs exactly one of device or identifier")
                key = entry.get("device") or entry.get("identifier")
                if not isinstance(key, str) or not key:
                    raise RoomsError("devices: device and identifier must be strings")
                if "device" in entry and "/" not in key:
                    raise RoomsError("devices: device %s must be <base>/<name>" % key)
                if "identifier" in entry and ":" not in key:
                    raise RoomsError("devices: identifier %s must be <domain>:<id>" % key)
                if key in seen:
                    raise RoomsError("devices: %s appears twice" % key)
                seen.add(key)
                if "area_id" in entry and entry["area_id"] is not None and not ID.match(str(entry["area_id"])):
                    raise RoomsError("devices: area_id %s must match ^[a-z0-9_]+$" % entry["area_id"])
                for label in entry.get("labels", []):
                    if not ID.match(label):
                        raise RoomsError("devices: label %s must match ^[a-z0-9_]+$" % label)
                continue
            id_field = fields[0]
            ident = entry.get(id_field)
            if not isinstance(ident, str) or not ID.match(ident):
                raise RoomsError("%s: %s must match ^[a-z0-9_]+$" % (section, id_field))
            if ident in seen:
                raise RoomsError("%s: %s appears twice" % (section, ident))
            seen.add(ident)
            if not isinstance(entry.get("name"), str) or not entry["name"]:
                raise RoomsError("%s: %s needs a name" % (section, ident))
        if section == "devices":
            names = [e["name_by_user"] for e in items if e.get("name_by_user")]
            if len(names) != len(set(names)):
                raise RoomsError("devices: two devices have the same name_by_user")
    return data


def load(text):
    return validate(parse(text))


# Devices.
def identifiers(device):
    return [tuple(i) for i in device.get("identifiers") or [] if len(i) == 2]


def bridge_of(device):
    """Returns (bridge, name) for a device that a bridge publishes, else None."""
    for _, ident in identifiers(device):
        for base in BRIDGES:
            if str(ident).startswith(base):
                return base, device.get("name") or ""
    return None


def matches(entry, device):
    if "identifier" in entry:
        domain, _, ident = entry["identifier"].partition(":")
        return (domain, ident) in identifiers(device)
    base, _, name = entry["device"].partition("/")
    found = bridge_of(device)
    if not found or found[0] != base:
        return False
    return found[1] == name or any(str(i).endswith(name) and str(i).startswith(base) for _, i in identifiers(device))


def changes(current, wanted, fields):
    return {f: wanted[f] for f in fields if f in wanted and wanted[f] != current.get(f)}


class Rooms:
    """Applies a rooms.yaml mapping to the Home Assistant registries without deleting anything."""

    def __init__(self, admin, log):
        self.admin = admin
        self.log = log
        self.unmatched = 0

    def apply(self, data):
        """Returns the number of device entries that matched no Home Assistant device."""
        self.unmatched = 0
        for section in ("floors", "labels", "areas"):
            self.registry(section, data.get(section) or [])
        self.devices(data.get("devices") or [])
        return self.unmatched

    def registry(self, section, entries):
        kind = REGISTRIES[section]
        id_field = FIELDS[section][0]
        existing = self.admin.command("config/%s_registry/list" % kind) or []
        for entry in entries:
            ident = entry[id_field]
            current = next((r for r in existing if r.get(id_field) == ident), None)
            if current is None:
                current = next((r for r in existing if (r.get("name") or "").casefold() == entry["name"].casefold()), None)
                if current is not None:
                    self.log("rooms: %s %s has the id %s in Home Assistant, not %s" % (kind, entry["name"], current[id_field], ident))
            if current is None:
                create = {f: entry[f] for f in FIELDS[section][1:] if f in entry}
                current = self.admin.command("config/%s_registry/create" % kind, **create)
                existing.append(current)
                self.log("rooms: created %s %s" % (kind, entry["name"]))
                if current.get(id_field) != ident:
                    self.log("rooms: %s %s got the id %s, not %s" % (kind, entry["name"], current.get(id_field), ident))
                continue
            delta = changes(current, entry, FIELDS[section][1:])
            if delta:
                self.admin.command("config/%s_registry/update" % kind, **{id_field: current[id_field]}, **delta)
                current.update(delta)
                self.log("rooms: updated %s %s" % (kind, current[id_field]))

    def devices(self, entries):
        if not entries:
            return
        devices = self.admin.command("config/device_registry/list") or []
        for entry in entries:
            found = [d for d in devices if matches(entry, d)]
            key = entry.get("device") or entry.get("identifier")
            if not found:
                self.unmatched += 1
                self.log("rooms: no Home Assistant device matches %s" % key)
                continue
            if len(found) > 1:
                self.log("rooms: %s matches %d devices: %s" % (key, len(found), ", ".join(d["id"] for d in found)))
            for device in found:
                delta = changes(device, entry, ("name_by_user", "area_id", "labels"))
                if delta:
                    self.admin.command("config/device_registry/update", device_id=device["id"], **delta)
                    device.update(delta)
                    self.log("rooms: updated device %s" % key)


# Export.
def plain(text):
    return bool(PLAIN.match(text)) and text not in ("null", "true", "false", "~") and not NUMBER.match(text) and not text.endswith(" ")


def dump_scalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return v if plain(v) else json.dumps(v, ensure_ascii=False)


def dump_value(v):
    if isinstance(v, list):
        return "[" + ", ".join(dump_scalar(i) for i in v) + "]"
    return dump_scalar(v)


def dump(data):
    """Returns rooms.yaml text for data, in the YAML subset that parse reads."""
    lines = []
    for section in ("floors", "areas", "labels", "devices"):
        items = data.get(section)
        if not items:
            continue
        lines.append("%s:" % section)
        for entry in items:
            first = True
            for field, v in entry.items():
                lines.append("%s%s: %s" % ("  - " if first else "    ", field, dump_value(v)))
                first = False
    return "\n".join(lines) + "\n" if lines else "{}\n"


def export(admin):
    """Returns the rooms.yaml mapping that the registries hold."""
    data = {}
    for section in ("floors", "areas", "labels"):
        kind, fields = REGISTRIES[section], FIELDS[section]
        rows = []
        for row in admin.command("config/%s_registry/list" % kind) or []:
            entry = {}
            for f in fields:
                v = row.get(f)
                if v in (None, [], ""):
                    continue
                entry[f] = sorted(v) if f in LISTS else v
            rows.append(entry)
        data[section] = sorted(rows, key=lambda e: e[fields[0]])
    devices = []
    for device in admin.command("config/device_registry/list") or []:
        if not (device.get("name_by_user") or device.get("area_id") or device.get("labels")):
            continue
        found = bridge_of(device)
        ids = identifiers(device)
        if found:
            entry = {"device": "%s/%s" % found}
        elif ids:
            entry = {"identifier": "%s:%s" % ids[0]}
        else:
            continue
        if device.get("name_by_user"):
            entry["name_by_user"] = device["name_by_user"]
        if device.get("area_id"):
            entry["area_id"] = device["area_id"]
        if device.get("labels"):
            entry["labels"] = sorted(device["labels"])
        devices.append(entry)
    data["devices"] = sorted(devices, key=lambda e: e.get("device") or e.get("identifier"))
    return data
