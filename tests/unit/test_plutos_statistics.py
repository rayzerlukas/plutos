"""The statistics collectors against what the offices really answered.

`samples/statistics` holds one answer of each office, fetched by hand on 7 December 2026
and kept as it came. The newest value of each series was compared with the office's own
site on that day (see `samples/README.md`).
"""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from plutos import jobs
from plutos.collectors import bls, ecb, eurostat, nyfed, stats, umich
from plutos.collectors.stats import Observation, StatisticsError
from plutos.config import Settings
from plutos.db.models import Statistic
from plutos.runs import RunHandle
from plutos.secrets import SecretStore

SAMPLES = Path(__file__).parent / "samples" / "statistics"
TODAY = dt.date(2026, 12, 7)


def sample(name: str) -> str:
    return (SAMPLES / name).read_text()


def handle(job: str = jobs.NY_FED) -> RunHandle:
    return RunHandle(1, job)


def context(sessions, tmp_path, fake, **settings) -> jobs.JobContext:
    return jobs.JobContext(
        settings=Settings(data_dir=tmp_path, **settings),
        sessions=sessions,
        secrets=SecretStore(tmp_path),  # no key at all
        claude=lambda key: pytest.fail("no Claude in a collector"),
        http=fake.client,
    )


async def stored(sessions) -> dict[str, list[tuple[dt.date, Decimal]]]:
    out: dict[str, list[tuple[dt.date, Decimal]]] = {}
    async with sessions() as session:
        rows = await session.execute(
            select(Statistic.series, Statistic.day, Statistic.value).order_by(
                Statistic.series, Statistic.day
            )
        )
        for series, day, value in rows:
            out.setdefault(series, []).append((day, value))
    return out


# --- what each office's answer says ---


def test_the_new_york_fed_answers_the_target_range_of_every_business_day():
    answer = nyfed.parse(json.loads(sample("ny_fed_effr.json")))
    low = sorted(answer[stats.US_RATE_LOW], key=lambda o: o.day)
    high = sorted(answer[stats.US_RATE], key=lambda o: o.day)
    # the range the Federal Reserve set, not the 3.89 % banks paid that day
    assert (low[-1], high[-1]) == (
        Observation(dt.date(2026, 12, 3), Decimal("3.75")),
        Observation(dt.date(2026, 12, 3), Decimal("4.0")),
    )
    assert (low[0].value, high[0].value) == (Decimal("5.25"), Decimal("5.5"))
    assert high[0].day == dt.date(2023, 10, 2)
    assert len(low) == len(high) == 795
    assert all(o.day.isoweekday() <= 5 for o in high)
    assert all(a.value < b.value for a, b in zip(low, high, strict=True))


def test_a_row_without_both_ends_of_the_range_is_left_out():
    rows = [
        {"effectiveDate": "2026-12-03", "type": "EFFR", "percentRate": 3.89,
         "targetRateFrom": 3.75, "targetRateTo": 4.0},
        {"effectiveDate": "2026-12-02", "type": "EFFR", "percentRate": 3.89,
         "targetRateFrom": 3.75},
        {"effectiveDate": "2026-12-01", "type": "EFFR", "percentRate": 3.89},
    ]  # fmt: skip
    answer = nyfed.parse({"refRates": rows})
    assert [o.day for o in answer[stats.US_RATE]] == [dt.date(2026, 12, 3)]
    assert [o.day for o in answer[stats.US_RATE_LOW]] == [dt.date(2026, 12, 3)]


def test_the_labour_office_answers_prices_and_unemployment_by_month():
    series = bls.parse(json.loads(sample("bls_timeseries.json")))
    prices = sorted(series[stats.US_PRICES], key=lambda o: o.day)
    jobless = sorted(series[stats.US_UNEMPLOYMENT], key=lambda o: o.day)
    assert prices[-1] == Observation(dt.date(2026, 10, 1), Decimal("337.511"))
    assert jobless[-1] == Observation(dt.date(2026, 11, 1), Decimal("4.0"))
    assert prices[0].day == jobless[0].day == dt.date(2022, 1, 1)
    # October 2025 was never published: the office writes a dash, plutos stores nothing
    october = dt.date(2025, 10, 1)
    assert october not in {o.day for o in prices} | {o.day for o in jobless}
    assert {dt.date(2025, 9, 1), dt.date(2025, 11, 1)} <= {o.day for o in prices}


def test_the_university_of_michigan_answers_consumer_mood_by_month():
    mood = umich.parse(sample("umich_tbmics.csv"))
    assert mood[-1] == Observation(dt.date(2026, 11, 1), Decimal("51.5"))
    assert mood[-2] == Observation(dt.date(2026, 10, 1), Decimal("48"))
    assert mood[0] == Observation(dt.date(1952, 11, 1), Decimal("86.2"))


def test_the_ecb_answers_its_deposit_rate_for_every_day():
    rate = ecb.parse(sample("ecb_deposit_facility.csv"))
    assert rate[-1] == Observation(dt.date(2026, 12, 7), Decimal("2.5"))
    assert rate[0] == Observation(dt.date(2023, 10, 1), Decimal("4"))
    assert len(rate) == 1164


def test_eurostat_answers_euro_inflation_by_month():
    inflation = eurostat.parse(json.loads(sample("eurostat_prc_hicp_minr.json")))
    assert inflation[-1] == Observation(dt.date(2026, 11, 1), Decimal("3.7"))
    assert inflation[-2] == Observation(dt.date(2026, 10, 1), Decimal("4.0"))
    assert inflation[0] == Observation(dt.date(2023, 10, 1), Decimal("2.9"))
    assert len(inflation) == 38  # no month is missing


# --- the jobs ---

RESULTS = {
    jobs.NY_FED: "US rate 3.75% to 4.00% on 3 Dec 2026",
    jobs.BLS: "Price index 337.511 for Oct 2026 · unemployment 4.0% for Nov 2026",
    jobs.UMICH: "Consumer mood 51.5 for Nov 2026",
    jobs.ECB: "Euro rate 2.5% on 7 Dec 2026",
    jobs.EUROSTAT: "Euro inflation 3.7% for Nov 2026",
}


@pytest.mark.parametrize("job", list(jobs.STATISTICS))
async def test_each_office_is_one_job_that_says_its_newest_value(
    sessions, tmp_path, fake_statistics, job
):
    run = handle(job)
    await jobs.JOBS[job](context(sessions, tmp_path, fake_statistics), run)
    assert run.result == RESULTS[job]
    assert not run.warning and run.usage == {"requests": 1}
    assert jobs.JOB_INFO[job].source == "statistics" and jobs.JOB_INFO[job].needs == ()
    assert len(fake_statistics.requests) == 1


async def test_all_five_store_seven_series_and_a_second_run_changes_nothing(
    sessions, tmp_path, fake_statistics
):
    ctx = context(sessions, tmp_path, fake_statistics)
    for job in jobs.STATISTICS:
        await jobs.JOBS[job](ctx, handle(job))
    first = await stored(sessions)
    assert {name: len(rows) for name, rows in first.items()} == {
        stats.EURO_INFLATION: 38,
        stats.EURO_RATE: 1164,
        stats.US_CONSUMER_MOOD: 679,
        stats.US_PRICES: 57,
        stats.US_RATE: 795,
        stats.US_RATE_LOW: 795,
        stats.US_UNEMPLOYMENT: 58,
    }
    assert first[stats.US_RATE][-1] == (dt.date(2026, 12, 3), Decimal("4.0"))
    assert first[stats.US_RATE_LOW][-1] == (dt.date(2026, 12, 3), Decimal("3.75"))
    assert first[stats.US_PRICES][-1] == (dt.date(2026, 10, 1), Decimal("337.511"))

    for job in jobs.STATISTICS:
        await jobs.JOBS[job](ctx, handle(job))
    assert await stored(sessions) == first


async def test_a_value_the_office_revised_replaces_the_stored_one(sessions):
    async with sessions() as session:
        day = dt.date(2026, 11, 1)
        await stats.store(session, stats.EURO_INFLATION, [Observation(day, Decimal("3.7"))])
        await stats.store(session, stats.EURO_INFLATION, [Observation(day, Decimal("3.6"))])
        await session.commit()
        assert await session.scalar(select(func.count()).select_from(Statistic)) == 1
        assert await session.scalar(select(Statistic.value)) == Decimal("3.6")


# --- what is asked ---


async def asked(collector, fake, base: str | None = None) -> httpx.Request:
    async with fake.client() as http:
        await collector.fetch(http, handle(), TODAY, base)
    return fake.requests[-1]


async def test_each_office_is_asked_for_the_last_three_years_and_a_little_more(fake_statistics):
    request = await asked(nyfed, fake_statistics)
    assert str(request.url) == (
        "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"
        "?startDate=2023-10-01&endDate=2026-12-07&type=rate"
    )
    request = await asked(ecb, fake_statistics)
    assert str(request.url) == (
        "https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.DFR.LEV"
        "?startPeriod=2023-10-01&format=csvdata&detail=dataonly"
    )
    request = await asked(eurostat, fake_statistics)
    assert str(request.url) == (
        "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr"
        "?format=JSON&lang=en&geo=EA&unit=RCH_A&coicop18=TOTAL&sinceTimePeriod=2023-10"
    )
    request = await asked(umich, fake_statistics)
    assert str(request.url) == "https://www.sca.isr.umich.edu/files/tbmics.csv"
    request = await asked(bls, fake_statistics)
    assert (request.method, str(request.url)) == (
        "POST",
        "https://api.bls.gov/publicAPI/v1/timeseries/data/",
    )
    # the year before the three shown, for the change on a year ago
    assert json.loads(request.content) == {
        "seriesid": ["CUUR0000SA0", "LNS14000000"],
        "startyear": "2022",
        "endyear": "2026",
    }


async def test_nothing_about_the_owner_is_sent(fake_statistics):
    for collector in jobs.STATISTICS.values():
        request = await asked(collector, fake_statistics)
        assert set(request.headers) <= {
            "host", "accept", "accept-encoding", "connection", "user-agent",
            "content-length", "content-type",
        }  # fmt: skip
        assert request.headers["user-agent"].startswith("python-httpx/")
        assert "key" not in str(request.url).lower() and "token" not in str(request.url).lower()


async def test_in_tests_one_server_stands_in_for_every_office(fake_statistics):
    assert stats.address(None, nyfed.URL) == nyfed.URL
    assert stats.address("http://fake:8089/statistics/", ecb.URL) == (
        "http://fake:8089/statistics/data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.DFR.LEV"
    )


def test_the_window_starts_on_the_first_of_a_month():
    assert stats.months_back(TODAY, 38) == dt.date(2023, 10, 1)
    assert stats.months_back(dt.date(2027, 1, 31), 1) == dt.date(2026, 12, 1)
    assert stats.months_back(dt.date(2027, 1, 31), 13) == dt.date(2025, 12, 1)


# --- an office that gives nothing ---


@pytest.mark.parametrize(
    ("job", "host", "instead", "error"),
    [
        (
            jobs.NY_FED,
            "markets.newyorkfed.org",
            httpx.ConnectTimeout("timed out: https://markets.newyorkfed.org/api/rates"),
            "The New York Fed could not be reached (ConnectTimeout).",
        ),
        (
            jobs.ECB,
            "data-api.ecb.europa.eu",
            httpx.Response(503, text="Service Unavailable"),
            "The ECB answered with HTTP status 503.",
        ),
        (
            jobs.EUROSTAT,
            "ec.europa.eu",
            httpx.Response(200, text="<html>maintenance</html>"),
            "Eurostat answered something unreadable.",
        ),
        (
            jobs.EUROSTAT,
            "ec.europa.eu",
            httpx.Response(200, json={"value": {}, "size": [0], "dimension": {}}),
            "Eurostat answered something unreadable.",
        ),
        (
            jobs.UMICH,
            "www.sca.isr.umich.edu",
            httpx.Response(200, text="Month,YYYY,ICS_ALL\n"),
            "The University of Michigan delivered no values.",
        ),
        (
            jobs.ECB,
            "data-api.ecb.europa.eu",
            httpx.Response(200, text="KEY,PERIOD,VALUE\nx,2026-12-07,2.5\n"),
            "The ECB answered something unreadable.",
        ),
        (
            jobs.NY_FED,
            "markets.newyorkfed.org",
            httpx.Response(200, json={"refRates": []}),
            "The New York Fed delivered no values.",
        ),
        (
            jobs.BLS,
            "api.bls.gov",
            httpx.Response(
                200,
                json={
                    "status": "REQUEST_NOT_PROCESSED",
                    "message": ["daily threshold reached"],
                    "Results": {},
                },
            ),
            "The labour statistics office did not process the request (REQUEST_NOT_PROCESSED).",
        ),
        (
            jobs.BLS,
            "api.bls.gov",
            httpx.Response(
                200,
                json={
                    "status": "REQUEST_SUCCEEDED",
                    "Results": {
                        "series": [
                            {"seriesID": "CUUR0000SA0", "data": []},
                            {
                                "seriesID": "LNS14000000",
                                "data": [{"year": "2026", "period": "M11", "value": "4.0"}],
                            },
                        ]
                    },
                },
            ),
            "The labour statistics office delivered no values.",
        ),
    ],
    ids=["unreachable", "status", "not json", "other layout", "empty table", "other columns",
         "no rows", "refused", "one series empty"],
)  # fmt: skip
async def test_an_office_that_gives_nothing_fails_in_plutos_words_and_stores_nothing(
    sessions, tmp_path, fake_statistics, job, host, instead, error
):
    fake_statistics.instead[host] = instead
    with pytest.raises(StatisticsError) as raised:
        await jobs.JOBS[job](context(sessions, tmp_path, fake_statistics), handle(job))
    assert str(raised.value) == error
    assert raised.value.__cause__ is None  # the library's text would hold the address
    assert await stored(sessions) == {}


async def test_the_test_server_is_asked_instead_when_it_is_set(sessions, tmp_path, fake_statistics):
    def stand_in(request: httpx.Request) -> httpx.Response:
        fake_statistics.requests.append(request)
        assert request.url.host == "fake" and request.url.path.startswith("/statistics/")
        host = request.url.path.split("/")[2]
        name, _ = fake_statistics.FILES[host]
        return httpx.Response(200, content=(SAMPLES / name).read_bytes())

    ctx = context(sessions, tmp_path, fake_statistics, statistics_base_url="http://fake/statistics")
    ctx.http = lambda: httpx.AsyncClient(transport=httpx.MockTransport(stand_in))
    for job in jobs.STATISTICS:
        run = handle(job)
        await jobs.JOBS[job](ctx, run)
        assert run.result == RESULTS[job]
    assert len(fake_statistics.requests) == 5
