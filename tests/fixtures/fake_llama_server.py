#!/usr/bin/env python3
"""A stdlib stand-in for ``llama-server``, for the offline tests.

Implements the three endpoints the app talks to — ``/health``, ``/v1/models`` and
``/v1/chat/completions`` (aggregated and streaming) — and accepts the flags the server
manager passes, so the real argv path is exercised without a model or a GPU.

    fake_llama_server.py --host 127.0.0.1 --port 9000 --api-key k [--fail] [--slow N]
                         [--record <path>]

``--fail`` exits with code 3 instead of serving, which is how a crash is simulated;
``--slow N`` answers the first N health checks with 503, so readiness is observable.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"slow": 0, "key": "", "record": ""}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        sys.stdout.write(f"[fake] {format % args}\n")
        sys.stdout.flush()

    def _send(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self) -> bool:
        expected = STATE["key"]
        if not expected:
            return True
        return self.headers.get("Authorization", "") == f"Bearer {expected}"

    def do_GET(self) -> None:
        if self.path == "/health":
            if STATE["slow"] > 0:
                STATE["slow"] -= 1
                self._send(503, {"status": "loading model"})
                return
            self._send(200, {"status": "ok"})
            return
        if self.path == "/v1/models" and self._authorised():
            self._send(
                200,
                {
                    "object": "list",
                    "data": [{"id": "fake-model", "object": "model", "owned_by": "fake"}],
                },
            )
            return
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"error": "bad json"})
            return
        if self.path != "/v1/chat/completions" or not self._authorised():
            self._send(404, {"error": "not found"})
            return
        if STATE["record"]:
            # ``--record`` keeps the last request on disk so a test can assert on what really
            # went over the wire (the image block the adapter built), not on what it assumes.
            with open(STATE["record"], "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for piece in ("Move ", "left ", "now."):
                chunk = {
                    "choices": [{"delta": {"content": piece}, "index": 0, "finish_reason": None}],
                    "model": "fake-model",
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.01)
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        self._send(
            200,
            {
                "id": "fake-1",
                "object": "chat.completion",
                "model": "fake-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Move left now."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
            },
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--api-key", default="")
    parser.add_argument("--no-webui", action="store_true")
    parser.add_argument("-m", "--model", default="")
    parser.add_argument("--device", default="")
    parser.add_argument("--tensor-split", default="")
    parser.add_argument("--fail", action="store_true", help="exit 3 instead of serving")
    parser.add_argument("--slow", type=int, default=0, help="answer N health checks with 503")
    parser.add_argument("--record", default="", help="write the last chat request to this path")
    args, _unknown = parser.parse_known_args(argv)

    if args.fail:
        print("[fake] refusing to start", flush=True)
        return 3

    STATE["slow"] = int(args.slow)
    STATE["key"] = args.api_key
    STATE["record"] = args.record
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[fake] listening on {args.host}:{server.server_address[1]}", flush=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        while True:
            time.sleep(0.2)
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
