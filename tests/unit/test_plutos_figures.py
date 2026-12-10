"""The key figures of a company, hand-calculated on the made-up EDGAR samples.

The full sample company (`samples/README.md`) in millions: revenue 38,000, 42,000,
48,000 and 54,000 in its last four quarters and 34,000 a year before the latest; the
other figures are listed with each test.
"""

import datetime as dt
import json
from pathlib import Path

import httpx
import pytest

from plutos import figures, jobs, portfolio
from plutos.collectors import edgar, eodhd, flex
from plutos.config import Settings
from plutos.db.models import Instrument, Kind, Watched
from plutos.figures import Company, Point
from plutos.runs import RunHandle
from plutos.secrets import SecretStore
from plutos.web.api import create_app

SAMPLES = Path(__file__).parent / "samples"
M = 1_000_000
TODAY = dt.date(2026, 12, 7)
FULL, BROKER, YOUNG, NO_REVENUE = "0001045810", "0001381197", "0001181412", "0001535527"
TOTAL, PARTS = "0001652044", "0000002488"  # cash and investments as one line, as two
LATEST, YEAR_AGO = dt.date(2026, 7, 26), dt.date(2025, 7, 27)
PRICES = [
    (dt.date(2024, 1, 2), 60.0),
    (dt.date(2025, 7, 25), 100.0),  # the Friday before the quarter's end a year ago
    (dt.date(2026, 7, 24), 140.0),
    (dt.date(2026, 12, 7), 150.0),
]


def company(cik: str = FULL, **more) -> Company:
    """A sample company as the collector would have stored it."""
    found = edgar.filings(
        json.loads((SAMPLES / "edgar" / f"submissions_CIK{cik}.json").read_text())
    )
    facts = json.loads((SAMPLES / "edgar" / f"companyfacts_CIK{cik}.json").read_text())
    out = Company("US0000000001", Kind.COMPANY, TODAY, currency="USD", price_currency="USD")
    for value in edgar.figures(facts, edgar.latest_report(found)):
        out.figures.setdefault(value.figure, []).append(
            Point(value.start, value.end, float(value.value))
        )
    out.prices = PRICES
    for name, value in more.items():
        setattr(out, name, value)
    return out


def rows(out: figures.FiguresOut) -> dict[str, figures.FigureRow]:
    return {row.id: row for block in out.blocks for row in block.rows}


def change(row: figures.FigureRow) -> tuple[str, float | None, str]:
    assert row.change is not None
    value = row.change.value
    return row.change.kind, None if value is None else round(value, 2), row.change.tone


# --- the blocks ---


def test_the_card_has_its_six_blocks_and_their_rows():
    out = figures.build(company())
    assert (out.available, out.quarter_end, out.currency, out.quarters) == (
        True,
        LATEST,
        "USD",
        8,
    )
    assert [(b.title, b.column) for b in out.blocks] == [
        ("Growth", "Year on year"),
        ("Margins", "Year on year"),
        ("Cash", "Year on year"),
        ("Balance sheet", "Year on year"),
        ("Valuation", "5-year average"),
        ("Shares and payouts", "Year on year"),
    ]
    assert [[r.label for r in b.rows] for b in out.blocks] == [
        ["Revenue, quarter", "Revenue, 12 months", "Operating income", "Net income",
         "Earnings per share"],
        ["Gross margin", "Operating margin", "Net margin", "Free cash flow margin",
         "Research, share of revenue"],
        ["Operating cash flow", "Capital spending", "Free cash flow", "Stock-based pay",
         "Free cash flow per share"],
        ["Cash and investments", "Debt", "Net cash", "Current ratio"],
        ["Price to earnings", "Price to sales", "Price to free cash flow",
         "Company value to operating income", "Free cash flow yield"],
        ["Market value", "Shares outstanding", "Buybacks, 12 months", "Dividend yield",
         "Your dividends, 12 months"],
    ]  # fmt: skip


def test_growth_is_the_latest_quarter_against_the_one_a_year_before():
    r = rows(figures.build(company()))
    # revenue: 54,000 against 34,000 = +58.82%
    assert r["revenue_quarter"].value == 54000 * M
    assert change(r["revenue_quarter"]) == ("percent", 58.82, "up")
    assert [v / M for v in r["revenue_quarter"].trend] == [
        24000, 26000, 30000, 34000, 38000, 42000, 48000, 54000,
    ]  # fmt: skip
    # 12 months: 38,000 + 42,000 + 48,000 + 54,000 = 182,000,
    # a year before 24,000 + 26,000 + 30,000 + 34,000 = 114,000: +59.65%
    assert r["revenue_12m"].value == 182000 * M
    assert change(r["revenue_12m"]) == ("percent", 59.65, "up")
    # ten quarters give seven 12-month sums
    assert [v / M for v in r["revenue_12m"].trend] == [
        92000, 102000, 114000, 128000, 144000, 162000, 182000,
    ]  # fmt: skip
    assert (r["operating_income"].value, r["net_income"].value) == (32400 * M, 27000 * M)
    assert change(r["net_income"]) == ("percent", 58.82, "up")  # 27,000 against 17,000
    # earnings per share: 1.12 against 0.69 = +62.32%; no fourth quarters in the trend
    assert r["eps"].value == 1.12
    assert change(r["eps"]) == ("percent", 62.32, "up")
    assert r["eps"].trend == [0.48, 0.61, 0.69, 0.78, 0.99, 1.12]


def test_margins_are_shares_of_the_quarters_revenue_and_change_in_points():
    r = rows(figures.build(company()))
    # gross: 40,500 / 54,000 = 75.0%, a year before 24,820 / 34,000 = 73.0%
    assert r["gross_margin"].value == pytest.approx(75.0)
    assert change(r["gross_margin"]) == ("points", 2.0, "up")
    # operating 32,400 / 54,000 = 60% and 20,400 / 34,000 = 60%: unchanged
    assert r["operating_margin"].value == pytest.approx(60.0)
    assert change(r["operating_margin"]) == ("points", 0.0, "flat")
    assert r["net_margin"].value == pytest.approx(50.0)
    # free cash flow: (28,000 - 1,400) / 54,000 = 49.26%, a year before
    # (18,000 - 900) / 34,000 = 50.29%: -1.03 points
    assert r["fcf_margin"].value == pytest.approx(49.259, abs=0.001)
    assert change(r["fcf_margin"]) == ("points", -1.03, "down")
    # research 5,400 / 54,000 = 10% both times; a row without good or bad
    assert r["research_share"].value == pytest.approx(10.0)
    assert change(r["research_share"]) == ("points", 0.0, "flat")


def test_cash_figures_come_from_the_single_quarters():
    r = rows(figures.build(company()))
    assert r["operating_cash_flow"].value == 28000 * M
    assert change(r["operating_cash_flow"]) == ("percent", 55.56, "up")  # against 18,000
    assert r["capital_spending"].value == 1400 * M
    assert change(r["capital_spending"]) == ("percent", 55.56, "flat")  # against 900
    assert r["free_cash_flow"].value == 26600 * M
    assert change(r["free_cash_flow"]) == ("percent", 55.56, "up")  # against 17,100
    assert r["stock_pay"].value == 2700 * M
    # per share: 26,600 / 24,100 = 1.1037, a year before 17,100 / 24,350 = 0.7023
    assert r["fcf_per_share"].value == pytest.approx(1.10373, abs=1e-5)
    assert change(r["fcf_per_share"]) == ("percent", 57.17, "up")


def test_the_balance_sheet_is_the_quarters_last_day():
    r = rows(figures.build(company()))
    assert (r["cash"].value, r["debt"].value, r["net_cash"].value) == (
        22000 * M,
        10000 * M,
        12000 * M,
    )
    assert change(r["cash"]) == ("percent", 57.14, "up")  # against 14,000
    assert change(r["debt"]) == ("percent", 17.65, "flat")  # against 8,500
    assert change(r["net_cash"]) == ("percent", 118.18, "up")  # against 14,000 - 8,500
    # current assets of 66,000 for 22,000 due within a year; 49,000 for 14,000 a year before
    assert r["current_ratio"].value == 3.0
    assert (r["current_ratio"].unit, r["current_ratio"].label) == ("times", "Current ratio")
    assert change(r["current_ratio"]) == ("percent", -14.29, "flat")
    assert r["current_ratio"].trend[-2:] == [3.1, 3.0]


def test_cash_and_investments_are_as_wide_as_the_company_reports_them():
    # its own total of cash and short-term investments: 98,000, of which 56,000 are cash
    total = rows(figures.build(company(TOTAL)))
    assert (total["cash"].label, total["cash"].value) == ("Cash and investments", 98000 * M)
    assert total["net_cash"].value == (98000 - 125000) * M
    # cash and short-term investments as two lines: 6,800 + 2,200
    parts = figures.build(company(PARTS))
    assert rows(parts)["cash"].value == 9000 * M
    # a quarter with only one of the two lines has no sum: no trend point, and nothing
    # is made of the cash alone
    assert [v / M for v in rows(parts)["cash"].trend] == [7000, 5500, 6000, 7200, 7900, 9000]
    # neither a total nor investments: the cash is all there is
    alone = rows(figures.build(company()))
    assert alone["cash"].value == 22000 * M
    # no figure for one side of the ratio: no ratio
    assert empty(rows(figures.build(company(BROKER)))["current_ratio"])
    assert empty(total["current_ratio"])


def test_valuation_sets_todays_market_value_against_the_last_twelve_months():
    r = rows(figures.build(company()))
    # market value today: 150 a share x 24,100 million shares = 3,615,000 million;
    # at the quarter's end a year before 100 x 24,350 = 2,435,000: +48.46%
    worth = 150 * 24100 * M
    assert r["market_value"].value == worth
    assert change(r["market_value"]) == ("percent", 48.46, "up")
    # the trend ends with today's value, after the quarter ends at their own prices
    assert r["market_value"].trend[-3:] == [100 * 24250 * M, 100 * 24200 * M, worth]
    # earnings of 12 months: 19,000 + 21,000 + 24,000 + 27,000 = 91,000
    assert r["pe"].value == pytest.approx(3615000 / 91000)
    assert r["ps"].value == pytest.approx(3615000 / 182000)
    # free cash flow of 12 months: 19,000 + 20,900 + 23,800 + 26,600 = 90,300
    assert r["p_fcf"].value == pytest.approx(3615000 / 90300)
    assert r["fcf_yield"].value == pytest.approx(90300 / 3615000 * 100)
    # company value: market value less net cash of 12,000, against operating income of
    # 22,800 + 25,200 + 28,800 + 32,400 = 109,200
    assert r["ev_oi"].value == pytest.approx((3615000 - 12000) / 109200)
    # ten quarters are no five years
    for name in ("pe", "ps", "p_fcf", "ev_oi", "fcf_yield"):
        assert r[name].change is None


def test_shares_and_payouts():
    paid = [(dt.date(2026, 9, 30), 0.5), (dt.date(2026, 3, 30), 0.4), (dt.date(2025, 12, 7), 9.0)]
    r = rows(figures.build(company(dividends=paid)))
    assert r["shares"].value == 24100 * M
    assert change(r["shares"]) == ("percent", -1.03, "flat")  # against 24,350
    # buybacks: 8,000 + 8,000 + 10,000 + 12,000 = 38,000, a year before 26,000
    assert r["buybacks_12m"].value == 38000 * M
    assert change(r["buybacks_12m"]) == ("percent", 46.15, "flat")
    # dividends paid in 12 months: 240 + 240 + 250 + 250 = 980 of 3,615,000 = 0.0271%
    assert r["dividend_yield"].value == pytest.approx(980 / 3615000 * 100)
    assert r["dividend_yield"].unit == "percent2"
    # what the owner received in the last 365 days; a year ago to the day is out
    yours = r["your_dividends"]
    assert (yours.value, yours.unit, yours.trend) == (pytest.approx(0.9), "euros", [])
    assert yours.change is not None and yours.change.note == "before tax"
    none = rows(figures.build(company()))["your_dividends"]
    assert none.value == 0 and none.change is not None
    assert none.change.note == "none received"


def test_a_watched_company_has_the_same_card_without_the_owners_dividends():
    held, watched = figures.build(company()), figures.build(company(held=False))
    assert "your_dividends" not in rows(watched)
    assert [b.id for b in watched.blocks] == [b.id for b in held.blocks]
    for mine, theirs in zip(held.blocks, watched.blocks, strict=True):
        assert theirs.rows == [row for row in mine.rows if row.id != "your_dividends"]


# --- what is not there ---


def empty(row: figures.FigureRow) -> bool:
    return row.value is None and row.change is None and row.trend == []


def test_a_figure_the_company_does_not_report_has_no_value():
    r = rows(figures.build(company(BROKER)))
    for name in (
        "operating_income", "net_income", "gross_margin", "operating_margin", "net_margin",
        "fcf_margin", "research_share", "capital_spending", "free_cash_flow", "fcf_per_share",
        "debt", "net_cash", "current_ratio", "pe", "p_fcf", "ev_oi", "fcf_yield", "buybacks_12m",
    ):  # fmt: skip
        assert empty(r[name]), name
    assert r["revenue_quarter"].value == 690 * M
    assert r["eps"].value == 0.69
    assert r["operating_cash_flow"].value == 3900 * M
    assert r["cash"].value == 5900 * M
    # dividends: 28 + 34 + 35 + 35 = 132 of 150 x 454 million shares
    assert r["dividend_yield"].value == pytest.approx(132 / (150 * 454) * 100)
    # the company with revenue under another tag has no revenue and nothing built on it
    r = rows(figures.build(company(NO_REVENUE)))
    for name in ("revenue_quarter", "revenue_12m", "gross_margin", "fcf_margin", "ps"):
        assert empty(r[name]), name
    assert r["operating_income"].value == -1 * M
    assert change(r["operating_income"]) == ("was", -70.0 * M, "up")  # a smaller loss
    assert r["free_cash_flow"].value == (640 - 140) * M


def test_a_company_with_four_quarters_shows_four():
    out = figures.build(company(YOUNG))
    r = rows(out)
    assert (out.quarters, out.quarter_end) == (4, dt.date(2026, 9, 30))
    assert [v / M for v in r["revenue_quarter"].trend] == [9000, 10000, 13000, 14500]
    assert change(r["revenue_quarter"]) == ("percent", 45.0, "up")  # against 10,000
    # two quarters, a gap, two quarters: no four in a row, so no 12 months
    for name in ("revenue_12m", "pe", "ps", "p_fcf", "ev_oi", "fcf_yield", "buybacks_12m"):
        assert empty(r[name]), name
    # cash flows only for the third quarters
    assert [v / M for v in r["operating_cash_flow"].trend] == [3000, 4500]
    assert change(r["operating_cash_flow"]) == ("percent", 50.0, "up")
    # cash only for the two quarters reported on: no year before
    assert r["cash"].value == 51000 * M and r["cash"].change is None


def test_no_figures_at_all_is_not_available_as_a_whole():
    nothing = Company("US0000000002", Kind.COMPANY, TODAY, prices=PRICES, price_currency="USD")
    out = figures.build(nothing)
    assert (out.available, out.blocks, out.quarter_end, out.quarters) == (False, [], None, 0)
    fund = company()
    fund.kind = Kind.FUND
    assert figures.build(fund).available is False  # company figures are for companies


def test_the_latest_quarter_decides_what_latest_means():
    # earnings per share stop a quarter before the rest (a fourth quarter): the row is
    # empty, it does not fall back on the quarter before
    full = company()
    full.figures["eps"] = full.figures["eps"][:-1]
    r = rows(figures.build(full))
    assert r["eps"].value is None and r["eps"].change is None
    assert r["eps"].trend == [0.48, 0.61, 0.69, 0.78, 0.99]  # the trend shows what there is


def test_without_a_price_in_the_figures_currency_nothing_is_valued():
    for other in ({"prices": []}, {"price_currency": "EUR"}, {"currency": "TWD"}):
        r = rows(figures.build(company(**other)))
        for name in ("market_value", "pe", "ps", "p_fcf", "ev_oi", "fcf_yield", "dividend_yield"):
            assert empty(r[name]), (other, name)
        assert r["revenue_quarter"].value == 54000 * M


# --- the rules by themselves ---


def quarter(year: int, q: int, value: float) -> Point:
    first = dt.date(year, 3 * q - 2, 1)
    after = dt.date(year + (q == 4), 3 * q % 12 + 1, 1)
    return Point(first, after - dt.timedelta(days=1), value)


def test_twelve_months_need_four_quarters_in_a_row():
    points = [quarter(2025, q, 10.0 * q) for q in (1, 2, 3, 4)] + [quarter(2026, 1, 50.0)]
    assert figures.twelve_months(points) == {
        dt.date(2025, 12, 31): 100.0,  # 10 + 20 + 30 + 40
        dt.date(2026, 3, 31): 140.0,  # 20 + 30 + 40 + 50
    }
    del points[2]  # the third quarter is missing: nothing adds up to a year
    assert figures.twelve_months(points) == {}
    assert figures.twelve_months([Point(None, dt.date(2025, 12, 31), 1.0)] * 4) == {}


def test_the_year_before_is_found_by_its_date():
    ends = [dt.date(2025, 7, 27), dt.date(2025, 10, 26), dt.date(2026, 4, 26)]
    assert figures.year_before(ends, dt.date(2026, 7, 26)) == dt.date(2025, 7, 27)  # 52 weeks
    assert figures.year_before(ends, dt.date(2026, 11, 1)) == dt.date(2025, 10, 26)  # 53 weeks
    assert figures.year_before(ends, dt.date(2027, 1, 31)) is None
    calendar = [dt.date(2024, 2, 29), dt.date(2025, 9, 30)]
    assert figures.year_before(calendar, dt.date(2025, 2, 28)) == dt.date(2024, 2, 29)
    assert figures.year_before(calendar, dt.date(2026, 9, 30)) == dt.date(2025, 9, 30)


def long_history(quarters: int = 24, earnings: float = 10.0) -> Company:
    """A company with years of quarters: revenue 100 and earnings as given a quarter,
    one share, a price of 400."""
    out = Company("US0000000003", Kind.COMPANY, TODAY, currency="USD", price_currency="USD")
    periods = [(y, q) for y in range(2019, 2027) for q in (1, 2, 3, 4)][-quarters - 1 : -1]
    out.figures = {
        "revenue": [quarter(y, q, 100.0) for y, q in periods],
        "net_income": [quarter(y, q, earnings) for y, q in periods],
        "shares": [Point(None, quarter(y, q, 0).end, 1.0) for y, q in periods],
    }
    out.prices = [(dt.date(2018, 1, 2), 200.0), (dt.date(2024, 9, 30), 400.0)]
    return out


def test_the_five_year_average_needs_five_years_of_quarters():
    r = rows(figures.build(long_history()))
    # sales of 12 months are 400. The price was 200 until 30 Sep 2024 and is 400 since:
    # the 20 quarter ends of the last five years hold 11 times 0.5 (31 Dec 2021 to
    # 30 Jun 2024) and 9 times 1.0, on average 0.725
    assert r["ps"].value == pytest.approx(1.0)
    assert change(r["ps"]) == ("average", 0.72, "flat")
    assert r["ps"].change is not None and r["ps"].change.value == pytest.approx(0.725)
    assert len(r["ps"].trend) == 8
    # earnings of 12 months are 40: the price is 10 times earnings, on average 7.25
    assert change(r["pe"]) == ("average", 7.25, "flat")
    # four years of quarters are not enough
    assert rows(figures.build(long_history(16)))["ps"].change is None


def test_a_price_cannot_be_set_against_a_loss():
    r = rows(figures.build(long_history(earnings=-5.0)))
    assert r["pe"].value == 0  # the page writes "none"
    assert r["pe"].trend == [] and r["pe"].change is None
    assert r["ps"].value == pytest.approx(1.0)


def test_how_a_change_is_worded():
    def one(unit, now, was, neutral=False):
        out = figures.year_on_year(unit, now, was, neutral=neutral)
        return None if out is None else (out.kind, out.value, out.tone)

    assert one("money", 150.0, 100.0) == ("percent", pytest.approx(50.0), "up")
    assert one("money", 50.0, 100.0) == ("percent", pytest.approx(-50.0), "down")
    assert one("money", 50.0, 100.0, neutral=True) == ("percent", pytest.approx(-50.0), "flat")
    assert one("money", 100.0, 100.0) == ("percent", 0.0, "flat")
    # a loss turned into a profit, and back: the earlier value says more than a percentage
    assert one("money", 20.0, -10.0) == ("was", -10.0, "up")
    assert one("per_share", -0.1, 0.3) == ("was", 0.3, "down")
    assert one("money", 0.0, 0.0) == ("none", None, "flat")
    assert one("money", 0.0, 5.0) == ("was", 5.0, "down")
    assert one("percent", 61.0, 59.5) == ("points", pytest.approx(1.5), "up")
    assert one("percent", 61.02, 61.0) == ("points", 0.0, "flat")
    assert one("percent2", 0.4, 0.5, neutral=True) == ("points", pytest.approx(-0.1), "flat")
    assert one("money", 5.0, None) is None  # no quarter a year before


# --- from the database, through the API ---

NVIDIA, ALPHABET, CROWDSTRIKE = "US67066G1040", "US02079K3059", "US22788C1053"
FUND, MUSTERWERK = "IE00BQQP9F84", "DE000MADEUP1"


async def no_wait(seconds: float) -> None:
    return None


@pytest.fixture
async def api(sessions, tmp_path, fake_eodhd, fake_edgar):
    """All three collectors have run on the samples; the API serves what they stored."""
    async with sessions() as session:
        await flex.store(session, flex.parse((SAMPLES / "flex_report.xml").read_bytes()))
    async with fake_eodhd.client() as http:
        client = eodhd.Client(http, fake_eodhd.key, RunHandle(1, jobs.PRICE_REFRESH))
        table = {(CROWDSTRIKE, "IBIS"): "45C.F"}
        await eodhd.refresh(sessions, client, table, with_history=True)
    async with fake_edgar.client() as http:
        asker = edgar.Client(http, fake_edgar.contact, lambda: None, no_wait)
        outcome = await edgar.collect(sessions, asker)
    assert outcome.unknown == ["MUSTERWERK AG"]
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend")
    app = create_app(settings, sessions, SecretStore(tmp_path))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://plutos.test") as client:
        yield client


async def test_the_position_page_gets_the_figures_the_collector_stored(api):
    body = (await api.get(f"/api/positions/{NVIDIA}/figures")).json()
    assert (body["available"], body["quarter_end"], body["filed"], body["currency"]) == (
        True,
        "2026-07-26",
        "2026-08-26",
        "USD",
    )
    r = {row["id"]: row for block in body["blocks"] for row in block["rows"]}
    assert r["revenue_quarter"]["value"] == 54000 * M
    assert r["revenue_quarter"]["change"] == {
        "kind": "percent",
        "value": pytest.approx(58.8235, abs=1e-4),
        "note": None,
        "tone": "up",
    }
    assert r["eps"]["value"] == 1.12
    # the main listing's latest quote in the price samples is 159.2 dollars
    assert r["market_value"]["value"] == pytest.approx(159.2 * 24100 * M)
    assert r["pe"]["value"] == pytest.approx(159.2 * 24100 / 91000)
    # the price samples hold some days only: no market value at the earlier quarter ends
    assert r["market_value"]["trend"] == [pytest.approx(159.2 * 24100 * M)]
    assert r["market_value"]["change"] is None
    # the sample broker report holds a dividend of Nvidia, but from more than a year ago
    assert r["your_dividends"]["change"]["kind"] == "note"

    crowdstrike = (await api.get(f"/api/positions/{CROWDSTRIKE}/figures")).json()
    r = {row["id"]: row for block in crowdstrike["blocks"] for row in block["rows"]}
    assert r["revenue_quarter"]["value"] is None and r["revenue_quarter"]["trend"] == []
    assert r["operating_income"]["value"] == -1 * M


async def test_a_watched_company_gets_its_key_figures_too(api, sessions, fake_edgar):
    amd = "US0079031078"
    async with sessions() as session:
        session.add(
            Instrument(
                isin=amd, name="AMD", kind=Kind.COMPANY, main_symbol="AMD.US", main_currency="USD"
            )
        )
        session.add(Watched(isin=amd, symbol="AMD.US", exchange="US", currency="USD"))
        await session.commit()
    async with fake_edgar.client() as http:
        await edgar.collect(sessions, edgar.Client(http, fake_edgar.contact, lambda: None, no_wait))

    body = (await api.get(f"/api/watchlist/{amd}/figures")).json()
    assert body["available"] and body["currency"] == "USD"
    r = {row["id"]: row for block in body["blocks"] for row in block["rows"]}
    assert r["revenue_quarter"]["value"] is not None
    assert "your_dividends" not in r
    # what is held has its figures on its position page, not here
    held = await api.get(f"/api/watchlist/{NVIDIA}/figures")
    assert (held.status_code, held.json()) == (
        404,
        {"detail": "This is not on the watchlist."},
    )


async def test_a_fund_and_a_company_edgar_does_not_know_have_no_figures(api):
    for isin in (FUND, MUSTERWERK):
        body = (await api.get(f"/api/positions/{isin}/figures")).json()
        assert (body["available"], body["blocks"]) == (False, [])
    missing = await api.get("/api/positions/US0000000000/figures")
    assert (missing.status_code, missing.json()) == (
        404,
        {"detail": "Nothing is held under this ISIN."},
    )


async def test_company_size_is_the_market_value_in_dollars(api, sessions):
    async with sessions() as session:
        book = await portfolio.load(
            session,
            dt.datetime(2026, 12, 7, 12, tzinfo=dt.UTC),
            portfolio.ZoneInfo("Europe/Berlin"),
        )
    # 159.2 x 24,100 million, 306.5 x 12,300 million, 268.0 x 1,030 million shares
    assert book.market_value(NVIDIA) == pytest.approx(159.2 * 24100 * M)
    assert book.market_value(CROWDSTRIKE) == pytest.approx(268.0 * 1030 * M)
    assert [book.size(i) for i in (NVIDIA, ALPHABET, CROWDSTRIKE, FUND, MUSTERWERK)] == [
        "Above $1tn",
        "Above $1tn",
        "$200bn to $1tn",
        "Not a company",
        None,
    ]
    held = (await api.get("/api/positions")).json()
    assert [(p["label"], p["members"]) for p in held["by_size"]] == [
        ("Above $1tn", ["NVIDIA Corporation", "Alphabet Inc Class A"]),
        ("Not a company", ["VanEck Gold Miners UCITS ETF"]),
        ("$200bn to $1tn", ["CrowdStrike Holdings Inc"]),
    ]
    assert sum(p["share_pct"] for p in held["by_size"]) == pytest.approx(100)
    page = (await api.get(f"/api/positions/{CROWDSTRIKE}")).json()
    assert page["size"] == "$200bn to $1tn"
    # the sample company has an industry code at EDGAR, but no address
    assert (page["sector"], page["country"]) == ("Technology", None)


async def test_sector_and_country_come_from_what_the_filings_run_stored(api):
    held = (await api.get("/api/positions")).json()
    assert [(p["label"], p["members"]) for p in held["by_sector"]] == [
        (
            "Technology",
            ["NVIDIA Corporation", "Alphabet Inc Class A", "CrowdStrike Holdings Inc"],
        ),
        ("Not a company", ["VanEck Gold Miners UCITS ETF"]),
    ]
    assert [(p["label"], p["members"]) for p in held["by_country"]] == [
        ("United States", ["NVIDIA Corporation", "Alphabet Inc Class A"]),
        ("Not a company", ["VanEck Gold Miners UCITS ETF"]),
        ("Not available", ["CrowdStrike Holdings Inc"]),
    ]
    assert held["largest_sector"]["label"] == "Technology"
    sectors = {p["name"]: p["sector"] for p in held["positions"]}
    assert sectors["NVIDIA Corporation"] == "Technology"
    assert sectors["VanEck Gold Miners UCITS ETF"] is None
    # a company EDGAR does not know has neither
    page = (await api.get(f"/api/positions/{MUSTERWERK}")).json()
    assert (page["sector"], page["country"]) == (None, None)
    assert (await api.get(f"/api/positions/{MUSTERWERK}")).json()["size"] is None


def test_sizes_by_market_value():
    book = portfolio.Portfolio(
        now=dt.datetime(2026, 12, 7, tzinfo=dt.UTC), tz=portfolio.ZoneInfo("UTC")
    )
    for isin, count in (("A", 1.0e10), ("B", 2.0e9), ("C", 1.999e9), ("D", 1.0e9)):
        book.papers[isin] = portfolio.Paper(isin, isin, Kind.COMPANY, f"{isin}.US", "USD")
        book.closes[f"{isin}.US"] = [(dt.date(2026, 12, 4), 100.0)]
        book.shares_outstanding[isin] = count
    assert [book.size(i) for i in "ABCD"] == [
        "Above $1tn",  # exactly 1,000 billion
        "$200bn to $1tn",  # exactly 200 billion
        "Below $200bn",
        "Below $200bn",
    ]
    book.papers["E"] = portfolio.Paper("E", "E", Kind.COMPANY, "E.XETRA", "EUR")
    book.closes["E.XETRA"] = [(dt.date(2026, 12, 4), 100.0)]
    book.shares_outstanding["E"] = 1.0e10
    assert book.size("E") is None  # the thresholds are in dollars


def test_the_size_comes_from_the_main_listing_wherever_the_line_is_held():
    book = portfolio.Portfolio(
        now=dt.datetime(2026, 12, 7, tzinfo=dt.UTC), tz=portfolio.ZoneInfo("UTC")
    )
    # held on Xetra in euros at 90 a share; the main listing stands at 100 dollars
    book.papers["A"] = portfolio.Paper("A", "A", Kind.COMPANY, "A.US", "USD")
    book.lines.append(portfolio.Line("A", "IBIS", "A1", "EUR", 10.0, "A1.XETRA"))
    book.closes["A1.XETRA"] = [(dt.date(2026, 12, 4), 90.0)]
    book.closes["A.US"] = [(dt.date(2026, 12, 4), 100.0)]
    book.shares_outstanding["A"] = 2.0e9
    assert book.value(book.lines[0]) == 900.0
    assert book.market_value("A") == 2.0e11  # 100 dollars, not 90 euros, times the shares
    assert book.size("A") == "$200bn to $1tn"
    # no main listing in dollars: no size, whatever the line itself costs
    book.papers["B"] = portfolio.Paper("B", "B", Kind.COMPANY, None, None)
    book.lines.append(portfolio.Line("B", "IBIS", "B1", "EUR", 10.0, "B1.XETRA"))
    book.closes["B1.XETRA"] = [(dt.date(2026, 12, 4), 90.0)]
    book.shares_outstanding["B"] = 2.0e9
    assert book.size("B") is None
