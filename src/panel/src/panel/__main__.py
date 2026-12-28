"""Entry point: `python -m panel /etc/panel/config.yaml`."""

import logging
import sys
import threading
from pathlib import Path

from panel import config, dashboards, registry, weather
from panel.link import Link
from panel.outbox import Outbox
from panel.server import App, serve
from panel.state import State

NODE_REFRESH_SECONDS = 60


def _refresh_nodes(link: Link, stop: threading.Event) -> None:
    """Ask for the Z-Wave nodes each minute, which finds a gateway or a node that starts late."""
    while not stop.wait(NODE_REFRESH_SECONDS):
        link.request_nodes()


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(argv) != 2:
        print("usage: python -m panel <config.yaml>", file=sys.stderr)
        return 2
    cfg = config.load(Path(argv[1]))
    ids = registry.parse_tuya_ids(_read_optional(cfg.devices_file))
    reg = registry.build(Path(cfg.rooms_file).read_text(), ids)
    state = State(reg, cfg.units, cfg.air_device, cfg.meters)
    link = Link(cfg.mqtt, state)
    outbox = Outbox(link.publish, cfg.publish_rate)
    app = App(state, outbox, dashboards.discover(cfg.custom_dir), cfg.dashboard, cfg.actions)
    stop = threading.Event()
    outbox.start()
    link.start()
    if cfg.weather.enabled:
        threading.Thread(
            target=weather.run,
            args=(state, cfg.weather.latitude_file, cfg.weather.longitude_file, stop),
            name="weather",
            daemon=True,
        ).start()
    if state.has_zwave:
        threading.Thread(
            target=_refresh_nodes, args=(link, stop), name="zwave", daemon=True
        ).start()
    server = serve(app, cfg.listen_host, cfg.listen_port)
    logging.getLogger("panel").info(
        "serving %d rooms on %s:%d", len(reg.rooms), cfg.listen_host, cfg.listen_port
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        outbox.stop()
        link.stop()
    return 0


def _read_optional(path: str) -> str:
    try:
        return Path(path).read_text()
    except FileNotFoundError:
        return ""


if __name__ == "__main__":
    sys.exit(main(sys.argv))
