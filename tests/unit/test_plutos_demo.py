"""Demo mode serves the mockup's sample values."""

import datetime as dt

import pytest

from plutos import briefing, demo, figures, jobs, reports, system
from plutos.networth import RANGES


def demo_system() -> system.SystemOut:
    return system.build(
        list(demo.runs()),
        demo.NOW,
        demo.TZ,
        claude_test_available=False,
        job_info=demo.DEMO_JOB_INFO | jobs.JOB_INFO,
    )


STOCKS = 19_100
COINS = 4_900
WORTH = STOCKS + COINS  # the mockup's 24,000 euros


@pytest.mark.parametrize("range_", RANGES)
def test_every_range_ends_at_the_value_of_the_mockups_positions(range_):
    out = demo.net_worth(range_)
    assert out.available and out.summary is not None
    assert out.points[-1].value == pytest.approx(WORTH)
    assert out.summary.net_worth == pytest.approx(WORTH)
    assert 2 <= len(out.points) <= 241
    times = [p.t for p in out.points]
    assert times == sorted(times) and len(set(times)) == len(times)
    assert out.summary.change == pytest.approx(out.points[-1].value - out.points[0].value)
    assert out.points[0].performance_pct == 0 and out.points[0].market_pct == 0
    assert out.summary.market_pct is not None


def test_the_day_range_runs_from_8_to_22_by_the_minute():
    out = demo.net_worth("1D")
    assert out.intraday and len(out.points) == 85
    assert out.points[0].t == dt.datetime(2026, 12, 6, 8, 0, tzinfo=demo.TZ)
    assert out.points[-1].t == dt.datetime(2026, 12, 6, 22, 0, tzinfo=demo.TZ)
    assert out.summary is not None and out.summary.added is None


def test_longer_ranges_are_by_day_and_end_now():
    out = demo.net_worth("6M")
    assert not out.intraday and len(out.points) == 181
    assert out.points[0].t.date() == dt.date(2026, 6, 9)
    assert out.points[-1].t == demo.NOW  # today's value is from live prices
    assert out.points[-2].t.date() == dt.date(2026, 12, 5)
    # the sample data is fixed: the same numbers on every call and in every process
    assert out.points[0].value == pytest.approx(12_075.77, abs=0.01)


def test_the_sample_history_starts_at_zero_the_day_before_the_first_buy():
    out = demo.net_worth("All")
    first_buy = dt.date(2026, 12, 6) - dt.timedelta(days=1100)
    assert (out.points[0].t.date(), out.points[0].value) == (first_buy - dt.timedelta(days=1), 0)
    assert out.summary is not None
    # everything it is worth is either money added or gain: the rules hold on the sample
    paid = demo.positions("All").paid
    assert paid is not None and out.summary.added == pytest.approx(paid)
    assert out.summary.change == pytest.approx(WORTH)
    assert 0 < out.summary.performance_pct < 100
    assert demo.net_worth("5Y").summary == out.summary  # the account is three years old


def test_the_positions_are_the_mockups():
    out = demo.positions("6M")
    assert [(r.name, r.ticker, round(r.value or 0)) for r in out.positions] == [
        ("Bitcoin", "BTC", 4900),
        ("Nvidia", "NVDA", 4200),
        ("Alphabet", "GOOGL", 3100),
        ("AMD", "AMD", 2600),
        ("Palantir", "PLTR", 2300),
        ("CrowdStrike", "CRWD", 2100),
        ("TSMC", "TSM", 1900),
        ("Gold miners ETF", "GDX", 1200),
        ("SpaceX", "SPCX", 900),
        ("Anthropic", "ANT", 700),
        ("Interactive Brokers", "IBKR", 100),
    ]
    assert out.net_worth == pytest.approx(WORTH)
    assert out.no_price == []
    assert sum(r.share_pct or 0 for r in out.positions) == pytest.approx(100)
    assert all(len(r.spark) >= 2 and r.paid and r.moved is not None for r in out.positions)
    assert [(p.label, round(p.value)) for p in out.by_kind] == [
        ("Companies", 17_900),
        ("Bitcoin", 4900),
        ("Funds", 1200),
    ]
    # the coins are their own part, and one line is held on Xetra in euros
    assert [(p.label, round(p.share_pct), p.members) for p in out.by_currency][1:] == [
        ("Bitcoin", 20, ["Bitcoin"]),
        ("Euro", 9, ["CrowdStrike"]),
    ]
    assert out.by_currency[0].label == "US dollar"
    assert out.concentration is not None
    assert out.concentration.three_largest == ["Bitcoin", "Nvidia", "Alphabet"]
    assert out.concentration.equal_positions == pytest.approx(7.775, abs=0.001)


def test_the_sample_wallet_is_the_mockups_bitcoin_page():
    out = demo.position("BTC", "6M")
    assert out is not None
    assert (out.name, out.ticker, out.kind) == ("Bitcoin", "BTC", "bitcoin")
    assert out.value == pytest.approx(COINS)
    assert out.price == pytest.approx(80_065)
    assert out.shares == pytest.approx(0.0612, abs=0.00005)
    assert [line.where for line in out.lines] == ["Wallet"]
    # 38 weekly arrivals, the latest two days before the sample evening
    assert out.buys_count == 38
    assert out.buys[0].day == dt.date(2026, 12, 4)
    assert out.buys[1].day == dt.date(2026, 11, 27)
    assert out.buys[-1].day == dt.date(2026, 12, 4) - dt.timedelta(weeks=37)
    # two of them carry a cost that was typed in, all the others the day's estimate
    assert [(b.cost, b.typed_in) for b in out.buys[:4]] == [
        (115.66, False),
        (118.0, True),
        (115.66, False),
        (117.5, True),
    ]
    assert sum(b.typed_in for b in out.buys) == 2
    assert out.paid == pytest.approx(36 * 115.66 + 118.0 + 117.5)
    assert out.gain == pytest.approx(COINS - (out.paid or 0))
    amount, money, average = out.stack
    assert amount.value == pytest.approx(out.shares) and len(amount.trend) == 8
    assert amount.trend == sorted(amount.trend)  # coins only ever arrived
    assert money.value == pytest.approx(out.paid)
    assert average.value == pytest.approx(out.average_buy_price)
    assert (amount.change or 0) > 0 and (money.change or 0) > 0
    day = demo.position("BTC", "1D")
    assert day is not None and day.intraday and len(day.points) == 85
    # the Market board's Bitcoin tile is the same price in dollars at the board's rate
    assert out.priced_from == "BTC-USD.CC"


def test_the_sample_buys_are_the_mockups():
    out = demo.position("US67066G1040", "6M")
    assert out is not None
    assert (out.name, out.shares, out.buys_count, out.price) == ("Nvidia", 28, 4, 150)
    assert [(b.day, b.shares) for b in out.buys] == [
        (dt.date(2026, 10, 27), 4),  # 40 days back
        (dt.date(2026, 7, 9), 8),
        (dt.date(2025, 10, 12), 8),
        (dt.date(2024, 6, 19), 8),  # 900 days back
    ]
    assert out.average_buy_price == pytest.approx((out.paid or 0) / 28)
    assert [line.where for line in out.lines] == ["Nasdaq"]
    assert out.points[-1].value == pytest.approx(150)
    day = demo.position("US67066G1040", "1D")
    assert day is not None and day.intraday and len(day.points) == 85
    assert demo.position("US0000000000", "6M") is None


def test_sample_positions_of_one_kind_move_together_as_in_the_mockup():
    together = demo.positions("1Y").together
    assert together is not None
    value = {
        (a, b): together.matrix[i][j]
        for i, a in enumerate(together.tickers)
        for j, b in enumerate(together.tickers)
    }
    assert value["NVDA", "NVDA"] is None
    assert (value["NVDA", "AMD"] or 0) > 0.7  # chip makers move almost as one
    assert (value["PLTR", "CRWD"] or 0) > 0.7
    assert 0.45 < (value["NVDA", "GOOGL"] or 0) < 0.7
    assert (value["GDX", "NVDA"] or 0) < 0.25  # the gold miners fund moves on its own
    assert abs(value["BTC", "NVDA"] or 0) < 0.25  # and so does Bitcoin, most of all
    assert together.least == "Bitcoin"
    assert set(together.most) <= {"Nvidia", "AMD", "TSMC", "Palantir", "CrowdStrike", "Anthropic"}


def test_sample_runs_give_every_source_a_status():
    out = demo_system()
    by_id = {s.id: s for s in out.sources}
    assert all(s.status == "ok" for s in out.sources)
    assert by_id["eodhd"].used_today == "59 runs · 1,069 calls"
    assert by_id["ibkr_flex"].used_today == "1 run · 1 call"
    assert by_id["bitcoin_node"].used_today == "56 runs · 56 calls"
    assert by_id["claude"].used_today.startswith("3 runs · $0.")
    # the mockup's 14-day strips: EODHD slow on three days and failed on one, IBKR late once
    strip = [d.status for d in by_id["eodhd"].days]
    assert [i for i, s in enumerate(strip) if s == "warning"] == [3, 6, 13]
    assert [i for i, s in enumerate(strip) if s == "failed"] == [10]
    assert [i for i, d in enumerate(by_id["ibkr_flex"].days) if d.status == "warning"] == [9]
    assert 0 < out.claude_cost_month_usd < 5
    assert not out.claude_test_available


def test_sample_runs_read_like_the_mockups_list():
    out = demo_system()
    first = out.runs[0]
    assert (first.label, first.result, first.repeats) == ("Price refresh", "19 symbols priced", 55)
    assert first.at == dt.datetime(2026, 12, 6, 22, 0, tzinfo=demo.TZ)
    labels = {r.label for r in out.runs}
    assert {
        "Link news",
        "IBKR Flex report",
        "Read a report, CrowdStrike",
        "Database backup",
    } <= labels
    read = next(r for r in out.runs if r.job == "read_report")
    assert (read.cost_usd, read.duration_ms, read.model) == (0.84, 570_000, "claude-sonnet-5-5")
    assert all(r.at <= demo.NOW for r in out.runs)


def test_sample_keys_are_set_and_show_the_mockups_endings():
    by_name = {s.field.name: s for s in demo.secrets()}
    assert all(s.is_set for s in by_name.values())
    assert by_name["eodhd_api_key"].ending == "3f9a"
    assert by_name["ibkr_flex_token"].ending == "71c2"
    assert by_name["wallet_public_key"].ending == "k9w2"


# --- the market (Market.dc.html) ---


def test_the_board_shows_the_mockups_levels_with_the_moment_they_are_from():
    out = demo.market("1M")
    assert [(t.name, t.value) for t in out.board] == [
        ("S&P 500", pytest.approx(6912)),
        ("Nasdaq 100", pytest.approx(25480)),
        ("World", pytest.approx(4318)),
        ("Europe", pytest.approx(592)),
        ("EUR / USD", pytest.approx(1.164)),
        ("Gold", pytest.approx(3100)),
        ("Silver", pytest.approx(36.40)),
        ("Oil (Brent)", pytest.approx(68.20)),
        ("Bitcoin", pytest.approx(93196)),
    ]
    assert out.as_of == demo.NOW
    board = {t.id: t for t in out.board}
    friday = dt.datetime(2026, 12, 4, 22, 0, tzinfo=demo.TZ)
    # the demo clock stands on a Sunday: exchanges closed on Friday, Bitcoin trades
    assert (board["sp500"].as_of, board["sp500"].daily, board["sp500"].live) == (
        friday,
        False,
        False,
    )
    assert board["bitcoin"].live and board["bitcoin"].as_of == demo.NOW - dt.timedelta(minutes=1)
    # daily values only, and Brent three trading days behind
    assert board["gold"].daily and board["gold"].as_of == dt.datetime(2026, 12, 4, tzinfo=demo.TZ)
    assert board["brent"].daily and board["brent"].as_of == dt.datetime(2026, 12, 1, tzinfo=demo.TZ)
    assert all(t.change_pct is not None and len(t.spark) > 1 for t in out.board)
    day = {t.id: t for t in demo.market("1D").board}
    assert len(day["sp500"].spark) == 30 and len(day["gold"].spark) == 2


def test_the_sectors_are_the_mockups_eleven_and_technology_moves_like_the_nasdaq():
    out = demo.market("6M")
    assert len(out.sectors) == 11 and all(s.change_pct is not None for s in out.sectors)
    nasdaq = next(t for t in out.board if t.id == "nasdaq100")
    assert out.sectors[0].name == "Technology"
    assert out.sectors[0].change_pct == pytest.approx(nasdaq.change_pct)
    assert out.sectors_as_of == dt.datetime(2026, 12, 4, 22, 0, tzinfo=demo.TZ)


def test_rates_and_inflation_are_the_mockups_three_years():
    us, euro = demo.market("1M").rates
    assert next(x.month for x in us.months) == dt.date(2024, 1, 1)
    assert [x.month for x in us.months][-1] == dt.date(2026, 12, 1)
    # the mockup's steps: the month the rate changed in and the new rate
    # for the United States the target range, a quarter point wide
    us_rate = [(x.rate_low, x.rate) for x in us.months]
    assert (us_rate[0], us_rate[8], us_rate[9], us_rate[12], us_rate[29], us_rate[35]) == (
        (5.25, 5.5), (5.25, 5.5), (4.75, 5.0), (4.25, 4.5), (3.5, 3.75), (3.5, 3.75),
    )  # fmt: skip
    assert us.rate is not None and us.rate_low is not None
    assert (us.rate_low.value, us.rate.value) == (3.5, 3.75)
    assert euro.rate_low is None and all(x.rate_low is None for x in euro.months)
    euro_rate = [x.rate for x in euro.months]
    assert (euro_rate[0], euro_rate[5], euro_rate[17], euro_rate[35]) == (4.0, 3.75, 2.0, 2.0)
    # inflation ends where the mockup says: 2.6 % and 2.1 %; the US one is worked out
    # from a price index, as with the real source
    assert us.inflation is not None and us.inflation.value == pytest.approx(2.6)
    assert euro.inflation is not None and euro.inflation.value == pytest.approx(2.1)
    assert us.months[0].inflation == pytest.approx(3.05, abs=0.01)
    assert all(x.inflation is not None for x in [*us.months, *euro.months])
    assert us.rate is not None and (us.rate.value, us.rate.day) == (3.75, dt.date(2026, 12, 4))


def test_the_economy_rows_are_the_mockups():
    (block,) = demo.market("1M").economy
    jobless, mood = block.rows
    assert jobless.latest is not None and jobless.latest.value == pytest.approx(4.4)
    assert mood.latest is not None and mood.latest.value == pytest.approx(71)
    assert len(jobless.spark) == len(mood.spark) == 36
    assert jobless.spark[0] == pytest.approx(3.9, abs=0.08)  # 3.9 with the mockup's noise
    assert jobless.change_on_year == pytest.approx(jobless.spark[-1] - jobless.spark[-13])
    assert mood.change_on_year == pytest.approx(mood.spark[-1] - mood.spark[-13])


# --- company figures (Position.dc.html) ---

NVIDIA, ALPHABET, SPACEX, BROKER = "US67066G1040", "US02079K3059", "US84615Q1031", "US45841N1072"
TSMC, ANTHROPIC, FUND = "US8740391003", "US03703U1079", "US92189F1066"


def figure_rows(isin: str) -> dict[str, figures.FigureRow]:
    out = demo.figures(isin)
    assert out is not None
    return {row.id: row for block in out.blocks for row in block.rows}


def test_the_key_figures_are_the_mockups():
    out = demo.figures(NVIDIA)
    assert out is not None
    assert (out.available, out.quarter_end, out.filed, out.quarters, out.currency) == (
        True,
        dt.date(2026, 9, 30),
        dt.date(2026, 11, 19),
        8,
        "USD",
    )
    r = figure_rows(NVIDIA)
    # the mockup's Nvidia: revenue $39.0bn (+58.0%), margins 72 / 61 / 52 / 53, research 9%,
    # cash $60.0bn, debt $15.0bn, market value $3.60tn
    assert r["revenue_quarter"].value == pytest.approx(39e9)
    assert r["revenue_quarter"].change is not None
    assert r["revenue_quarter"].change.value == pytest.approx(58.0)
    assert [round(r[name].value or 0, 6) for name in (
        "gross_margin", "operating_margin", "net_margin", "fcf_margin", "research_share",
    )] == [72, 61, 52, 53, 9]  # fmt: skip
    assert r["operating_income"].value == pytest.approx(39e9 * 0.61)
    assert r["free_cash_flow"].value == pytest.approx(39e9 * 0.53)
    assert r["capital_spending"].value == pytest.approx(39e9 * 0.03)
    assert (r["cash"].value, r["debt"].value, r["net_cash"].value) == (
        pytest.approx(60e9),
        pytest.approx(15e9),
        pytest.approx(45e9),
    )
    # the sample company reports its own total of cash and investments, of which two
    # fifths are cash: the row shows the total
    nvidia = demo.company(NVIDIA)
    assert nvidia is not None
    assert nvidia.figures["cash"][-1].value == pytest.approx(24e9)
    assert nvidia.figures["cash_and_investments"][-1].value == pytest.approx(60e9)
    # current assets for one dollar due within a year: 1.5 + 3 x 60 / (60 + 15 + 39),
    # and 7% more in the eighth quarter
    assert r["current_ratio"].value == pytest.approx((1.5 + 3 * 60 / 114) * 1.07)
    assert r["market_value"].value == pytest.approx(3600e9)
    # 12 months are the sum of the mockup's last four quarters
    assert r["revenue_12m"].value == pytest.approx(sum(r["revenue_quarter"].trend[4:]))
    assert r["ps"].value == pytest.approx(3600e9 / (r["revenue_12m"].value or 0))
    # six years of sample prices carry a 5-year average
    assert r["pe"].change is not None and r["pe"].change.kind == "average"
    assert all(len(row.trend) == 8 for row in r.values() if row.id != "your_dividends")
    assert r["your_dividends"].change is not None
    assert r["your_dividends"].change.note == "before tax"


def test_a_watched_company_has_key_figures_like_a_held_one():
    microsoft = figure_rows("US5949181045")
    assert microsoft["revenue_quarter"].value == pytest.approx(78e9)
    assert microsoft["market_value"].value == pytest.approx(3300e9)
    assert microsoft["current_ratio"].value is not None
    assert "your_dividends" not in microsoft  # nothing is received on what is only watched
    assert all(len(row.trend) == 8 for row in microsoft.values())
    asml = demo.figures("USN070592100")  # reports like TSMC: no quarterly figures
    assert asml is not None and (asml.available, asml.blocks) == (False, [])


def test_the_known_gaps_are_gaps_in_the_sample_data_too():
    for isin in (TSMC, ANTHROPIC, FUND):
        out = demo.figures(isin)
        assert out is not None and (out.available, out.blocks) == (False, [])
    assert demo.figures("US0000000000") is None
    alphabet = figure_rows(ALPHABET)
    assert alphabet["gross_margin"].value is None
    assert alphabet["operating_margin"].value == pytest.approx(32)
    broker = figure_rows(BROKER)
    missing = [id_ for id_, row in broker.items() if row.value is None]
    assert missing == [
        "operating_income", "net_income", "gross_margin", "operating_margin", "net_margin",
        "fcf_margin", "research_share", "capital_spending", "free_cash_flow", "fcf_per_share",
        "debt", "net_cash", "current_ratio", "pe", "p_fcf", "ev_oi", "fcf_yield",
    ]  # fmt: skip
    assert broker["revenue_quarter"].value == pytest.approx(1.4e9)
    # SpaceX has reported on four quarters, two and two: no 12 months, no valuation
    spacex = demo.figures(SPACEX)
    assert spacex is not None and spacex.quarters == 4
    rows = figure_rows(SPACEX)
    assert len(rows["revenue_quarter"].trend) == 4
    assert rows["revenue_quarter"].change is not None
    assert rows["revenue_quarter"].change.value == pytest.approx(38.0)
    assert rows["gross_margin"].value is None
    for name in ("revenue_12m", "pe", "ps", "fcf_yield", "buybacks_12m", "dividend_yield"):
        assert rows[name].value is None, name


def test_company_sizes_follow_the_sample_market_values():
    book = demo.portfolio()
    assert {s.name: book.size(s.isin) for s in demo._SAMPLES} == {
        "Nvidia": "Above $1tn",
        "Alphabet": "Above $1tn",
        "AMD": "$200bn to $1tn",
        "Palantir": "$200bn to $1tn",
        "CrowdStrike": "Below $200bn",
        "TSMC": None,
        "Gold miners ETF": "Not a company",
        "SpaceX": "$200bn to $1tn",
        "Anthropic": None,
        "Interactive Brokers": "Below $200bn",
    }
    out = demo.positions("6M")
    assert [p.label for p in out.by_size] == [
        "Above $1tn",
        "Not a company",
        "$200bn to $1tn",
        "Not available",
        "Below $200bn",
    ]
    assert out.by_size[1].members == ["Bitcoin", "Gold miners ETF"]
    assert out.by_size[3].members == ["TSMC", "Anthropic"]


def test_a_line_held_outside_the_us_has_its_size_from_the_main_listing_in_dollars():
    book = demo.portfolio()
    isin = "US22788C1053"
    (line,) = book.lines_of(isin)
    assert (line.where, line.currency, line.price_symbol) == ("Xetra", "EUR", "45C.XETRA")
    paper = book.papers[isin]
    assert (paper.main_symbol, paper.main_currency) == ("CRWD.US", "USD")
    dollars = book.prices("CRWD.US")[-1][1]
    euros = book.prices("45C.XETRA")[-1][1]
    assert dollars != pytest.approx(euros)
    # the sample market value of 90 billion dollars: shares out times the dollar price
    assert book.market_value(isin) == pytest.approx(book.shares_outstanding[isin] * dollars)
    assert book.market_value(isin) == pytest.approx(90e9)
    assert book.size(isin) == "Below $200bn"
    page = demo.position(isin, "6M")
    assert page is not None
    assert (page.size, page.priced_from) == ("Below $200bn", "CRWD.US")
    assert [(held.symbol, held.where, held.currency) for held in page.lines] == [
        ("45C", "Xetra", "EUR")
    ]
    assert page.value == pytest.approx(2100)


def test_sectors_and_countries_come_from_the_codes_through_the_one_table():
    book = demo.portfolio()
    assert {s.name: (book.sector(s.isin), book.country(s.isin)) for s in demo._SAMPLES} == {
        "Nvidia": ("Technology", "United States"),
        "Alphabet": ("Technology", "United States"),
        "AMD": ("Technology", "United States"),
        "Palantir": ("Technology", "United States"),
        "CrowdStrike": ("Technology", "United States"),
        "TSMC": ("Technology", "Taiwan"),
        "Gold miners ETF": ("Not a company", "Not a company"),
        "SpaceX": ("Industrials", "United States"),
        "Anthropic": ("Technology", "United States"),
        "Interactive Brokers": ("Financials", "United States"),
    }
    out = demo.positions("6M")
    assert [(p.label, round(p.share_pct, 1)) for p in out.by_sector] == [
        ("Technology", 70.4),
        ("Not a company", 25.4),  # Bitcoin and the fund
        ("Industrials", 3.8),
        ("Financials", 0.4),
    ]
    assert [(p.label, round(p.share_pct, 1)) for p in out.by_country] == [
        ("United States", 66.7),
        ("Not a company", 25.4),
        ("Taiwan", 7.9),
    ]
    assert out.largest_sector == out.by_sector[0]
    assert sum(p.share_pct for p in out.by_sector) == pytest.approx(100)
    rows = {row.name: row.sector for row in out.positions}
    assert (rows["Nvidia"], rows["Gold miners ETF"]) == ("Technology", None)
    page = demo.position("US8740391003", "6M")
    assert page is not None and (page.sector, page.country) == ("Technology", "Taiwan")


def test_one_sample_read_is_from_the_announcement_while_its_report_is_not_filed():
    early = {
        c.name: c.reads[0].results_day
        for c in demo.reports_book().companies
        if c.reads and c.reads[0].report_day is None
    }
    assert early == {"CrowdStrike": dt.date(2026, 12, 2)}  # out four days ago
    out = reports.read(demo.reports_book(), "US22788C1053")
    assert out is not None and out.available
    assert (out.results_out, out.report_filed, out.report_url) == (
        dt.date(2026, 12, 2),
        None,
        None,
    )
    assert out.results_url is not None
    older = reports.read(demo.reports_book(), "US67066G1040")
    assert older is not None and older.report_filed == dt.date(2026, 11, 19)


# --- what the Claude jobs would have stored ---


def test_coming_up_shows_the_sample_dates_by_week_with_the_heavy_positions_marked():
    out = briefing.coming_up(demo.portfolio(), demo.briefing())
    assert out.available and len(out.weeks) == 12
    assert out.weeks[0].start == dt.date(2026, 12, 7)  # the sample evening is a Sunday
    events = [event for week in out.weeks for event in week.events]
    assert [(e.day.isoformat(), e.time, e.name, e.type) for e in events][:3] == [
        ("2026-12-09", "20:00", "United States: rate decision", "Big picture"),
        ("2026-12-17", "14:15", "Euro area: rate decision", "Big picture"),
        ("2027-01-14", None, "TSMC", "Earnings"),
    ]
    # above a tenth of net worth, which Bitcoin is part of
    assert [e.name for e in events if e.heavy] == ["Alphabet", "AMD", "Nvidia"]
    assert all(e.weight_pct is None for e in events if e.type == "Big picture")
    assert [(n.name, n.watched) for n in out.not_announced] == [
        ("Anthropic", False), ("SpaceX", False), ("Tesla", True),
    ]  # fmt: skip
    # what is watched has its dates there too, without a weight
    assert [(e.name, e.day.isoformat(), e.weight_pct) for e in events if e.watched] == [
        ("ASML Holding", "2027-01-19", None),
        ("Microsoft", "2027-01-26", None),
    ]


def test_the_economy_calendar_has_the_six_dates_with_one_not_announced():
    out = briefing.calendar(demo.briefing())
    assert out.available
    assert [(r.day and r.day.isoformat(), r.time, r.name, r.region) for r in out.rows] == [
        ("2026-12-09", "20:00", "Rate decision", "United States"),
        ("2026-12-10", "14:30", "Inflation", "United States"),
        ("2026-12-17", "14:15", "Rate decision", "Euro area"),
        ("2026-12-17", "11:00", "Inflation", "Euro area"),
        ("2026-12-18", "16:00", "Consumer mood", "United States"),
        (None, None, "Unemployment", "United States"),
    ]
    assert [r.decision for r in out.rows] == [True, False, True, False, False, False]


def test_the_sample_news_goes_to_the_overview_the_market_page_and_the_positions():
    book, sample = demo.portfolio(), demo.briefing()
    overview = briefing.news(book, sample)
    assert [(n.tag, n.big_picture) for n in overview.items] == [
        ("Company", False), ("Rates", True), ("Company", False),
        ("Energy", True), ("Company", False), ("Currencies", True),
    ]  # fmt: skip
    market = briefing.news(book, sample, everything_only=True, limit=briefing.MARKET_ITEMS)
    assert [n.tag for n in market.items] == ["Rates", "Energy", "Currencies"]
    nvidia = briefing.news(book, sample, isin="US67066G1040", limit=briefing.POSITION_ITEMS)
    assert [[p.name for p in n.positions] for n in nvidia.items] == [["AMD", "Nvidia"], ["Nvidia"]]
    assert all(n.what and n.why and n.source for n in overview.items)


def test_the_reports_page_counts_the_sample_reads():
    page = reports.page(demo.reports_book())
    assert (page.season.companies, page.season.read) == (12, 9)  # nine held, three watched
    assert (page.season.with_guidance, page.season.kept) == (6, 5)
    assert page.season.next is not None and page.season.next.name == "TSMC"
    assert page.season.next_day == dt.date(2027, 1, 14)
    lanes = {lane.name: lane for lane in page.lanes}
    assert [lane.name for lane in page.lanes][:3] == ["Nvidia", "Alphabet", "AMD"]  # by weight
    assert {name: lane.word for name, lane in lanes.items()} == {
        "Nvidia": "more", "Alphabet": "none", "AMD": "as_said", "Palantir": "more",
        "CrowdStrike": "more", "TSMC": None, "SpaceX": "short", "Anthropic": None,
        "Interactive Brokers": "none",
        "Microsoft": "as_said", "ASML Holding": None, "Tesla": "none",
    }  # fmt: skip
    # the watched companies come after everything held, and nothing of them needs shares
    assert [lane.name for lane in page.lanes if lane.watched] == [
        "Microsoft", "ASML Holding", "Tesla",
    ]  # fmt: skip
    assert [lane.name for lane in page.lanes][9:] == ["Microsoft", "ASML Holding", "Tesla"]
    assert lanes["Microsoft"].share_pct is None and lanes["Microsoft"].position_eur is None
    assert lanes["Microsoft"].has_read and not lanes["ASML Holding"].has_read
    assert not lanes["TSMC"].has_read and lanes["TSMC"].last_report is None
    assert lanes["Nvidia"].next_day_pct is not None and lanes["Nvidia"].position_eur is not None
    assert lanes["SpaceX"].next_report.available and lanes["SpaceX"].next_report.day is None


def test_a_sample_read_fills_every_block_of_the_reports_page():
    out = reports.read(demo.reports_book(), "US67066G1040")
    assert out is not None and out.available
    assert out.period_end == dt.date(2026, 9, 30) and out.results_out == dt.date(2026, 11, 19)
    assert (out.word, [k.verdict for k in out.kept]) == ("more", ["above", "as_said"])
    assert out.reaction is not None and out.reaction.day == dt.date(2026, 11, 20)
    assert [row.label for row in out.numbers][:2] == ["Revenue, quarter", "Gross margin"]
    assert round(out.numbers[0].value or 0) == 39_000_000_000  # the key figures' revenue
    assert out.segments and out.customers is not None and out.money
    assert out.orders is None and out.guidance and len(out.outlook) == 6
    signed = reports.read(demo.reports_book(), "US02079K3059")  # a company that states them
    assert signed is not None and signed.orders is not None
    assert signed.orders.quarters == pytest.approx(1.6)
    assert len(out.reading) == 3 and out.connections
    assert len(out.history) == 8 and out.history[-1].verdict == "more"
    assert out.history_judged == 7  # the first of eight has no read before it
    assert out.next_report is not None and out.next_report.day == dt.date(2027, 2, 25)
    # what changed and the revenue bars follow from the same sample figures
    assert out.changed is not None and out.changed.revenue == pytest.approx(39e9)
    assert out.changed.revenue_on_year_pct == pytest.approx(58)
    assert out.changed.operating_margin == pytest.approx(61)
    assert [move.label for move in out.changed.guidance] == [
        "Next quarter revenue",
        "Next quarter gross margin",
    ]
    assert all(move.was_low is not None for move in out.changed.guidance)
    assert len(out.revenue_bars) == 8 and out.revenue_bars[-1].revenue == pytest.approx(39e9)
    early = reports.read(demo.reports_book(), "US22788C1053")  # the report is not filed yet
    assert early is not None and early.report_filed is None
    assert early.changed is not None and early.changed.revenue is not None
    assert len(early.revenue_bars) == 8
    # a company without figures has no read, a fund has no Reports page at all
    missing = reports.read(demo.reports_book(), "US8740391003")
    assert missing is not None and not missing.available
    assert reports.read(demo.reports_book(), "US92189F1066") is None


def test_the_sample_runs_show_what_claude_cost_per_day_and_job():
    out = demo_system()
    assert (out.claude_budget_usd, out.claude_cap_usd) == (200.0, 150.0)
    assert len(out.claude_cost_days) == 14 and out.claude_cost_days[-1].day == demo.NOW.date()
    reading = next(d for d in out.claude_cost_days if d.day == dt.date(2026, 12, 3))
    assert [p.label for p in reading.parts] == ["Read a report", "Link news"]  # dearest first
    assert reading.usd == pytest.approx(sum(p.usd for p in reading.parts))
