"""The Reports page's rules on values written by hand: a company held against its own
guidance, the price around its results, and what a read passes on."""

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from plutos import figures, reports
from plutos.briefing import Briefing, Coming, Named
from plutos.claude.reads import ReadLayout
from plutos.db.models import DateKind, Kind
from plutos.figures import Point

TZ = ZoneInfo("Europe/Berlin")
NEW_YORK = ZoneInfo("America/New_York")
TODAY = dt.date(2026, 12, 7)
ISIN, OTHER = "US0000000001", "US0000000002"
B = 1_000_000_000
QUOTE = "the exact words of the document"
FIGURES = ("revenue", "gross_profit", "operating_income", "net_income", "eps_diluted")
FIGURES += ("research", "cash")
OUTLOOK = ("full_year", "demand", "costs", "spending", "risks", "changed")
ENDS = [dt.date(2026, 3, 31), dt.date(2026, 6, 30), dt.date(2026, 9, 30)]


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def span(low: float | None, high: float | None = None) -> dict[str, Any]:
    if low is None:
        return {"status": "not reported", "low": 0, "high": 0, "quote": "", "doc": "release"}
    return {"status": "reported", "low": low, "high": high, "quote": QUOTE, "doc": "release"}


def layout(
    revenue: tuple[float, float] | None = None,
    margin: tuple[float, float] | None = None,
    **more: Any,
) -> ReadLayout:
    """A read with only what a test is about; everything else "not reported"."""
    none = {"status": "not reported", "quote": "", "doc": "release"}
    said = {"text": "It said so.", "quote": QUOTE, "doc": "release"}
    body: dict[str, Any] = {
        "verdict": {"text": "A strong quarter.", "quote": QUOTE, "doc": "release"},
        "figures": {name: {**none, "value": 0} for name in FIGURES},
        "segments": [],
        "customers": {**none, "largest_pct": 0, "three_largest_pct": 0},
        "one_offs": [],
        "guidance": {
            "revenue": span(*revenue) if revenue else span(None),
            "gross_margin": span(*margin) if margin else span(None),
        },
        "outlook": {name: {**none, "text": ""} for name in OUTLOOK},
        "reading": [said, said, said],
        "connections": [],
    }
    return ReadLayout.model_validate({**body, **more})


def quarter_read(end: dt.date, read: ReadLayout, out: str = "2026-10-28") -> reports.QuarterRead:
    return reports.QuarterRead(
        period_end=end,
        results_day=day(out),
        results_at=None,
        report_day=day(out),
        written_at=dt.datetime(2026, 10, 29, 6, tzinfo=TZ),
        layout=read,
    )


def company(reads: list[reports.QuarterRead], **figure_values: list[float]) -> reports.Company:
    """A company with three quarters of figures, in billions per quarter."""
    data = figures.Company(ISIN, Kind.COMPANY, TODAY, currency="USD")
    for name, values in figure_values.items():
        data.figures[name] = [
            Point(None, end, value * B) for end, value in zip(ENDS, values, strict=True)
        ]
    return reports.Company(figures=data, name="Sample Chips", ticker="SMPL", reads=reads)


# --- held against its own guidance ---


@pytest.mark.parametrize(
    ("said", "did", "verdict", "word"),
    [
        ((48.0, 50.0), 54.0, "above", "more"),
        ((48.0, 50.0), 50.0, "as_said", "as_said"),  # the edge of the range is inside it
        ((48.0, 50.0), 48.0, "as_said", "as_said"),
        ((48.0, 50.0), 47.9, "short", "short"),
    ],
)
def test_revenue_is_held_against_the_range_given_a_quarter_before(said, did, verdict, word):
    before = quarter_read(ENDS[1], layout(revenue=(said[0] * B, said[1] * B)))
    latest = quarter_read(ENDS[2], layout())
    held = company([latest, before], revenue=[40, 44, did])
    (check,) = reports.kept(held, latest)
    assert (check.label, check.unit, check.verdict) == ("Revenue", "money", verdict)
    assert (check.low, check.high, check.did) == (said[0] * B, said[1] * B, did * B)
    assert check.quote == QUOTE
    assert reports.word([check]) == word


def test_gross_margin_is_worked_out_from_edgars_figures_and_held_against_its_range():
    before = quarter_read(ENDS[1], layout(revenue=(48 * B, 50 * B), margin=(74.5, 75.5)))
    latest = quarter_read(ENDS[2], layout())
    held = company([latest, before], revenue=[40, 44, 50], gross_profit=[30, 33, 37.78])
    revenue, margin = reports.kept(held, latest)
    assert (margin.label, margin.unit, round(margin.did, 2)) == ("Gross margin", "percent", 75.56)
    assert margin.verdict == "above"  # 75.56 against 74.5 to 75.5
    assert reports.word([revenue, margin]) == "more"
    # 75.54 reads "75.5%": inside. Short anywhere makes the quarter short.
    held = company([latest, before], revenue=[40, 44, 47], gross_profit=[30, 33, 35.504])
    revenue, margin = reports.kept(held, latest)
    assert (revenue.verdict, margin.verdict) == ("short", "as_said")
    assert reports.word([revenue, margin]) == "short"


def test_without_guidance_or_without_the_read_before_there_is_nothing_to_hold_against():
    latest = quarter_read(ENDS[2], layout())
    silent = quarter_read(ENDS[1], layout())  # the company gave no range
    assert reports.kept(company([latest, silent], revenue=[40, 44, 50]), latest) == []
    assert reports.word([]) == "none"
    # the read two quarters back is not the quarter before
    old = quarter_read(ENDS[0], layout(revenue=(48 * B, 50 * B)))
    assert reports.kept(company([latest, old], revenue=[40, 44, 50]), latest) == []
    # a range, but EDGAR has no revenue for the quarter: not held against anything
    before = quarter_read(ENDS[1], layout(revenue=(48 * B, 50 * B)))
    assert reports.kept(company([latest, before]), latest) == []


# --- the price around the results ---

PRICES = [
    (day("2026-10-26"), 100.0),
    (day("2026-10-27"), 102.0),
    (day("2026-10-28"), 104.0),  # a Wednesday
    (day("2026-10-29"), 109.2),
    (day("2026-10-30"), 110.0),
    (day("2026-11-02"), 117.0),  # after a weekend
]


def priced(shares: float = 0.0) -> reports.Company:
    held = company([])
    held.figures.prices = PRICES
    held.shares_on = lambda on: shares if on >= day("2026-10-27") else 0.0
    held.rate = lambda on: 0.9
    return held


def at(text: str, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day(text), dt.time(hour, minute), tzinfo=NEW_YORK)


def test_results_after_the_close_move_the_price_on_the_next_trading_day():
    found = reports.reaction(priced(10), day("2026-10-28"), at("2026-10-28", 16, 20))
    assert found is not None
    assert (found.before, found.day) == (day("2026-10-28"), day("2026-10-29"))
    assert found.next_day_pct == pytest.approx(5.0)
    assert found.position_eur == pytest.approx(10 * 5.2 * 0.9)  # ten shares, in euros
    assert found.since_pct == pytest.approx(12.5)
    assert [p.day for p in found.prices] == [d for d, _ in PRICES]


def test_results_before_the_open_move_the_price_the_same_day():
    found = reports.reaction(priced(), day("2026-10-28"), at("2026-10-28", 7, 0))
    assert found is not None
    assert (found.before, found.day) == (day("2026-10-27"), day("2026-10-28"))
    assert found.next_day_pct == pytest.approx(104 / 102 * 100 - 100)
    assert found.position_eur is None  # nothing was held: no euros


def test_results_without_a_time_count_as_out_after_the_close_and_weekends_are_skipped():
    found = reports.reaction(priced(), day("2026-10-30"), None)
    assert found is not None
    assert (found.before, found.day) == (day("2026-10-30"), day("2026-11-02"))
    # no trading day since, or no price before: nothing to show
    assert reports.reaction(priced(), day("2026-11-02"), None) is None
    assert reports.reaction(priced(), day("2026-10-20"), None) is None


# --- one read ---


def book(*companies: reports.Company, next_day: str | None = None) -> reports.Book:
    dates = [Coming(DateKind.REPORT, ISIN, day(next_day) if next_day else None, None,
                    "https://investor.example.com/events" if next_day else None)]  # fmt: skip
    return reports.Book(
        today=TODAY,
        companies=list(companies),
        briefing=Briefing(today=TODAY, tz=TZ, dates=dates),
        tickers={
            "SMPL": Named(isin=ISIN, name="Sample Chips"),
            "OTHR": Named(isin=OTHER, name="Other Corp"),
        },
        share_pct={ISIN: 12.5},
    )


def test_a_read_passes_on_what_was_read_and_not_reported_as_nothing():
    said = {"status": "reported", "text": "Demand stays ahead of supply.", "quote": QUOTE,
            "doc": "release"}  # fmt: skip
    absent = {"status": "not reported", "text": "", "quote": "", "doc": "release"}
    part = {"quote": QUOTE, "doc": "report"}
    read = layout(
        revenue=(56 * B, 58 * B),
        outlook={
            **dict.fromkeys(("full_year", "costs", "spending", "risks", "changed"), absent),
            "demand": said,
        },
        segments=[
            {
                "name": "Data Center",
                "revenue": 45 * B,
                "year_ago": {"status": "reported", "value": 30 * B},
                **part,
            },
            {
                "name": "Gaming",
                "revenue": 5 * B,
                "year_ago": {"status": "not reported", "value": 0},
                **part,
            },
        ],
        customers={"status": "reported", "largest_pct": 21, "three_largest_pct": 48, **part},
        one_offs=[{"label": "Closing a site", "amount": -0.3 * B, **part}],
        connections=[
            {"ticker": "othr", "tie": "buys its systems", **part},
            {"ticker": "GONE", "tie": "sold since the read was written", **part},
        ],
    )
    held = company(
        [quarter_read(ENDS[2], read), quarter_read(ENDS[1], layout(revenue=(48 * B, 50 * B)))],
        revenue=[40, 44, 54],
        orders_signed=[60, 70, 81],
    )
    held.insiders = [day("2026-10-20"), day("2026-10-28"), day("2026-11-15")]

    out = reports.read(book(held, next_day="2027-01-27"), ISIN)

    assert out is not None and out.available
    assert (out.name, out.period_end, out.currency) == ("Sample Chips", ENDS[2], "USD")
    assert out.verdict is not None and out.verdict.text == "A strong quarter."
    assert out.verdict.quote == QUOTE
    assert out.word == "more" and [k.verdict for k in out.kept] == ["above"]
    assert [(g.label, g.low, g.high) for g in out.guidance] == [
        ("Next quarter revenue", 56 * B, 58 * B),
        ("Next quarter gross margin", None, None),
    ]
    assert [(o.label, o.text) for o in out.outlook] == [
        ("Full year", None),
        ("Demand", "Demand stays ahead of supply."),
        ("Costs and margins", None),
        ("Spending plans", None),
        ("Risks they named", None),
        ("Changed since last quarter", None),
    ]
    data_center, gaming = out.segments
    assert (data_center.share_pct, data_center.change_pct) == (90.0, pytest.approx(50.0))
    assert (gaming.share_pct, gaming.change_pct) == (10.0, None)
    assert out.customers is not None and out.customers.three_largest_pct == 48
    assert [(o.label, o.amount) for o in out.one_offs] == [("Closing a site", -0.3 * B)]
    assert [(c.isin, c.name, c.tie) for c in out.connections] == [
        (OTHER, "Other Corp", "buys its systems")
    ]
    assert out.orders is not None and out.orders.row.value == 81 * B
    assert out.orders.quarters == pytest.approx(1.5) and out.orders.row.trend == [
        60 * B,
        70 * B,
        81 * B,
    ]
    assert out.insider_filings == 2  # since the results came out
    assert len(out.reading) == 3
    assert [(w.period_end, w.verdict) for w in out.history] == [
        (ENDS[0], None), (ENDS[1], "none"), (ENDS[2], "more"),
    ]  # fmt: skip
    assert (out.history_kept, out.history_judged) == (1, 1)
    assert out.next_report is not None and out.next_report.day == day("2027-01-27")
    assert [row.label for row in out.numbers][:1] == ["Revenue, quarter"]


def test_edgars_rows_are_shown_only_while_they_are_about_the_reads_quarter():
    held = company([quarter_read(ENDS[1], layout())], revenue=[40, 44, 54])
    out = reports.read(book(held), ISIN)
    assert out is not None and out.available
    assert out.numbers == [] and out.money == []  # EDGAR is a quarter ahead of the read


def test_a_company_without_a_stored_read_is_not_available_and_a_fund_has_no_read():
    out = reports.read(book(company([], revenue=[40, 44, 54])), ISIN)
    assert out is not None and not out.available
    assert out.verdict is None and out.reading == [] and out.next_report is not None
    assert reports.read(book(), "US92189F1066") is None


# --- the page ---


def test_the_page_counts_reads_and_guidance_kept_and_names_the_next_report():
    before = quarter_read(ENDS[1], layout(revenue=(48 * B, 50 * B)), out="2026-07-29")
    latest = quarter_read(ENDS[2], layout())
    kept = company([latest, before], revenue=[40, 44, 54])
    kept.last_results = day("2026-10-28")
    kept.figures.prices = PRICES
    waiting = company([latest], revenue=[40, 44, 54])  # newer results are out, not read yet
    waiting.figures.isin, waiting.name, waiting.last_results = OTHER, "Other Corp", TODAY
    silent = company([])
    silent.figures.isin, silent.name = "US0000000003", "No Filer"

    page = reports.page(book(kept, waiting, silent, next_day="2027-01-27"))

    assert page.season == reports.SeasonOut(
        companies=3, read=1, with_guidance=1, kept=1,
        next=Named(isin=ISIN, name="Sample Chips"), next_day=day("2027-01-27"),
    )  # fmt: skip
    first, second, third = page.lanes
    assert (first.has_read, first.word, first.last_report) == (True, "more", day("2026-10-28"))
    assert first.next_day_pct == pytest.approx(5.0) and first.share_pct == 12.5
    assert (first.next_report.available, first.next_report.day) == (True, day("2027-01-27"))
    assert (second.has_read, second.word, second.last_report) == (False, None, TODAY)
    assert (third.has_read, third.last_report, third.next_day_pct) == (False, None, None)
    assert not third.next_report.available


def test_the_record_puts_every_company_into_columns_of_calendar_quarters():
    assert reports.calendar_quarter(day("2026-09-30")) == (2026, 3)
    assert reports.calendar_quarter(day("2026-07-26")) == (2026, 2)  # May to July
    assert reports.calendar_quarter(day("2027-01-31")) == (2026, 4)  # November to January
    before = quarter_read(ENDS[1], layout(revenue=(48 * B, 50 * B)), out="2026-07-29")
    latest = quarter_read(ENDS[2], layout(revenue=(60 * B, 62 * B)))
    first = company([latest, before], revenue=[40, 44, 54])
    behind = company([quarter_read(ENDS[1], layout())], revenue=[40, 44, 47])
    behind.figures.isin, behind.name = OTHER, "Other Corp"
    behind.figures.figures["revenue"].pop()  # its third quarter is not out yet
    none = company([])
    none.figures.isin, none.name = "US0000000003", "No Filer"

    page = reports.page(book(first, behind, none))

    assert page.quarters == ["Q4 24", "Q1 25", "Q2 25", "Q3 25", "Q4 25", "Q1 26", "Q2 26", "Q3 26"]
    one, two, three = page.record
    assert one.cells == [None] * 5 + [None, "none", "more"]  # no read of the first quarter
    assert (one.kept, one.judged) == (1, 1)
    assert two.cells == [None] * 6 + ["none", None] and (two.kept, two.judged) == (0, 0)
    assert three.cells == [None] * 8
    assert reports.page(book()).quarters == []
