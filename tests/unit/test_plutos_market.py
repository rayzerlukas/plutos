"""What the Market page shows, on made-up values that can be checked by hand, and on what
the collectors store from the sample answers."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from plutos import jobs, market
from plutos.collectors import eodhd, stats
from plutos.config import Settings
from plutos.market import Market
from plutos.runs import RunHandle
from plutos.secrets import SecretStore

TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 12, 7, 16, 50, tzinfo=TZ)  # a Monday afternoon
SP500 = eodhd.BOARD["sp500"]
GOLD = eodhd.BOARD["gold"]


def day(n: int) -> dt.date:
    """A day of December 2026; 0 and below reach into November."""
    return dt.date(2026, 12, 1) + dt.timedelta(days=n - 1)


def tile(out: market.MarketOut, id_: str) -> market.TileOut:
    return next(t for t in out.board if t.id == id_)


# --- the board ---


def test_a_tile_shows_the_latest_quote_with_its_time():
    # closes of the three days before, then a quote from ten minutes ago
    quote_at = NOW - dt.timedelta(minutes=10)
    m = Market(
        now=NOW,
        tz=TZ,
        closes={SP500: [(day(2), 7000.0), (day(3), 7100.0), (day(4), 7200.0)]},
        quotes={SP500: (quote_at, 7344.0)},
    )
    sp = tile(market.build(m, "1D"), "sp500")
    assert (sp.value, sp.as_of, sp.daily, sp.live) == (7344.0, quote_at, False, True)
    # against the last close: 7344 / 7200 = +2 %
    assert sp.change_pct == pytest.approx(2.0)
    assert sp.spark == [7200.0, 7344.0]
    # a week back from Monday the 7th is Monday the 30th: the value before 2 December
    # does not exist, so the range starts with the first one there is: 7344 / 7000
    assert tile(market.build(m, "1W"), "sp500").change_pct == pytest.approx(4.9142857)


def test_on_1d_a_tiles_line_is_the_course_of_its_day():
    quote_at = NOW - dt.timedelta(minutes=10)
    start = dt.datetime(2026, 12, 7, tzinfo=TZ)
    m = Market(
        now=NOW,
        tz=TZ,
        closes={SP500: [(day(3), 7100.0), (day(4), 7200.0)]},
        quotes={SP500: (quote_at, 7344.0)},
        today={
            SP500: [
                (start, 7200.0),  # Friday's close
                (quote_at - dt.timedelta(minutes=30), 7290.0),
                (quote_at - dt.timedelta(minutes=15), 7380.0),
                (quote_at, 7344.0),
            ]
        },
    )
    sp = tile(market.build(m, "1D"), "sp500")
    assert sp.spark == [7200.0, 7290.0, 7380.0, 7344.0]
    assert sp.change_pct == pytest.approx(2.0)  # still against the close before
    # a longer range is drawn from the daily values
    assert tile(market.build(m, "1W"), "sp500").spark == [7100.0, 7200.0, 7344.0]


def test_after_the_close_the_quote_stands_for_its_day():
    """EODHD's quote after the close is the day's close with the closing time."""
    closed = dt.datetime(2026, 12, 4, 22, 0, tzinfo=TZ)
    m = Market(
        now=NOW,
        tz=TZ,
        closes={SP500: [(day(3), 7100.0), (day(4), 7200.0)]},
        quotes={SP500: (closed, 7200.0)},
    )
    sp = tile(market.build(m, "1D"), "sp500")
    assert (sp.value, sp.as_of, sp.daily, sp.live) == (7200.0, closed, False, False)
    assert sp.change_pct == pytest.approx((7200 / 7100 - 1) * 100)  # Friday against Thursday


def test_a_tile_with_daily_values_only_shows_the_day_of_its_value():
    """Gold and silver have no quote; Brent runs some days behind."""
    m = Market(
        now=NOW,
        tz=TZ,
        closes={
            GOLD: [(day(-29), 3000.0), (day(1), 3120.0), (day(4), 3100.0), (day(6), 3131.0)],
            eodhd.BRENT: [(day(-1), 70.0), (day(0), 68.0), (day(1), 68.34)],
        },
    )
    out = market.build(m, "1D")
    gold, brent = tile(out, "gold"), tile(out, "brent")
    assert (gold.value, gold.daily, gold.live) == (3131.0, True, False)
    assert gold.as_of == dt.datetime(2026, 12, 6, tzinfo=TZ)
    assert gold.change_pct == pytest.approx(1.0)  # 3131 / 3100
    assert (brent.value, brent.as_of) == (68.34, dt.datetime(2026, 12, 1, tzinfo=TZ))
    assert brent.change_pct == pytest.approx(0.5)  # 68.34 / 68
    # a month is measured back from the day of the value: 6 December less 30 days is
    # 6 November, and the value on or before it is the one of 1 November: 3131 / 3000
    month = market.build(m, "1M")
    assert tile(month, "gold").change_pct == pytest.approx((3131 / 3000 - 1) * 100)
    assert tile(month, "gold").spark == [3000.0, 3120.0, 3100.0, 3131.0]


def test_a_quote_older_than_the_last_daily_value_is_left_aside():
    stale = dt.datetime(2026, 12, 1, 22, 0, tzinfo=TZ)
    m = Market(
        now=NOW,
        tz=TZ,
        closes={SP500: [(day(3), 7100.0), (day(4), 7200.0)]},
        quotes={SP500: (stale, 6900.0)},
    )
    sp = tile(market.build(m, "1D"), "sp500")
    assert (sp.value, sp.daily, sp.as_of) == (7200.0, True, dt.datetime(2026, 12, 4, tzinfo=TZ))


def test_a_tile_nothing_was_stored_for_is_not_available():
    out = market.build(Market(now=NOW, tz=TZ), "1M")
    assert [t.name for t in out.board] == [
        "S&P 500", "Nasdaq 100", "World", "Europe", "EUR / USD", "Gold", "Silver",
        "Oil (Brent)", "Bitcoin",
    ]  # fmt: skip
    for t in out.board:
        assert (t.value, t.change_pct, t.spark, t.as_of, t.live) == (None, None, [], None, False)
    assert len(out.sectors) == 11 and all(s.change_pct is None for s in out.sectors)
    assert out.sectors_as_of is None
    assert out.as_of == NOW  # the page writes "Today" and "Yesterday" by this clock
    for region in out.rates:
        assert (region.rate, region.inflation) == (None, None) and len(region.months) == 36
        assert all(m.rate is None and m.inflation is None for m in region.months)
    for row in out.economy[0].rows:
        assert (row.latest, row.change_on_year, row.spark) == (None, None, [])


def test_one_value_alone_has_no_change():
    m = Market(now=NOW, tz=TZ, closes={GOLD: [(day(4), 3100.0)]})
    gold = tile(market.build(m, "1M"), "gold")
    assert (gold.value, gold.change_pct, gold.spark) == (3100.0, None, [3100.0])


# --- sectors ---


def test_every_sector_is_its_fund_over_the_range():
    closed = dt.datetime(2026, 12, 4, 22, 0, tzinfo=TZ)
    m = Market(now=NOW, tz=TZ)
    for i, symbol in enumerate(eodhd.SECTORS.values()):
        m.closes[symbol] = [(day(3), 100.0), (day(4), 100.0)]
        m.quotes[symbol] = (closed, 100.0 + i)  # +0 %, +1 %, ... +10 %
    del m.quotes[eodhd.SECTORS["energy"]], m.closes[eodhd.SECTORS["energy"]]
    out = market.build(m, "1D")
    assert [s.name for s in out.sectors] == [
        "Technology", "Financials", "Consumer goods and services", "Health care",
        "Communication", "Industrials", "Everyday goods", "Energy", "Utilities", "Materials",
        "Real estate",
    ]  # fmt: skip
    moved = {s.id: s.change_pct for s in out.sectors}
    assert moved["technology"] == pytest.approx(0.0)
    assert moved["financials"] == pytest.approx(1.0)
    assert moved["real_estate"] == pytest.approx(10.0)
    assert moved["energy"] is None  # the one fund nothing was delivered for
    assert (out.sectors_as_of, out.sectors_daily) == (closed, False)


# --- rates and inflation ---


def month(year: int, number: int) -> dt.date:
    return dt.date(year, number, 1)


def test_the_rate_of_a_month_is_the_one_it_ended_with():
    m = Market(
        now=NOW,
        tz=TZ,
        statistics={
            stats.EURO_RATE: [
                (dt.date(2026, 9, 1), 2.25),
                (dt.date(2026, 10, 14), 2.25),
                (dt.date(2026, 10, 15), 2.0),  # a cut in the middle of October
                (dt.date(2026, 12, 7), 2.0),
            ],
            stats.EURO_INFLATION: [(month(2026, 10), 4.0), (month(2026, 11), 3.7)],
        },
    )
    euro = next(r for r in market.build(m, "1M").rates if r.id == "euro")
    assert (euro.name, euro.bank) == ("Euro area", "European Central Bank · 8 meetings a year")
    by_month = {x.month: x for x in euro.months}
    assert next(x.month for x in euro.months) == month(2024, 1)
    assert [x.month for x in euro.months][-1] == month(2026, 12)
    assert by_month[month(2026, 8)].rate is None  # before the series starts
    assert by_month[month(2026, 9)].rate == 2.25
    assert by_month[month(2026, 10)].rate == 2.0
    assert by_month[month(2026, 12)].rate == 2.0
    assert by_month[month(2026, 11)].inflation == 3.7
    assert by_month[month(2026, 12)].inflation is None  # not published yet
    assert euro.rate == market.Latest(value=2.0, day=dt.date(2026, 12, 7))
    assert euro.inflation == market.Latest(value=3.7, day=month(2026, 11))


def test_us_inflation_is_the_price_index_against_the_same_month_a_year_before():
    m = Market(
        now=NOW,
        tz=TZ,
        statistics={
            stats.US_RATE: [(dt.date(2026, 12, 3), 4.0)],
            stats.US_RATE_LOW: [(dt.date(2026, 12, 3), 3.75)],
            stats.US_PRICES: [
                (month(2025, 9), 320.0),
                # October 2025 was never published
                (month(2025, 11), 322.0),
                (month(2026, 9), 329.6),
                (month(2026, 10), 331.0),
                (month(2026, 11), 331.66),
            ],
        },
    )
    us = next(r for r in market.build(m, "1M").rates if r.id == "us")
    by_month = {x.month: x.inflation for x in us.months}
    assert by_month[month(2026, 9)] == pytest.approx(3.0)  # 329.6 / 320
    assert by_month[month(2026, 10)] is None  # no index a year before: nothing is filled in
    assert by_month[month(2026, 11)] == pytest.approx(3.0)  # 331.66 / 322
    assert by_month[month(2025, 11)] is None  # no index of 2024 in this example
    assert us.inflation is not None and us.inflation.day == month(2026, 11)
    # the target range: 3.75 % to 4 %
    assert us.rate == market.Latest(value=4.0, day=dt.date(2026, 12, 3))
    assert us.rate_low == market.Latest(value=3.75, day=dt.date(2026, 12, 3))
    december = next(x for x in us.months if x.month == month(2026, 12))
    assert (december.rate_low, december.rate) == (3.75, 4.0)
    euro = next(r for r in market.build(m, "1M").rates if r.id == "euro")
    assert euro.rate_low is None  # the ECB sets one rate, not a range


def test_a_rate_series_that_ended_is_not_carried_on():
    m = Market(now=NOW, tz=TZ, statistics={stats.US_RATE: [(dt.date(2026, 9, 30), 4.1)]})
    us = next(r for r in market.build(m, "1M").rates if r.id == "us")
    rates = {x.month: x.rate for x in us.months}
    assert rates[month(2026, 9)] == 4.1
    assert rates[month(2026, 10)] is None and rates[month(2026, 12)] is None
    assert us.rate == market.Latest(value=4.1, day=dt.date(2026, 9, 30))  # with its date


# --- the economy ---


def test_the_economy_rows_show_the_latest_month_and_the_change_on_a_year_ago():
    m = Market(
        now=NOW,
        tz=TZ,
        statistics={
            stats.US_UNEMPLOYMENT: [
                (month(2023, 11), 3.7),  # older than the three years shown
                (month(2025, 11), 4.5),
                (month(2026, 10), 4.1),
                (month(2026, 11), 4.0),
            ],
            stats.US_CONSUMER_MOOD: [(month(2026, 10), 48.0), (month(2026, 11), 51.5)],
        },
    )
    block = market.build(m, "1M").economy[0]
    jobless, mood = block.rows
    assert block.name == "United States"
    assert (jobless.label, jobless.what, jobless.unit) == (
        "Unemployment",
        "people looking for work",
        "percent",
    )
    assert jobless.latest == market.Latest(value=4.0, day=month(2026, 11))
    assert jobless.change_on_year == pytest.approx(-0.5)  # 4.0 - 4.5
    assert jobless.spark == [4.5, 4.1, 4.0]
    assert (mood.label, mood.what, mood.unit) == ("Consumer mood", "survey index", "index")
    assert mood.latest == market.Latest(value=51.5, day=month(2026, 11))
    assert mood.change_on_year is None  # November 2025 is not there


# --- from the database: what the collectors stored from the sample answers ---


async def test_the_page_is_built_from_what_the_collectors_stored(
    sessions, tmp_path, fake_eodhd, fake_statistics
):
    async with fake_eodhd.client() as http:
        client = eodhd.Client(http, fake_eodhd.key, RunHandle(1, jobs.PRICE_REFRESH))
        await eodhd.refresh_market(sessions, client, with_history=True)
    ctx = jobs.JobContext(
        settings=Settings(data_dir=tmp_path),
        sessions=sessions,
        secrets=SecretStore(tmp_path),
        claude=lambda key: pytest.fail("no Claude in a collector"),
        http=fake_statistics.client,
    )
    for job in jobs.STATISTICS:
        await jobs.JOBS[job](ctx, RunHandle(2, job))

    now = dt.datetime(2026, 12, 7, 0, 30, tzinfo=TZ)  # Sunday night, just past midnight
    async with sessions() as session:
        out = market.build(await market.load(session, now, TZ, "1W"), "1W")

    board = {t.id: t for t in out.board}
    assert all(t.value is not None and t.as_of is not None for t in out.board)
    assert board["sp500"].value == pytest.approx(7297.0698)
    assert board["sp500"].as_of == dt.datetime(2026, 12, 4, 21, 45, tzinfo=dt.UTC)
    assert board["bitcoin"].value == pytest.approx(45837.441406)
    assert board["bitcoin"].live  # stamped 23:47 in Berlin, 43 minutes before `now`
    assert not board["sp500"].live
    assert (board["gold"].daily, board["gold"].as_of) == (True, dt.datetime(2026, 12, 6, tzinfo=TZ))
    assert (board["silver"].daily, board["silver"].value) == (True, 46.266)
    assert board["brent"].as_of == dt.datetime(2026, 12, 1, tzinfo=TZ)
    assert board["brent"].value == 98.28
    assert all(s.change_pct is not None for s in out.sectors)
    assert out.sectors_as_of == dt.datetime(2026, 12, 4, 21, 0, tzinfo=dt.UTC)

    # 1D: the close before a tile's latest day, then the prices the fetch stored
    async with sessions() as session:
        today = market.build(await market.load(session, now, TZ, "1D"), "1D")
    sp = tile(today, "sp500")
    assert len(sp.spark) == 2 and sp.spark[-1] == pytest.approx(7297.0698)
    assert sp.change_pct == pytest.approx((sp.spark[-1] / sp.spark[0] - 1) * 100)
    assert len(tile(today, "gold").spark) == 2  # daily values only: the last two

    us, euro = out.rates
    assert us.rate == market.Latest(value=4.0, day=dt.date(2026, 12, 3))
    assert us.rate_low == market.Latest(value=3.75, day=dt.date(2026, 12, 3))
    assert euro.rate == market.Latest(value=2.5, day=dt.date(2026, 12, 7))
    assert euro.inflation == market.Latest(value=3.7, day=month(2026, 11))
    # US inflation from the recorded index: September 2026 is 336.940 / 324.800
    us_months = {x.month: x.inflation for x in us.months}
    assert us_months[month(2026, 9)] == pytest.approx((336.940 / 324.800 - 1) * 100)
    assert round(us_months[month(2026, 9)] or 0, 1) == 3.7
    # October 2025 was never published, so October 2026 has no change on a year ago
    assert us_months[month(2025, 10)] is None and us_months[month(2026, 10)] is None
    assert us.inflation is not None and us.inflation.day == month(2026, 9)
    assert all(x.rate is not None for x in [*us.months, *euro.months])
    assert {x.month: x.rate for x in us.months}[month(2024, 1)] == 5.5
    assert {x.month: x.rate for x in euro.months}[month(2024, 1)] == 4.0

    jobless, mood = out.economy[0].rows
    assert jobless.latest == market.Latest(value=4.0, day=month(2026, 11))
    assert jobless.change_on_year == pytest.approx(-0.5)  # November 2025 was 4.5
    assert mood.latest == market.Latest(value=51.5, day=month(2026, 11))
    assert len(mood.spark) == 35  # three years to December, of which December is not out
