"""Fixtures for plutos tests. Tests never call a real source: Claude is a fake client.

Database tests need a Postgres instance; set PLUTOS_TEST_DATABASE_URL, e.g.
    postgresql+asyncpg://plutos:plutos@localhost:5442/plutos_test
(`docker compose -f docker-compose.dev.yml up -d postgres` provides one). It is read from
the environment or, failing that, from the `.env` file in the repository root. Without
it, database tests are skipped (pytest lists skips because of `-rs` in the addopts). The
database is wiped at the start of the run.
"""

import datetime as dt
import json
import logging
import os
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import structlog
from anthropic.types import Message
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from plutos.common.logging import QUIET_LOGGERS, configure_logging
from plutos.db import migrate
from plutos.db.models import Base
from plutos.db.session import create_sessionmaker

REPO_ROOT = Path(__file__).resolve().parents[2]


def resolve_test_database_url(environ: dict[str, str], env_file: Path) -> str | None:
    """PLUTOS_TEST_DATABASE_URL from the environment, else from the `.env` file."""
    if url := environ.get("PLUTOS_TEST_DATABASE_URL"):
        return url
    if env_file.is_file():
        return dotenv_values(env_file).get("PLUTOS_TEST_DATABASE_URL") or None
    return None


TEST_DB_URL = resolve_test_database_url(dict(os.environ), REPO_ROOT / ".env")


@pytest.fixture(scope="session")
def database_url() -> str:
    if not TEST_DB_URL:
        pytest.skip("PLUTOS_TEST_DATABASE_URL not set (environment or .env)")
    return TEST_DB_URL


@pytest.fixture(scope="session")
def migrated_db(database_url: str) -> str:
    """Reset the schema once per test run and apply all migrations."""
    import asyncio

    async def reset() -> None:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset())
    migrate.upgrade(database_url)
    return database_url


@pytest.fixture
async def sessions(migrated_db: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A session factory on a clean database (all tables truncated before the test)."""
    engine = create_async_engine(migrated_db)
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield create_sessionmaker(engine)
    await engine.dispose()


@pytest.fixture
async def session(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """A session on a clean database."""
    async with sessions() as s:
        yield s


def make_message(
    model: str = "claude-haiku-5-5",
    text: str = "ok",
    input_tokens: int = 14,
    output_tokens: int = 5,
    **usage: Any,
) -> Message:
    """An answer of the Messages API as the SDK returns it (made-up ids and counts)."""
    return Message.model_validate(
        {
            "id": "msg_test_0001",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens, **usage},
        }
    )


class FakeMessages:
    def __init__(self, answer: Message | Exception) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Message:
        self.calls.append(kwargs)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class FakeAnthropic:
    """Stands in for `anthropic.AsyncAnthropic`: records calls, returns a fixed answer."""

    def __init__(self, answer: Message | Exception | None = None) -> None:
        self.messages = FakeMessages(answer if answer is not None else make_message())
        self.closed = False

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def message() -> Callable[..., Message]:
    """Factory: `message(input_tokens=..., output_tokens=...)` -> an SDK `Message`."""
    return make_message


@pytest.fixture
def fake_anthropic() -> Callable[..., FakeAnthropic]:
    """Factory: `fake_anthropic(answer_or_exception)` -> a fake SDK client."""
    return FakeAnthropic


# --- EODHD, answered from the hand-written samples ---

SAMPLES = Path(__file__).parent / "samples"
EODHD_KEY = "made-up-eodhd-key-0123456789abcdef"


class FakeEodhd:
    """Answers EODHD's endpoints from `samples/eodhd`, the way the real service does:
    an empty list for an unknown ISIN, 404 for an unknown symbol, "NA" where a symbol
    has no quote (gold and silver never have one), 401 for a wrong key."""

    def __init__(self, key: str = EODHD_KEY) -> None:
        self.key = key
        self.requests: list[httpx.Request] = []
        self.status: int | None = None
        """Set to answer every request with this HTTP status."""
        self.unknown: set[str] = set()
        """Symbols and feed codes this EODHD does not carry, whatever the samples hold."""

    def _sample(self, name: str) -> Any:
        path = SAMPLES / "eodhd" / name
        if name.removesuffix(".json").split("_", 1)[-1] in self.unknown:
            return None
        return json.loads(path.read_text()) if path.is_file() else None

    def paths(self, kind: str) -> list[str]:
        """What was asked of one endpoint, e.g. `paths("eod")` -> ["NVDA.US", ...]."""
        prefix = f"/api/{kind}/"
        return [
            r.url.path.removeprefix(prefix) for r in self.requests if r.url.path.startswith(prefix)
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status is not None:
            return httpx.Response(self.status, text="error")
        if request.url.params.get("api_token") != self.key:
            return httpx.Response(401, text="Unauthenticated")
        _, _, kind, name = request.url.path.split("/", 3)
        if kind == "search":
            return httpx.Response(200, json=self._sample(f"search_{name}.json") or [])
        if kind == "eod":
            rows = self._sample(f"eod_{name}.json")
            if rows is None:
                return httpx.Response(404, text="Ticker Not Found.")
            since = request.url.params.get("from")
            if since:
                rows = [
                    r
                    for r in rows
                    if dt.date.fromisoformat(r["date"]) >= dt.date.fromisoformat(since)
                ]
            return httpx.Response(200, json=rows)
        if kind == "commodities":
            feed = self._sample(f"commodity_{name.removeprefix('historical/')}.json")
            if feed is None:
                return httpx.Response(404, text="Not Found")
            return httpx.Response(200, json=feed)
        if kind == "real-time":
            book = self._sample("real_time.json")
            more = request.url.params.get("s")
            symbols = [name, *(more.split(",") if more else [])]
            none = {"timestamp": "NA", "gmtoffset": 0, "close": "NA"}
            rows = [
                book[s] if s in book and s not in self.unknown else {"code": s, **none}
                for s in symbols
            ]
            return httpx.Response(200, json=rows if more else rows[0])
        return httpx.Response(404, text="Not Found")

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
def fake_eodhd() -> FakeEodhd:
    return FakeEodhd()


# --- the statistics offices, answered from the recorded samples ---


class FakeStatistics:
    """Answers the five statistics offices from `samples/statistics`, by host: what each
    really answered on 7 December 2026."""

    FILES: ClassVar[dict[str, tuple[str, str]]] = {
        "markets.newyorkfed.org": ("ny_fed_effr.json", "application/json"),
        "api.bls.gov": ("bls_timeseries.json", "application/json"),
        "www.sca.isr.umich.edu": ("umich_tbmics.csv", "text/csv"),
        "data-api.ecb.europa.eu": ("ecb_deposit_facility.csv", "text/csv"),
        "ec.europa.eu": ("eurostat_prc_hicp_minr.json", "application/json"),
    }

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.instead: dict[str, httpx.Response | Exception] = {}
        """Per host: what to answer or raise in place of the sample."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        instead = self.instead.get(request.url.host)
        if isinstance(instead, Exception):
            raise instead
        if instead is not None:
            return instead
        name, kind = self.FILES[request.url.host]
        content = (SAMPLES / "statistics" / name).read_bytes()
        return httpx.Response(200, content=content, headers={"content-type": kind})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
def fake_statistics() -> FakeStatistics:
    return FakeStatistics()


# --- SEC EDGAR, answered from the hand-written samples ---

EDGAR_CONTACT = "sample.contact@example.org"
"""A made-up contact address, the kind EDGAR asks for."""


class FakeEdgar:
    """Answers EDGAR's addresses from `samples/edgar`, the way the real service does:
    404 where it has nothing, 403 for a request that does not say who asks."""

    def __init__(self, contact: str = EDGAR_CONTACT) -> None:
        self.contact = contact
        self.requests: list[httpx.Request] = []
        self.status: int | None = None
        """Set to answer every request with this HTTP status."""
        self.instead: dict[str, httpx.Response | Exception] = {}
        """Per part of an address: what to answer or raise in place of the sample."""

    def _file(self, request: httpx.Request) -> Path | None:
        host, path = request.url.host, request.url.path
        folder = SAMPLES / "edgar"
        if host == "www.sec.gov" and path == "/files/company_tickers.json":
            return folder / "company_tickers.json"
        if host == "data.sec.gov" and path.startswith("/submissions/CIK"):
            return folder / f"submissions_{path.rsplit('/', 1)[1]}"
        if host == "data.sec.gov" and path.startswith("/api/xbrl/companyfacts/CIK"):
            return folder / f"companyfacts_{path.rsplit('/', 1)[1]}"
        if host == "www.sec.gov" and path.startswith("/Archives/edgar/data/"):
            parts = path.split("/")
            if len(parts) == 7 and parts[6] == "index.json":
                return folder / f"index_{parts[5]}.json"
        return None

    def asked(self, part: str) -> list[str]:
        """The addresses asked that contain `part`."""
        return [str(r.url) for r in self.requests if part in str(r.url)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        for part, instead in self.instead.items():
            if part in str(request.url):
                if isinstance(instead, Exception):
                    raise instead
                return instead
        if self.status is not None:
            return httpx.Response(self.status, text="error")
        if self.contact not in request.headers.get("user-agent", ""):
            return httpx.Response(
                403, text="Your Request Originates from an Undeclared Automated Tool"
            )
        file = self._file(request)
        if file is None or not file.is_file():
            return httpx.Response(404, text="Not Found")
        return httpx.Response(
            200, content=file.read_bytes(), headers={"content-type": "application/json"}
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
def fake_edgar() -> FakeEdgar:
    return FakeEdgar()


@pytest.fixture
def app_logging() -> Iterator[None]:
    """Logging set up the way the processes set it up, at the most talkative level, and
    put back afterwards. For tests that check what does not reach a log."""
    before = structlog.get_config()
    levels = {name: logging.getLogger(name).level for name in QUIET_LOGGERS}
    configure_logging("DEBUG", json=False)
    try:
        yield
    finally:
        structlog.configure(**before)
        for name, level in levels.items():
            logging.getLogger(name).setLevel(level)
