"""The money side of the Claude jobs: the monthly budget and the cap inside plutos.

The owner's budget for plutos is 200 US dollars a month, set as the workspace limit in
the Claude Console. The cap in Settings ("Pipeline and budget") lies below it: once the
runs of the current month have cost that much, no Claude job sends another request, so
the Console limit is never the thing that stops them. Cost is what `runs` recorded, at
list prices.
"""

import datetime as dt
from collections.abc import Awaitable, Callable
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import settings_store
from plutos.db.models import Run
from plutos.errors import JobError
from plutos.runs import RunHandle

MONTHLY_BUDGET_USD = Decimal(200)
"""The owner's budget (docs/build-plan.md, "Claude"); the cap cannot be set above it."""


class CapReached(JobError):
    def __init__(self, cap: Decimal, spent: Decimal) -> None:
        super().__init__(
            f"The monthly cap for Claude (${cap:.2f}, set in Settings) is reached: "
            f"${spent:.2f} spent this month."
        )


def month_start(now: dt.datetime, tz: ZoneInfo) -> dt.datetime:
    today = now.astimezone(tz).date()
    return dt.datetime(today.year, today.month, 1, tzinfo=tz)


async def spent(session: AsyncSession, now: dt.datetime, tz: ZoneInfo) -> Decimal:
    """What the runs of the current month have cost so far."""
    total = await session.scalar(
        select(func.coalesce(func.sum(Run.cost_usd), 0)).where(
            func.coalesce(Run.started_at, Run.queued_at) >= month_start(now, tz)
        )
    )
    return Decimal(total or 0)


def guard(
    sessions: async_sessionmaker[AsyncSession], tz: ZoneInfo
) -> Callable[[RunHandle], Awaitable[None]]:
    """A check to run ahead of every Claude request (`ClaudeClient.before`): raises
    `CapReached` once the month's cost, with what this run has spent so far, has reached
    the cap."""

    async def check(run: RunHandle) -> None:
        async with sessions() as session:
            cap = Decimal(str((await settings_store.load(session)).claude_cap_usd))
            total = await spent(session, dt.datetime.now(dt.UTC), tz)
        total += run.cost_usd or Decimal(0)
        if total >= cap:
            raise CapReached(cap, total)

    return check
