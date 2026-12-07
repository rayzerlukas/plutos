"""Fixtures for plutos tests. Tests never call a real source: Claude is a fake client.

Database tests need a Postgres instance; set PLUTOS_TEST_DATABASE_URL, e.g.
    postgresql+asyncpg://plutos:plutos@localhost:5442/plutos_test
(`docker compose -f docker-compose.dev.yml up -d postgres` provides one). It is read from
the environment or, failing that, from the `.env` file in the repository root. Without
it, database tests are skipped (pytest lists skips because of `-rs` in the addopts). The
database is wiped at the start of the run.
"""

import datetime as dt
import functools
import json
import logging
import os
from collections.abc import AsyncIterator, Callable, Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import httpx
import pytest
import structlog
from anthropic import AsyncAnthropic
from anthropic.types import Message
from anthropic.types.messages import MessageBatchIndividualResponse
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from plutos import jobs, runs, settings_store, worker
from plutos.claude.client import ClaudeClient
from plutos.collectors import wallet
from plutos.common.logging import QUIET_LOGGERS, configure_logging
from plutos.config import Settings
from plutos.db import migrate
from plutos.db.models import Base, Instrument, Kind, Listing, Position, Run, Watched
from plutos.db.session import create_sessionmaker
from plutos.secrets import SecretStore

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
    *,
    stop_reason: str = "end_turn",
    content: list[dict[str, Any]] | None = None,
    **usage: Any,
) -> Message:
    """An answer of the Messages API as the SDK returns it (made-up ids and counts)."""
    return Message.model_validate(
        {
            "id": "msg_test_0001",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": content if content is not None else [{"type": "text", "text": text}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens, **usage},
        }
    )


def make_layout(answer: Any, **kwargs: Any) -> Message:
    """An answer in a fixed layout: the JSON as the text of the message."""
    return make_message(text=json.dumps(answer), **kwargs)


def make_search(
    text: str, addresses: list[str], *, stop_reason: str = "end_turn", searches: int = 1
) -> Message:
    """An answer that used the web search tool: the pages it returned, then the text."""
    return make_message(
        stop_reason=stop_reason,
        content=[
            {
                "type": "server_tool_use",
                "id": "srvtoolu_test_1",
                "name": "web_search",
                "input": {"query": "made-up query"},
            },
            {
                "type": "web_search_tool_result",
                "tool_use_id": "srvtoolu_test_1",
                "content": [
                    {
                        "type": "web_search_result",
                        "url": address,
                        "title": "A page",
                        "encrypted_content": "made-up",
                        "page_age": None,
                    }
                    for address in addresses
                ],
            },
            {"type": "text", "text": text},
        ],
        input_tokens=9000,
        output_tokens=120,
        server_tool_use={"web_search_requests": searches, "web_fetch_requests": 0},
    )


Answer = Message | Exception
Answers = Answer | list[Answer] | Callable[[dict[str, Any]], Answer]


class FakeBatches:
    """Stands in for `client.messages.batches`: keeps what was handed in and answers
    every request the way `answer` says once the batch has `ended`."""

    def __init__(self) -> None:
        self.created: dict[str, list[dict[str, Any]]] = {}
        self.ended = True
        self.answer: Callable[[dict[str, Any]], Message | None] = lambda request: None
        """The answer to one request of a batch; None for a request that expired."""
        self.collected: list[str] = []

    async def create(self, *, requests: list[dict[str, Any]]) -> Any:
        batch_id = f"msgbatch_test_{len(self.created) + 1:04d}"
        self.created[batch_id] = list(requests)
        return SimpleNamespace(id=batch_id, processing_status="in_progress")

    async def retrieve(self, batch_id: str) -> Any:
        status = "ended" if self.ended else "in_progress"
        return SimpleNamespace(id=batch_id, processing_status=status)

    async def results(self, batch_id: str) -> AsyncIterator[MessageBatchIndividualResponse]:
        self.collected.append(batch_id)
        rows = []
        for request in self.created[batch_id]:
            message = self.answer(request)
            result: dict[str, Any] = (
                {"type": "expired"}
                if message is None
                else {"type": "succeeded", "message": message.model_dump()}
            )
            rows.append(
                MessageBatchIndividualResponse.model_validate(
                    {"custom_id": request["custom_id"], "result": result}
                )
            )

        async def stream() -> AsyncIterator[MessageBatchIndividualResponse]:
            for row in rows:
                yield row

        return stream()


class FakeMessages:
    def __init__(self, answer: Answers) -> None:
        self.answer = answer
        """One answer for every call, a list served in order, or a function of the
        request. An exception is raised instead of returned."""
        self.calls: list[dict[str, Any]] = []
        self.batches = FakeBatches()

    async def create(self, **kwargs: Any) -> Message:
        self.calls.append(kwargs)
        answer = self.answer
        if isinstance(answer, list):
            if not answer:
                pytest.fail("Claude was called more often than the test has answers for")
            answer = answer.pop(0)
        elif callable(answer):
            answer = answer(kwargs)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeAnthropic:
    """Stands in for `anthropic.AsyncAnthropic`: records calls, returns the answers the
    test gives it."""

    def __init__(self, answer: Answers | None = None) -> None:
        self.messages = FakeMessages(answer if answer is not None else make_message())
        self.closed = False

    async def close(self) -> None:
        self.closed = True


async def put_holding(
    sessions: async_sessionmaker[AsyncSession],
    isin: str,
    name: str,
    main: str | None,
    kind: Kind = Kind.COMPANY,
    *,
    cik: str | None = None,
    website: str | None = None,
) -> None:
    """Put a held paper into the database, as the broker's report, the price source and
    the filings check leave it."""
    async with sessions() as session:
        session.add(
            Instrument(
                isin=isin, name=name, kind=kind, main_symbol=main, main_currency="USD",
                cik=cik, website=website,
            )
        )  # fmt: skip
        listing = Listing(isin=isin, exchange="NASDAQ", symbol=name[:4].upper(), currency="USD")
        session.add(listing)
        await session.flush()
        session.add(
            Position(
                listing_id=listing.id,
                report_date=dt.date(2026, 12, 4),
                quantity=Decimal(10),
                mark_price=Decimal(100),
                fx_to_eur=Decimal("0.92"),
            )
        )
        await session.commit()


async def put_watched(
    sessions: async_sessionmaker[AsyncSession],
    isin: str,
    name: str,
    main: str,
    kind: Kind = Kind.COMPANY,
    *,
    cik: str | None = None,
    website: str | None = None,
) -> None:
    """Put something on the watchlist, as the Positions page and the filings check leave
    it: no listing held, no position."""
    async with sessions() as session:
        session.add(
            Instrument(
                isin=isin, name=name, kind=kind, main_symbol=main, main_currency="USD",
                cik=cik, website=website,
            )
        )  # fmt: skip
        session.add(Watched(isin=isin, symbol=main, exchange="US", currency="USD"))
        await session.commit()


@pytest.fixture
def message() -> Callable[..., Message]:
    """Factory: `message(input_tokens=..., output_tokens=...)` -> an SDK `Message`."""
    return make_message


@pytest.fixture
def layout_answer() -> Callable[..., Message]:
    """Factory: `layout_answer({...})` -> an answer whose text is that JSON."""
    return make_layout


@pytest.fixture
def search_answer() -> Callable[..., Message]:
    """Factory: `search_answer(text, [addresses])` -> an answer of the web search tool."""
    return make_search


@pytest.fixture
def hold(sessions: async_sessionmaker[AsyncSession]) -> Callable[..., Any]:
    """Factory: `await hold(isin, name, main_symbol, ...)` puts a held paper in."""
    return functools.partial(put_holding, sessions)


@pytest.fixture
def watch(sessions: async_sessionmaker[AsyncSession]) -> Callable[..., Any]:
    """Factory: `await watch(isin, name, main_symbol, ...)` puts a watched paper in."""
    return functools.partial(put_watched, sessions)


@pytest.fixture
def fake_anthropic() -> Callable[..., FakeAnthropic]:
    """Factory: `fake_anthropic(answer_or_exception)` -> a fake SDK client."""
    return FakeAnthropic


# --- EODHD, answered from the hand-written samples ---

SAMPLES = Path(__file__).parent / "samples"
EODHD_KEY = "made-up-eodhd-key-0123456789abcdef"
ANTHROPIC_KEY = "sk-test-made-up-key-0000"
"""Made up; the fake client never sends it anywhere."""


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
        if request.url.path == "/api/news":
            symbol = request.url.params.get("s", "")
            return httpx.Response(200, json=self._sample(f"news_{symbol}.json") or [])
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
            if len(parts) == 7 and parts[6].endswith(".htm"):
                return folder / f"document_{parts[6]}"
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
        kind = "text/html" if file.suffix == ".htm" else "application/json"
        return httpx.Response(200, content=file.read_bytes(), headers={"content-type": kind})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
def fake_edgar() -> FakeEdgar:
    return FakeEdgar()


# --- the Electrum server, answered from the made-up samples ---

WALLET_KEY = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUU"
    "kgDKf31mGDtKsAYz2oz2AGutZYs"
)
"""The published test wallet of BIP 84: nobody's. The samples are answers for it."""
ELECTRUM_SERVER = "tcp://electrum.test:50001"


class NoSuchThing(Exception):
    """The fake server knows no such transaction or block: a real one answers an error."""


class FakeElectrum:
    """Answers the Electrum requests plutos sends from `samples/electrum/answers.json`,
    the way a real server does: an empty history for an address that was never used, an
    error for a transaction or a block it does not know. Also a `wallet.Connection`, so
    a job can be handed `fake.connect`."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = json.loads(
            (SAMPLES / "electrum" / "answers.json").read_text()
        )
        self.asked: list[tuple[str, tuple[object, ...]]] = []
        self.addresses: list[str | None] = []
        """The server addresses a line was opened to."""
        self.closed = 0

    def answer(self, method: str, params: tuple[object, ...]) -> Any:
        self.asked.append((method, params))
        if method == "server.version":
            return ["made-up server 1.0", "1.4"]
        known = self.answers[method]
        if method == "blockchain.scripthash.get_history":
            return known.get(params[0], [])
        if str(params[0]) not in known:
            raise NoSuchThing
        return known[str(params[0])]

    def of(self, method: str) -> list[object]:
        """What one method was asked for, in order."""
        return [params[0] for asked, params in self.asked if asked == method]

    async def connect(self, address: str | None) -> "FakeElectrum":
        wallet.server_address(address)  # the real client refuses a missing address too
        self.addresses.append(address)
        return self

    async def ask(self, method: str, *params: object) -> Any:
        try:
            return self.answer(method, params)
        except NoSuchThing:
            raise wallet.ServerFailed(wallet.REFUSED) from None

    async def close(self) -> None:
        self.closed += 1


@pytest.fixture
def fake_electrum() -> FakeElectrum:
    return FakeElectrum()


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


# --- the Claude jobs, with every key set and a fake client ---


async def _no_wait(seconds: float) -> None:
    return None


def _no_source() -> httpx.AsyncClient:
    pytest.fail("this test asks no source")


@pytest.fixture
def claude_context(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> Callable[..., Any]:
    """Factory: `await claude_context(fake, on=("dates_job",))` -> what a Claude job gets
    to work with: every key set, the named switches on, Claude answered by `fake`."""

    async def build(
        fake: FakeAnthropic,
        *,
        on: tuple[str, ...] = (),
        http: Callable[[], httpx.AsyncClient] = _no_source,
        **settings: Any,
    ) -> jobs.JobContext:
        secrets = SecretStore(tmp_path)
        secrets.set("anthropic_api_key", ANTHROPIC_KEY)
        secrets.set("eodhd_api_key", EODHD_KEY)
        secrets.set("sec_contact", EDGAR_CONTACT)
        if on:
            async with sessions() as session:
                change = settings_store.SettingsChange(**dict.fromkeys(on, True))
                await settings_store.save(session, change)
        return jobs.JobContext(
            settings=Settings(data_dir=tmp_path, **settings),
            sessions=sessions,
            secrets=secrets,
            claude=lambda key: ClaudeClient(cast(AsyncAnthropic, fake)),
            http=http,
            pause=_no_wait,
        )

    return build


@pytest.fixture
def work(sessions: async_sessionmaker[AsyncSession]) -> Callable[..., Any]:
    """Factory: `await work(ctx, job)` queues the job, lets the worker run it and returns
    its finished run."""

    async def go(ctx: jobs.JobContext, job: str) -> Run:
        async with sessions() as session:
            await runs.enqueue(session, job, jobs.JOB_INFO[job].source)
        claimed = await runs.claim_next(sessions)
        assert claimed is not None
        await worker.execute(ctx, claimed)
        async with sessions() as session:
            return await session.get_one(Run, claimed.id)

    return go
