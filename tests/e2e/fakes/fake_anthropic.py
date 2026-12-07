"""A stand-in for the Anthropic API in the end-to-end tests (standard library only).

Answers `POST /v1/messages` the way the real API does for a tiny request: a message with
usage figures for the key in FAKE_ANTHROPIC_KEY, the API's 401 error for any other key.
`GET /requests` tells the tests what arrived. Nothing here ever leaves the test stack.

Run: python fake_anthropic.py   (listens on 0.0.0.0:8089)
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8089
KEY = os.environ.get("FAKE_ANTHROPIC_KEY", "")
REQUESTS: list[dict[str, object]] = []


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict[str, object]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.send_header("request-id", "req_fake_0001")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/requests":
            self._send(200, {"requests": REQUESTS})
        elif self.path == "/health":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"type": "error", "error": {"type": "not_found_error", "message": ""}})

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        # anthropic SDK 2.x sends the key as a bearer token; older clients as x-api-key
        sent = (self.headers.get("authorization") or "").removeprefix("Bearer ")
        authorized = bool(KEY) and KEY in (sent, self.headers.get("x-api-key"))
        REQUESTS.append(
            {
                "path": self.path,
                "authorized": authorized,
                "model": body.get("model"),
                "max_tokens": body.get("max_tokens"),
                "messages": body.get("messages"),
                "anthropic_version": self.headers.get("anthropic-version"),
            }
        )
        if self.path != "/v1/messages":
            self._send(404, {"type": "error", "error": {"type": "not_found_error", "message": ""}})
        elif not authorized:
            self._send(
                401,
                {
                    "type": "error",
                    "error": {"type": "authentication_error", "message": "invalid x-api-key"},
                    "request_id": "req_fake_0001",
                },
            )
        else:
            self._send(
                200,
                {
                    "id": "msg_fake_0001",
                    "type": "message",
                    "role": "assistant",
                    "model": body.get("model"),
                    "content": [{"type": "text", "text": "ok"}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {
                        "input_tokens": 14,
                        "output_tokens": 4,
                        "cache_creation_input_tokens": 0,
                        "cache_read_input_tokens": 0,
                    },
                },
            )

    def log_message(self, format: str, *args: object) -> None:
        return  # quiet; the tests read /requests


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
