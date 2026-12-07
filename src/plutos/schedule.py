"""When the collectors run.

The worker looks once a minute (`tick`) and starts a collector when it is due:

- its keys are set in Settings,
- no run of it is waiting or running,
- and it has not been started since the last moment it was due to start.

"Due to start" is a moment on the clock: half past five for the broker's report, twenty
to six for the filings at SEC EDGAR, half past four in the afternoon for the statistics
offices (which need no key), and for
prices the last full quarter hour, full hour or 22:30, depending on the refresh setting,
on weekdays between 8:00 and 22:15. So a collector also runs soon after its key is typed
in or after the server was off, and a failed run waits for the next moment instead of
asking again every minute.
"""

import datetime as dt
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import jobs, runs, settings_store
from plutos.common.logging import get_logger
from plutos.config import Settings
from plutos.secrets import SecretStore
from plutos.settings_store import PriceRefresh

log = get_logger("plutos.schedule")

MARKET_OPEN = dt.time(8, 0)
MARKET_CLOSE = dt.time(22, 15)
DAILY_PRICES = dt.time(22, 30)
"""Xetra opens at 8:00 (Frankfurt) and the US exchanges close at 22:00, in the app's
time zone (Europe/Berlin)."""
STEP_MINUTES: dict[PriceRefresh, int | None] = {"15min": 15, "60min": 60, "daily": None}


def last_daily(now: dt.datetime, at: dt.time) -> dt.datetime:
    """The last time the clock showed `at`, at or before `now`."""
    moment = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    return moment if moment <= now else moment - dt.timedelta(days=1)


def last_price_slot(now: dt.datetime, refresh: PriceRefresh) -> dt.datetime:
    """The last moment prices were due, at or before `now` (a local time)."""
    step = STEP_MINUTES[refresh]
    for back in range(8):
        day = (now - dt.timedelta(days=back)).date()
        if day.isoweekday() > 5:
            continue  # exchanges are closed at the weekend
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
    raise AssertionError("a week without a weekday")


def keys_set(secrets: SecretStore, job: str) -> bool:
    return all(secrets.status_of(name).is_set for name in jobs.JOB_INFO[job].needs)


async def due(
    session: AsyncSession, settings: Settings, secrets: SecretStore, now: dt.datetime
) -> list[str]:
    """The collectors to start now. `now` is in the app's time zone."""
    refresh = (await settings_store.load(session)).price_refresh
    moments = {
        jobs.IBKR_FLEX_REPORT: last_daily(now, settings.flex_time),
        jobs.PRICE_REFRESH: last_price_slot(now, refresh),
        jobs.FILINGS_CHECK: last_daily(now, settings.edgar_time),
        **dict.fromkeys(jobs.STATISTICS, last_daily(now, settings.statistics_time)),
    }
    out: list[str] = []
    for job, moment in moments.items():
        if not keys_set(secrets, job) or await runs.has_open(session, job):
            continue
        last = await runs.last_queued(session, job)
        if last is None or last < moment:
            out.append(job)
    return out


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
