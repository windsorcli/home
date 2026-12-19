"""Make the test PKI of the Lutron simulator: `python -m harness.pki <hub-dir> <client-dir>`."""

import shutil
import sys
import tempfile
from pathlib import Path

from harness.leap_server import make_pki

VALID_DAYS = 36500
HUB_FILES = ("hub.pem", "hub.key")
CLIENT_FILES = ("ca.pem", "client.pem", "client.key")


def main(argv: list[str]) -> int:
    """Write a PKI with a validity of 100 years and print the hub fingerprint."""
    if len(argv) != 2:
        print("usage: python -m harness.pki <hub-dir> <client-dir>", file=sys.stderr)
        return 2
    hub_dir, client_dir = Path(argv[0]), Path(argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        pki = make_pki(Path(tmp), VALID_DAYS)
        for directory, names in ((hub_dir, HUB_FILES), (client_dir, CLIENT_FILES)):
            directory.mkdir(parents=True, exist_ok=True)
            for name in names:
                shutil.copy(Path(tmp) / name, directory / name)
    print(f"hub_fingerprint: {pki.fingerprint}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
