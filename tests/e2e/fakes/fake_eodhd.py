"""A stand-in for EODHD in the end-to-end tests (standard library only).

The worker and the web service are pointed here by PLUTOS_EODHD_BASE_URL. Answers come
from the hand-written samples in `tests/unit/samples/eodhd` (mounted at /samples), the
way the real service gives them: an empty list for a search that finds nothing, 404 for
a symbol it does not carry, "NA" where a symbol has no quote, 401 for a wrong key.
`GET /requests` tells the tests what arrived, without the key. Nothing here ever leaves
the test stack.

Run: python fake_eodhd.py   (listens on 0.0.0.0:8087)
"""

import datetime as dt
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

PORT = 8087
SAMPLES = Path("/samples")
KEY = os.environ.get("FAKE_EODHD_KEY", "")
REQUESTS: list[dict[str, object]] = []


def sample(name: str) -> object | None:
    path = (SAMPLES / name).resolve()
    if not path.is_relative_to(SAMPLES) or not path.is_file():
        return None
    return json.loads(path.read_text())


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: object) -> None:
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/health":
            return self._send(200, {"status": "ok"})
        if url.path == "/requests":
            return self._send(200, {"requests": REQUESTS})
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        token = query.pop("api_token", None)
        path = unquote(url.path).removeprefix("/api/")
        REQUESTS.append({"path": path, "query": query})
        if token != KEY:
            return self._send(401, "Unauthenticated")
        kind, _, name = path.partition("/")
        if kind == "news":
            return self._send(200, sample(f"news_{query.get('s', '')}.json") or [])
        if kind == "search":
            return self._send(200, sample(f"search_{name}.json") or [])
        if kind == "eod":
            rows = sample(f"eod_{name}.json")
            if not isinstance(rows, list):
                return self._send(404, "Ticker Not Found.")
            since = query.get("from")
            if since:
                first = dt.date.fromisoformat(since)
                rows = [r for r in rows if dt.date.fromisoformat(r["date"]) >= first]
            return self._send(200, rows)
        if kind == "commodities":
            feed = sample(f"commodity_{name.removeprefix('historical/')}.json")
            return self._send(200, feed) if feed is not None else self._send(404, "Not Found")
        if kind == "real-time":
            book = sample("real_time.json")
            assert isinstance(book, dict)
            more = query.get("s")
            symbols = [name, *(more.split(",") if more else [])]
            none = {"timestamp": "NA", "gmtoffset": 0, "close": "NA"}
            rows = [book.get(s, {"code": s, **none}) for s in symbols]
            return self._send(200, rows if more else rows[0])
        return self._send(404, "Not Found")

    def log_message(self, format: str, *args: object) -> None:
        return  # quiet; the tests read /requests


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
