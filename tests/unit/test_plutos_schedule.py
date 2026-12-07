"""When the collectors are started, and that they only run with their keys set."""

import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from plutos import jobs, runs, schedule, settings_store, worker
from plutos.config import Settings
from plutos.db.models import Run, RunStatus
from plutos.secrets import SecretStore

TZ = ZoneInfo("Europe/Berlin")
SAMPLES = Path(__file__).parent / "samples"


def at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    """A moment in December 2026; the 7th is a Monday."""
    return dt.datetime(2026, 12, day, hour, minute, 30, tzinfo=TZ)


def clock(moment: dt.datetime) -> tuple[int, int, int]:
    return moment.day, moment.hour, moment.minute


def test_the_flex_report_is_due_at_half_past_five_every_day():
    assert clock(schedule.last_daily(at(7, 5, 30), dt.time(5, 30))) == (7, 5, 30)
    assert clock(schedule.last_daily(at(7, 5, 29), dt.time(5, 30))) == (6, 5, 30)
    assert clock(schedule.last_daily(at(6, 23), dt.time(5, 30))) == (6, 5, 30)  # a Sunday too


@pytest.mark.parametrize(
    ("refresh", "now", "slot"),
    [
        ("15min", at(7, 14, 22), (7, 14, 15)),
        ("15min", at(7, 14, 15), (7, 14, 15)),
        ("15min", at(7, 8, 0), (7, 8, 0)),
        ("15min", at(7, 7, 59), (6, 22, 15)),  # before the first slot: yesterday's last
        ("15min", at(7, 23, 40), (7, 22, 15)),
        ("15min", at(5, 12), (5, 12, 0)),  # Saturday: Bitcoin trades every day
        ("15min", at(6, 7, 30), (5, 22, 15)),  # Sunday before the first slot
        ("60min", at(7, 14, 22), (7, 14, 0)),
        ("60min", at(7, 22, 59), (7, 22, 0)),
        ("daily", at(7, 22, 29), (6, 22, 30)),
        ("daily", at(7, 22, 30), (7, 22, 30)),
        ("daily", at(6, 9), (5, 22, 30)),  # Sunday morning: Saturday's
    ],
)
def test_prices_are_due_by_the_refresh_setting_on_every_day_of_the_week(refresh, now, slot):
    assert clock(schedule.last_price_slot(now, refresh)) == slot


def with_keys(tmp_path, *names: str) -> SecretStore:
    secrets = SecretStore(tmp_path)
    for name in names:
        secrets.set(name, f"made-up-value-for-{name}")
    return secrets


ALL_KEYS = ("ibkr_flex_token", "ibkr_flex_query_id", "eodhd_api_key")


async def queued(sessions) -> list[str]:
    """What waits, the statistics offices left out (they have their own tests below)."""
    async with sessions() as session:
        rows = (await session.scalars(select(Run).order_by(Run.id))).all()
    return [r.job for r in rows if r.status is RunStatus.QUEUED and r.job not in jobs.STATISTICS]


async def keyed(settings, sessions, secrets, moment) -> list[str]:
    """One look of the scheduler: the collectors it started that need a key."""
    started = await schedule.tick(settings, sessions, secrets, moment)
    return [job for job in started if job not in jobs.STATISTICS]


async def test_without_keys_nothing_is_started(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    assert await keyed(settings, sessions, SecretStore(tmp_path), at(7, 14)) == []
    # half a key pair is not enough for the broker's report
    secrets = with_keys(tmp_path, "ibkr_flex_token")
    assert await keyed(settings, sessions, secrets, at(7, 14)) == []
    assert await queued(sessions) == []


async def test_each_collector_starts_once_its_own_keys_are_set(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, "eodhd_api_key")
    assert await keyed(settings, sessions, secrets, at(7, 14)) == [jobs.PRICE_REFRESH]
    secrets = with_keys(tmp_path, *ALL_KEYS)
    # prices are already waiting; the report is new
    assert await keyed(settings, sessions, secrets, at(7, 14, 1)) == [jobs.IBKR_FLEX_REPORT]
    assert await queued(sessions) == [jobs.PRICE_REFRESH, jobs.IBKR_FLEX_REPORT]
    async with sessions() as session:
        sources = {r.job: r.source for r in (await session.scalars(select(Run))).all()}
    assert sources == {
        jobs.PRICE_REFRESH: "eodhd",
        jobs.IBKR_FLEX_REPORT: "ibkr_flex",
        **dict.fromkeys(jobs.STATISTICS, "statistics"),
    }


async def finish_all(sessions, moment: dt.datetime, *, failed: bool = False) -> None:
    """Let the worker have run everything that waits, as if it was queued at `moment`."""
    async with sessions() as session:
        for run in (await session.scalars(select(Run))).all():
            if run.status is RunStatus.QUEUED:
                run.status = RunStatus.FAILED if failed else RunStatus.OK
                run.queued_at = run.started_at = run.finished_at = moment
        await session.commit()


async def test_a_collector_runs_once_per_moment_it_is_due(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, *ALL_KEYS)

    async def tick(moment: dt.datetime) -> list[str]:
        started = await keyed(settings, sessions, secrets, moment)
        await finish_all(sessions, moment)
        return started

    assert await tick(at(7, 14, 0)) == [jobs.IBKR_FLEX_REPORT, jobs.PRICE_REFRESH]
    assert await tick(at(7, 14, 1)) == []
    assert await tick(at(7, 14, 14)) == []
    assert await tick(at(7, 14, 15)) == [jobs.PRICE_REFRESH]  # the next quarter of an hour
    assert await tick(at(7, 23, 0)) == [jobs.PRICE_REFRESH]  # 22:15, the last slot of the day
    assert await tick(at(7, 23, 30)) == []
    assert await tick(at(8, 5, 29)) == []
    assert await tick(at(8, 5, 30)) == [jobs.IBKR_FLEX_REPORT]  # the next morning
    assert await tick(at(8, 7, 59)) == []
    assert await tick(at(8, 8, 0)) == [jobs.PRICE_REFRESH]


async def test_the_refresh_setting_decides_how_often_prices_run(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, "eodhd_api_key")
    async with sessions() as session:
        await settings_store.save(session, settings_store.AppSettings(price_refresh="60min"))
    assert await keyed(settings, sessions, secrets, at(7, 14, 0)) == [jobs.PRICE_REFRESH]
    await finish_all(sessions, at(7, 14, 0))
    assert await keyed(settings, sessions, secrets, at(7, 14, 45)) == []
    assert await keyed(settings, sessions, secrets, at(7, 15, 0)) == [jobs.PRICE_REFRESH]
    await finish_all(sessions, at(7, 15, 0))

    async with sessions() as session:
        await settings_store.save(session, settings_store.AppSettings(price_refresh="daily"))
    assert await keyed(settings, sessions, secrets, at(7, 21, 0)) == []
    assert await keyed(settings, sessions, secrets, at(7, 22, 30)) == [jobs.PRICE_REFRESH]


async def test_a_failed_run_waits_for_the_next_moment(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, "ibkr_flex_token", "ibkr_flex_query_id")
    assert await keyed(settings, sessions, secrets, at(7, 6)) == [jobs.IBKR_FLEX_REPORT]
    await finish_all(sessions, at(7, 6), failed=True)
    assert await keyed(settings, sessions, secrets, at(7, 6, 1)) == []
    assert await keyed(settings, sessions, secrets, at(7, 23)) == []
    assert await keyed(settings, sessions, secrets, at(8, 5, 30)) == [jobs.IBKR_FLEX_REPORT]


async def test_the_statistics_offices_need_no_key_and_are_asked_once_a_day(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    secrets = SecretStore(tmp_path)
    offices = list(jobs.STATISTICS)
    assert len(offices) == 5

    async def tick(moment: dt.datetime) -> list[str]:
        started = await schedule.tick(settings, sessions, secrets, moment)
        await finish_all(sessions, moment)
        return started

    assert await tick(at(7, 14, 0)) == offices  # never asked before: at once
    assert await tick(at(7, 16, 29)) == []
    assert await tick(at(7, 16, 30)) == offices  # after the day's releases
    assert await tick(at(7, 23, 0)) == []
    assert await tick(at(8, 16, 30)) == offices
    assert clock(schedule.last_daily(at(12, 9), settings.statistics_time)) == (11, 16, 30)


async def test_the_filings_check_runs_once_a_day_after_the_brokers_report(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    assert await keyed(settings, sessions, SecretStore(tmp_path), at(7, 14)) == []  # no contact
    secrets = with_keys(tmp_path, "sec_contact")

    async def tick(moment: dt.datetime) -> list[str]:
        started = await keyed(settings, sessions, secrets, moment)
        await finish_all(sessions, moment)
        return started

    assert await tick(at(7, 14, 0)) == [jobs.FILINGS_CHECK]  # the address was just typed in
    assert await tick(at(7, 23, 0)) == []
    assert await tick(at(8, 5, 39)) == []
    assert await tick(at(8, 5, 40)) == [jobs.FILINGS_CHECK]
    assert settings.edgar_time > settings.flex_time
    async with sessions() as session:
        sources = {
            r.source
            for r in (await session.scalars(select(Run))).all()
            if r.job == jobs.FILINGS_CHECK
        }
    assert sources == {"sec_edgar"}


async def test_demo_mode_fetches_nothing(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path, demo=True)
    secrets = with_keys(tmp_path, *ALL_KEYS)
    assert await schedule.tick(settings, sessions, secrets, at(7, 14)) == []
    async with sessions() as session:
        assert (await session.scalars(select(Run))).all() == []


async def test_a_collector_run_by_hand_is_recorded_like_any_other(
    sessions, tmp_path, migrated_db, monkeypatch, fake_eodhd
):
    secrets = with_keys(tmp_path)
    secrets.set("eodhd_api_key", fake_eodhd.key)
    settings = Settings(data_dir=tmp_path, database_url=migrated_db)
    real = worker.context

    def context(settings, sessions):
        ctx = real(settings, sessions)
        ctx.http = fake_eodhd.client  # never the real source in a test
        return ctx

    monkeypatch.setattr(worker, "context", context)
    run = await worker.run_once(settings, jobs.PRICE_REFRESH)
    assert (run.status, run.source) == (RunStatus.OK, "eodhd")
    assert run.result == "1 symbol priced · market: 9 of 9 tiles, 11 of 11 sectors"
    # the yardstick, the rate and their quotes; 19 histories, Brent and two quote calls
    assert run.usage == {"requests": 3 + 19 + 1 + 2}
    assert run.started_at is not None and run.finished_at is not None

    # and without the key it fails in plain words, with nothing asked
    secrets.delete("eodhd_api_key")
    fake_eodhd.requests.clear()
    run = await worker.run_once(settings, jobs.IBKR_FLEX_REPORT)
    assert (run.status, run.error) == (
        RunStatus.FAILED,
        "The key for this source is not set in Settings.",
    )
    assert fake_eodhd.requests == []
    async with sessions() as session:
        assert not await runs.has_open(session, jobs.IBKR_FLEX_REPORT)
