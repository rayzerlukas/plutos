"""The jobs the worker can run, by name. A run's `job` column holds the name.

- Step 0: the Claude connection test (started from the System page) and the daily
  database backup (started by the scheduler).
- Step 1: the two collectors. `ibkr_flex_report` reads the broker's report once a day,
  `price_refresh` fetches prices and exchange rates from EODHD as often as the refresh
  setting says. Each runs only when its key is set (`needs`), from the scheduler
  (`plutos.schedule`) or once by hand (`python -m plutos collect ...`).
- Step 3: `price_refresh` also takes the Market board and the sectors, and five
  collectors read the statistics offices (`STATISTICS`), one job each. They need no key.
- Step 4: `filings_check` asks SEC EDGAR once a day for the filings and the tagged
  figures of every company held. It needs the contact address EDGAR asks for.
"""

import asyncio
import datetime as dt
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import backup, runs
from plutos.claude.client import ClaudeClient
from plutos.collectors import (
    bls,
    ecb,
    edgar,
    eodhd,
    eurostat,
    flex,
    nyfed,
    overrides,
    stats,
    umich,
)
from plutos.config import Settings
from plutos.errors import JobError
from plutos.runs import RunHandle
from plutos.secrets import SecretStore

CLAUDE_CONNECTION_TEST = "claude_connection_test"
BACKUP = "backup"
IBKR_FLEX_REPORT = "ibkr_flex_report"
PRICE_REFRESH = "price_refresh"
FILINGS_CHECK = "filings_check"
NY_FED = "statistics_ny_fed"
BLS = "statistics_bls"
UMICH = "statistics_umich"
ECB = "statistics_ecb"
EUROSTAT = "statistics_eurostat"

STATISTICS: dict[str, stats.Collector] = {
    NY_FED: nyfed,
    BLS: bls,
    UMICH: umich,
    ECB: ecb,
    EUROSTAT: eurostat,
}
"""The statistics collectors: one job per office."""

HTTP_TIMEOUT = 60.0

CONNECTION_TEST_MODEL = "claude-haiku-5-5"  # the cheapest model; the test only needs an answer


@dataclass(frozen=True)
class JobInfo:
    label: str
    """Name shown on the System page."""
    source: str | None
    """Id of the source the job talks to (`plutos.sources`), if any."""
    needs: tuple[str, ...] = ()
    """The keys (`plutos.secrets`) that must be set before the job is scheduled."""


JOB_INFO: dict[str, JobInfo] = {
    CLAUDE_CONNECTION_TEST: JobInfo("Claude connection test", "claude", ("anthropic_api_key",)),
    BACKUP: JobInfo("Database backup", None),
    IBKR_FLEX_REPORT: JobInfo(
        "IBKR Flex report", "ibkr_flex", ("ibkr_flex_token", "ibkr_flex_query_id")
    ),
    PRICE_REFRESH: JobInfo("Price refresh", "eodhd", ("eodhd_api_key",)),
    FILINGS_CHECK: JobInfo("Filings check", edgar.SOURCE, ("sec_contact",)),
    NY_FED: JobInfo("US rate (New York Fed)", stats.SOURCE),
    BLS: JobInfo("US prices and unemployment (labour statistics office)", stats.SOURCE),
    UMICH: JobInfo("Consumer mood (University of Michigan)", stats.SOURCE),
    ECB: JobInfo("Euro rate (ECB)", stats.SOURCE),
    EUROSTAT: JobInfo("Euro inflation (Eurostat)", stats.SOURCE),
}


def _http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=False)


@dataclass
class JobContext:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    secrets: SecretStore
    claude: Callable[[str], ClaudeClient]
    """Builds the Claude client for an API key; tests pass a fake."""
    http: Callable[[], httpx.AsyncClient] = field(default=_http_client)
    """Builds the HTTP client of the collectors; tests pass one that answers from files."""
    pause: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)
    """Waits between requests to a source; tests do not wait."""

    def need(self, job: str) -> list[str]:
        """The values of the keys `job` needs, in their order. Raises if one is not set."""
        values = [self.secrets.get(name) for name in JOB_INFO[job].needs]
        if not all(values):
            raise JobError("The key for this source is not set in Settings.")
        return [v for v in values if v]


Job = Callable[[JobContext, RunHandle], Awaitable[None]]


async def claude_connection_test(ctx: JobContext, run: RunHandle) -> None:
    """One minimal request with plutos' own key: proves key, network and accounting."""
    api_key = ctx.secrets.get("anthropic_api_key")
    if not api_key:
        raise JobError("No Claude API key is set.")
    client = ctx.claude(api_key)
    try:
        message = await client.create(
            run,
            model=CONNECTION_TEST_MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": "Reply with the single word: ok"}],
        )
    finally:
        await client.close()
    tokens_in = run.usage.get("input_tokens", 0)
    tokens_out = run.usage.get("output_tokens", 0)
    run.result = f"Answered ({message.stop_reason}) · {tokens_in} tokens in, {tokens_out} out"


async def backup_job(ctx: JobContext, run: RunHandle) -> None:
    result = await backup.run(ctx.settings.database_url, backup.backup_dir(ctx.settings.data_dir))
    run.result = f"{result.file.name} · {backup.fmt_size(result.size)}"
    if result.deleted:
        run.result += f" · {result.deleted} old removed"


async def ibkr_flex_report(ctx: JobContext, run: RunHandle) -> None:
    token, query_id = ctx.need(IBKR_FLEX_REPORT)
    async with ctx.http() as http:
        data = await flex.fetch(http, token, query_id, run, ctx.pause)
    report = flex.parse(data)
    async with ctx.sessions() as session:
        await flex.store(session, report)
    run.result = flex.summary(report)
    if run.warning:
        run.result += f", after {run.usage.get('attempts', 0)} tries"


async def price_refresh(ctx: JobContext, run: RunHandle) -> None:
    (key,) = ctx.need(PRICE_REFRESH)
    table = overrides.load(ctx.settings.config_dir)
    # daily closes are fetched by the first run of a day; the later ones only take quotes
    now = dt.datetime.now(ZoneInfo(ctx.settings.timezone))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    async with ctx.sessions() as session:
        with_history = not await runs.succeeded_since(session, PRICE_REFRESH, midnight)
    async with ctx.http() as http:
        client = eodhd.Client(http, key, run)
        outcome = await eodhd.refresh(ctx.sessions, client, table, with_history=with_history)
        market = await eodhd.refresh_market(ctx.sessions, client, with_history=with_history)
    run.result = f"{eodhd.summary(outcome)} · {eodhd.market_summary(market)}"
    run.warning = bool(outcome.no_price or outcome.no_data or market.nothing)


async def filings_check(ctx: JobContext, run: RunHandle) -> None:
    (contact,) = ctx.need(FILINGS_CHECK)
    async with ctx.http() as http:
        client = edgar.Client(
            http,
            contact,
            count=lambda: run.count(requests=1),
            pause=ctx.pause,
            base=ctx.settings.edgar_base_url,
        )
        outcome = await edgar.collect(ctx.sessions, client)
    run.result = edgar.summary(outcome)
    run.warning = bool(outcome.failed)


def _statistics(collector: stats.Collector) -> Job:
    """The job of one statistics office: ask, store what it published, say the newest."""

    async def job(ctx: JobContext, run: RunHandle) -> None:
        today = dt.datetime.now(ZoneInfo(ctx.settings.timezone)).date()
        async with ctx.http() as http:
            delivered = await collector.fetch(http, run, today, ctx.settings.statistics_base_url)
        async with ctx.sessions() as session:
            for series, observations in delivered.items():
                await stats.store(session, series, observations)
            await session.commit()
        run.result = collector.summary(delivered)

    return job


JOBS: dict[str, Job] = {
    CLAUDE_CONNECTION_TEST: claude_connection_test,
    BACKUP: backup_job,
    IBKR_FLEX_REPORT: ibkr_flex_report,
    PRICE_REFRESH: price_refresh,
    FILINGS_CHECK: filings_check,
    **{name: _statistics(collector) for name, collector in STATISTICS.items()},
}
