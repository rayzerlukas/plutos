"""The EDGAR collector against hand-written sample answers (tests/unit/samples/edgar).

Every value in the samples is made up; only the layout is EDGAR's. What each sample
company stands for is in `samples/README.md`.
"""

import datetime as dt
import json
import logging
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from plutos import jobs
from plutos.collectors import edgar
from plutos.collectors.edgar import EdgarError, Shape
from plutos.config import Settings
from plutos.db.models import (
    CompanyFigure,
    Filing,
    FilingKind,
    Instrument,
    Kind,
    Listing,
    Position,
    Watched,
)
from plutos.runs import RunHandle
from plutos.secrets import SecretStore

SAMPLES = Path(__file__).parent / "samples" / "edgar"
EDGAR_CONTACT = "sample.contact@example.org"  # made up; the stand-in accepts this one
M = 1_000_000

FULL = "0001045810"  # a fiscal year to late January, ten quarters, every figure
NO_GROSS_PROFIT = "0001652044"  # calendar quarters; shares as an average; dividends given up
OTHER_REVENUE_TAG = "0001535527"  # revenue under a tag that is not accepted
REVENUE_TAG_CHANGED = "0000002488"  # one revenue tag until 2017, another since
BROKER = "0001381197"  # a net income tag last used in 2014; much is not reported
YEARLY = "0001046179"  # yearly reports only, another rule set and currency
JUST_LISTED = "0002130357"  # no report yet
TWO_REPORTS = "0001181412"  # four single quarters that do not follow each other


def sample(name: str) -> Any:
    return json.loads((SAMPLES / name).read_text())


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def read(cik: str) -> dict[str, dict[dt.date, edgar.Value]]:
    """A sample company's figures as the collector would store them, by figure and
    quarter end."""
    found = edgar.filings(sample(f"submissions_CIK{cik}.json"))
    values = edgar.figures(sample(f"companyfacts_CIK{cik}.json"), edgar.latest_report(found))
    out: dict[str, dict[dt.date, edgar.Value]] = {}
    for value in values:
        out.setdefault(value.figure, {})[value.end] = value
    return out


def millions(quarters: dict[dt.date, edgar.Value]) -> list[Decimal]:
    return [quarters[end].value / M for end in sorted(quarters)]


# --- the list of accepted tags ---


def test_every_figure_has_its_tags_and_no_tag_serves_two_figures():
    assert list(edgar.FIGURES) == [
        "revenue", "gross_profit", "operating_income", "net_income", "eps",
        "operating_cash_flow", "capital_spending", "research", "stock_pay", "shares", "cash",
        "cash_and_investments", "short_term_investments", "debt", "current_assets",
        "current_liabilities", "buybacks", "dividends_paid", "orders_signed",
    ]  # fmt: skip
    ids = [tag.id for tags in edgar.FIGURES.values() for tag in tags]
    assert len(ids) == len(set(ids))
    assert [tag.id for tag in edgar.FIGURES["revenue"]] == [
        "us-gaap:Revenues",
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        "ifrs-full:Revenue",
    ]
    # what cannot be subtracted is marked as such
    shapes = {tag.id: tag.shape for tags in edgar.FIGURES.values() for tag in tags}
    assert shapes["us-gaap:EarningsPerShareDiluted"] is Shape.AVERAGE
    assert shapes["us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding"] is Shape.AVERAGE
    assert shapes["dei:EntityCommonStockSharesOutstanding"] is Shape.COVER
    assert shapes["us-gaap:LongTermDebt"] is Shape.BALANCE
    # the wider line stands before the narrower one
    assert [tag.id for tag in edgar.FIGURES["debt"]] == [
        "us-gaap:DebtLongtermAndShorttermCombinedAmount",
        "us-gaap:LongTermDebt",
        "us-gaap:LongTermDebtNoncurrent",
    ]
    for figure in ("cash_and_investments", "short_term_investments", "current_assets",
                   "current_liabilities"):  # fmt: skip
        assert {tag.shape for tag in edgar.FIGURES[figure]} == {Shape.BALANCE}


def quarter_facts(tags: dict[str, list[tuple[str | None, str, int]]]) -> dict[str, Any]:
    """A made-up company's tagged values in EDGAR's layout: per tag its periods as
    (start, end, millions), all from the report for the quarter to 30 September 2026."""
    return {
        "facts": {
            "us-gaap": {
                name: {
                    "units": {
                        "USD": [
                            {
                                **({"start": start} if start else {}),
                                "end": end,
                                "val": value * M,
                                "accn": "0009999999-26-000001",
                                "fy": 2026,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2026-11-02",
                            }
                            for start, end, value in periods
                        ]
                    }
                }
                for name, periods in tags.items()
            }
        }
    }


def test_a_company_that_reports_all_revenue_and_a_part_of_it_gets_the_total():
    # a broker: commissions are "revenue from contracts with customers", interest is
    # not; the whole stands under `Revenues`
    third = ("2026-07-01", "2026-09-30")
    second = ("2026-04-01", "2026-06-30")
    facts = quarter_facts(
        {
            "RevenueFromContractWithCustomerExcludingAssessedTax": [(*second, 500), (*third, 520)],
            "Revenues": [(*second, 1400), (*third, 1480)],
        }
    )
    values = edgar.figures(facts, day("2026-09-30"))
    revenue = {v.end: v for v in values if v.figure == "revenue"}
    assert {v.tag for v in revenue.values()} == {"us-gaap:Revenues"}
    assert [v.value / M for v in revenue.values()] == [1400, 1480]
    # the same whichever of the two EDGAR lists first
    facts["facts"]["us-gaap"] = dict(reversed(facts["facts"]["us-gaap"].items()))
    again = edgar.figures(facts, day("2026-09-30"))
    assert [(v.tag, v.value) for v in again] == [(v.tag, v.value) for v in values]
    # a company that reports only the part has only the part: no total is made up
    del facts["facts"]["us-gaap"]["Revenues"]
    part = [v for v in edgar.figures(facts, day("2026-09-30")) if v.figure == "revenue"]
    assert {v.tag for v in part} == {"us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"}
    assert [v.value / M for v in part] == [500, 520]


def test_all_debt_in_one_line_is_taken_before_long_term_debt_alone():
    end = (None, "2026-09-30")
    facts = quarter_facts(
        {
            "Revenues": [("2026-07-01", "2026-09-30", 1480)],  # the quarter the lines end
            "LongTermDebtNoncurrent": [(*end, 700)],
            "LongTermDebt": [(*end, 800)],
            "DebtLongtermAndShorttermCombinedAmount": [(*end, 950)],
        }
    )
    debt = [v for v in edgar.figures(facts, day("2026-09-30")) if v.figure == "debt"]
    assert [(v.tag, v.value / M) for v in debt] == [
        ("us-gaap:DebtLongtermAndShorttermCombinedAmount", 950)
    ]
    del facts["facts"]["us-gaap"]["DebtLongtermAndShorttermCombinedAmount"]
    debt = [v for v in edgar.figures(facts, day("2026-09-30")) if v.figure == "debt"]
    assert [(v.tag, v.value / M) for v in debt] == [("us-gaap:LongTermDebt", 800)]


def test_the_wider_balance_sheet_lines_are_read_where_a_company_reports_them():
    full = read(FULL)
    assert millions(full["current_assets"])[-1] == 66000
    assert millions(full["current_liabilities"])[-1] == 22000
    assert "cash_and_investments" not in full and "short_term_investments" not in full
    total = read(NO_GROSS_PROFIT)
    assert millions(total["cash_and_investments"])[-1] == 98000
    assert millions(total["cash"])[-1] == 56000
    parts = read(REVENUE_TAG_CHANGED)
    assert {v.tag for v in parts["short_term_investments"].values()} == {
        "us-gaap:ShortTermInvestments"
    }
    assert millions(parts["short_term_investments"])[-1] == 2200
    # a broker's balance sheet has no "current" part
    assert "current_assets" not in read(BROKER)


def test_three_companies_report_revenue_under_three_different_tags():
    assert read(FULL)["revenue"][day("2026-07-26")].tag == "us-gaap:Revenues"
    contracts = "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    assert read(TWO_REPORTS)["revenue"][day("2026-09-30")].tag == contracts
    # the third, `ifrs-full:Revenue`, is accepted too, but that company reports by the
    # year only (see below); the tag is read all the same
    yearly = sample(f"companyfacts_CIK{YEARLY}.json")
    assert set(yearly["facts"]["ifrs-full"]["Revenue"]["units"]) == {"TWD"}
    report = day("2024-12-31")  # as if its latest report were the one its figures end with
    assert edgar.figures(yearly, report) == []  # a year is no quarter


def test_a_figure_under_a_tag_that_is_not_accepted_is_not_there():
    figures = read(OTHER_REVENUE_TAG)
    facts = sample(f"companyfacts_CIK{OTHER_REVENUE_TAG}.json")["facts"]["us-gaap"]
    assert "RevenueFromContractWithCustomerIncludingAssessedTax" in facts  # it does report one
    assert "revenue" not in figures
    assert "dividends_paid" not in figures  # pays none, reports none
    assert millions(figures["gross_profit"])[-1] == 1200
    assert millions(figures["operating_income"])[-3:] == [-40, -20, -1]  # a loss stays a loss


# --- the guard: a tag the company stopped using ---


def test_a_tag_that_ends_before_the_latest_report_is_not_accepted():
    # net income: the tag was last used for 2014, the latest report is for September 2026
    broker = read(BROKER)
    facts = sample(f"companyfacts_CIK{BROKER}.json")["facts"]["us-gaap"]
    assert [row["end"] for row in facts["NetIncomeLoss"]["units"]["USD"]] == [
        "2014-12-31",
        "2014-09-30",
    ]
    assert "net_income" not in broker
    assert "buybacks" not in broker  # last used for 2010
    # what the broker does not report at all is not there either
    for figure in ("gross_profit", "operating_income", "capital_spending", "research", "debt"):
        assert figure not in broker
    assert sorted(broker) == [
        "cash", "dividends_paid", "eps", "operating_cash_flow", "revenue", "shares", "stock_pay",
    ]  # fmt: skip


def test_after_a_tag_that_was_given_up_the_next_of_the_list_is_tried():
    # equipment: the first tag ended in 2019, the company uses the second since
    spending = read(FULL)["capital_spending"]
    assert {v.tag for v in spending.values()} == {"us-gaap:PaymentsToAcquireProductiveAssets"}
    assert min(spending) == day("2024-04-28")  # and the old tag's years are not mixed in
    # revenue: all revenue until 2017, revenue from contracts since
    revenue = read(REVENUE_TAG_CHANGED)["revenue"]
    assert {v.tag for v in revenue.values()} == {
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    }
    assert millions(revenue)[-1] == 13400


def test_a_tag_given_up_some_months_ago_is_not_accepted_either():
    # dividends under this tag until March 2026; the latest report is for September
    assert "dividends_paid" not in read(NO_GROSS_PROFIT)
    assert "gross_profit" not in read(NO_GROSS_PROFIT)  # never reported


def test_the_latest_report_is_the_newest_quarterly_or_annual_one():
    found = edgar.filings(sample(f"submissions_CIK{FULL}.json"))
    # the announcement of 17 November is newer than the latest report (for 26 July)
    assert max(f.filed for f in found if f.kind is FilingKind.RESULTS) == day("2026-11-17")
    assert edgar.latest_report(found) == day("2026-07-26")
    assert edgar.latest_report(edgar.filings(sample(f"submissions_CIK{JUST_LISTED}.json"))) is None


# --- single quarters ---


def test_sums_since_the_start_of_the_year_become_single_quarters():
    full = read(FULL)
    # cash from operations is reported to date: 16,000 / 34,000 / 54,000 / 76,000 for
    # fiscal 2026 and 25,000 / 53,000 for 2027. Quarters: 16,000, 18,000, 20,000, 22,000
    # and 25,000, 28,000.
    cash_flow = full["operating_cash_flow"]
    assert millions(cash_flow)[-6:] == [16000, 18000, 20000, 22000, 25000, 28000]
    assert [cash_flow[end].subtracted for end in sorted(cash_flow)][-6:] == [
        False, True, True, True, False, True,
    ]  # fmt: skip
    latest = cash_flow[day("2026-07-26")]
    assert (latest.start, latest.filed) == (day("2026-04-27"), day("2026-08-26"))
    assert millions(full["capital_spending"])[-2:] == [1200, 1400]
    assert millions(full["stock_pay"])[-2:] == [2400, 2700]
    assert millions(full["buybacks"])[-2:] == [10000, 12000]


def test_the_fourth_quarter_is_the_year_less_nine_months():
    revenue = read(FULL)["revenue"]
    # fiscal 2025: 92,000 for the year less 66,000 for nine months
    fourth = revenue[day("2025-01-26")]
    assert (fourth.value / M, fourth.subtracted, fourth.start) == (26000, True, day("2024-10-28"))
    assert len(revenue) == 10
    assert millions(revenue) == [
        20000, 22000, 24000, 26000, 30000, 34000, 38000, 42000, 48000, 54000,
    ]  # fmt: skip


def test_a_restated_quarter_counts_as_it_was_filed_last():
    # first reported as 33,900, restated to 34,000 in the report a year later
    quarter = read(FULL)["revenue"][day("2025-07-27")]
    assert (quarter.value / M, quarter.filed) == (34000, day("2026-08-26"))


def test_earnings_per_share_have_no_fourth_quarter():
    per_share = read(FULL)["eps"]
    # the year's 2.94 less 0.61 + 0.69 + 0.78 would be 0.86, but shares change in a year
    assert day("2026-01-25") not in per_share and day("2025-01-26") not in per_share
    assert [per_share[end].value for end in sorted(per_share)] == [
        Decimal(v) for v in ("0.4", "0.44", "0.48", "0.61", "0.69", "0.78", "0.99", "1.12")
    ]
    assert per_share[day("2026-07-26")].unit == "USD/shares"


def test_a_value_at_a_point_in_time_is_taken_on_the_quarters_last_day():
    full = read(FULL)
    assert millions(full["cash"])[-2:] == [20000, 22000]
    assert full["cash"][day("2026-07-26")].start is None
    assert millions(full["debt"])[-3:] == [8500, 10000, 10000]
    assert sorted(full["orders_signed"]) == [day("2026-04-26"), day("2026-07-26")]


def test_shares_from_a_reports_cover_belong_to_the_quarter_before():
    shares = read(FULL)["shares"]
    # the cover of the report for 26 July says 24,100 million on 21 August
    latest = shares[day("2026-07-26")]
    assert (latest.value / M, latest.tag) == (24100, "dei:EntityCommonStockSharesOutstanding")
    assert len(shares) == 10
    # a company without that number: the quarter's average, where it was reported
    average = read(NO_GROSS_PROFIT)["shares"]
    assert {v.tag for v in average.values()} == {
        "us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding"
    }
    assert day("2025-12-31") not in average  # the year's average is no quarter
    assert average[day("2026-09-30")].value / M == 12300


def test_a_period_that_is_neither_a_quarter_nor_a_sum_to_date_is_left_out():
    # the broker's dividends carry a period of one month next to the sums to date
    dividends = read(BROKER)["dividends_paid"]
    assert millions(dividends)[-3:] == [34, 35, 35]
    assert all((v.end - v.start).days > 80 for v in dividends.values() if v.start)


# --- companies with little or nothing ---


def test_a_company_with_two_reports_has_four_quarters_that_do_not_follow_each_other():
    young = read(TWO_REPORTS)
    quarters = [day(d) for d in ("2025-06-30", "2025-09-30", "2026-06-30", "2026-09-30")]
    assert sorted(young["revenue"]) == quarters
    assert millions(young["revenue"]) == [9000, 10000, 13000, 14500]
    assert sorted(young["eps"]) == quarters
    # cash flows only as sums of six and nine months: the third quarters can be worked
    # out (13,000 - 8,500 and 8,000 - 5,000), the second cannot
    assert millions(young["operating_cash_flow"]) == [3000, 4500]
    assert sorted(young["operating_cash_flow"]) == [day("2025-09-30"), day("2026-09-30")]
    # the balance of 31 December 2025 is no quarter the company reported on
    assert sorted(young["cash"]) == [day("2026-06-30"), day("2026-09-30")]
    assert "gross_profit" not in young and "buybacks" not in young


def test_a_company_without_tagged_figures_has_none():
    facts = sample(f"companyfacts_CIK{JUST_LISTED}.json")
    assert list(facts["facts"]) == ["ffd"]  # only the fee tags of its registration
    assert read(JUST_LISTED) == {}
    # nor does a company EDGAR holds no tagged values for at all, or a broken answer
    assert edgar.figures(None, day("2026-09-30")) == []
    assert edgar.figures({"facts": []}, day("2026-09-30")) == []


def test_a_company_that_reports_by_the_year_only_has_no_quarters():
    found = edgar.filings(sample(f"submissions_CIK{YEARLY}.json"))
    assert edgar.latest_report(found) == day("2025-12-31")
    assert read(YEARLY) == {}


# --- filings ---


def test_the_list_of_filings_keeps_announcements_reports_and_insider_filings():
    found = edgar.filings(sample(f"submissions_CIK{FULL}.json"))
    kinds = [f.kind for f in found]
    assert (kinds.count(FilingKind.RESULTS), kinds.count(FilingKind.REPORT)) == (9, 10)
    assert kinds.count(FilingKind.INSIDER) == 5
    forms = {f.form for f in found}
    assert forms == {"8-K", "10-Q", "10-K", "4"}  # no proxy, no share plan, no other 8-K
    newest = found[0]
    assert (newest.kind, newest.form, newest.filed) == (
        FilingKind.INSIDER,
        "4",
        day("2026-11-20"),
    )
    announcement = next(f for f in found if f.kind is FilingKind.RESULTS)
    assert announcement.accepted_at == dt.datetime(2026, 11, 17, 21, 20, 35, tzinfo=dt.UTC)
    assert announcement.document == "nvda-20261117.htm"
    report = next(f for f in found if f.kind is FilingKind.REPORT)
    assert (report.form, report.period, report.filed) == (
        "10-Q",
        day("2026-07-26"),
        day("2026-08-26"),
    )


def test_an_8k_about_something_else_is_no_results_announcement():
    found = edgar.filings(sample(f"submissions_CIK{JUST_LISTED}.json"))
    assert {f.kind for f in found} == {FilingKind.INSIDER}
    assert len(found) == 5
    # a foreign company's announcements come as another form without items: not kept
    yearly = edgar.filings(sample(f"submissions_CIK{YEARLY}.json"))
    assert {f.form for f in yearly} == {"20-F", "4"}


def test_an_unreadable_list_of_filings_fails_in_plutos_words():
    with pytest.raises(EdgarError, match="list of filings was not readable"):
        edgar.filings({"name": "x"})


def test_the_announcement_is_the_exhibit_99_of_its_filing():
    def index(*names: str) -> dict[str, Any]:
        return {"directory": {"item": [{"name": n} for n in names]}}

    marked = sample("index_000104581026011053.json")
    assert edgar.exhibit(marked, "nvda-20261117.htm") == "nvda-20261117xex99-1.htm"
    two = sample("index_000153552726011060.json")
    assert edgar.exhibit(two, "crwd-20261123.htm") == "crwd-20261123xex99_1.htm"
    # no file says "ex99": the first page that is not the form itself
    plain = sample("index_000104581025011060.json")
    assert edgar.exhibit(plain, "nvda-20251119.htm") == "q3fy26pr.htm"
    # nothing but the form
    assert edgar.exhibit(sample("index_000165204426002039.json"), "goog-20260204.htm") is None
    assert edgar.exhibit(None, "x.htm") is None
    # a name that could not be part of an address is never kept
    assert edgar.exhibit(index("../../ex99.htm", "a b ex99.htm"), "form.htm") is None


def test_the_list_of_companies_gives_the_number_by_ticker():
    numbers = edgar.company_numbers(sample("company_tickers.json"))
    assert numbers["NVDA"] == "0001045810"
    assert numbers["AMD"] == "0000002488"
    assert edgar.company_numbers(["no", "list"]) == {}


# --- a run ---

COMPANIES = {
    "US67066G1040": ("Nvidia", "NVDA.US"),
    "US02079K3059": ("Alphabet", "GOOGL.US"),
    "US22788C1053": ("CrowdStrike", "CRWD.US"),
    "US03703U1079": ("Anthropic", "ANT.US"),
}


async def hold(
    sessions,
    isin: str,
    name: str,
    main: str | None,
    kind: Kind = Kind.COMPANY,
    *,
    open_: bool = True,
) -> None:
    """Put a paper into the database, as the broker's report and the price source do."""
    async with sessions() as session:
        session.add(
            Instrument(isin=isin, name=name, kind=kind, main_symbol=main, main_currency="USD")
        )
        listing = Listing(isin=isin, exchange="NASDAQ", symbol=name[:4].upper(), currency="USD")
        session.add(listing)
        await session.flush()
        if open_:
            session.add(
                Position(
                    listing_id=listing.id,
                    report_date=dt.date(2026, 12, 4),
                    quantity=Decimal(10),
                    mark_price=Decimal(100),
                    fx_to_eur=Decimal("0.92"),
                )
            )
        await session.commit()


@pytest.fixture
async def held(sessions):
    for isin, (name, main) in COMPANIES.items():
        await hold(sessions, isin, name, main)
    return sessions


def handle() -> RunHandle:
    return RunHandle(1, jobs.FILINGS_CHECK)


async def no_wait(seconds: float) -> None:
    return None


def context(sessions, tmp_path, fake, contact: str | None = EDGAR_CONTACT, **settings):
    secrets = SecretStore(tmp_path)
    if contact:
        secrets.set("sec_contact", contact)
    return jobs.JobContext(
        settings=Settings(data_dir=tmp_path, **settings),
        sessions=sessions,
        secrets=secrets,
        claude=lambda key: pytest.fail("no Claude in a collector"),
        http=fake.client,
        pause=no_wait,
    )


async def check(sessions, tmp_path, fake, **kwargs) -> RunHandle:
    run = handle()
    await jobs.JOBS[jobs.FILINGS_CHECK](context(sessions, tmp_path, fake, **kwargs), run)
    return run


async def figures_of(sessions, isin: str) -> dict[str, dict[dt.date, CompanyFigure]]:
    out: dict[str, dict[dt.date, CompanyFigure]] = {}
    async with sessions() as session:
        rows = await session.scalars(select(CompanyFigure).where(CompanyFigure.isin == isin))
        for row in rows.all():
            out.setdefault(row.figure, {})[row.period_end] = row
    return out


async def filings_of(sessions, isin: str, kind: FilingKind) -> list[Filing]:
    async with sessions() as session:
        rows = await session.scalars(
            select(Filing)
            .where(Filing.isin == isin, Filing.kind == kind)
            .order_by(Filing.filed.desc(), Filing.accession.desc())
        )
        return list(rows.all())


async def watch(sessions, isin: str, name: str, main: str, kind: Kind = Kind.COMPANY) -> None:
    """Put something on the watchlist, as the Positions page does."""
    async with sessions() as session:
        session.add(Instrument(isin=isin, name=name, kind=kind, main_symbol=main))
        session.add(Watched(isin=isin, symbol=main, exchange="US", currency="USD"))
        await session.commit()


async def test_a_watched_company_is_asked_like_a_held_one(held, tmp_path, fake_edgar):
    await watch(held, "US0079031078", "AMD", "AMD.US")
    await watch(held, "IE00B4L5Y983", "A watched fund", "IWDA.US", Kind.FUND)
    run = await check(held, tmp_path, fake_edgar)
    assert (run.result or "").startswith("5 companies checked")
    assert len(fake_edgar.asked("/submissions/")) == 5
    amd = await figures_of(held, "US0079031078")
    assert amd["revenue"] and amd["cash"]
    assert await filings_of(held, "US0079031078", FilingKind.REPORT)
    async with held() as session:
        fund = await session.get_one(Instrument, "IE00B4L5Y983")
        assert fund.cik is None  # a fund is not a company: nothing is asked about it


async def test_a_run_stores_numbers_filings_and_figures(held, tmp_path, fake_edgar):
    run = await check(held, tmp_path, fake_edgar)
    assert run.result == "4 companies checked, 57 new filings"
    assert not run.warning
    # one list of companies, two requests per company, and the announcements' indexes
    assert len(fake_edgar.asked("company_tickers.json")) == 1
    assert len(fake_edgar.asked("/submissions/")) == 4
    assert len(fake_edgar.asked("/companyfacts/")) == 4
    assert len(fake_edgar.asked("/index.json")) == 8 + 4 + 4  # at most eight per company
    assert run.usage == {"requests": 25}

    async with held() as session:
        numbers = dict((await session.execute(select(Instrument.isin, Instrument.cik))).all())
    assert numbers == {
        "US67066G1040": "0001045810",
        "US02079K3059": "0001652044",
        "US22788C1053": "0001535527",
        "US03703U1079": "0002130357",
    }

    nvidia = await figures_of(held, "US67066G1040")
    revenue = nvidia["revenue"][dt.date(2026, 7, 26)]
    assert (revenue.value, revenue.unit, revenue.tag) == (54000 * M, "USD", "us-gaap:Revenues")
    assert (revenue.period_start, revenue.filed) == (dt.date(2026, 4, 27), dt.date(2026, 8, 26))
    assert nvidia["operating_cash_flow"][dt.date(2026, 7, 26)].subtracted is True
    assert nvidia["eps"][dt.date(2026, 7, 26)].value == Decimal("1.12")
    assert nvidia["cash"][dt.date(2026, 7, 26)].period_start is None
    assert len(nvidia["revenue"]) == 10
    assert "revenue" not in await figures_of(held, "US22788C1053")
    assert await figures_of(held, "US03703U1079") == {}

    announcements = await filings_of(held, "US67066G1040", FilingKind.RESULTS)
    assert len(announcements) == 9
    newest = announcements[0]
    assert newest.accepted_at == dt.datetime(2026, 11, 17, 21, 20, 35, tzinfo=dt.UTC)
    assert (newest.form, newest.document) == ("8-K", "nvda-20261117.htm")
    assert newest.exhibit == "nvda-20261117xex99-1.htm"
    assert announcements[-1].exhibit is None  # the ninth: older than the pages show
    assert len(await filings_of(held, "US67066G1040", FilingKind.REPORT)) == 10
    assert len(await filings_of(held, "US67066G1040", FilingKind.INSIDER)) == 5
    assert len(await filings_of(held, "US03703U1079", FilingKind.INSIDER)) == 5


async def test_a_second_run_finds_nothing_new_and_asks_for_no_index_twice(
    held, tmp_path, fake_edgar
):
    await check(held, tmp_path, fake_edgar)
    async with held() as session:
        before = await session.scalar(select(func.count()).select_from(CompanyFigure))
    fake_edgar.requests.clear()
    run = await check(held, tmp_path, fake_edgar)
    assert run.result == "4 companies checked, 0 new filings"
    assert fake_edgar.asked("company_tickers.json") == []  # the numbers are known
    # only the one announcement whose filing holds nothing but the form is looked at again
    assert len(fake_edgar.asked("/index.json")) == 1
    async with held() as session:
        assert await session.scalar(select(func.count()).select_from(CompanyFigure)) == before


async def test_a_companys_figures_are_replaced_by_what_edgar_holds_now(held, tmp_path, fake_edgar):
    await check(held, tmp_path, fake_edgar)
    # the company's tagged values change: the latest revenue is corrected, research is gone
    facts = sample(f"companyfacts_CIK{FULL}.json")
    del facts["facts"]["us-gaap"]["ResearchAndDevelopmentExpense"]
    for row in facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"]:
        if (row["start"], row["end"]) == ("2026-04-27", "2026-07-26"):
            row["val"] = 54100 * M
    fake_edgar.instead[f"companyfacts/CIK{FULL}"] = httpx.Response(200, json=facts)
    await check(held, tmp_path, fake_edgar)
    nvidia = await figures_of(held, "US67066G1040")
    assert nvidia["revenue"][dt.date(2026, 7, 26)].value == 54100 * M
    assert "research" not in nvidia


async def test_only_companies_that_are_held_are_asked_about(sessions, tmp_path, fake_edgar):
    await hold(sessions, "US67066G1040", "Nvidia", "NVDA.US")
    await hold(sessions, "US92189F1066", "Gold miners fund", "GDX.US", Kind.FUND)
    await hold(sessions, "US0079031078", "AMD", "AMD.US", open_=False)  # sold
    await hold(sessions, "DE000MADEUP1", "Musterwerk AG", None)  # no US listing
    await hold(sessions, "US0000000001", "Nowhere Inc", "NWHR.US")  # not in EDGAR's list
    run = await check(sessions, tmp_path, fake_edgar)
    assert run.result == (
        "1 company checked, 24 new filings · not at EDGAR: Musterwerk AG, Nowhere Inc"
    )
    assert not run.warning
    assert len(fake_edgar.asked("/submissions/")) == 1
    async with sessions() as session:
        with_number = (
            await session.scalars(select(Instrument.isin).where(Instrument.cik.is_not(None)))
        ).all()
    assert with_number == ["US67066G1040"]


async def test_nothing_held_asks_nothing(sessions, tmp_path, fake_edgar):
    run = await check(sessions, tmp_path, fake_edgar)
    assert run.result == "0 companies checked, 0 new filings"
    assert fake_edgar.requests == []


# --- who asks, and how often ---


async def test_every_request_says_who_asks_and_nothing_else_about_the_owner(
    held, tmp_path, fake_edgar
):
    await check(held, tmp_path, fake_edgar)
    assert len(fake_edgar.requests) == 25
    for request in fake_edgar.requests:
        assert request.headers["user-agent"] == f"plutos personal project {EDGAR_CONTACT}"
        assert request.headers["accept-encoding"] == "gzip, deflate"
        assert request.method == "GET" and request.content == b""
        assert EDGAR_CONTACT not in str(request.url)
        assert request.url.query == b""
        assert "cookie" not in request.headers and "authorization" not in request.headers
        assert request.url.host in ("www.sec.gov", "data.sec.gov")
    asked = [str(r.url) for r in fake_edgar.requests]
    assert asked[0] == "https://www.sec.gov/files/company_tickers.json"
    assert "https://data.sec.gov/submissions/CIK0001045810.json" in asked
    assert "https://data.sec.gov/api/xbrl/companyfacts/CIK0001045810.json" in asked
    index = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026011053/index.json"
    assert index in asked


async def test_after_every_request_the_collector_waits(held, tmp_path, fake_edgar):
    waits: list[float] = []

    async def wait(seconds: float) -> None:
        waits.append(seconds)

    ctx = context(held, tmp_path, fake_edgar)
    ctx.pause = wait
    await jobs.JOBS[jobs.FILINGS_CHECK](ctx, handle())
    assert waits == [0.25] * len(fake_edgar.requests)  # at most four requests a second


async def test_without_a_contact_address_nothing_is_asked(held, tmp_path, fake_edgar):
    with pytest.raises(jobs.JobError, match="not set in Settings"):
        await check(held, tmp_path, fake_edgar, contact=None)
    assert fake_edgar.requests == []


async def test_a_contact_that_cannot_be_sent_stops_the_run_without_being_shown(
    held, tmp_path, fake_edgar
):
    # Settings refuses line breaks; a letter a request header cannot carry gets this far
    odd = "m\u00fcller@example.org"
    with pytest.raises(EdgarError) as error:
        await check(held, tmp_path, fake_edgar, contact=odd)
    assert "cannot be sent as it is" in str(error.value)
    assert "example.org" not in str(error.value)
    assert fake_edgar.requests == []
    async with fake_edgar.client() as http:
        with pytest.raises(EdgarError, match="cannot be sent as it is"):
            edgar.Client(http, "owner@example.org\r\nX-Injected: 1", lambda: None, no_wait)


async def test_in_tests_one_server_stands_in_for_edgar(held, tmp_path, fake_edgar):
    seen: list[httpx.Request] = []

    class Elsewhere:
        @staticmethod
        def client() -> httpx.AsyncClient:
            def answer(request: httpx.Request) -> httpx.Response:
                seen.append(request)
                parts = request.url.path.split("/", 2)
                real = httpx.Request(
                    "GET", f"https://{parts[1]}/{parts[2]}", headers=request.headers
                )
                return fake_edgar(real)

            return httpx.AsyncClient(transport=httpx.MockTransport(answer))

    run = await check(held, tmp_path, Elsewhere, edgar_base_url="http://fake-edgar:8087")
    assert run.result == "4 companies checked, 57 new filings"
    assert {r.url.host for r in seen} == {"fake-edgar"}
    assert str(seen[0].url) == "http://fake-edgar:8087/www.sec.gov/files/company_tickers.json"


# --- when EDGAR does not answer ---


async def failure(sessions, tmp_path, fake) -> str:
    with pytest.raises(EdgarError) as error:
        await check(sessions, tmp_path, fake)
    return str(error.value)


async def test_a_refusal_stops_the_run_at_once(held, tmp_path, fake_edgar, caplog, app_logging):
    caplog.set_level(logging.DEBUG)
    fake_edgar.contact = "another.contact@example.org"  # EDGAR does not accept ours
    text = await failure(held, tmp_path, fake_edgar)
    assert text == (
        "SEC EDGAR refused the request (HTTP status 403). "
        "It wants a contact address it accepts; check the SEC contact in Settings."
    )
    assert len(fake_edgar.requests) == 1  # it does not ask on
    assert EDGAR_CONTACT not in text
    assert EDGAR_CONTACT not in caplog.text

    fake_edgar.contact = EDGAR_CONTACT
    fake_edgar.requests.clear()
    fake_edgar.instead["/submissions/"] = httpx.Response(429, text="Too Many Requests")
    text = await failure(held, tmp_path, fake_edgar)
    assert text == "SEC EDGAR's request limit is reached (HTTP status 429)."
    assert len(fake_edgar.asked("/submissions/")) == 1


async def test_the_contact_reaches_no_error_no_result_and_no_log(
    held, tmp_path, fake_edgar, caplog, app_logging
):
    caplog.set_level(logging.DEBUG)
    run = await check(held, tmp_path, fake_edgar)
    assert EDGAR_CONTACT not in (run.result or "")
    for instead in (
        httpx.ConnectError(f"cannot connect, sent {EDGAR_CONTACT}"),
        httpx.ReadTimeout(f"timed out, sent {EDGAR_CONTACT}"),
        httpx.Response(500, text=f"error for {EDGAR_CONTACT}"),
        httpx.Response(200, text=f"<html>not json {EDGAR_CONTACT}</html>"),
    ):
        fake_edgar.instead = {"sec.gov": instead}
        text = await failure(held, tmp_path, fake_edgar)
        assert EDGAR_CONTACT not in text and "example.org" not in text
        assert "sec.gov" not in text  # nor a request's address
    assert EDGAR_CONTACT not in caplog.text
    assert "example.org" not in caplog.text


async def test_failures_are_worded_by_plutos(held, tmp_path, fake_edgar):
    # the numbers are not known yet: the list of companies is the first request
    fake_edgar.instead = {"sec.gov": httpx.ConnectError("boom")}
    assert await failure(held, tmp_path, fake_edgar) == (
        "SEC EDGAR could not be reached (ConnectError)."
    )
    fake_edgar.instead = {"sec.gov": httpx.Response(503, text="busy")}
    assert await failure(held, tmp_path, fake_edgar) == "SEC EDGAR answered with HTTP status 503."
    fake_edgar.instead = {"sec.gov": httpx.Response(200, text="<html>")}
    assert await failure(held, tmp_path, fake_edgar) == "SEC EDGAR's answer was not readable."
    fake_edgar.instead = {"company_tickers": httpx.Response(200, json={"fields": []})}
    assert await failure(held, tmp_path, fake_edgar) == (
        "SEC EDGAR's list of companies was not readable."
    )


async def test_one_company_that_cannot_be_asked_does_not_stop_the_others(
    held, tmp_path, fake_edgar
):
    await check(held, tmp_path, fake_edgar)
    before = await figures_of(held, "US67066G1040")
    fake_edgar.instead[f"companyfacts/CIK{FULL}"] = httpx.Response(500, text="error")
    run = await check(held, tmp_path, fake_edgar)
    assert run.result == "3 companies checked, 0 new filings · not reached: Nvidia"
    assert run.warning
    # what was stored for it before stays
    after = await figures_of(held, "US67066G1040")
    assert {f: sorted(q) for f, q in after.items()} == {f: sorted(q) for f, q in before.items()}

    fake_edgar.instead = {"/submissions/": httpx.Response(500, text="error")}
    assert await failure(held, tmp_path, fake_edgar) == (
        "SEC EDGAR could not be asked about any company."
    )


# --- step 5: a company's own sites and a filing's text ---


def test_a_companys_own_sites_come_from_its_list_of_filings():
    nvidia = edgar.websites(sample(f"submissions_CIK{FULL}.json"))
    assert nvidia == "sample-chips.example,investor.sample-chips.example"
    assert edgar.websites(sample(f"submissions_CIK{REVENUE_TAG_CHANGED}.json")) == (
        "sample-processors.example"
    )
    assert edgar.websites(sample("submissions_CIK0001652044.json")) is None  # EDGAR names none
    assert edgar.websites({"website": "see our annual report", "investorWebsite": 7}) is None
    assert edgar.websites({"website": "HTTPS://WWW.Example.COM/ir/", "investorWebsite": ""}) == (
        "example.com"
    )
    assert edgar.websites([]) is None


async def test_the_sites_are_stored_with_the_company(held, tmp_path, fake_edgar):
    await check(held, tmp_path, fake_edgar)
    async with held() as session:
        nvidia = await session.get_one(Instrument, "US67066G1040")
        alphabet = await session.get_one(Instrument, "US02079K3059")
    assert nvidia.website == "sample-chips.example,investor.sample-chips.example"
    assert alphabet.website is None


# --- step 7: the industry code and the code of the address ---


def test_the_industry_code_and_the_address_code_come_from_the_list_of_filings():
    nvidia = sample(f"submissions_CIK{FULL}.json")
    assert (edgar.industry(nvidia), edgar.address_code(nvidia)) == ("3674", "CA")
    abroad = sample(f"submissions_CIK{YEARLY}.json")
    assert (edgar.industry(abroad), edgar.address_code(abroad)) == ("3674", "F5")
    # a company without an address at EDGAR
    no_address = sample(f"submissions_CIK{OTHER_REVENUE_TAG}.json")
    assert (edgar.industry(no_address), edgar.address_code(no_address)) == ("7372", None)
    assert edgar.industry({"sic": "100"}) == "0100"
    assert edgar.industry({"sic": 3674}) == "3674"
    for body in ({}, [], {"sic": ""}, {"sic": "36745"}, {"sic": "chips"}, {"sic": None}):
        assert edgar.industry(body) is None, body
    # the mailing address does not stand in for the business address
    mailing_only = {"addresses": {"mailing": {"stateOrCountry": "CA"}}}
    for body in (
        mailing_only,
        {"addresses": {"business": {"stateOrCountry": None}}},
        {"addresses": {"business": {"stateOrCountry": "California"}}},
        {"addresses": []},
        [],
    ):
        assert edgar.address_code(body) is None, body
    assert edgar.address_code({"addresses": {"business": {"stateOrCountry": " f5 "}}}) == "F5"


async def test_the_two_codes_are_stored_with_the_company(held, tmp_path, fake_edgar):
    handle = await check(held, tmp_path, fake_edgar)
    async with held() as session:
        codes = {
            paper.name: (paper.industry_code, paper.address_code)
            for paper in (await session.scalars(select(Instrument))).all()
        }
    assert codes == {
        "Nvidia": ("3674", "CA"),
        "Alphabet": ("7370", "CA"),
        "CrowdStrike": ("7372", None),  # EDGAR names no address in this sample
        "Anthropic": ("7372", "CA"),
    }
    assert "no label" not in (handle.result or "")


async def test_a_code_without_a_label_is_named_in_the_runs_result(held, tmp_path, fake_edgar):
    body = sample(f"submissions_CIK{FULL}.json")
    body["sic"] = "9995"
    body["addresses"]["business"]["stateOrCountry"] = "ZZ"
    fake_edgar.instead = {f"/submissions/CIK{FULL}.json": httpx.Response(200, json=body)}
    handle = await check(held, tmp_path, fake_edgar)
    assert (handle.result or "").endswith("no label for: industry code 9995, address code ZZ")
    async with held() as session:
        nvidia = await session.get_one(Instrument, "US67066G1040")
    assert (nvidia.industry_code, nvidia.address_code) == ("9995", "ZZ")


def test_a_filings_page_becomes_the_text_a_reader_sees():
    page = """<html><head><title>10-Q</title><style>p { margin: 0 }</style></head><body>
    <ix:header><ix:hidden>0001045810 false Q2</ix:hidden></ix:header>
    <p>Revenue&nbsp;was <b>$54.0</b> billion &mdash; a record.</p>
    <script>track()</script>
    <table><tr><td>Revenue</td><td>$</td><td>54,000</td><td></td><td>34,000</td></tr>
    <tr><td>Gross profit</td><td></td><td>40,500</td></tr></table>
    <div>Second<br>line</div></body></html>"""
    assert edgar.to_text(page).split("\n") == [
        "Revenue was $54.0 billion — a record.",
        "Revenue | $ | 54,000 | 34,000",
        "Gross profit | 40,500",
        "Second",
        "line",
    ]


async def test_a_document_is_fetched_as_text_with_the_contact_in_the_head(fake_edgar):
    async with fake_edgar.client() as http:
        client = edgar.Client(http, EDGAR_CONTACT, lambda: None, no_wait)
        text = await client.document(
            "0001045810", "0001045810-26-008046", "nvda-20260826xex99-1.htm"
        )
        assert text is not None and text.startswith("Sample Chips Announces Financial Results")
        assert "Revenue | $54,000 | $48,000 | $34,000" in text
        (request,) = fake_edgar.requests
        assert str(request.url) == (
            "https://www.sec.gov/Archives/edgar/data/1045810/000104581026008046/"
            "nvda-20260826xex99-1.htm"
        )
        assert EDGAR_CONTACT in request.headers["user-agent"]
        # EDGAR does not have it: nothing; a name that is no file name: not even asked
        assert await client.document("0001045810", "0001045810-26-008046", "missing.htm") is None
        assert await client.document("0001045810", "0001045810-26-008046", "../x.htm") is None
        assert await client.document("0001045810", "0001045810-26-008046", "a/b.htm") is None
        assert len(fake_edgar.requests) == 2
