"""`python -m harness tuya|lutron|check`."""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from harness import check, tuya
from harness.fixture import CONTROL_PORT, LUTRON_PORT
from harness.leap_server import ServerPki


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="harness", description="Device simulators and checks.")
    commands = parser.add_subparsers(dest="command", required=True)

    sim = commands.add_parser("tuya", help="serve the simulated Tuya devices")
    sim.add_argument("--host", default="0.0.0.0")  # noqa: S104
    sim.add_argument("--control-port", type=int, default=CONTROL_PORT)

    hub = commands.add_parser("lutron", help="serve the simulated Lutron hub")
    hub.add_argument("--host", default="0.0.0.0")  # noqa: S104
    hub.add_argument("--port", type=int, default=LUTRON_PORT)
    hub.add_argument("--control-port", type=int, default=CONTROL_PORT)
    hub.add_argument("--ca-file", type=Path, required=True, help="CA of the client certificate")
    hub.add_argument("--hub-cert-file", type=Path, default=Path("/app/pki/hub.pem"))
    hub.add_argument("--hub-key-file", type=Path, default=Path("/app/pki/hub.key"))

    chk = commands.add_parser("check", help="run the checks and exit non-zero on a failure")
    chk.add_argument("--mqtt-host", required=True)
    chk.add_argument("--mqtt-port", type=int, default=1883)
    chk.add_argument("--mqtt-user", default=os.environ.get("MQTT_USER"))
    chk.add_argument("--mqtt-password-file", type=Path)
    chk.add_argument("--tuya-url", required=True, help="control API of the Tuya simulator")
    chk.add_argument("--lutron-url", required=True, help="control API of the Lutron simulator")
    chk.add_argument("--tuya-base", default="tuya2mqtt")
    chk.add_argument("--lutron-base", default="lutron2mqtt")
    chk.add_argument("--discovery-topic", default="homeassistant")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one subcommand and return its exit code."""
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "tuya":
        tuya.run(args.host, args.control_port)
        return 0
    if args.command == "lutron":
        from harness import lutron

        pki = ServerPki(args.ca_file, args.hub_cert_file, args.hub_key_file)
        lutron.run(args.host, pki, args.port, args.control_port)
        return 0
    password = args.mqtt_password_file.read_text().strip() if args.mqtt_password_file else None
    broker = check.MqttBroker(args.mqtt_host, args.mqtt_port, args.mqtt_user, password)
    settings = check.Settings(args.tuya_base, args.lutron_base, args.discovery_topic)
    checks = check.Checks(
        broker, check.HttpApi(args.tuya_url), check.HttpApi(args.lutron_url), settings
    )
    results = asyncio.run(check.run_checks(checks))
    failed = [r for r in results if r.error]
    print(f"{len(results) - len(failed)} of {len(results)} checks passed")
    for result in failed:
        print(f"FAIL {result.name}: {result.error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
