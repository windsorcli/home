"""A small JSON API over HTTP that the check and a person with `kubectl` use."""

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MAX_BODY = 4096

Handler = Callable[[str, str, dict[str, Any]], tuple[int, Any]]


def serve(handler: Handler, host: str, port: int) -> ThreadingHTTPServer:
    """Serve `handler(method, path, body)` in a thread and return the server.

    The handler returns the HTTP status and a JSON value. A `KeyError` is a 404 and a
    `ValueError` is a 400.
    """

    class _Request(BaseHTTPRequestHandler):
        def _respond(self, method: str) -> None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0:
                    raise ValueError("Content-Length must not be negative")
                length = min(length, MAX_BODY)
                body = json.loads(self.rfile.read(length) or b"{}")
                status, value = handler(method, self.path, body)
            except KeyError:
                status, value = 404, {"error": "not found"}
            except (ValueError, TypeError) as error:
                status, value = 400, {"error": str(error)}
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            self._respond("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._respond("POST")

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer((host, port), _Request)
    threading.Thread(target=server.serve_forever, name="control-api", daemon=True).start()
    return server
