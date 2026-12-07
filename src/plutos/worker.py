"""The worker: runs queued jobs one at a time and schedules the recurring ones.

- APScheduler only enqueues (a `queued` row in `runs`); one loop executes. So a job runs
  the same way whether the scheduler or the System page started it.
- A small file is touched every `ALIVE_SECONDS`; `plutos health worker` checks its age.
  A worker whose event loop hangs stops touching it and the container turns unhealthy.
"""

import asyncio
import contextlib
import signal
import tempfile
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos import jobs, runs, schedule
from plutos.claude.client import ClaudeClient
from plutos.common.logging import get_logger
from plutos.config import Settings
from plutos.db.models import Run
from plutos.db.session import create_engine, create_sessionmaker
from plutos.secrets import SecretStore

log = get_logger("plutos.worker")

POLL_SECONDS = 2.0
ALIVE_SECONDS = 30.0
ALIVE_MAX_AGE = 120.0
ALIVE_FILE = Path(tempfile.gettempdir()) / "plutos-worker.alive"


async def execute(ctx: jobs.JobContext, run: Run) -> None:
    """Run the job of a claimed run and record its outcome. Never raises."""
    handle = runs.RunHandle(run.id, run.job)
    error: str | None = None
    try:
        job = jobs.JOBS.get(run.job)
        if job is None:
            raise jobs.JobError(f"Unknown job {run.job!r}.")
        await job(ctx, handle)
    except jobs.JobError as e:
        error = str(e)
    except Exception as e:
        log.exception("job failed", job=run.job, run=run.id)
        error = runs.describe_error(e)
    try:
        await runs.finish(ctx.sessions, handle, error)
    except Exception:
        log.exception("could not record the run", job=run.job, run=run.id)
    log.info("run finished", job=run.job, run=run.id, failed=error is not None)


def context(settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> jobs.JobContext:
    """What a job gets to work with, on the real sources."""
    return jobs.JobContext(
        settings=settings,
        sessions=sessions,
        secrets=SecretStore(settings.data_dir),
        claude=lambda key: ClaudeClient.from_key(key, settings.anthropic_base_url),
    )


async def run_once(settings: Settings, job: str) -> Run:
    """Run one job right now, outside the queue, and return its finished run
    (`python -m plutos collect ...`)."""
    engine = create_engine(settings.database_url)
    sessions = create_sessionmaker(engine)
    try:
        async with sessions() as session:
            run = await runs.start(session, job, jobs.JOB_INFO[job].source)
        await execute(context(settings, sessions), run)
        async with sessions() as session:
            return await session.get_one(Run, run.id)
    finally:
        await engine.dispose()


async def enqueue_scheduled(sessions: async_sessionmaker[AsyncSession], job: str) -> None:
    async with sessions() as session:
        if await runs.has_open(session, job):
            return
        await runs.enqueue(session, job, jobs.JOB_INFO[job].source)


def build_scheduler(
    settings: Settings, sessions: async_sessionmaker[AsyncSession], secrets: SecretStore
) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=ZoneInfo(settings.timezone))
    scheduler.add_job(
        enqueue_scheduled,
        CronTrigger(hour=settings.backup_time.hour, minute=settings.backup_time.minute),
        args=[sessions, jobs.BACKUP],
        id=jobs.BACKUP,
        misfire_grace_time=3600,
    )
    # the collectors: looked at every minute, started when due (`plutos.schedule`)
    scheduler.add_job(
        schedule.tick,
        CronTrigger(minute="*"),
        args=[settings, sessions, secrets],
        id="collectors",
        misfire_grace_time=30,
        coalesce=True,
    )
    return scheduler


async def alive_loop(stop: asyncio.Event, file: Path = ALIVE_FILE) -> None:
    while not stop.is_set():
        file.touch()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=ALIVE_SECONDS)


def is_alive(file: Path = ALIVE_FILE, now: float | None = None) -> bool:
    try:
        age = (now or time.time()) - file.stat().st_mtime
    except FileNotFoundError:
        return False
    return age <= ALIVE_MAX_AGE


async def run_queue(ctx: jobs.JobContext, stop: asyncio.Event) -> None:
    """Execute queued runs until `stop` is set; waits `POLL_SECONDS` when the queue is empty."""
    while not stop.is_set():
        try:
            run = await runs.claim_next(ctx.sessions)
        except Exception:
            log.exception("could not read the queue, retrying")
            run = None
        if run is not None:
            await execute(ctx, run)
            continue
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)


async def worker(settings: Settings, stop: asyncio.Event | None = None) -> None:
    """Long-running loop until stopped (SIGTERM/SIGINT, or `stop` from tests)."""
    if stop is None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError):  # not available on Windows
                loop.add_signal_handler(sig, stop.set)

    engine = create_engine(settings.database_url)
    sessions = create_sessionmaker(engine)
    ctx = context(settings, sessions)
    interrupted = await runs.fail_interrupted(sessions)
    if interrupted:
        log.warning("runs interrupted by the last stop marked as failed", count=interrupted)

    scheduler = build_scheduler(settings, sessions, ctx.secrets)
    scheduler.start()
    alive = asyncio.create_task(alive_loop(stop))
    log.info("worker started", demo=settings.demo)
    try:
        await run_queue(ctx, stop)
    finally:
        stop.set()
        scheduler.shutdown(wait=False)
        await alive
        await engine.dispose()
    log.info("worker stopped")
