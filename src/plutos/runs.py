"""Recording runs in the `runs` table, which is also the job queue.

- The web process (or the scheduler) calls `enqueue`; the worker `claim_next`s the oldest
  queued run, executes its job and `finish`es it.
- A job receives a `RunHandle` and puts on it what the run delivered: the result line,
  usage counters, the Claude model and cost. `finish` writes the handle to the row, also
  when the job failed, so usage that was already paid for is never lost.
"""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos.db.models import Run, RunStatus

ERROR_MAX_LENGTH = 500


@dataclass
class RunHandle:
    id: int
    job: str
    result: str | None = None
    warning: bool = False
    """Set when the run finished but was slow, retried or incomplete."""
    model: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    cost_usd: Decimal | None = None

    def count(self, **counters: int) -> None:
        """Add to the usage counters (e.g. `requests=1`, `input_tokens=120`)."""
        for name, value in counters.items():
            if value:
                self.usage[name] = self.usage.get(name, 0) + value

    def add_cost(self, usd: Decimal) -> None:
        self.cost_usd = (self.cost_usd or Decimal(0)) + usd


def describe_error(error: BaseException) -> str:
    """A short text for the System page: the kind of error and its message."""
    text = f"{type(error).__name__}: {error}".strip().rstrip(":")
    return text[:ERROR_MAX_LENGTH]


async def enqueue(
    session: AsyncSession, job: str, source: str | None = None, detail: str | None = None
) -> Run:
    run = Run(job=job, source=source, detail=detail, status=RunStatus.QUEUED, usage={})
    session.add(run)
    await session.commit()
    return run


async def has_open(session: AsyncSession, job: str) -> bool:
    """True if a run of `job` is queued or running."""
    open_states = (RunStatus.QUEUED, RunStatus.RUNNING)
    found = await session.scalar(
        select(Run.id).where(Run.job == job, Run.status.in_(open_states)).limit(1)
    )
    return found is not None


async def last_queued(session: AsyncSession, job: str) -> dt.datetime | None:
    """When `job` was last started, by anyone and with any outcome."""
    return await session.scalar(
        select(Run.queued_at).where(Run.job == job).order_by(Run.queued_at.desc()).limit(1)
    )


async def succeeded_since(session: AsyncSession, job: str, since: dt.datetime) -> bool:
    """True if a run of `job` that started at or after `since` delivered something."""
    done = (RunStatus.OK, RunStatus.WARNING)
    found = await session.scalar(
        select(Run.id).where(Run.job == job, Run.status.in_(done), Run.started_at >= since).limit(1)
    )
    return found is not None


async def start(
    session: AsyncSession, job: str, source: str | None = None, detail: str | None = None
) -> Run:
    """A run that begins right now, outside the queue (a collector run by hand, a
    lookup the owner started on a page)."""
    run = Run(
        job=job,
        source=source,
        detail=detail,
        status=RunStatus.RUNNING,
        usage={},
        started_at=dt.datetime.now(dt.UTC),
    )
    session.add(run)
    await session.commit()
    return run


async def claim_next(
    sessions: async_sessionmaker[AsyncSession], now: dt.datetime | None = None
) -> Run | None:
    """Take the oldest queued run and mark it running. Safe with several workers."""
    async with sessions() as session:
        run = await session.scalar(
            select(Run)
            .where(Run.status == RunStatus.QUEUED)
            .order_by(Run.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if run is None:
            return None
        run.status = RunStatus.RUNNING
        run.started_at = now or dt.datetime.now(dt.UTC)
        await session.commit()
        return run


async def finish(
    sessions: async_sessionmaker[AsyncSession],
    handle: RunHandle,
    error: str | None = None,
    now: dt.datetime | None = None,
) -> None:
    if error is not None:
        status = RunStatus.FAILED
    else:
        status = RunStatus.WARNING if handle.warning else RunStatus.OK
    async with sessions() as session:
        await session.execute(
            update(Run)
            .where(Run.id == handle.id)
            .values(
                status=status,
                finished_at=now or dt.datetime.now(dt.UTC),
                result=handle.result,
                error=error,
                model=handle.model,
                usage=dict(handle.usage),
                cost_usd=handle.cost_usd,
            )
        )
        await session.commit()


async def fail_interrupted(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Mark runs left `running` by a worker that stopped as failed. Called at worker start."""
    async with sessions() as session:
        result = await session.execute(
            update(Run)
            .where(Run.status == RunStatus.RUNNING)
            .values(
                status=RunStatus.FAILED,
                finished_at=dt.datetime.now(dt.UTC),
                error="The worker stopped while this run was in progress.",
            )
            .returning(Run.id)
        )
        await session.commit()
        return len(result.all())
