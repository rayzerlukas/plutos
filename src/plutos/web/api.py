"""The JSON API under `/api`, and the built frontend for every other path.

The API has no authentication of its own: plutos is reached through the Umbrel login
inside the tailnet. In demo mode every route answers from `plutos.demo` and nothing is
written. The frontend's TypeScript types are generated from this module's OpenAPI schema
(`scripts/export_openapi.py`), so response models here are the contract.
"""

import datetime as dt
import time
from decimal import Decimal
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import (
    briefing,
    demo,
    figures,
    jobs,
    market,
    networth,
    portfolio,
    reports,
    runs,
    settings_store,
    system,
    watchlist,
)
from plutos.collectors import eodhd, wallet
from plutos.common.version import app_version
from plutos.config import Settings
from plutos.errors import JobError
from plutos.runs import RunHandle
from plutos.secrets import MAX_LENGTH, InvalidSecret, SecretStatus, SecretStore
from plutos.sources import SOURCES

DEMO_READ_ONLY = "Demo mode shows sample data and cannot be changed."
PORTFOLIO_SECONDS = 15.0
"""How long the loaded portfolio is reused: a page asks for it several times at once,
and prices change every quarter of an hour at most."""
NOT_HELD = "Nothing is held under this ISIN."
NO_ARRIVAL = "There is no such arrival in the wallet."
NO_EODHD_KEY = "No EODHD API key is set."
LOOKUP_TIMEOUT = 20.0

Chosen = Annotated[networth.Range, Query(alias="range")]
"""The time range of a page, as the `range` query parameter."""


class MetaOut(BaseModel):
    version: str
    demo: bool
    timezone: str
    """IANA name; the pages show times in this timezone."""
    now: dt.datetime
    """The server's clock; in demo mode the fixed moment of the sample data."""


class SecretOut(BaseModel):
    name: str
    label: str
    source: str
    """Id of the source the key belongs to."""
    source_name: str
    is_set: bool
    ending: str | None
    """The last characters of a set value, if it is long enough to show any."""


class SecretIn(BaseModel):
    value: str = Field(min_length=1, max_length=MAX_LENGTH)


class JobStarted(BaseModel):
    run_id: int


class PositionBriefOut(BaseModel):
    """What the Claude jobs stored about one position, or about one watched listing."""

    next_report: briefing.NextReportOut
    news: briefing.NewsOut
    read: reports.ReadOut | None
    """None for something that is not a company."""


class ArrivalCostIn(BaseModel):
    cost: float | None = Field(gt=0, le=1_000_000_000)
    """Euros paid for the coins of the arrival. Null takes a correction back: the cost
    is then estimated from that day's price again."""


class ArrivalCostOut(BaseModel):
    arrival: int
    cost: float | None
    """What is typed in now; null where the estimate counts."""


class WatchIn(BaseModel):
    isin: str = Field(pattern=watchlist.ISIN.pattern)
    symbol: str = Field(pattern=eodhd.SYMBOL.pattern)
    """The listing picked from a lookup, `SAP.XETRA`."""


def _lookup_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=LOOKUP_TIMEOUT, follow_redirects=False)


def _secret_out(status: SecretStatus) -> SecretOut:
    source_names = {s.id: s.name for s in SOURCES}
    return SecretOut(
        name=status.field.name,
        label=status.field.label,
        source=status.field.source,
        source_name=source_names[status.field.source],
        is_set=status.is_set,
        ending=status.ending,
    )


def create_api(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    secrets: SecretStore,
    http: Callable[[], httpx.AsyncClient] = _lookup_client,
) -> APIRouter:
    """`http` builds the client for the one thing the web process asks a source
    itself, the ticker lookup of the watchlist; tests pass one that answers from files."""
    api = APIRouter(prefix="/api")
    tz = ZoneInfo(settings.timezone)

    def refuse_in_demo() -> None:
        if settings.demo:
            raise HTTPException(status_code=409, detail=DEMO_READ_ONLY)

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/meta")
    async def meta() -> MetaOut:
        return MetaOut(
            version=app_version(),
            demo=settings.demo,
            timezone=str(demo.TZ) if settings.demo else settings.timezone,
            now=demo.NOW if settings.demo else dt.datetime.now(dt.UTC),
        )

    loaded: dict[str, tuple[float, portfolio.Portfolio]] = {}

    async def current() -> portfolio.Portfolio:
        """What the collectors stored, loaded at most every `PORTFOLIO_SECONDS`."""
        if settings.demo:
            return demo.portfolio()
        have = loaded.get("portfolio")
        if have is not None and time.monotonic() - have[0] < PORTFOLIO_SECONDS:
            return have[1]
        async with sessions() as session:
            fresh = await portfolio.load(session, dt.datetime.now(dt.UTC), tz)
        loaded["portfolio"] = (time.monotonic(), fresh)
        return fresh

    @api.get("/net-worth")
    async def net_worth(range_: Chosen = "6M") -> networth.NetWorthOut:
        if settings.demo:
            return demo.net_worth(range_)
        return portfolio.net_worth(await current(), range_)

    @api.get("/positions")
    async def positions(range_: Chosen = "6M") -> portfolio.PositionsOut:
        if settings.demo:
            return demo.positions(range_)
        return portfolio.positions(await current(), range_)

    @api.get("/positions/{isin}")
    async def position(isin: str, range_: Chosen = "6M") -> portfolio.PositionOut:
        if settings.demo:
            found = demo.position(isin, range_)
        else:
            found = portfolio.position(await current(), isin, range_)
        if found is None:
            raise HTTPException(status_code=404, detail=NOT_HELD)
        return found

    @api.put("/bitcoin/arrivals/{arrival}")
    async def set_arrival_cost(arrival: int, body: ArrivalCostIn) -> ArrivalCostOut:
        """The owner's correction of what an arrival in the wallet cost."""
        refuse_in_demo()
        cost = Decimal(str(body.cost)) if body.cost is not None else None
        async with sessions() as session:
            if not await wallet.correct(session, arrival, cost):
                raise HTTPException(status_code=404, detail=NO_ARRIVAL)
        loaded.clear()  # paid and performance change with it: the pages load anew
        return ArrivalCostOut(arrival=arrival, cost=round(body.cost, 2) if body.cost else None)

    @api.get("/positions/{isin}/figures")
    async def position_figures(isin: str) -> figures.FiguresOut:
        if settings.demo:
            found = demo.figures(isin)
            if found is None:
                raise HTTPException(status_code=404, detail=NOT_HELD)
            return found
        book = await current()
        paper = book.papers.get(isin)
        if paper is None:
            raise HTTPException(status_code=404, detail=NOT_HELD)
        prices = book.prices(paper.main_symbol) if paper.main_symbol else []
        async with sessions() as session:
            company = await figures.load(
                session, isin, paper.kind, book.day, prices, paper.main_currency
            )
        return figures.build(company)

    markets: dict[str, tuple[float, market.MarketOut]] = {}

    @api.get("/market")
    async def market_page(range_: Chosen = "1M") -> market.MarketOut:
        if settings.demo:
            return demo.market(range_)
        have = markets.get(range_)
        if have is not None and time.monotonic() - have[0] < PORTFOLIO_SECONDS:
            return have[1]
        now = dt.datetime.now(dt.UTC)
        async with sessions() as session:
            fresh = market.build(await market.load(session, now, tz, range_), range_)
        markets[range_] = (time.monotonic(), fresh)
        return fresh

    briefings: dict[str, tuple[float, briefing.Briefing, reports.Book]] = {}

    async def stored() -> tuple[portfolio.Portfolio, briefing.Briefing, reports.Book]:
        """What the dates, news and reads jobs stored, loaded at most every
        `PORTFOLIO_SECONDS`. Demo mode has its own sample of it and runs no job."""
        if settings.demo:
            return demo.portfolio(), demo.briefing(), demo.reports_book()
        book = await current()
        have = briefings.get("stored")
        if have is not None and time.monotonic() - have[0] < PORTFOLIO_SECONDS:
            return book, have[1], have[2]
        async with sessions() as session:
            brief = await briefing.load(session, book.day, tz)
            reads = await reports.load(session, book, brief)
        briefings["stored"] = (time.monotonic(), brief, reads)
        return book, brief, reads

    @api.get("/coming-up")
    async def coming_up() -> briefing.ComingUpOut:
        book, brief, _ = await stored()
        return briefing.coming_up(book, brief)

    @api.get("/news")
    async def news() -> briefing.NewsOut:
        book, brief, _ = await stored()
        return briefing.news(book, brief)

    @api.get("/market/calendar")
    async def market_calendar() -> briefing.CalendarOut:
        _, brief, _ = await stored()
        return briefing.calendar(brief)

    @api.get("/market/news")
    async def market_news() -> briefing.NewsOut:
        book, brief, _ = await stored()
        return briefing.news(book, brief, everything_only=True, limit=briefing.MARKET_ITEMS)

    @api.get("/positions/{isin}/brief")
    async def position_brief(isin: str) -> PositionBriefOut:
        book, brief, reads = await stored()
        if isin not in book.papers or not book.lines_of(isin):
            raise HTTPException(status_code=404, detail=NOT_HELD)
        return PositionBriefOut(
            next_report=briefing.next_report(brief, isin),
            news=briefing.news(book, brief, isin=isin, limit=briefing.POSITION_ITEMS),
            read=reports.read(reads, isin),
        )

    async def ask_eodhd[T](
        detail: str, work: Callable[[AsyncSession, eodhd.Client, RunHandle], Awaitable[T]]
    ) -> T:
        """One question to EODHD from the web process, recorded as a run like any other.
        The key never leaves this function: errors are worded by the collector."""
        key = secrets.get("eodhd_api_key")
        if not key:
            raise HTTPException(status_code=409, detail=NO_EODHD_KEY)
        async with sessions() as session:
            row = await runs.start(session, jobs.TICKER_LOOKUP, eodhd.SOURCE, detail)
        handle = RunHandle(row.id, row.job)
        try:
            async with http() as client, sessions() as session:
                asked = eodhd.Client(client, key, handle, settings.eodhd_base_url)
                answer = await work(session, asked, handle)
        except watchlist.Refused as refused:
            handle.result = str(refused)
            await runs.finish(sessions, handle)
            raise HTTPException(status_code=409, detail=str(refused)) from None
        except JobError as error:
            await runs.finish(sessions, handle, error=runs.describe_error(error))
            raise HTTPException(status_code=502, detail=str(error)) from None
        await runs.finish(sessions, handle)
        return answer

    @api.get("/watchlist")
    async def watchlist_rows(range_: Chosen = "6M") -> watchlist.WatchlistOut:
        return watchlist.rows(await current(), range_)

    @api.get("/watchlist/lookup")
    async def watchlist_lookup(
        words: Annotated[str, Query(pattern=watchlist.WORDS.pattern)],
    ) -> watchlist.LookupOut:
        refuse_in_demo()

        async def work(
            session: AsyncSession, client: eodhd.Client, run: RunHandle
        ) -> watchlist.LookupOut:
            found = await watchlist.lookup(session, client, words.strip())
            count = len(found.listings)
            run.result = f"{count} listing{'' if count == 1 else 's'} found"
            return found

        return await ask_eodhd(words.strip(), work)

    @api.post("/watchlist", status_code=201)
    async def watchlist_add(body: WatchIn) -> watchlist.WatchlistOut:
        refuse_in_demo()

        async def work(session: AsyncSession, client: eodhd.Client, run: RunHandle) -> None:
            name = await watchlist.add(session, client, body.isin, body.symbol)
            run.result = f"{name} added to the watchlist"
            # prices for it at once, not at the next moment on the clock
            if not await runs.has_open(session, jobs.PRICE_REFRESH):
                await runs.enqueue(session, jobs.PRICE_REFRESH, eodhd.SOURCE)

        await ask_eodhd(body.symbol, work)
        loaded.clear()
        return watchlist.rows(await current(), "6M")

    @api.delete("/watchlist/{isin}")
    async def watchlist_remove(isin: str) -> watchlist.WatchlistOut:
        refuse_in_demo()
        async with sessions() as session:
            if not await watchlist.remove(session, isin):
                raise HTTPException(status_code=404, detail=watchlist.NOT_WATCHED)
        loaded.clear()
        return watchlist.rows(await current(), "6M")

    @api.get("/watchlist/{isin}")
    async def watched_page(isin: str, range_: Chosen = "6M") -> watchlist.WatchedOut:
        found = watchlist.page(await current(), isin, range_)
        if found is None:
            raise HTTPException(status_code=404, detail=watchlist.NOT_WATCHED)
        return found

    @api.get("/watchlist/{isin}/figures")
    async def watched_figures(isin: str) -> figures.FiguresOut:
        book = await current()
        watch = book.watched.get(isin)
        if watch is None:
            raise HTTPException(status_code=404, detail=watchlist.NOT_WATCHED)
        if settings.demo:
            found = demo.figures(isin)
            if found is None:
                raise HTTPException(status_code=404, detail=watchlist.NOT_WATCHED)
            return found
        prices = book.prices(watch.main_symbol) if watch.main_symbol else []
        async with sessions() as session:
            company = await figures.load(
                session, isin, watch.kind, book.day, prices, watch.main_currency, held=False
            )
        return figures.build(company)

    @api.get("/watchlist/{isin}/brief")
    async def watched_brief(isin: str) -> PositionBriefOut:
        book, brief, reads = await stored()
        if isin not in book.watched:
            raise HTTPException(status_code=404, detail=watchlist.NOT_WATCHED)
        return PositionBriefOut(
            next_report=briefing.next_report(brief, isin),
            news=briefing.news(book, brief, isin=isin, limit=briefing.POSITION_ITEMS),
            read=reports.read(reads, isin),
        )

    @api.get("/reports")
    async def reports_page() -> reports.ReportsOut:
        _, _, reads = await stored()
        return reports.page(reads)

    @api.get("/reports/{isin}")
    async def report(isin: str) -> reports.ReadOut:
        _, _, reads = await stored()
        found = reports.read(reads, isin)
        if found is None:
            raise HTTPException(status_code=404, detail=NOT_HELD)
        return found

    @api.get("/system")
    async def system_page() -> system.SystemOut:
        if settings.demo:
            return system.build(
                list(demo.runs()),
                demo.NOW,
                demo.TZ,
                claude_test_available=False,
                job_info=demo.DEMO_JOB_INFO | jobs.JOB_INFO,
            )
        now = dt.datetime.now(dt.UTC)
        async with sessions() as session:
            rows = await system.load_runs(session, now, tz)
            cap = (await settings_store.load(session)).claude_cap_usd
        key_set = secrets.status_of("anthropic_api_key").is_set
        return system.build(rows, now, tz, claude_test_available=key_set, cap_usd=cap)

    @api.post("/jobs/claude-connection-test", status_code=202)
    async def start_claude_connection_test() -> JobStarted:
        refuse_in_demo()
        if not secrets.status_of("anthropic_api_key").is_set:
            raise HTTPException(status_code=409, detail="No Claude API key is set.")
        job = jobs.CLAUDE_CONNECTION_TEST
        async with sessions() as session:
            if await runs.has_open(session, job):
                raise HTTPException(status_code=409, detail="A connection test is already running.")
            run = await runs.enqueue(session, job, jobs.JOB_INFO[job].source)
        return JobStarted(run_id=run.id)

    @api.get("/secrets")
    async def list_secrets() -> list[SecretOut]:
        statuses = demo.secrets() if settings.demo else secrets.status()
        return [_secret_out(s) for s in statuses]

    @api.put("/secrets/{name}")
    async def set_secret(name: str, body: SecretIn) -> SecretOut:
        refuse_in_demo()
        try:
            return _secret_out(secrets.set(name, body.value))
        except InvalidSecret as e:
            raise HTTPException(status_code=422, detail=str(e)) from None

    @api.delete("/secrets/{name}")
    async def delete_secret(name: str) -> SecretOut:
        refuse_in_demo()
        try:
            removed = secrets.delete(name)
        except InvalidSecret as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        if name == "wallet_public_key":
            # without the key plutos knows of no wallet: its coins leave net worth
            async with sessions() as session:
                await wallet.forget(session)
            loaded.clear()
        return _secret_out(removed)

    @api.get("/settings")
    async def get_settings() -> settings_store.AppSettings:
        if settings.demo:
            # the sample shows every block filled, so its switches read as on;
            # demo mode itself runs no job
            return settings_store.AppSettings(dates_job=True, news_job=True, reads_job=True)
        async with sessions() as session:
            return await settings_store.load(session)

    @api.put("/settings")
    async def put_settings(body: settings_store.SettingsChange) -> settings_store.AppSettings:
        refuse_in_demo()
        async with sessions() as session:
            return await settings_store.save(session, body)

    return api


def mount_frontend(app: FastAPI, web_dir: Path) -> None:
    """Serve the built single-page app: its files, and `index.html` for every page path."""
    index = web_dir / "index.html"
    app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(status_code=404)
        file = (web_dir / path).resolve()
        if path and file.is_file() and file.is_relative_to(web_dir.resolve()):
            return FileResponse(file)
        # never cache the entry page, so a new release is picked up on the next load
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


async def _invalid_request(request: Request, exc: Exception) -> JSONResponse:
    """Say what is wrong with a request without repeating what was sent.

    FastAPI's own answer echoes the rejected input; here that input can be a key.
    """
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    detail = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", "")} for e in errors]
    return JSONResponse(status_code=422, content={"detail": detail})


def create_app(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    secrets: SecretStore,
    http: Callable[[], httpx.AsyncClient] = _lookup_client,
) -> FastAPI:
    app = FastAPI(
        title="plutos",
        version=app_version(),
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.include_router(create_api(settings, sessions, secrets, http))
    if (settings.web_dir / "index.html").is_file():
        mount_frontend(app, settings.web_dir)
    return app
