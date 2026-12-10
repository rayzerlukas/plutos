"""When the collectors run.

The worker looks once a minute (`tick`) and starts a collector when it is due:

- its keys are set in Settings,
- no run of it is waiting or running,
- and it has not been started since the last moment it was due to start.

"Due to start" is a moment on the clock: half past five for the broker's report, twenty
to six for the filings at SEC EDGAR, half past four in the afternoon for the statistics
offices (which need no key), and for prices the last full quarter hour, full hour or
22:30, depending on the refresh setting, between 8:00 and 22:15, on every day of the
week (at the weekend the runs after the day's first only fetch what trades then, see
`jobs.price_refresh`). So a collector also runs soon after its key is typed in or after
the server was off, and a failed run waits for the next moment instead of asking again
every minute.

Step 5 adds four jobs that have a switch in Settings (`JobInfo.switch`) and are never
due while it is off: news from EODHD three times a day and, ten minutes later, the news
job; the reads job once a day after the filings check, and every hour while requests
are waiting at the Batch API; the dates job on Mondays, and again once a company has
published results since its last run.

The wallet check is due every full hour, once the wallet's public key is typed into
Settings and the deployment names the owner's Electrum server (`PLUTOS_ELECTRUM_SERVER`).
"""

import datetime as dt
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import jobs, runs, settings_store
from plutos.common.logging import get_logger
from plutos.config import Settings
from plutos.db.models import ClaudeBatch, Filing, FilingKind, Listing, Position, Watched
from plutos.secrets import SecretStore
from plutos.settings_store import PriceRefresh

log = get_logger("plutos.schedule")

MARKET_OPEN = dt.time(8, 0)
MARKET_CLOSE = dt.time(22, 15)
DAILY_PRICES = dt.time(22, 30)
"""Xetra opens at 8:00 (Frankfurt) and the US exchanges close at 22:00, in the app's
time zone (Europe/Berlin)."""
STEP_MINUTES: dict[PriceRefresh, int | None] = {"15min": 15, "60min": 60, "daily": None}
NEWS_SLOTS = (dt.time(7, 0), dt.time(13, 0), dt.time(19, 0))
NEWS_LINK_AFTER = dt.timedelta(minutes=10)
"""The news job starts this long after the news was fetched."""
DATES_WEEKDAY = 1
"""Monday."""
BATCH_LOOK = dt.timedelta(hours=1)


def last_daily(now: dt.datetime, at: dt.time) -> dt.datetime:
    """The last time the clock showed `at`, at or before `now`."""
    moment = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    return moment if moment <= now else moment - dt.timedelta(days=1)


def last_price_slot(now: dt.datetime, refresh: PriceRefresh) -> dt.datetime:
    """The last moment prices were due, at or before `now` (a local time)."""
    step = STEP_MINUTES[refresh]
    for back in range(2):
        day = (now - dt.timedelta(days=back)).date()
        if step is None:
            slots = [DAILY_PRICES]
        else:
            first = MARKET_OPEN.hour * 60 + MARKET_OPEN.minute
            last = MARKET_CLOSE.hour * 60 + MARKET_CLOSE.minute
            slots = [dt.time(m // 60, m % 60) for m in range(first, last + 1, step)]
        for slot in reversed(slots):
            moment = dt.datetime.combine(day, slot, tzinfo=now.tzinfo)
            if moment <= now:
                return moment
    raise AssertionError("no moment since yesterday")


def last_slot(now: dt.datetime, slots: tuple[dt.time, ...]) -> dt.datetime:
    """The last of several times of day, at or before `now`."""
    return max(last_daily(now, slot) for slot in slots)


def last_weekly(now: dt.datetime, weekday: int, at: dt.time) -> dt.datetime:
    """The last time it was `at` on `weekday` (1 is Monday), at or before `now`."""
    moment = last_daily(now, at)
    while moment.isoweekday() != weekday:
        moment -= dt.timedelta(days=1)
    return moment


def keys_set(secrets: SecretStore, job: str) -> bool:
    return all(secrets.status_of(name).is_set for name in jobs.JOB_INFO[job].needs)


async def due(
    session: AsyncSession, settings: Settings, secrets: SecretStore, now: dt.datetime
) -> list[str]:
    """The collectors to start now. `now` is in the app's time zone."""
    chosen = await settings_store.load(session)
    refresh = chosen.price_refresh
    news_slot = last_slot(now, NEWS_SLOTS)
    moments = {
        jobs.IBKR_FLEX_REPORT: last_daily(now, settings.flex_time),
        jobs.PRICE_REFRESH: last_price_slot(now, refresh),
        jobs.FILINGS_CHECK: last_daily(now, settings.edgar_time),
        **dict.fromkeys(jobs.STATISTICS, last_daily(now, settings.statistics_time)),
        jobs.NEWS_COLLECT: news_slot,
        jobs.NEWS_LINK: last_slot(now - NEWS_LINK_AFTER, NEWS_SLOTS) + NEWS_LINK_AFTER,
        jobs.REPORT_READS: last_daily(now, settings.reads_time),
        jobs.DATES_LOOKUP: last_weekly(now, DATES_WEEKDAY, settings.dates_time),
    }
    if settings.electrum_server:  # no server named: the wallet check is never due
        moments[jobs.WALLET_CHECK] = now.replace(minute=0, second=0, microsecond=0)
    out: list[str] = []
    for job, moment in moments.items():
        switch = jobs.JOB_INFO[job].switch
        if switch is not None and getattr(chosen, switch) is not True:
            continue  # switched off in Settings: never due
        if not keys_set(secrets, job) or await runs.has_open(session, job):
            continue
        last = await runs.last_queued(session, job)
        if last is None or last < moment or await _again(session, job, last, now):
            out.append(job)
    return out


async def _again(session: AsyncSession, job: str, last: dt.datetime, now: dt.datetime) -> bool:
    """True if a job has a reason to run before its next moment on the clock."""
    if job == jobs.DATES_LOOKUP:
        return await _results_since(session, last)
    if job == jobs.REPORT_READS:
        return last < now - BATCH_LOOK and await _batch_open(session)
    return False


async def _results_since(session: AsyncSession, since: dt.datetime) -> bool:
    """True if a company held or watched has published results since `since`: its next
    date is open. (Filings of something sold or taken off the watchlist stay stored and
    do not count.)"""
    held = select(Listing.isin).join(Position, Position.listing_id == Listing.id)
    found = await session.scalar(
        select(Filing.accession)
        .where(
            Filing.kind == FilingKind.RESULTS,
            Filing.accepted_at > since,
            or_(Filing.isin.in_(held), Filing.isin.in_(select(Watched.isin))),
        )
        .limit(1)
    )
    return found is not None


async def _batch_open(session: AsyncSession) -> bool:
    found = await session.scalar(
        select(ClaudeBatch.id).where(ClaudeBatch.collected_at.is_(None)).limit(1)
    )
    return found is not None


async def tick(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    secrets: SecretStore,
    now: dt.datetime | None = None,
) -> list[str]:
    """Queue the collectors that are due. Never raises: the next minute tries again."""
    if settings.demo:
        return []  # demo mode fetches nothing
    now = now or dt.datetime.now(ZoneInfo(settings.timezone))
    try:
        async with sessions() as session:
            started = await due(session, settings, secrets, now)
            for job in started:
                await runs.enqueue(session, job, jobs.JOB_INFO[job].source)
        return started
    except Exception:
        log.exception("could not look for due collectors")
        return []
