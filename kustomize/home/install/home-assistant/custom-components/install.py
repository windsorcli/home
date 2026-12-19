"""Installs the pinned custom components into /config/custom_components before Home Assistant starts.

Reads the pins from CUSTOM_COMPONENTS, separated by spaces. Each pin is owner/repo@tag, with an optional #sha256 of the archive.
"""

import glob
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request

CONFIG = "/config"


def download(pin, work):
    repo, _, ref = pin.partition("@")
    tag = ref.partition("#")[0]
    url = "https://github.com/%s/archive/refs/tags/%s.tar.gz" % (repo, urllib.parse.quote(tag, safe="/"))
    print("download %s" % url, flush=True)
    archive = os.path.join(work, "src.tar.gz")
    with urllib.request.urlopen(url, timeout=120) as r, open(archive, "wb") as f:
        shutil.copyfileobj(r, f)
    return archive


def install(pin, root, work):
    digest = pin.partition("@")[2].partition("#")[2]
    archive = download(pin, work)
    if digest:
        with open(archive, "rb") as f:
            got = hashlib.file_digest(f, "sha256").hexdigest()
        if got != digest:
            sys.exit("%s: archive sha256 is %s, not %s" % (pin, got, digest))
    with tarfile.open(archive) as tar:
        tar.extractall(os.path.join(work, "src"), filter="data")
    found = sorted(p for p in glob.glob(os.path.join(work, "src", "*", "custom_components", "*")) if os.path.isdir(p))
    if not found:
        sys.exit("%s has no custom_components/<domain> directory" % pin)
    for src in found:
        domain = os.path.basename(src)
        dest = os.path.join(root, domain)
        if os.path.lexists(dest):
            os.rename(dest, os.path.join(work, "old-" + domain))
        os.rename(src, dest)
        print("install %s from %s" % (domain, pin), flush=True)
    return [os.path.basename(p) for p in found]


def sync(pin_list):
    root = os.path.join(CONFIG, "custom_components")
    manifest = os.path.join(CONFIG, ".custom_components.json")
    try:
        with open(manifest) as f:
            owned = json.load(f)["pins"]
    except FileNotFoundError:
        owned = {}
    os.makedirs(root, exist_ok=True)
    pins = {}
    # Owned pins whose directories exist need no download, so a restart does not need GitHub.
    for pin in pin_list:
        if pin in owned and all(os.path.isdir(os.path.join(root, d)) for d in owned[pin]):
            pins[pin] = owned[pin]
            continue
        work = tempfile.mkdtemp(dir=CONFIG)
        try:
            pins[pin] = install(pin, root, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    listed = {d for ds in pins.values() for d in ds}
    for d in {d for ds in owned.values() for d in ds} - listed:
        print("remove %s" % d, flush=True)
        shutil.rmtree(os.path.join(root, d), ignore_errors=True)
    with open(manifest + ".tmp", "w") as f:
        json.dump({"pins": pins}, f, indent=2)
    os.replace(manifest + ".tmp", manifest)


if __name__ == "__main__":
    sync(os.environ["CUSTOM_COMPONENTS"].split())
