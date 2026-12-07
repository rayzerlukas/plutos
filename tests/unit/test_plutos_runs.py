import datetime as dt
from decimal import Decimal

from sqlalchemy import select

from plutos import runs
from plutos.db.models import Run, RunStatus


async def test_a_run_goes_from_queued_to_running_to_ok(sessions, session):
    queued = await runs.enqueue(session, "backup")
    assert queued.status is RunStatus.QUEUED
    assert await runs.has_open(session, "backup")

    started = dt.datetime(2026, 12, 7, 3, 0, tzinfo=dt.UTC)
    claimed = await runs.claim_next(sessions, now=started)
    assert claimed is not None
    assert (claimed.id, claimed.status, claimed.started_at) == (
        queued.id,
        RunStatus.RUNNING,
        started,
    )
    assert await runs.claim_next(sessions) is None  # nothing else is queued

    handle = runs.RunHandle(claimed.id, claimed.job, result="done")
    handle.count(requests=2)
    handle.count(requests=1, input_tokens=0)
    await runs.finish(sessions, handle, now=started + dt.timedelta(seconds=4))

    async with sessions() as fresh:
        row = await fresh.get(Run, queued.id)
    assert row is not None
    assert (row.status, row.result, row.error) == (RunStatus.OK, "done", None)
    assert row.usage == {"requests": 3}
    assert row.duration == dt.timedelta(seconds=4)
    assert not await runs.has_open(session, "backup")


async def test_runs_are_claimed_oldest_first(sessions, session):
    first = await runs.enqueue(session, "backup")
    second = await runs.enqueue(session, "claude_connection_test", "claude")
    claimed = [await runs.claim_next(sessions), await runs.claim_next(sessions)]
    assert [r.id for r in claimed if r] == [first.id, second.id]


async def test_a_failed_run_keeps_what_it_already_used(sessions, session):
    run = await runs.enqueue(session, "claude_connection_test", "claude")
    await runs.claim_next(sessions)
    handle = runs.RunHandle(run.id, run.job, model="claude-haiku-5-5")
    handle.count(input_tokens=100)
    handle.add_cost(Decimal("0.00001"))
    handle.add_cost(Decimal("0.00002"))
    await runs.finish(sessions, handle, error="RuntimeError: broke afterwards")

    async with sessions() as fresh:
        row = await fresh.get(Run, run.id)
    assert row is not None
    assert (row.status, row.error) == (RunStatus.FAILED, "RuntimeError: broke afterwards")
    assert (row.model, row.usage, row.cost_usd) == (
        "claude-haiku-5-5",
        {"input_tokens": 100},
        Decimal("0.000030"),
    )


async def test_a_warning_is_its_own_status(sessions, session):
    run = await runs.enqueue(session, "backup")
    await runs.claim_next(sessions)
    await runs.finish(sessions, runs.RunHandle(run.id, run.job, result="slow", warning=True))
    async with sessions() as fresh:
        assert await fresh.scalar(select(Run.status)) is RunStatus.WARNING


async def test_runs_left_running_by_a_stopped_worker_are_marked_failed(sessions, session):
    await runs.enqueue(session, "backup")
    await runs.claim_next(sessions)
    waiting = await runs.enqueue(session, "backup")

    assert await runs.fail_interrupted(sessions) == 1
    async with sessions() as fresh:
        rows = (await fresh.scalars(select(Run).order_by(Run.id))).all()
    assert [r.status for r in rows] == [RunStatus.FAILED, RunStatus.QUEUED]
    assert "worker stopped" in (rows[0].error or "")
    assert rows[1].id == waiting.id


def test_describe_error_is_short():
    assert runs.describe_error(ValueError("no")) == "ValueError: no"
    assert runs.describe_error(ValueError()) == "ValueError"
    assert len(runs.describe_error(ValueError("x" * 2000))) == runs.ERROR_MAX_LENGTH
