import asyncio
import datetime as dt
import os
from typing import cast

from anthropic import AsyncAnthropic
from sqlalchemy import select

from plutos import jobs, runs, worker
from plutos.claude.client import ClaudeClient
from plutos.config import Settings
from plutos.db.models import Run, RunStatus
from plutos.secrets import SecretStore


async def test_the_queue_loop_runs_what_is_queued_and_stops(sessions, tmp_path, fake_anthropic):
    fake = fake_anthropic()
    ctx = jobs.JobContext(
        settings=Settings(data_dir=tmp_path),
        sessions=sessions,
        secrets=SecretStore(tmp_path),
        claude=lambda key: ClaudeClient(cast(AsyncAnthropic, fake)),
    )
    ctx.secrets.set("anthropic_api_key", "sk-test-made-up-key-0000")
    async with sessions() as session:
        await runs.enqueue(session, jobs.CLAUDE_CONNECTION_TEST, "claude")
        await runs.enqueue(session, "no_such_job")

    stop = asyncio.Event()
    loop = asyncio.create_task(worker.run_queue(ctx, stop))
    for _ in range(200):
        async with sessions() as session:
            rows = (await session.scalars(select(Run).order_by(Run.id))).all()
        if all(r.finished_at for r in rows):
            break
        await asyncio.sleep(0.02)
    stop.set()
    await asyncio.wait_for(loop, timeout=5)

    assert [r.status for r in rows] == [RunStatus.OK, RunStatus.FAILED]
    assert len(fake.messages.calls) == 1


async def test_the_scheduler_queues_the_daily_backup_once(sessions, tmp_path):
    settings = Settings(backup_time=dt.time(3, 30), timezone="Europe/Berlin")
    scheduler = worker.build_scheduler(settings, sessions, SecretStore(tmp_path))
    job, collectors = scheduler.get_jobs()
    assert job.id == jobs.BACKUP
    assert str(job.trigger) == "cron[hour='3', minute='30']"
    assert (collectors.id, str(collectors.trigger)) == ("collectors", "cron[minute='*']")
    assert str(scheduler.timezone) == "Europe/Berlin"

    await worker.enqueue_scheduled(sessions, jobs.BACKUP)
    await worker.enqueue_scheduled(sessions, jobs.BACKUP)  # the first is still waiting
    async with sessions() as session:
        rows = (await session.scalars(select(Run))).all()
    assert [(r.job, r.status) for r in rows] == [(jobs.BACKUP, RunStatus.QUEUED)]


async def test_the_alive_file_tells_whether_the_worker_hangs(tmp_path):
    file = tmp_path / "alive"
    assert not worker.is_alive(file)
    stop = asyncio.Event()
    beating = asyncio.create_task(worker.alive_loop(stop, file))
    await asyncio.sleep(0.05)
    stop.set()
    await beating
    assert worker.is_alive(file)
    old = file.stat().st_mtime - worker.ALIVE_MAX_AGE - 1
    os.utime(file, (old, old))
    assert not worker.is_alive(file)
