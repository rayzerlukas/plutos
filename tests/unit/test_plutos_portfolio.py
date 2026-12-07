"""From the sample answers of both sources to what the pages show, against hand
calculations. The collectors store the samples; `portfolio.load` reads them back."""

import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select

from plutos import portfolio
from plutos.collectors import eodhd, flex
from plutos.db.models import Kind, Listing, Position, PriceMoment, Quote
from plutos.runs import RunHandle

SAMPLES = Path(__file__).parent / "samples"
TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 12, 7, 17, 0, tzinfo=TZ)  # Monday; the sample quotes are from 16:45
OVERRIDES = {("US22788C1053", "IBIS"): "45C.F"}

NVIDIA, ALPHABET, CROWDSTRIKE = "US67066G1040", "US02079K3059", "US22788C1053"
FUND, MUSTERWERK = "IE00BQQP9F84", "DE000MADEUP1"

# today's euro values of the priced lines: shares x quote, dollars at 1.076 dollars a euro
NVIDIA_NOW = 11 * 159.2 / 1.076
ALPHABET_NOW = 3 * 273.0 + 2 * 306.5 / 1.076
CROWDSTRIKE_NOW = 2 * 247.1
FUND_NOW = 20 * 46.4
PRICED_NOW = NVIDIA_NOW + ALPHABET_NOW + CROWDSTRIKE_NOW + FUND_NOW


async def collect(sessions, fake_eodhd) -> None:
    async with sessions() as session:
        await flex.store(session, flex.parse((SAMPLES / "flex_report.xml").read_bytes()))
    async with fake_eodhd.client() as http:
        client = eodhd.Client(http, fake_eodhd.key, RunHandle(1, "price_refresh"))
        await eodhd.refresh(sessions, client, OVERRIDES, with_history=True)


@pytest.fixture
async def stored(sessions, fake_eodhd):
    """Both collectors have run on the samples. Musterwerk has no price."""
    await collect(sessions, fake_eodhd)
    return sessions


@pytest.fixture
async def all_priced(stored):
    """The same without the line that has no price."""
    async with stored() as session:
        line = await session.scalar(select(Listing).where(Listing.isin == MUSTERWERK))
        assert line is not None
        await session.execute(delete(Position).where(Position.listing_id == line.id))
        await session.commit()
    return stored


async def load(sessions, now: dt.datetime = NOW) -> portfolio.Portfolio:
    async with sessions() as session:
        return await portfolio.load(session, now, TZ)


# --- net worth ---


async def test_nothing_collected_is_not_available(sessions):
    held = await load(sessions)
    assert portfolio.net_worth(held, "6M").available is False
    out = portfolio.positions(held, "6M")
    assert (out.available, out.positions, out.net_worth) == (False, [], 0)
    assert portfolio.position(held, NVIDIA, "6M") is None


async def test_net_worth_history_is_ibkrs_daily_stock_value(stored):
    out = portfolio.net_worth(await load(stored), "All")
    assert out.available and not out.intraday and out.summary is not None
    # the days before the first holding are dropped: the history starts at zero on 20 Nov
    assert [(p.t.date(), p.value) for p in out.points[:2]] == [
        (dt.date(2026, 11, 20), 0),
        (dt.date(2026, 11, 23), 1705.5),
    ]
    # one line has no price, so today's value cannot be told: the newest is IBKR's
    assert out.points[-1].t.date() == dt.date(2026, 12, 4)
    assert out.summary.net_worth == 4539.74
    assert out.summary.change == 4539.74


async def test_performance_and_added_by_you_match_the_hand_calculation(stored):
    out = portfolio.net_worth(await load(stored), "All")
    assert out.summary is not None
    # euros spent on buys and received from sells, each trade at its day's rate:
    #   23 Nov  1501 x 0.90 + 401 x 0.90          = 1711.80 bought
    #   24 Nov  481.25                             =  481.25 bought
    #   25 Nov  811.25 + 601 x 0.91               = 1358.16 bought
    #   26 Nov  901.25                             =  901.25 bought
    #   27 Nov  419 x 0.92                         =  385.48 received
    #   30 Nov  621 x 0.92                         =  571.32 bought
    #    1 Dec  121.25 bought; dividend (1.40 - 0.21) x 0.92 = 1.0948
    #    2 Dec  479 x 0.93                         =  445.47 received
    #    3 Dec  payment in lieu 0.42 x 0.93        =  0.3906
    assert out.summary.added == pytest.approx(4314.08)
    assert out.summary.change - out.summary.added == pytest.approx(225.66)
    days = [
        1705.50 / 1711.80,
        2210.00 / (1705.50 + 481.25),
        3590.00 / (2210.00 + 1358.16),
        4500.00 / (3590.00 + 901.25),
        (4150.00 + 385.48) / 4500.00,
        4760.00 / (4150.00 + 571.32),
        (4900.00 + 1.0948) / (4760.00 + 121.25),
        (4480.00 + 445.47) / 4900.00,
        (4520.00 + 0.3906) / 4480.00,
        4539.74 / 4520.00,
    ]
    growth = 1.0
    for day in days:
        growth *= day
    assert growth == pytest.approx(1.054983, abs=1e-6)  # +5.5 % while 4,314 euros went in
    assert out.summary.performance_pct == pytest.approx((growth - 1) * 100)
    assert out.points[-1].performance_pct == pytest.approx(out.summary.performance_pct)
    assert out.points[0].performance_pct == 0


async def test_versus_market_is_the_fund_with_dividends_in_euros(stored):
    out = portfolio.net_worth(await load(stored), "All")
    assert out.summary is not None
    # adjusted close x euros a dollar: 718.21 / 1.1111 on 20 Nov, 728.08 x 0.93 on 4 Dec
    expected = (728.08 * 0.93) / (718.21 / 1.1111) - 1
    assert out.summary.market_pct == pytest.approx(expected * 100)
    assert out.points[0].market_pct == 0
    # the plain close would understate it: the fund paid a dividend on 1 Dec
    assert expected > (728.08 * 0.93) / (720.0 / 1.1111) - 1


async def test_a_range_starts_from_the_value_at_its_first_day(stored):
    out = portfolio.net_worth(await load(stored), "1W")  # the week up to Friday 4 Dec
    assert out.summary is not None
    assert [p.t.date().day for p in out.points] == [27, 30, 1, 2, 3, 4]
    assert out.summary.change == pytest.approx(4539.74 - 4150.00)
    assert out.summary.added == pytest.approx(571.32 + 121.25 - 445.47)


async def test_todays_value_comes_from_live_prices_once_every_line_has_one(all_priced):
    held = await load(all_priced)
    out = portfolio.net_worth(held, "1M")
    assert out.summary is not None
    assert out.summary.net_worth == pytest.approx(PRICED_NOW)
    assert out.points[-1].t == NOW
    assert out.points[-2].t.date() == dt.date(2026, 12, 4)
    # no trade is known for today: the day's move is all price
    before = out.points[-2].performance_pct
    assert before is not None and out.points[-1].performance_pct == pytest.approx(
        ((1 + before / 100) * PRICED_NOW / 4539.74 - 1) * 100
    )


async def test_quotes_as_old_as_ibkrs_last_day_add_no_day(all_priced):
    async with all_priced() as session:  # Saturday morning: the quotes are Friday's
        for quote in (await session.scalars(select(Quote))).all():
            quote.at = dt.datetime(2026, 12, 4, 21, 0, tzinfo=dt.UTC)
        await session.commit()
    out = portfolio.net_worth(await load(all_priced, NOW - dt.timedelta(days=2)), "1M")
    assert out.summary is not None and out.summary.net_worth == 4539.74


# --- range 1D: the course of the day ---

MIDNIGHT = dt.datetime(2026, 12, 7, tzinfo=TZ)
QUOTED = dt.datetime(2026, 12, 7, 16, 45, tzinfo=TZ)
US = ("NVDA.US", "GOOGL.US", "CRWD.US", "SPY.US")
# Friday's closes of the priced lines at today's rate, as the day starts
PRICED_AT_THE_START = (
    11 * 158.0 / 1.076 + 3 * 272.5 + 2 * 305.0 / 1.076 + 2 * 246.3 + 20 * 46.1
)  # fmt: skip


async def fetched(sessions, symbol: str, at: dt.datetime, price: float) -> None:
    """One more price fetch brought `price` for `symbol`."""
    async with sessions() as session:
        session.add(PriceMoment(symbol=symbol, at=at, price=price))
        quote = await session.get(Quote, symbol)
        assert quote is not None
        quote.at, quote.price = at, price  # type: ignore[assignment]
        await session.commit()


async def test_1d_of_a_position_is_the_close_before_and_every_price_fetched_today(stored):
    await fetched(stored, "NVDA.US", QUOTED + dt.timedelta(minutes=15), 160.4)
    await fetched(stored, "NVDA.US", QUOTED + dt.timedelta(minutes=30), 159.8)
    out = portfolio.position(await load(stored, NOW + dt.timedelta(minutes=30)), NVIDIA, "1D")
    assert out is not None and out.intraday
    assert [(p.t, p.value) for p in out.points] == [
        (MIDNIGHT, pytest.approx(158.0 / 1.076)),  # Friday's close
        (QUOTED, pytest.approx(159.2 / 1.076)),
        (QUOTED + dt.timedelta(minutes=15), pytest.approx(160.4 / 1.076)),
        (QUOTED + dt.timedelta(minutes=30), pytest.approx(159.8 / 1.076)),
    ]
    assert out.change_pct == pytest.approx((159.8 / 158.0 - 1) * 100)


async def test_1d_of_net_worth_follows_every_fetch_of_the_day(all_priced):
    await fetched(all_priced, "GDX.PA", QUOTED + dt.timedelta(minutes=15), 46.9)
    out = portfolio.net_worth(await load(all_priced, NOW + dt.timedelta(minutes=15)), "1D")
    assert out.intraday and out.summary is not None
    assert [p.t for p in out.points] == [MIDNIGHT, QUOTED, QUOTED + dt.timedelta(minutes=15)]
    assert [p.value for p in out.points] == [
        pytest.approx(PRICED_AT_THE_START),
        pytest.approx(PRICED_NOW),
        pytest.approx(PRICED_NOW + 20 * 0.5),  # only the fund moved: 20 shares, 50 cents
    ]
    assert out.summary.change == pytest.approx(PRICED_NOW + 10 - PRICED_AT_THE_START)
    assert out.summary.performance_pct == pytest.approx(
        ((PRICED_NOW + 10) / PRICED_AT_THE_START - 1) * 100
    )
    # the yardstick: 729.5 against Friday's 728.08, and no newer price at the last moment
    assert [p.market_pct for p in out.points] == [
        0.0,
        pytest.approx((729.5 / 728.08 - 1) * 100),
        pytest.approx((729.5 / 728.08 - 1) * 100),
    ]


async def test_in_the_morning_the_us_lines_stand_still_until_their_exchange_opens(all_priced):
    friday = dt.datetime(2026, 12, 4, 22, 0, tzinfo=TZ)
    morning = dt.datetime(2026, 12, 7, 9, 15, tzinfo=TZ)
    async with all_priced() as session:
        for row in (await session.scalars(select(PriceMoment))).all():
            row.at = friday if row.symbol in US else morning
        for quote in (await session.scalars(select(Quote))).all():
            quote.at = friday if quote.symbol in US else morning
        await session.commit()
    await fetched(all_priced, "GDX.PA", morning + dt.timedelta(minutes=15), 46.9)
    held = await load(all_priced, morning + dt.timedelta(minutes=30))
    out = portfolio.net_worth(held, "1D")
    assert out.intraday
    assert [p.t for p in out.points] == [MIDNIGHT, morning, morning + dt.timedelta(minutes=15)]
    values = [p.value for p in out.points]
    # the European lines moved: Alphabet on Xetra, CrowdStrike in Frankfurt, the fund
    assert values[1] - values[0] == pytest.approx(3 * 0.5 + 2 * 0.8 + 20 * 0.3)
    assert values[2] - values[1] == pytest.approx(20 * 0.5)
    assert [p.market_pct for p in out.points] == [0.0, 0.0, 0.0]  # New York is still closed
    # a US position alone still shows Friday as its last day
    nvidia = portfolio.position(held, NVIDIA, "1D")
    assert nvidia is not None and nvidia.points[-1].t == friday


async def test_1d_falls_back_to_the_last_close_when_nothing_was_fetched_during_a_day(all_priced):
    async with all_priced() as session:
        await session.execute(delete(PriceMoment))
        await session.commit()
    held = await load(all_priced)
    assert held.today == {}
    out = portfolio.net_worth(held, "1D")
    assert not out.intraday and len(out.points) == 2


# --- positions ---


async def test_one_position_per_isin_valued_from_the_listing_each_line_is_held_on(stored):
    out = portfolio.positions(await load(stored), "1M")
    rows = {r.isin: r for r in out.positions}
    assert len(rows) == 5  # six lines: Alphabet's two are one position
    assert [r.isin for r in out.positions] == [NVIDIA, ALPHABET, FUND, CROWDSTRIKE, MUSTERWERK]
    assert rows[NVIDIA].value == pytest.approx(NVIDIA_NOW)
    assert rows[ALPHABET].value == pytest.approx(ALPHABET_NOW)  # euros on Xetra + dollars
    assert rows[CROWDSTRIKE].value == pytest.approx(CROWDSTRIKE_NOW)  # from Frankfurt
    assert out.net_worth == pytest.approx(PRICED_NOW)
    assert rows[NVIDIA].share_pct == pytest.approx(NVIDIA_NOW / PRICED_NOW * 100)
    assert (rows[NVIDIA].name, rows[NVIDIA].ticker, rows[NVIDIA].kind) == (
        "NVIDIA Corporation",
        "NVDA",
        Kind.COMPANY,
    )
    assert (rows[CROWDSTRIKE].ticker, rows[ALPHABET].ticker) == ("CRWD", "GOOGL")
    assert (rows[FUND].ticker, rows[FUND].kind) == ("GDX", Kind.FUND)


async def test_a_line_without_a_price_says_so(stored):
    out = portfolio.positions(await load(stored), "1M")
    row = next(r for r in out.positions if r.isin == MUSTERWERK)
    assert (row.value, row.share_pct, row.change_pct, row.spark) == (None, None, None, [])
    assert (row.gain, row.moved) == (None, None)
    assert row.paid == pytest.approx(121.25)  # what was paid is known all the same
    assert out.no_price == ["MWK on Xetra"]
    assert (out.paid, out.gain) == (None, None)  # no total with a part missing


async def test_paid_and_gain(all_priced):
    out = portfolio.positions(await load(all_priced), "1M")
    rows = {r.isin: r for r in out.positions}
    # Nvidia: 10 for 1350.90, then 4 for 571.32, then 3 of the first buy sold:
    #   1350.90 x 7/10 + 571.32 = 1516.95
    assert rows[NVIDIA].paid == pytest.approx(1516.95)
    assert rows[NVIDIA].gain == pytest.approx(NVIDIA_NOW - 1516.95)
    assert rows[NVIDIA].gain_pct == pytest.approx((NVIDIA_NOW / 1516.95 - 1) * 100)
    assert rows[ALPHABET].paid == pytest.approx(811.25 + 601 * 0.91)
    total = 1516.95 + 811.25 + 546.91 + 481.25 + 901.25
    assert out.paid == pytest.approx(total)
    assert out.gain == pytest.approx(PRICED_NOW - total)
    assert out.gain_pct == pytest.approx((PRICED_NOW / total - 1) * 100)


async def test_change_and_line_follow_the_main_listing_in_euros(stored):
    out = portfolio.positions(await load(stored), "1W")
    rows = {r.isin: r for r in out.positions}
    # Nvidia in New York: 155.5 dollars at 0.92 on 30 Nov, 159.2 dollars today at 1 / 1.076
    assert rows[NVIDIA].change_pct == pytest.approx(((159.2 / 1.076) / (155.5 * 0.92) - 1) * 100)
    assert rows[NVIDIA].spark[0] == pytest.approx(155.5 * 0.92)
    assert rows[NVIDIA].spark[-1] == pytest.approx(159.2 / 1.076)
    # the sample's CrowdStrike line is priced in Frankfurt euros, shown as the company in New York
    assert rows[CROWDSTRIKE].change_pct == pytest.approx(
        ((268.0 / 1.076) / (267.0 * 0.92) - 1) * 100
    )
    # the fund has no US listing: its own listing in Paris
    assert rows[FUND].change_pct == pytest.approx((46.4 / 45.8 - 1) * 100)


async def test_what_moved_net_worth_leaves_buys_and_sells_aside(stored):
    held = await load(stored)
    week = {r.isin: r for r in portfolio.positions(held, "1W").positions}
    # Nvidia since 30 Nov: 14 shares then (4 bought that day), worth 14 x 155.5 x 0.92;
    # 3 sold on 2 Dec for 445.47; 11 worth NVIDIA_NOW today
    assert week[NVIDIA].moved == pytest.approx(NVIDIA_NOW - 14 * 155.5 * 0.92 + 445.47)
    assert week[FUND].moved == pytest.approx(20 * (46.4 - 45.8))
    whole = {r.isin: r for r in portfolio.positions(held, "All").positions}
    # since the start: everything it is worth, less what went in, plus what came out
    assert whole[NVIDIA].moved == pytest.approx(NVIDIA_NOW - 1350.90 - 571.32 + 445.47)
    out = portfolio.positions(held, "1W")
    assert out.moved == pytest.approx(sum(r.moved for r in out.positions if r.moved is not None))


async def test_splits_by_kind_and_by_currency(stored):
    out = portfolio.positions(await load(stored), "1M")
    assert [(p.label, pytest.approx(p.value)) for p in out.by_kind] == [
        ("Companies", pytest.approx(PRICED_NOW - FUND_NOW)),
        ("Funds", pytest.approx(FUND_NOW)),
    ]
    euros = 3 * 273.0 + CROWDSTRIKE_NOW + FUND_NOW  # Alphabet's Xetra line counts as euros
    assert [(p.label, pytest.approx(p.value)) for p in out.by_currency] == [
        ("Euro", pytest.approx(euros)),
        ("US dollar", pytest.approx(PRICED_NOW - euros)),
    ]
    assert out.by_currency[0].members == [
        "Alphabet Inc Class A",
        "VanEck Gold Miners UCITS ETF",
        "CrowdStrike Holdings Inc",
    ]
    assert sum(p.share_pct for p in out.by_kind) == pytest.approx(100)
    assert out.concentration is not None
    assert out.concentration.largest == "NVIDIA Corporation"
    assert out.concentration.three_largest_pct == pytest.approx(
        (NVIDIA_NOW + ALPHABET_NOW + FUND_NOW) / PRICED_NOW * 100
    )
    # eleven days of prices are too few to say what moves together
    assert out.together is not None and out.together.most == []
    assert all(v is None for row in out.together.matrix for v in row)


# --- one position ---


async def test_a_position_page(stored):
    held = await load(stored)
    out = portfolio.position(held, NVIDIA, "1M")
    assert out is not None
    assert (out.shares, out.buys_count, out.priced_from) == (11, 2, "NVDA.US")
    assert out.price == pytest.approx(159.2 / 1.076)
    assert out.average_buy_price == pytest.approx(1516.95 / 11)
    assert [(line.symbol, line.where, line.currency) for line in out.lines] == [
        ("NVDA", "Nasdaq", "USD")
    ]
    # the buys still held, newest first: 4 of 30 Nov, and 7 left of the 10 of 23 Nov
    assert [(b.day, b.shares) for b in out.buys] == [
        (dt.date(2026, 11, 30), 4),
        (dt.date(2026, 11, 23), 7),
    ]
    first = out.buys[1]
    assert first.price == pytest.approx(1350.90 / 10)
    assert first.cost == pytest.approx(945.63)
    assert first.worth == pytest.approx(7 * 159.2 / 1.076)
    assert first.gain_pct == pytest.approx(((159.2 / 1.076) / 135.09 - 1) * 100)
    # the chart: the US listing in euros, daily closes and the quote as the last point
    assert out.points[0].t.date() == dt.date(2026, 11, 20)
    assert out.points[0].value == pytest.approx(149.0 / 1.1111)
    assert out.points[-1].t == dt.datetime(2026, 12, 7, 15, 45, tzinfo=dt.UTC)
    assert out.points[-1].value == pytest.approx(159.2 / 1.076)


async def test_two_lines_of_one_paper_share_a_page(stored):
    out = portfolio.position(await load(stored), ALPHABET, "1M")
    assert out is not None
    assert [(line.symbol, line.where, line.shares) for line in out.lines] == [
        ("ABEA", "Xetra", 3),
        ("GOOGL", "Nasdaq", 2),
    ]
    assert out.shares == 5
    assert out.value == pytest.approx(ALPHABET_NOW)
    assert out.priced_from == "GOOGL.US"
    assert sorted(b.cost for b in out.buys) == pytest.approx([546.91, 811.25])


async def test_a_position_without_a_price_and_one_that_is_not_held(stored):
    held = await load(stored)
    out = portfolio.position(held, MUSTERWERK, "1M")
    assert out is not None
    assert (out.value, out.price, out.points, out.priced_from) == (None, None, [], None)
    assert out.paid == pytest.approx(121.25)
    assert portfolio.position(held, "US90353T1007", "1M") is None  # Uber was sold
    assert portfolio.position(held, "XX0000000000", "1M") is None


async def test_paid_is_not_available_when_the_report_misses_older_buys(stored):
    held = await load(stored)
    line = next(li for li in held.lines if li.isin == NVIDIA)
    held.trades = [t for t in held.trades if not (t.line == line.key and t.quantity == 10)]
    out = portfolio.position(held, NVIDIA, "All")
    assert out is not None
    assert (out.paid, out.average_buy_price, out.gain, out.buys) == (None, None, None, [])
    row = next(r for r in portfolio.positions(held, "All").positions if r.isin == NVIDIA)
    assert (row.paid, row.moved) == (None, None)
    assert row.value == pytest.approx(NVIDIA_NOW)  # the value does not need the buys
