"""A loopback HTTP server that answers like the keyed search APIs.

The keyed-provider tests point the provider endpoints at this server on
``127.0.0.1:<ephemeral port>`` and read the saved JSON responses from
``tests/fixtures/search/``. Every request is recorded so a test can assert the
key placement (body, header or query) without a MockTransport.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

#: path -> (body fixture, response fixture)
ROUTES = {
    "/tavily/search": ("POST", "tavily.json"),
    "/brave/search": ("GET", "brave.json"),
    "/serper/search": ("POST", "serper.json"),
    "/google-cse/search": ("GET", "google_cse.json"),
}


class FakeSearchServer:
    """A running fake of the four keyed search endpoints."""

    def __init__(self, fixtures_dir: Path) -> None:
        self._fixtures = Path(fixtures_dir)
        self.requests: list[dict[str, object]] = []
        self.status_overrides: dict[str, int] = {}
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._httpd is not None, "start() the server first"
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def endpoint(self, name: str) -> str:
        """Return the loopback URL for one keyed API (e.g. ``tavily``)."""
        return f"{self.base_url}/{name}/search"

    def start(self) -> FakeSearchServer:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:
                return

            def _handle(self, method: str) -> None:
                parsed = urlparse(self.path)
                length = int(self.headers.get("content-length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = None
                server.requests.append(
                    {
                        "method": method,
                        "path": parsed.path,
                        "query": parse_qs(parsed.query),
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": body,
                    }
                )
                route = ROUTES.get(parsed.path)
                if route is None:
                    self._reply(404, {"error": "unknown path"})
                    return
                expected_method, fixture = route
                if method != expected_method:
                    self._reply(405, {"error": "wrong method"})
                    return
                status = server.status_overrides.get(parsed.path, 200)
                if status != 200:
                    self._reply(status, {"error": "rejected"})
                    return
                payload = (server._fixtures / fixture).read_text(encoding="utf-8")
                self._reply(200, json.loads(payload))

            def _reply(self, status: int, payload: object) -> None:
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._handle("GET")

            def do_POST(self) -> None:
                self._handle("POST")

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
