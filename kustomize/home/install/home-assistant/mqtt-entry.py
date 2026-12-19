"""Sets the MQTT broker entry in the Home Assistant config entries store before Home Assistant starts."""

import datetime
import json
import os
import sys
import uuid

PATH = "/config/.storage/core.config_entries"


def sync(data):
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with open(PATH) as f:
            store = json.load(f)
    except FileNotFoundError:
        store = {"version": 1, "minor_version": 5, "key": "core.config_entries", "data": {"entries": []}}
    if store["version"] != 1:
        sys.exit("unsupported core.config_entries version %s; set the MQTT broker in the UI" % store["version"])
    entries = store["data"]["entries"]
    entry = next((e for e in entries if e["domain"] == "mqtt"), None)
    if entry is None:
        entries.append({
            "created_at": now, "data": data, "disabled_by": None, "discovery_keys": {},
            "domain": "mqtt", "entry_id": uuid.uuid4().hex.upper()[:26], "minor_version": 1,
            "modified_at": now, "options": {}, "pref_disable_new_entities": False,
            "pref_disable_polling": False, "source": "user", "subentries": [],
            "title": data["broker"], "unique_id": None, "version": 2,
        })
    elif entry["version"] != 2:
        sys.exit("unsupported mqtt entry version %s; set the MQTT broker in the UI" % entry["version"])
    elif {k: entry["data"].get(k) for k in data} != data:
        entry["data"].update(data)
        entry["modified_at"] = now
    else:
        return
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH + ".tmp", "w") as f:
        json.dump(store, f, indent=2)
    os.replace(PATH + ".tmp", PATH)


def main():
    sync({
        "broker": os.environ["MQTT_HOST"],
        "port": int(os.environ["MQTT_PORT"]),
        "username": os.environ["MQTT_USERNAME"],
        "password": os.environ["MQTT_PASSWORD"],
    })


if __name__ == "__main__":
    main()
