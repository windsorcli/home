"""The HTTP server: a state feed, a command endpoint and the dashboards."""

import json
import logging
import mimetypes
import queue
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote

from panel import commands
from panel.dashboards import Dashboard, resolve
from panel.outbox import Outbox, OutboxFull
from panel.state import State

logger = logging.getLogger("panel")

SDK = Path(__file__).parent / "sdk" / "panel.js"
MAX_BODY = 4096
HEARTBEAT_SECONDS = 15
COALESCE_SECONDS = 0.1
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)


class Hub:
    """Wakes the connected SSE clients after a state change."""

    def __init__(self) -> None:
        self._clients: set[queue.Queue[None]] = set()
        self._lock = threading.Lock()

    def subscribe(self) -> "queue.Queue[None]":
        client: queue.Queue[None] = queue.Queue(maxsize=1)
        with self._lock:
            self._clients.add(client)
        return client

    def unsubscribe(self, client: "queue.Queue[None]") -> None:
        with self._lock:
            self._clients.discard(client)

    def notify(self) -> None:
        with self._lock:
            for client in self._clients:
                try:
                    client.put_nowait(None)
                except queue.Full:
                    pass


class App:
    def __init__(
        self,
        state: State,
        outbox: Outbox,
        dashboards: dict[str, Dashboard],
        active: str,
        actions: tuple[str, ...] = (),
    ) -> None:
        self.actions = actions
        self.state = state
        self.outbox = outbox
        self.dashboards = dashboards
        self.active = active if active in dashboards else "default"
        self.hub = Hub()
        state.watch(self.hub.notify)

    def info(self) -> dict[str, Any]:
        registry = self.state.registry
        public = registry.public()
        for device in public["devices"]:
            found = registry.devices[device["id"]]
            device["dimmable"] = self.state.dimmable(found)
            device["supports"] = self.state.supports(found)
        return {
            **public,
            "air": self.state.air_specs(),
            "meters": self.state.meter_specs(),
            "units": self.state.units,
            "dashboards": [{"id": d.id, "title": d.title} for d in self.dashboards.values()],
            "active": self.active,
            "actions": list(self.actions),
        }


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "panel"
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            logger.debug("%s %s", self.address_string(), format % args)

        def _headers(
            self,
            status: int,
            ctype: str,
            length: int | None,
            cache: str,
            extra: tuple[tuple[str, str], ...] = (),
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in extra:
                self.send_header(key, value)
            self.end_headers()

        def _json(self, status: int, doc: Any) -> None:
            body = json.dumps(doc).encode()
            self._headers(status, "application/json", len(body), "no-store")
            self.wfile.write(body)

        def _file(self, path: Path) -> None:
            body = path.read_bytes()
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith(("javascript", "json")):
                ctype += "; charset=utf-8"
            self._headers(200, ctype, len(body), "no-cache")
            self.wfile.write(body)

        def _redirect(self, location: str) -> None:
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", quote(location, safe="/"))
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/healthz":
                return self._json(200, {"ok": True})
            if path == "/api/info":
                return self._json(200, app.info())
            if path == "/api/state":
                return self._json(200, app.state.snapshot())
            if path == "/api/events":
                return self._events()
            if path == "/sdk/panel.js":
                return self._file(SDK)
            if path == "/":
                return self._redirect(f"/d/{app.active}/")
            if path.startswith("/d/"):
                name, _, rest = path[3:].partition("/")
                dashboard = app.dashboards.get(name)
                if dashboard is None:
                    return self._json(404, {"error": "unknown dashboard"})
                if not rest and not path.endswith("/"):
                    return self._redirect(f"/d/{name}/")
                target = resolve(dashboard, rest)
                if target is None:
                    return self._json(404, {"error": "not found"})
                return self._file(target)
            return self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path.split("?", 1)[0] != "/api/command":
                return self._json(404, {"error": "not found"})
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self._json(415, {"error": "content type must be application/json"})
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._json(411, {"error": "content length is required"})
            if length > MAX_BODY:
                return self._json(413, {"error": "body too large"})
            try:
                request = json.loads(self.rfile.read(length))
                messages = commands.plan(app.state, request, app.actions)
                app.outbox.put(messages, coalesce=request.get("type") != "action")
            except json.JSONDecodeError:
                return self._json(400, {"error": "body is not JSON"})
            except commands.CommandError as error:
                return self._json(error.status, {"error": str(error)})
            except OutboxFull:
                return self._json(429, {"error": "too many queued commands"})
            return self._json(202, {"queued": len(messages)})

        def _events(self) -> None:
            client = app.hub.subscribe()
            try:
                self._headers(
                    200,
                    "text/event-stream",
                    None,
                    "no-store",
                    (("X-Accel-Buffering", "no"), ("Connection", "close")),
                )
                self.close_connection = True
                self._send_state()
                while True:
                    try:
                        client.get(timeout=HEARTBEAT_SECONDS)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    time.sleep(COALESCE_SECONDS)
                    self._send_state()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                app.hub.unsubscribe(client)

        def _send_state(self) -> None:
            data = json.dumps(app.state.snapshot())
            self.wfile.write(f"event: state\ndata: {data}\n\n".encode())
            self.wfile.flush()

    return Handler


def serve(app: App, host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(app))
    server.daemon_threads = True
    return server
