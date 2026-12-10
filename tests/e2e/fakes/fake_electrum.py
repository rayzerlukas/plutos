"""A stand-in for the owner's Electrum server in the end-to-end tests (standard library
only).

The worker is pointed here by PLUTOS_ELECTRUM_SERVER. It speaks the Electrum protocol as
far as plutos uses it: one request and one answer, each a line of JSON on a plain TCP
connection. Answers come from the made-up wallet in `tests/unit/samples/electrum`
(mounted at /samples), the way a real server gives them: an empty history for an address
that was never used, an error for a transaction or a block it does not know.

A second port answers `GET /health` and `GET /requests`, which tells the tests which
methods were asked and how often. It never repeats what was asked for: the script
hashes are the wallet's. Nothing here ever leaves the test stack.

Run: python fake_electrum.py   (Electrum on 0.0.0.0:50001, the test port on 0.0.0.0:8086)
"""

import json
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 50001
TEST_PORT = 8086
ANSWERS: dict[str, dict[str, object]] = json.loads(Path("/samples/answers.json").read_text())
ASKED: dict[str, int] = {}
LOCK = threading.Lock()


def answer(method: object, params: object) -> tuple[object, object]:
    """Result and error of one request."""
    with LOCK:
        ASKED[str(method)] = ASKED.get(str(method), 0) + 1
    if method == "server.version":
        return ["made-up server 1.0", "1.4"], None
    known = ANSWERS.get(str(method))
    if not isinstance(known, dict) or not isinstance(params, list) or len(params) != 1:
        return None, {"code": -32601, "message": "unknown method"}
    wanted = str(params[0])
    if method == "blockchain.scripthash.get_history":
        return known.get(wanted, []), None
    if wanted not in known:
        return None, {"code": 2, "message": "daemon error: not found"}
    return known[wanted], None


class Line(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        for raw in self.rfile:
            try:
                request = json.loads(raw)
                result, error = answer(request.get("method"), request.get("params"))
                reply = {"jsonrpc": "2.0", "id": request.get("id")}
                reply |= {"error": error} if error is not None else {"result": result}
            except (ValueError, AttributeError):
                reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "?"}}
            self.wfile.write(json.dumps(reply).encode() + b"\n")


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            body: object = {"status": "ok"}
        elif self.path == "/requests":
            with LOCK:
                body = {"asked": dict(ASKED)}
        else:
            self.send_error(404)
            return
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        return  # quiet; the tests read /requests


if __name__ == "__main__":
    electrum = Server(("0.0.0.0", PORT), Line)
    threading.Thread(target=electrum.serve_forever, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", TEST_PORT), Handler).serve_forever()
