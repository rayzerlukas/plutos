"""What holds for all three Claude jobs: the switch per job (off by default), demo mode,
the schedule and the monthly cap."""

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from plutos import jobs, runs, schedule, settings_store
from plutos.claude import budget
from plutos.config import Settings
from plutos.db.models import (
    ClaudeBatch,
    ComingDate,
    Filing,
    FilingKind,
    Instrument,
    Kind,
    NewsItem,
    Run,
    RunStatus,
    Watched,
)
from plutos.secrets import SecretStore

TZ = ZoneInfo("Europe/Berlin")
CLAUDE_JOBS = {
    jobs.DATES_LOOKUP: "dates_job",
    jobs.NEWS_LINK: "news_job",
    jobs.REPORT_READS: "reads_job",
}
ALL_KEYS = ("anthropic_api_key", "sec_contact", "eodhd_api_key")
NVIDIA = "US67066G1040"
WATCHED, GONE = "US0079031078", "US0000000099"


def at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    """A moment in December 2026; the 7th is a Monday."""
    return dt.datetime(2026, 12, day, hour, minute, 30, tzinfo=TZ)


# --- the switches ---


async def test_every_claude_job_has_a_switch_and_all_are_off_by_default(session):
    assert {job: info.switch for job, info in jobs.JOB_INFO.items() if info.source == "claude"} == {
        jobs.CLAUDE_CONNECTION_TEST: None,  # started by the owner's click only
        **CLAUDE_JOBS,
    }
    chosen = await settings_store.load(session)
    assert [getattr(chosen, switch) for switch in CLAUDE_JOBS.values()] == [False] * 3


class NoSecrets(SecretStore):
    """A store that holds every key and fails the test if a job reads one."""

    def get(self, name: str) -> str | None:
        pytest.fail(f"a job that is switched off read the key {name!r}")


@pytest.mark.parametrize("job", CLAUDE_JOBS)
async def test_a_job_that_is_off_never_calls_claude_whatever_keys_are_set(
    sessions, tmp_path, hold, fake_anthropic, claude_context, work, job
):
    await hold(NVIDIA, "Nvidia", "NVDA.US", cik="0001045810", website="sample-chips.example")
    fake = fake_anthropic()
    others = tuple(switch for switch in CLAUDE_JOBS.values() if switch != CLAUDE_JOBS[job])
    ctx = await claude_context(fake, on=others)  # every key set, the other two jobs on
    ctx.secrets = NoSecrets(tmp_path)
    ctx.claude = lambda key: pytest.fail("a job that is switched off built a Claude client")

    row = await work(ctx, job)

    assert (row.status, row.error) == (RunStatus.FAILED, "This job is switched off in Settings.")
    assert (row.model, row.cost_usd, row.usage) == (None, None, {})
    assert fake.messages.calls == [] and fake.messages.batches.created == {}


@pytest.mark.parametrize("job", CLAUDE_JOBS)
async def test_demo_mode_runs_no_claude_job_even_when_it_is_switched_on(
    fake_anthropic, claude_context, work, job
):
    fake = fake_anthropic()
    ctx = await claude_context(fake, on=tuple(CLAUDE_JOBS.values()), demo=True)
    ctx.claude = lambda key: pytest.fail("demo mode built a Claude client")
    row = await work(ctx, job)
    assert (row.status, row.error) == (RunStatus.FAILED, "Demo mode runs no Claude jobs.")
    assert fake.messages.calls == []


@pytest.mark.parametrize("job", CLAUDE_JOBS)
async def test_a_job_that_is_on_still_needs_the_key(sessions, tmp_path, work, job):
    async with sessions() as session:
        change = settings_store.SettingsChange(**{CLAUDE_JOBS[job]: True})
        await settings_store.save(session, change)
    ctx = jobs.JobContext(
        settings=Settings(data_dir=tmp_path),
        sessions=sessions,
        secrets=SecretStore(tmp_path),
        claude=lambda key: pytest.fail("no key, no client"),
    )
    row = await work(ctx, job)
    assert (row.status, row.error) == (RunStatus.FAILED, "No Claude API key is set.")


# --- the schedule ---


def with_keys(tmp_path, *names: str) -> SecretStore:
    secrets = SecretStore(tmp_path)
    for name in names:
        secrets.set(name, f"made-up-value-for-{name}")
    return secrets


SWITCHED = (jobs.NEWS_COLLECT, *CLAUDE_JOBS)


async def switched(settings, sessions, secrets, moment) -> list[str]:
    """One look of the scheduler: the jobs it started that have a switch."""
    started = await schedule.tick(settings, sessions, secrets, moment)
    async with sessions() as session:  # let the worker have run everything that waits
        for run in (await session.scalars(select(Run))).all():
            if run.status is RunStatus.QUEUED:
                run.status = RunStatus.OK
                run.queued_at = run.started_at = run.finished_at = moment
        await session.commit()
    return [job for job in started if job in SWITCHED]


async def test_with_every_key_set_and_the_switches_off_no_claude_job_is_ever_started(
    sessions, tmp_path
):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, *ALL_KEYS)
    for day in range(7, 15):  # a week and a day, every quarter of an hour
        for hour in range(24):
            for minute in (0, 15, 30, 45):
                assert await switched(settings, sessions, secrets, at(day, hour, minute)) == []
    async with sessions() as session:
        started = set((await session.scalars(select(Run.job))).all())
    assert started and not started & set(SWITCHED)


async def turn_on(sessions, *switches: str) -> None:
    async with sessions() as session:
        change = settings_store.SettingsChange(**dict.fromkeys(switches, True))
        await settings_store.save(session, change)


async def test_news_is_fetched_three_times_a_day_and_read_ten_minutes_later(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, *ALL_KEYS)
    await turn_on(sessions, "news_job")

    async def tick(moment: dt.datetime) -> list[str]:
        return await switched(settings, sessions, secrets, moment)

    assert await tick(at(7, 6, 0)) == [jobs.NEWS_COLLECT, jobs.NEWS_LINK]  # just switched on
    assert await tick(at(7, 6, 59)) == []
    assert await tick(at(7, 7, 0)) == [jobs.NEWS_COLLECT]
    assert await tick(at(7, 7, 9)) == []
    assert await tick(at(7, 7, 10)) == [jobs.NEWS_LINK]
    assert await tick(at(7, 12, 59)) == []
    assert await tick(at(7, 13, 0)) == [jobs.NEWS_COLLECT]
    assert await tick(at(7, 13, 10)) == [jobs.NEWS_LINK]
    assert await tick(at(7, 19, 10)) == [jobs.NEWS_COLLECT, jobs.NEWS_LINK]
    assert await tick(at(8, 6, 59)) == []
    # without the price source's key there is nothing to fetch, and without Claude's no reading
    assert jobs.JOB_INFO[jobs.NEWS_COLLECT].needs == ("eodhd_api_key",)
    assert jobs.JOB_INFO[jobs.NEWS_LINK].needs == ("anthropic_api_key",)


async def test_reads_run_once_a_day_and_every_hour_while_a_batch_is_out(sessions, tmp_path):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, "anthropic_api_key")
    await turn_on(sessions, "reads_job")

    async def tick(moment: dt.datetime) -> list[str]:
        return await switched(settings, sessions, secrets, moment)

    assert await tick(at(7, 14)) == []  # reading needs the documents: no SEC contact, no run
    secrets.set("sec_contact", "made-up-contact")
    assert await tick(at(7, 14)) == [jobs.REPORT_READS]
    assert await tick(at(7, 23)) == []
    assert await tick(at(8, 5, 59)) == []
    assert await tick(at(8, 6, 0)) == [jobs.REPORT_READS]  # after the filings check
    assert settings.reads_time > settings.edgar_time

    async with sessions() as session:
        session.add(
            ClaudeBatch(
                id="msgbatch_test_0001",
                job=jobs.REPORT_READS,
                model="claude-sonnet-5-5",
                submitted_at=at(8, 6, 1),
                requests={},
            )
        )
        await session.commit()
    assert await tick(at(8, 6, 59)) == []
    assert await tick(at(8, 7, 1)) == [jobs.REPORT_READS]
    assert await tick(at(8, 7, 30)) == []
    assert await tick(at(8, 8, 2)) == [jobs.REPORT_READS]
    async with sessions() as session:
        (await session.get_one(ClaudeBatch, "msgbatch_test_0001")).collected_at = at(8, 8, 3)
        await session.commit()
    assert await tick(at(8, 9, 30)) == []


async def test_dates_are_looked_up_on_mondays_and_after_a_company_has_reported(
    sessions, tmp_path, hold
):
    settings = Settings(data_dir=tmp_path)
    secrets = with_keys(tmp_path, "anthropic_api_key")
    await turn_on(sessions, "dates_job")
    await hold(NVIDIA, "Nvidia", "NVDA.US", Kind.COMPANY)

    async def tick(moment: dt.datetime) -> list[str]:
        return await switched(settings, sessions, secrets, moment)

    assert await tick(at(8, 14)) == [jobs.DATES_LOOKUP]  # a Tuesday: just switched on
    assert await tick(at(9, 6, 20)) == []
    assert await tick(at(13, 23)) == []
    assert await tick(at(14, 6, 19)) == []
    assert await tick(at(14, 6, 20)) == [jobs.DATES_LOOKUP]  # the next Monday

    # an announcement of something that is neither held nor watched (sold since, or
    # taken off the watchlist) opens no date
    async with sessions() as session:
        session.add(Instrument(isin=GONE, name="Sold Since", kind=Kind.COMPANY))
        await session.flush()
        session.add(
            Filing(
                accession="0000009999-26-012001",
                isin=GONE,
                kind=FilingKind.RESULTS,
                form="8-K",
                filed=dt.date(2026, 12, 15),
                accepted_at=at(15, 10, 5),
            )
        )
        await session.commit()
    assert await tick(at(15, 10, 6)) == []

    # the announcement of a watched company opens its date like one of a company held
    async with sessions() as session:
        session.add(Instrument(isin=WATCHED, name="AMD", kind=Kind.COMPANY))
        session.add(Watched(isin=WATCHED, symbol="AMD.US", exchange="US", currency="USD"))
        await session.flush()
        session.add(
            Filing(
                accession="0000002488-26-012001",
                isin=WATCHED,
                kind=FilingKind.RESULTS,
                form="8-K",
                filed=dt.date(2026, 12, 15),
                accepted_at=at(15, 22, 5),
            )
        )
        await session.commit()
    assert await tick(at(15, 22, 6)) == [jobs.DATES_LOOKUP]
    assert await tick(at(15, 22, 7)) == []

    # a results announcement arrives: the next date is open again
    async with sessions() as session:
        session.add(
            Filing(
                accession="0001045810-26-012001",
                isin=NVIDIA,
                kind=FilingKind.RESULTS,
                form="8-K",
                filed=dt.date(2026, 12, 16),
                accepted_at=at(16, 22, 5),
            )
        )
        await session.commit()
    assert await tick(at(16, 22, 6)) == [jobs.DATES_LOOKUP]
    assert await tick(at(17, 12)) == []


# --- the monthly cap ---


async def spend(sessions, usd: str, when: dt.datetime) -> None:
    """A finished run that cost `usd`."""
    async with sessions() as session:
        session.add(
            Run(
                job=jobs.REPORT_READS,
                source="claude",
                status=RunStatus.OK,
                usage={},
                queued_at=when,
                started_at=when,
                finished_at=when,
                cost_usd=Decimal(usd),
            )
        )
        await session.commit()


def this_month() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(day=1, hour=12)


async def test_the_month_counts_from_its_first_day_in_the_apps_time_zone(sessions):
    now = dt.datetime(2026, 12, 7, 12, tzinfo=dt.UTC)
    assert budget.month_start(now, TZ) == dt.datetime(2026, 12, 1, tzinfo=TZ)
    await spend(sessions, "80.25", dt.datetime(2026, 11, 30, 22, 59, tzinfo=dt.UTC))  # November
    await spend(sessions, "20.50", dt.datetime(2026, 11, 30, 23, 1, tzinfo=dt.UTC))  # 1 Dec, 00:01
    await spend(sessions, "1.25", dt.datetime(2026, 12, 6, 6, tzinfo=dt.UTC))
    async with sessions() as session:
        assert await budget.spent(session, now, TZ) == Decimal("21.75")


@pytest.mark.parametrize("job", CLAUDE_JOBS)
async def test_the_cap_stops_a_job_before_it_calls_claude(
    sessions, hold, fake_edgar, fake_anthropic, claude_context, work, job
):
    await hold(NVIDIA, "Nvidia", "NVDA.US", cik="0001045810", website="sample-chips.example")
    async with sessions() as session:
        session.add(
            NewsItem(
                link="https://news.example.com/one",
                title="One item",
                content="Text.",
                published_at=dt.datetime.now(dt.UTC),
                symbols=[],
                fetched_for="NVDA.US",
            )
        )
        await session.commit()
        await settings_store.save(session, settings_store.SettingsChange(claude_cap_usd=40))
    await spend(sessions, "39.10", this_month())
    await spend(sessions, "0.90", this_month())
    fake = fake_anthropic()
    ctx = await claude_context(fake, on=tuple(CLAUDE_JOBS.values()), http=fake_edgar.client)

    row = await work(ctx, job)

    assert (row.status, row.error) == (
        RunStatus.FAILED,
        "The monthly cap for Claude ($40.00, set in Settings) is reached: $40.00 spent this month.",
    )
    assert fake.messages.calls == [] and fake.messages.batches.created == {}
    assert row.cost_usd is None
    assert fake_edgar.requests == []  # no document is fetched for a read that cannot follow


async def test_answers_of_a_batch_are_collected_even_when_the_cap_is_reached(
    sessions, fake_edgar, fake_anthropic, claude_context, work
):
    """A batch is paid for when it is worked on; leaving its answers would waste them."""
    async with sessions() as session:
        session.add(
            ClaudeBatch(
                id="msgbatch_test_0001",
                job=jobs.REPORT_READS,
                model="claude-sonnet-5-5",
                submitted_at=this_month(),
                requests={},
            )
        )
        await session.commit()
    await spend(sessions, "150", this_month())
    fake = fake_anthropic()
    fake.messages.batches.created["msgbatch_test_0001"] = []
    ctx = await claude_context(fake, on=("reads_job",), http=fake_edgar.client)

    row = await work(ctx, jobs.REPORT_READS)

    assert row.status is RunStatus.FAILED and "monthly cap" in (row.error or "")
    assert fake.messages.batches.collected == ["msgbatch_test_0001"]
    async with sessions() as session:
        assert (await session.get_one(ClaudeBatch, "msgbatch_test_0001")).collected_at is not None


async def test_the_cap_stops_a_job_in_the_middle_and_keeps_what_was_spent(
    sessions, hold, fake_anthropic, search_answer, claude_context, work
):
    await hold(NVIDIA, "Nvidia", "NVDA.US", cik="0001045810", website="sample-chips.example")
    await spend(sessions, "149.995", this_month())  # half a cent below the cap of $150
    fake = fake_anthropic(search_answer("Not announced.", []))  # a search costs about a cent
    ctx = await claude_context(fake, on=("dates_job",))

    row = await work(ctx, jobs.DATES_LOOKUP)

    assert row.status is RunStatus.FAILED
    assert row.error is not None and row.error.startswith("The monthly cap for Claude ($150.00")
    assert len(fake.messages.calls) == 1  # the search went out, the request after it did not
    assert row.cost_usd == Decimal("0.01096")
    async with sessions() as session:
        assert (await session.scalars(select(ComingDate))).all() == []

    # the next run does not even start asking
    again = await work(ctx, jobs.DATES_LOOKUP)
    assert again.status is RunStatus.FAILED and len(fake.messages.calls) == 1


async def test_what_was_spent_last_month_does_not_count(
    sessions, hold, fake_anthropic, search_answer, layout_answer, claude_context, work
):
    await spend(sessions, "199", this_month() - dt.timedelta(days=20))
    nothing = {"found": "not announced", "date": "", "time": "", "source": ""}
    fake = fake_anthropic(
        lambda request: search_answer("No.", []) if "tools" in request else layout_answer(nothing)
    )
    row = await work(await claude_context(fake, on=("dates_job",)), jobs.DATES_LOOKUP)
    assert row.status is RunStatus.OK and len(fake.messages.calls) == 12


async def test_runs_are_recorded_so_that_cost_can_be_added_up(sessions):
    await spend(sessions, "1.5", this_month())
    async with sessions() as session:
        assert await runs.has_open(session, jobs.REPORT_READS) is False
        assert await budget.spent(session, dt.datetime.now(dt.UTC), TZ) == Decimal("1.5")
