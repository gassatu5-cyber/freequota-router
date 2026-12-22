"""Tiny OpenAI-compatible HTTP server built on the standard library.

Endpoints:
  POST /v1/chat/completions   routed across providers
  GET  /v1/models             lists the virtual model "freequota/auto"
  GET  /health                provider status incl. cooldowns
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .router import QuotaRouter, RouterError


def make_handler(router: QuotaRouter):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep stdout clean
            pass

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/health", "/v1/health"):
                self._send(200, {"ok": True, "providers": router.status()})
            elif self.path == "/v1/models":
                self._send(
                    200,
                    {
                        "object": "list",
                        "data": [
                            {
                                "id": "freequota/auto",
                                "object": "model",
                                "owned_by": "freequota-router",
                            }
                        ],
                    },
                )
            else:
                self._send(404, {"error": {"message": "not found"}})

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self._send(404, {"error": {"message": "not found"}})
                return
            length = int(self.headers.get("Content-Length") or 0)
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                self._send(400, {"error": {"message": "invalid JSON"}})
                return
            messages = payload.pop("messages", None)
            payload.pop("model", None)  # router picks the real model
            if not isinstance(messages, list) or not messages:
                self._send(400, {"error": {"message": "messages is required"}})
                return
            if payload.get("stream"):
                self._send(
                    400,
                    {"error": {"message": "streaming is not supported yet"}},
                )
                return
            try:
                self._send(200, router.chat(messages, **payload))
            except RouterError as exc:
                self._send(
                    503,
                    {
                        "error": {"message": str(exc)},
                        "_router": {"attempts": exc.attempts},
                    },
                )

    return Handler


def serve(router: QuotaRouter, host: str = "127.0.0.1", port: int = 8787) -> None:
    server = ThreadingHTTPServer((host, port), make_handler(router))
    print(f"freequota-router listening on http://{host}:{port}/v1")
    print("providers:", ", ".join(p.name for p in router.providers))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
