"""Writes the trusted proxies into the Home Assistant http store before Home Assistant starts."""

import datetime
import ipaddress
import json
import os

PATH = "/config/.storage/http"


def new_store():
    return {
        "version": 3,
        "minor_version": 1,
        "key": "http",
        "data": {
            "stable": {
                "server_port": 8123,
                "cors_allowed_origins": ["https://cast.home-assistant.io"],
                "login_attempts_threshold": -1,
                "ip_ban_enabled": True,
                "ssl_profile": "intermediate_v6",
                "use_x_frame_options": True,
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "error": None,
                "error_message": None,
            },
            "pending": None,
            "yaml_migration_done": True,
        },
    }


def apply(proxies):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    try:
        with open(PATH) as f:
            store = json.load(f)
    except FileNotFoundError:
        store = new_store()
    for slot in ("stable", "pending"):
        cfg = store["data"].get(slot)
        if cfg is not None:
            cfg["use_x_forwarded_for"] = bool(proxies)
            cfg["trusted_proxies"] = proxies
    with open(PATH + ".tmp", "w") as f:
        json.dump(store, f, indent=2)
    os.replace(PATH + ".tmp", PATH)


def main():
    proxies = [str(ipaddress.ip_network(p.strip())) for p in os.environ["TRUSTED_PROXIES"].split(",") if p.strip()]
    apply(proxies)


if __name__ == "__main__":
    main()
