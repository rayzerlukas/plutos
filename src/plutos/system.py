"""What the System page shows, computed from runs only.

`build` is a pure function over `Run` rows, so the database and demo mode share it:
the database passes the rows of the last 14 days, demo mode its sample rows.
"""

import datetime as dt
from collections.abc import Mapping
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos import jobs, settings_store
from plutos.claude import budget
from plutos.db.models import FINISHED, Run, RunStatus
from plutos.sources import SOURCES, Source

HISTORY_DAYS = 14
RUNS_SHOWN = 60

DayStatus = Literal["none", "ok", "warning", "failed"]
_RANK: dict[str, int] = {"none": 0, "ok": 1, "warning": 2, "failed": 3}


class RunOut(BaseModel):
    id: int
    job: str
    label: str
    """Name of the job as shown, with the run's detail (e.g. the company) if it has one."""
    source: str | None
    status: RunStatus
    at: dt.datetime
    """When it started; for a queued run, when it was queued."""
    duration_ms: int | None
    result: str | None
    """What the run delivered, or the error if it failed."""
    model: str | None
    cost_usd: float | None
    repeats: int
    """How many directly preceding runs of the same job with the same outcome this row
    stands for besides itself (a price refresh every 15 minutes is one row, not 50)."""


class SourceDay(BaseModel):
    date: dt.date
    status: DayStatus


class SourceOut(BaseModel):
    id: str
    name: str
    use: str
    status: DayStatus
    """The worst outcome among the latest finished run of each of the source's jobs;
    `none` if the source never ran."""
    status_text: str
    last_answer_at: dt.datetime | None
    """End of the latest run that got an answer."""
    took_ms: int | None
    """Duration of the latest finished run."""
    used_today: str
    days: list[SourceDay]
    """The last 14 days, oldest first; each day shows its worst run."""


class CostPart(BaseModel):
    job: str
    label: str
    usd: float


class CostDay(BaseModel):
    day: dt.date
    usd: float
    parts: list[CostPart]
    """What each job cost on the day, the dearest first."""


class SystemOut(BaseModel):
    as_of: dt.datetime
    sources: list[SourceOut]
    runs: list[RunOut]
    claude_cost_month_usd: float
    """Claude cost since the first of the current month, at list prices."""
    claude_budget_usd: float
    """The owner's monthly budget, set as the limit in the Claude Console."""
    claude_cap_usd: float
    """The cap from Settings: once the month has cost this much, the jobs stop."""
    claude_cost_days: list[CostDay]
    """The last 14 days, oldest first."""
    claude_test_available: bool
    """The connection test can be started: a key is set and this is not demo mode."""
    claude_test_running: bool


def _ms(delta: dt.timedelta | None) -> int | None:
    return None if delta is None else round(delta.total_seconds() * 1000)


def _label(run: Run, job_info: Mapping[str, jobs.JobInfo]) -> str:
    info = job_info.get(run.job)
    label = info.label if info else run.job
    return f"{label}, {run.detail}" if run.detail else label


def _at(run: Run) -> dt.datetime:
    return run.started_at or run.queued_at


def _day_status(status: RunStatus) -> DayStatus:
    if status is RunStatus.OK:
        return "ok"
    if status is RunStatus.WARNING:
        return "warning"
    if status is RunStatus.FAILED:
        return "failed"
    return "none"


def run_out(run: Run, job_info: Mapping[str, jobs.JobInfo] = jobs.JOB_INFO) -> RunOut:
    return RunOut(
        id=run.id,
        job=run.job,
        label=_label(run, job_info),
        source=run.source,
        status=run.status,
        at=_at(run),
        duration_ms=_ms(run.duration),
        result=run.error if run.status is RunStatus.FAILED else run.result,
        model=run.model,
        cost_usd=None if run.cost_usd is None else float(run.cost_usd),
        repeats=0,
    )


def collapse(
    runs: list[Run],
    tz: ZoneInfo,
    job_info: Mapping[str, jobs.JobInfo] = jobs.JOB_INFO,
    limit: int = RUNS_SHOWN,
) -> list[RunOut]:
    """Newest first. Fine runs of one job on one day that cost nothing become one row
    (the newest of them) that counts the others, as long as no run of that job with
    another outcome lies between them."""
    out: list[RunOut] = []
    open_rows: dict[tuple[str, str | None], tuple[RunOut, dt.date] | None] = {}
    for run in sorted(runs, key=lambda r: (_at(r), r.id), reverse=True):
        key = (run.job, run.detail)
        day = _at(run).astimezone(tz).date()
        foldable = run.status is RunStatus.OK and not run.cost_usd
        row = open_rows.get(key)
        if foldable and row is not None and row[1] == day:
            row[0].repeats += 1
            continue
        if len(out) == limit:
            break
        shown = run_out(run, job_info)
        out.append(shown)
        open_rows[key] = (shown, day) if foldable else None
    return out


def _used_today(source: Source, today: list[Run]) -> str:
    if not today:
        return "Nothing"
    parts = [f"{len(today):,} run" + ("" if len(today) == 1 else "s")]
    requests = sum(int(r.usage.get("requests", 0)) for r in today if r.usage)
    if source.id == "claude":
        cost = sum((r.cost_usd or Decimal(0) for r in today), Decimal(0))
        parts.append("<$0.01" if 0 < cost < Decimal("0.01") else f"${cost:.2f}")
    elif requests:
        parts.append(f"{requests:,} call" + ("" if requests == 1 else "s"))
    return " · ".join(parts)


def source_out(
    source: Source,
    runs: list[Run],
    today: dt.date,
    tz: ZoneInfo,
    job_info: Mapping[str, jobs.JobInfo] = jobs.JOB_INFO,
) -> SourceOut:
    finished = sorted(
        (r for r in runs if r.status in FINISHED), key=lambda r: (_at(r), r.id), reverse=True
    )
    latest = finished[0] if finished else None
    answered = next((r for r in finished if r.status is not RunStatus.FAILED), None)
    # a source can have several jobs (one per statistics office): each one's latest run
    # counts, so that a job that fails is not hidden by another that ran fine after it
    latest_of: dict[str, Run] = {}
    for run in finished:
        latest_of.setdefault(run.job, run)
    shown = max(
        latest_of.values(),
        key=lambda r: (_RANK[_day_status(r.status)], _at(r), r.id),
        default=None,
    )

    worst: dict[dt.date, DayStatus] = {}
    for run in finished:
        day = _at(run).astimezone(tz).date()
        status = _day_status(run.status)
        if _RANK[status] > _RANK[worst.get(day, "none")]:
            worst[day] = status
    days = [
        SourceDay(date=day, status=worst.get(day, "none"))
        for day in (today - dt.timedelta(days=back) for back in range(HISTORY_DAYS - 1, -1, -1))
    ]

    if shown is None:
        status, text = "none", "No run yet"
    elif shown.status is RunStatus.OK:
        status, text = "ok", "Fine"
    elif shown.status is RunStatus.WARNING:
        status, text = "warning", shown.result or "Warning"
    else:
        status, text = "failed", shown.error or "Failed"
    if shown is not None and status != "ok" and len(latest_of) > 1:
        text = f"{_label(shown, job_info)}: {text}"

    return SourceOut(
        id=source.id,
        name=source.name,
        use=source.use,
        status=status,
        status_text=text,
        last_answer_at=answered.finished_at if answered else None,
        took_ms=_ms(latest.duration) if latest else None,
        used_today=_used_today(
            source, [r for r in finished if _at(r).astimezone(tz).date() == today]
        ),
        days=days,
    )


def cost_days(
    runs: list[Run], today: dt.date, tz: ZoneInfo, job_info: Mapping[str, jobs.JobInfo]
) -> list[CostDay]:
    """Claude cost per day and job over the last 14 days."""
    spent: dict[dt.date, dict[str, Decimal]] = {}
    for run in runs:
        if run.cost_usd:
            by_job = spent.setdefault(_at(run).astimezone(tz).date(), {})
            by_job[run.job] = by_job.get(run.job, Decimal(0)) + run.cost_usd
    out: list[CostDay] = []
    for back in range(HISTORY_DAYS - 1, -1, -1):
        day = today - dt.timedelta(days=back)
        by_job = spent.get(day, {})
        out.append(
            CostDay(
                day=day,
                usd=float(sum(by_job.values(), Decimal(0))),
                parts=[
                    CostPart(
                        job=job,
                        label=job_info[job].label if job in job_info else job,
                        usd=float(usd),
                    )
                    for job, usd in sorted(by_job.items(), key=lambda item: (-item[1], item[0]))
                ],
            )
        )
    return out


def build(
    runs: list[Run],
    now: dt.datetime,
    tz: ZoneInfo,
    claude_test_available: bool,
    job_info: Mapping[str, jobs.JobInfo] = jobs.JOB_INFO,
    cap_usd: float = settings_store.AppSettings().claude_cap_usd,
) -> SystemOut:
    today = now.astimezone(tz).date()
    month_start = dt.datetime(today.year, today.month, 1, tzinfo=tz)
    cost_month = sum((r.cost_usd for r in runs if r.cost_usd and _at(r) >= month_start), Decimal(0))
    open_states = (RunStatus.QUEUED, RunStatus.RUNNING)
    return SystemOut(
        as_of=now,
        sources=[
            source_out(source, [r for r in runs if r.source == source.id], today, tz, job_info)
            for source in SOURCES
        ],
        runs=collapse(runs, tz, job_info),
        claude_cost_month_usd=float(cost_month),
        claude_budget_usd=float(budget.MONTHLY_BUDGET_USD),
        claude_cap_usd=cap_usd,
        claude_cost_days=cost_days(runs, today, tz, job_info),
        claude_test_available=claude_test_available,
        claude_test_running=any(
            r.job == jobs.CLAUDE_CONNECTION_TEST and r.status in open_states for r in runs
        ),
    )


async def load_runs(session: AsyncSession, now: dt.datetime, tz: ZoneInfo) -> list[Run]:
    """The runs the System page needs: the last 14 days, and the whole current month
    for the month's cost (whichever reaches further back)."""
    today = now.astimezone(tz).date()
    history_start = dt.datetime.combine(
        today - dt.timedelta(days=HISTORY_DAYS - 1), dt.time(), tzinfo=tz
    )
    month_start = dt.datetime(today.year, today.month, 1, tzinfo=tz)
    since = min(history_start, month_start)
    rows = await session.scalars(select(Run).where(Run.queued_at >= since).order_by(Run.id))
    return list(rows.all())
