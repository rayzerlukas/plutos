import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

from plutos import runs as run_queue
from plutos import system
from plutos.db.models import Run, RunStatus
from plutos.sources import SOURCES

TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 12, 6, 22, 6, tzinfo=TZ)


def make_run(
    id_: int,
    job: str,
    source: str | None,
    at: dt.datetime,
    status: RunStatus = RunStatus.OK,
    *,
    seconds: float = 3,
    result: str | None = "done",
    cost: str | None = None,
    requests: int = 0,
    detail: str | None = None,
) -> Run:
    done = status in (RunStatus.OK, RunStatus.WARNING, RunStatus.FAILED)
    failed = status is RunStatus.FAILED
    return Run(
        id=id_,
        job=job,
        source=source,
        detail=detail,
        status=status,
        queued_at=at,
        started_at=None if status is RunStatus.QUEUED else at,
        finished_at=at + dt.timedelta(seconds=seconds) if done else None,
        result=None if failed else result,
        error=result if failed else None,
        usage={"requests": requests} if requests else {},
        cost_usd=Decimal(cost) if cost else None,
    )


def at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def test_every_source_of_the_plan_is_listed_even_without_runs():
    out = system.build([], NOW, TZ, claude_test_available=False)
    assert [s.name for s in out.sources] == [
        "IBKR Flex query",
        "EODHD",
        "SEC EDGAR",
        "Bitcoin node",
        "Official statistics",
        "Claude API",
    ]
    assert len(SOURCES) == 6
    for source in out.sources:
        assert (source.status, source.status_text, source.used_today) == (
            "none",
            "No run yet",
            "Nothing",
        )
        assert source.last_answer_at is None
        assert [d.status for d in source.days] == ["none"] * 14
        assert source.days[-1].date == dt.date(2026, 12, 6)
        assert source.days[0].date == dt.date(2026, 11, 23)
    assert out.runs == []
    assert out.claude_cost_month_usd == 0


def test_a_source_shows_its_latest_run_and_its_worst_run_per_day():
    rows = [
        make_run(1, "price_refresh", "eodhd", at(4, 10), RunStatus.FAILED, result="No answer"),
        make_run(2, "price_refresh", "eodhd", at(4, 11)),
        make_run(
            3, "price_refresh", "eodhd", at(6, 12), RunStatus.WARNING, result="Slow, 2 retries"
        ),
        make_run(4, "price_refresh", "eodhd", at(6, 22), seconds=3, requests=19),
        make_run(5, "price_refresh", "eodhd", at(6, 22, 5), RunStatus.RUNNING),
    ]
    eodhd = next(
        s for s in system.build(rows, NOW, TZ, claude_test_available=False).sources
        if s.id == "eodhd"
    )  # fmt: skip
    assert (eodhd.status, eodhd.status_text) == ("ok", "Fine")  # the running one does not count
    assert eodhd.last_answer_at == at(6, 22) + dt.timedelta(seconds=3)
    assert eodhd.took_ms == 3000
    assert eodhd.used_today == "2 runs · 19 calls"
    by_day = {d.date.day: d.status for d in eodhd.days}
    assert (by_day[4], by_day[5], by_day[6]) == ("failed", "none", "warning")


def test_a_failed_latest_run_shows_its_error_and_the_last_answer_before_it():
    rows = [
        make_run(1, "ibkr_flex_report", "ibkr_flex", at(5, 5, 30)),
        make_run(
            2,
            "ibkr_flex_report",
            "ibkr_flex",
            at(6, 5, 30),
            RunStatus.FAILED,
            result="Token expired",
        ),
    ]
    ibkr = system.build(rows, NOW, TZ, claude_test_available=False).sources[0]
    assert (ibkr.status, ibkr.status_text) == ("failed", "Token expired")
    assert ibkr.last_answer_at == at(5, 5, 30) + dt.timedelta(seconds=3)


def test_a_job_that_failed_is_not_hidden_by_another_job_of_the_source_that_ran_fine():
    """The statistics offices are five jobs of one source."""
    rows = [
        make_run(1, "statistics_ecb", "statistics", at(5, 16, 30)),
        make_run(2, "statistics_eurostat", "statistics", at(5, 16, 31)),
        make_run(
            3,
            "statistics_ecb",
            "statistics",
            at(6, 16, 30),
            RunStatus.FAILED,
            result="The ECB answered with HTTP status 503.",
        ),
        make_run(4, "statistics_eurostat", "statistics", at(6, 16, 31)),
    ]

    def statistics(runs):
        built = system.build(runs, NOW, TZ, claude_test_available=False)
        return next(s for s in built.sources if s.id == "statistics")

    source = statistics(rows)
    assert source.status == "failed"
    assert source.status_text == "Euro rate (ECB): The ECB answered with HTTP status 503."
    assert source.last_answer_at == at(6, 16, 31) + dt.timedelta(seconds=3)
    assert {d.date.day: d.status for d in source.days}[6] == "failed"
    # once the office answers again, the source is fine
    source = statistics([*rows, make_run(5, "statistics_ecb", "statistics", at(6, 18))])
    assert (source.status, source.status_text) == ("ok", "Fine")


def test_claude_shows_runs_and_cost_and_the_month_total():
    rows = [
        make_run(1, "claude_connection_test", "claude", at(1, 0, 0), cost="0.50"),
        make_run(2, "claude_connection_test", "claude", at(6, 9), cost="0.02"),
        make_run(3, "claude_connection_test", "claude", at(6, 10), cost="0.03"),
        make_run(
            4,
            "claude_connection_test",
            "claude",
            dt.datetime(2026, 11, 30, 23, 59, tzinfo=TZ),
            cost="9",
        ),
    ]
    out = system.build(rows, NOW, TZ, claude_test_available=True)
    claude = out.sources[-1]
    assert claude.used_today == "2 runs · $0.05"
    assert out.claude_cost_month_usd == 0.55  # November's run is not part of December
    assert out.claude_test_available and not out.claude_test_running


def test_claudes_cost_is_listed_per_day_and_job_for_the_last_14_days():
    rows = [
        make_run(1, "news_link", "claude", at(5, 7), cost="0.20"),
        make_run(2, "news_link", "claude", at(5, 19), cost="0.10"),
        make_run(3, "report_reads", "claude", at(5, 6), cost="0.84"),
        make_run(4, "dates_lookup", "claude", at(6, 6, 20), cost="0.25"),
        make_run(5, "news_collect", "eodhd", at(6, 7)),  # costs nothing: not listed
        make_run(6, "news_link", "claude", at(6, 0, 30), cost="0.05"),  # half past midnight
        make_run(7, "an_old_job", "claude", dt.datetime(2026, 11, 22, 12, tzinfo=TZ), cost="3"),
    ]
    out = system.build(rows, NOW, TZ, claude_test_available=True, cap_usd=120)
    days = out.claude_cost_days
    assert [d.day for d in days] == [dt.date(2026, 11, 23) + dt.timedelta(n) for n in range(14)]
    assert [d.usd for d in days[:-2]] == [0] * 12  # 22 November is a day too old
    friday, today = days[-2], days[-1]
    assert friday.usd == 1.14
    assert [(p.job, p.label, p.usd) for p in friday.parts] == [
        ("report_reads", "Report reads", 0.84),
        ("news_link", "News linking", 0.3),
    ]
    assert [(p.label, p.usd) for p in today.parts] == [
        ("Dates lookup", 0.25),
        ("News linking", 0.05),
    ]
    assert (out.claude_budget_usd, out.claude_cap_usd) == (200.0, 120.0)
    assert out.claude_cost_month_usd == 1.44


def test_a_cost_below_a_cent_is_not_shown_as_nothing():
    rows = [make_run(1, "claude_connection_test", "claude", at(6, 9), cost="0.000004")]
    claude = system.build(rows, NOW, TZ, claude_test_available=True).sources[-1]
    assert claude.used_today == "1 run · <$0.01"


def test_runs_are_listed_newest_first_with_label_and_outcome():
    rows = [
        make_run(1, "backup", None, at(6, 3), result="plutos-2026-12-06.dump · 3.1 MB"),
        make_run(
            2,
            "claude_connection_test",
            "claude",
            at(6, 9),
            RunStatus.FAILED,
            result="AuthenticationError: invalid x-api-key",
            seconds=0.4,
        ),
        make_run(3, "claude_connection_test", "claude", at(6, 10), RunStatus.QUEUED),
    ]
    out = system.build(rows, NOW, TZ, claude_test_available=True)
    assert [(r.label, r.status.value, r.result) for r in out.runs] == [
        ("Claude connection test", "queued", "done"),
        ("Claude connection test", "failed", "AuthenticationError: invalid x-api-key"),
        ("Database backup", "ok", "plutos-2026-12-06.dump · 3.1 MB"),
    ]
    assert out.runs[1].duration_ms == 400
    assert out.runs[0].duration_ms is None
    assert out.claude_test_running


def test_fine_runs_of_one_job_on_one_day_fold_into_one_row():
    rows = [
        make_run(1, "price_refresh", "eodhd", at(5, 21, 45)),
        make_run(2, "price_refresh", "eodhd", at(6, 21, 30)),
        make_run(3, "wallet_check", "bitcoin_node", at(6, 21, 30)),
        make_run(4, "price_refresh", "eodhd", at(6, 21, 45)),
        make_run(5, "wallet_check", "bitcoin_node", at(6, 21, 45)),
        make_run(6, "price_refresh", "eodhd", at(6, 22)),
    ]
    out = system.collapse(rows, TZ)
    assert [(r.job, r.at, r.repeats) for r in out] == [
        ("price_refresh", at(6, 22), 2),
        ("wallet_check", at(6, 21, 45), 1),
        ("price_refresh", at(5, 21, 45), 0),  # another day is its own row
    ]


def test_a_different_outcome_or_a_cost_is_never_folded_away():
    rows = [
        make_run(1, "price_refresh", "eodhd", at(6, 21)),
        make_run(2, "price_refresh", "eodhd", at(6, 21, 15), RunStatus.FAILED, result="No answer"),
        make_run(3, "price_refresh", "eodhd", at(6, 21, 30)),
        make_run(4, "link_news", "claude", at(6, 21, 31), cost="0.07"),
        make_run(5, "link_news", "claude", at(6, 21, 32), cost="0.07"),
        make_run(6, "read_report", "claude", at(6, 21, 40), detail="CrowdStrike"),
        make_run(7, "read_report", "claude", at(6, 21, 50), detail="Palantir"),
    ]
    out = system.collapse(rows, TZ, job_info={})
    assert [(r.id, r.repeats) for r in out] == [
        (7, 0),
        (6, 0),
        (5, 0),
        (4, 0),
        (3, 0),
        (2, 0),
        (1, 0),
    ]
    assert [r.label for r in out[:2]] == ["read_report, Palantir", "read_report, CrowdStrike"]
    assert len(system.collapse(rows, TZ, limit=3)) == 3


async def test_the_database_loads_the_last_14_days_and_the_whole_month(sessions, session):
    old = await run_queue.enqueue(session, "backup")
    recent = await run_queue.enqueue(session, "backup")
    old.queued_at = dt.datetime(2026, 11, 22, 23, 0, tzinfo=TZ)  # one day too old
    recent.queued_at = dt.datetime(2026, 11, 23, 0, 30, tzinfo=TZ)
    await session.commit()

    rows = await system.load_runs(session, NOW, TZ)
    assert [r.id for r in rows] == [recent.id]
    late_in_month = dt.datetime(2026, 11, 29, 12, 0, tzinfo=TZ)
    rows = await system.load_runs(session, late_in_month, TZ)  # reaches back to 1 Nov
    assert [r.id for r in rows] == [old.id, recent.id]
