"""Gives the access driver a Home Assistant admin by editing .storage/auth before Home Assistant starts."""

import json
import os
import secrets
import sys
import uuid
from datetime import datetime, timezone

USER_NAME = "Windsor access driver"
ADMIN_GROUP = "system-admin"
KNOWN_VERSIONS = {(1, 1)}
STORE_KEYS = ("users", "groups", "credentials", "refresh_tokens")


def log(message):
    print(message, flush=True)


def load(path):
    """Returns the auth store, or None with a log line when the bootstrap must not edit it."""
    try:
        with open(path) as f:
            store = json.load(f)
    except FileNotFoundError:
        log("skip: %s does not exist until onboarding" % path)
        return None
    version = (store.get("version"), store.get("minor_version", 1))
    if version not in KNOWN_VERSIONS:
        log("skip: %s has version %s.%s, which this bootstrap does not know" % ((path,) + version))
        return None
    data = store.get("data")
    if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in STORE_KEYS):
        log("skip: %s does not have the users, groups, credentials, and refresh_tokens lists" % path)
        return None
    if not any(not u.get("system_generated") for u in data["users"]):
        log("skip: %s has no person user, so a new user could become the owner" % path)
        return None
    return store


def grant(data, now):
    """Adds or resets the driver user and returns its one new refresh token."""
    user = next((u for u in data["users"] if u.get("system_generated") and u.get("name") == USER_NAME), None)
    if user is None:
        user = {"id": uuid.uuid4().hex, "name": USER_NAME}
        data["users"].append(user)
    user.update(
        group_ids=[ADMIN_GROUP],
        is_owner=False,
        is_active=True,
        system_generated=True,
        local_only=True,
    )
    data["credentials"][:] = [c for c in data["credentials"] if c.get("user_id") != user["id"]]
    data["refresh_tokens"][:] = [t for t in data["refresh_tokens"] if t.get("user_id") != user["id"]]
    token = secrets.token_hex(64)
    data["refresh_tokens"].append(
        {
            "id": uuid.uuid4().hex,
            "user_id": user["id"],
            "client_id": None,
            "client_name": None,
            "client_icon": None,
            "token_type": "system",
            "created_at": now.isoformat(),
            "access_token_expiration": 1800.0,
            "token": token,
            "jwt_key": secrets.token_hex(64),
            "last_used_at": None,
            "last_used_ip": None,
            "expire_at": None,
            "credential_id": None,
            "version": None,
        }
    )
    return token


def write(path, content, mode, owner=None):
    """Writes content with a temporary file and a rename, so a reader sees the old or the new file."""
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    if owner is not None:
        os.chown(tmp, *owner)
    os.replace(tmp, path)


def bootstrap(auth_path, token_path, driver_uid, now):
    """Returns True when it wrote a refresh token for the driver."""
    if os.path.exists(token_path):
        os.remove(token_path)
    store = load(auth_path)
    if store is None:
        return False
    token = grant(store["data"], now)
    stat = os.stat(auth_path)
    owner = (stat.st_uid, stat.st_gid) if os.geteuid() == 0 else None
    write(auth_path, json.dumps(store, indent=2), 0o600, owner)
    write(token_path, token, 0o400, (driver_uid, driver_uid) if os.geteuid() == 0 else None)
    log("granted %s a new refresh token" % USER_NAME)
    return True


def main():
    try:
        bootstrap(
            os.environ.get("AUTH_PATH", "/config/.storage/auth"),
            os.environ.get("TOKEN_PATH", "/access/refresh-token"),
            int(os.environ.get("DRIVER_UID", "1000")),
            datetime.now(timezone.utc),
        )
    except Exception as e:
        log("skip: %s" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
