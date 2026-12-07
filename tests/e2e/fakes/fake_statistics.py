"""A stand-in for the five statistics offices in the end-to-end tests (standard library only).

The worker is pointed here by PLUTOS_STATISTICS_BASE_URL and asks for
`/<the office's host>/<the office's path>`; every office gets its recorded answer from
`tests/unit/samples/statistics` (mounted at /samples). `GET /requests` tells the tests
what arrived, `POST /break` with `{"host": ..., "status": ...}` makes one office answer
with an error and `POST /mend` puts all of them right again. Nothing here ever leaves
the test stack.

Run: python fake_statistics.py   (listens on 0.0.0.0:8088)
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8088
SAMPLES = Path("/samples")
FILES = {
    "markets.newyorkfed.org": ("ny_fed_effr.json", "application/json"),
    "api.bls.gov": ("bls_timeseries.json", "application/json"),
    "www.sca.isr.umich.edu": ("umich_tbmics.csv", "text/csv"),
    "data-api.ecb.europa.eu": ("ecb_deposit_facility.csv", "text/csv"),
    "ec.europa.eu": ("eurostat_prc_hicp_minr.json", "application/json"),
}
REQUESTS: list[dict[str, object]] = []
BROKEN: dict[str, int] = {}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, data: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("content-length", "0")))

    def _office(self) -> None:
        self._body()
        path, _, query = self.path.partition("?")
        host = path.strip("/").split("/", 1)[0]
        REQUESTS.append({"method": self.command, "host": host, "path": path, "query": query})
        if host in BROKEN:
            self._send(BROKEN[host], b"error", "text/plain")
        elif host in FILES:
            name, kind = FILES[host]
            self._send(200, (SAMPLES / name).read_bytes(), kind)
        else:
            self._send(404, b"Not Found", "text/plain")

    def do_GET(self) -> None:
        if self.path == "/requests":
            self._send(200, json.dumps({"requests": REQUESTS}).encode())
        elif self.path == "/health":
            self._send(200, b'{"status": "ok"}')
        else:
            self._office()

    def do_POST(self) -> None:
        if self.path == "/break":
            wish = json.loads(self._body())
            BROKEN[wish["host"]] = int(wish["status"])
            self._send(200, b"{}")
        elif self.path == "/mend":
            self._body()
            BROKEN.clear()
            self._send(200, b"{}")
        else:
            self._office()

    def log_message(self, format: str, *args: object) -> None:
        return  # quiet; the tests read /requests


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
