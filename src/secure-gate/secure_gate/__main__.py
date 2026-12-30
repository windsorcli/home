"""Command-line entry point.

`secure_gate run` serves the gate. `secure_gate health --live` and `--ready` read the
heartbeat file and exit 0 on a pass.
"""

import argparse
import asyncio
import os
import signal
import sys
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path

from secure_gate import config, health, logs
from secure_gate.gate import DuplicateDeviceError
from secure_gate.service import Service
from secure_gate.session import Session


def version() -> str:
    """Return the version from `SECURE_GATE_VERSION`, else the package metadata, else 0.0.0."""
    stamped = os.environ.get("SECURE_GATE_VERSION")
    if stamped:
        return stamped
    try:
        return metadata.version("secure-gate")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="secure_gate", description="The gate for the secure zone of the MQTT bridges."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Serve the gate until SIGTERM.")
    run.add_argument(
        "--config",
        type=Path,
        default=config.DEFAULT_PATH,
        help=f"Read the settings from this YAML file (default: {config.DEFAULT_PATH}).",
    )
    check = sub.add_parser("health", help="Check the heartbeat file of a running gate.")
    mode = check.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Pass when the gate runs.")
    mode.add_argument(
        "--ready", action="store_true", help="Pass when the gate runs and MQTT is up."
    )
    return parser


async def serve(cfg: config.Config) -> None:
    """Run the gate for `cfg` until SIGTERM or SIGINT."""
    session = Session(cfg.mqtt, Service(cfg), health.default_path())
    loop = asyncio.get_running_loop()
    for name in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(name, session.stop)
    await session.run()


def run(path: Path) -> int:
    """Load the settings, then serve until SIGTERM."""
    try:
        cfg = config.load(path)
    except config.ConfigError as err:
        print(f"secure_gate: {err}", file=sys.stderr)
        return 2
    logs.setup(cfg.log_level)
    try:
        asyncio.run(serve(cfg))
    except DuplicateDeviceError:
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command in `argv` and return the exit code."""
    args = _parser().parse_args(argv)
    if args.command == "health":
        return 0 if health.check(health.default_path(), ready=args.ready) else 1
    return run(args.config)


if __name__ == "__main__":
    sys.exit(main())
