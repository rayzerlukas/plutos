"""The Reports page, and the read blocks of a position page.

One `Book` of plain values goes in: per company held or watched the reads that passed every check
(`plutos.claude.reads`), its figures from SEC EDGAR, its prices and its next report
date. `load` fills it from the database, `plutos.demo` from sample data, so both go
through the same code.

Rules first: whatever a rule can compute is computed here and not taken from a read.

- The numbers of a quarter are EDGAR's figures (`plutos.figures`), the same rows the
  position page shows.
- "Did they do what they said?" holds the range the company gave in the quarter before
  (from that quarter's read, where it stands with its quote) against what EDGAR's
  figures say it then did: above the range, inside it, or short of it.
- The price's reaction is the first close after the results came out against the close
  before, from the prices plutos has.
- "What changed since last quarter" and the revenue bars set the read's quarter against
  the quarter before and the one a year before, from EDGAR's figures, and the range
  the company gave now against the one it gave a quarter earlier, from the two reads.
  While the report is not filed, EDGAR has nothing for the newest quarter: then the
  revenue and the operating income the read took from the announcement stand for it.

A read supplies only what has to be read: the one-line verdict, the split of revenue,
the largest customers, one-off items, the company's own outlook, the reading and the
connections. An item with the status "not reported" is passed on as None and the page
says "Not reported"; a company without a stored read says "Not available".
"""

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos import briefing as briefing_rules
from plutos import figures as figure_rules
from plutos import portfolio as portfolio_rules
from plutos import rules
from plutos.briefing import Briefing, Named, NextReportOut
from plutos.claude import reads as read_rules
from plutos.claude.reads import Number, ReadLayout
from plutos.collectors import edgar
from plutos.db import models
from plutos.db.models import FilingKind, Kind
from plutos.figures import FigureRow
from plutos.portfolio import Portfolio

EXCHANGE_TZ = ZoneInfo("America/New_York")
CLOSE = dt.time(16, 0)
"""US exchanges close at four in the afternoon, New York time: results that come out
later move the price on the next trading day."""
AROUND = 10
"""Trading days shown before and after the results."""
QUARTERS = 8
"""Quarters in "Do they keep their word?"."""
QUARTER_DAYS = (80, 100)
"""A read is the quarter before another if its last day lies this many days earlier."""
MARGIN_SLACK = 0.05
"""Gross margins are stated with one decimal."""

NUMBERS = ("revenue_quarter", "gross_margin", "operating_margin", "net_income", "eps",
           "free_cash_flow", "shares")  # fmt: skip
MONEY = ("cash", "debt", "net_cash", "buybacks_12m", "dividend_yield")
OUTLOOK: tuple[tuple[str, str], ...] = (
    ("full_year", "Full year"),
    ("demand", "Demand"),
    ("costs", "Costs and margins"),
    ("spending", "Spending plans"),
    ("risks", "Risks they named"),
    ("changed", "Changed since last quarter"),
)

_GUIDED: tuple[tuple[str, Literal["money", "percent"], str], ...] = (
    ("Next quarter revenue", "money", "revenue"),
    ("Next quarter gross margin", "percent", "gross_margin"),
)

Kept = Literal["above", "as_said", "short"]
Verdict = Literal["more", "as_said", "short", "none"]
"""A quarter against the company's own guidance; "none": it gave none (or the quarter
before has no read)."""


@dataclass(frozen=True)
class QuarterRead:
    """A stored read and the two filings it was written from."""

    period_end: dt.date
    results_day: dt.date
    results_at: dt.datetime | None
    """When the results came out (EDGAR's time of receipt), where it is known."""
    report_day: dt.date | None
    """None for a read written from the announcement, before the report was filed."""
    written_at: dt.datetime
    layout: ReadLayout
    results_url: str | None = None
    report_url: str | None = None


@dataclass
class Company:
    figures: figure_rules.Company
    """EDGAR's figures and the main listing's prices (`plutos.figures`)."""
    name: str
    ticker: str | None
    reads: list[QuarterRead] = field(default_factory=list)
    """Newest first."""
    shares_on: Callable[[dt.date], float] = lambda day: 0.0
    """Shares held at the end of a day."""
    rate: Callable[[dt.date], float | None] = lambda day: None
    """Euros for one unit of the price's currency on a day."""
    last_results: dt.date | None = None
    """The newest results announcement at EDGAR, read or not."""
    insiders: Sequence[dt.date] = ()
    """The days of the insider filings (form 4) at EDGAR."""

    @property
    def isin(self) -> str:
        return self.figures.isin

    @property
    def watched(self) -> bool:
        """True for a company that is watched, not held: it has a read like any other,
        and nothing that needs shares (no weight, no euros gained after results)."""
        return not self.figures.held


@dataclass
class Book:
    today: dt.date
    companies: list[Company] = field(default_factory=list)
    """Every company held, largest position first, then every company watched."""
    briefing: Briefing | None = None
    tickers: dict[str, Named] = field(default_factory=dict)
    """What is held, by ticker: for a read's connections."""
    share_pct: dict[str, float | None] = field(default_factory=dict)


# --- answers ---


class Statement(BaseModel):
    text: str
    quote: str
    """The exact words of the document the statement rests on."""


class KeptOut(BaseModel):
    label: str
    unit: Literal["money", "percent"]
    low: float
    high: float
    did: float
    verdict: Kept
    quote: str


class PricePoint(BaseModel):
    day: dt.date
    close: float


class ReactionOut(BaseModel):
    day: dt.date
    """The first trading day after the results came out."""
    next_day_pct: float
    position_eur: float | None
    """What that move did to the shares held on that day; None where none were held."""
    since_pct: float
    prices: list[PricePoint]
    """From ten trading days before to ten after."""
    before: dt.date
    """The close the move is measured from."""


class SegmentOut(BaseModel):
    name: str
    revenue: float
    change_pct: float | None
    share_pct: float
    quote: str


class CustomersOut(BaseModel):
    largest_pct: float
    three_largest_pct: float
    quote: str


class OneOffOut(BaseModel):
    label: str
    amount: float
    quote: str


class RangeOut(BaseModel):
    label: str
    unit: Literal["money", "percent"]
    low: float | None
    """None means "Not reported"."""
    high: float | None
    quote: str | None


class OutlookOut(BaseModel):
    label: str
    text: str | None
    """None means "Not reported"."""
    quote: str | None


class ConnectionOut(BaseModel):
    isin: str
    name: str
    tie: str
    quote: str


class OrdersOut(BaseModel):
    row: FigureRow
    quarters: float | None
    """The orders as a multiple of the quarter's revenue."""


class RangeMoveOut(BaseModel):
    """A range the company gave for the next quarter, beside the one it gave a quarter
    earlier for the quarter this read is about."""

    label: str
    unit: Literal["money", "percent"]
    low: float
    high: float
    was_low: float | None
    """None: the read of the quarter before holds no such range (or there is none)."""
    was_high: float | None


class ChangedOut(BaseModel):
    """ "What changed since last quarter": the read's quarter against the one before and
    the one a year before, and the new guidance against the last. All of it is computed
    from what is stored; None means "Not available"."""

    revenue: float | None
    revenue_on_quarter_pct: float | None
    revenue_on_year_pct: float | None
    operating_margin: float | None
    """Operating income as a share of revenue, in percent."""
    operating_margin_points: float | None
    """Against the same quarter a year before, in percentage points."""
    free_cash_flow: float | None
    free_cash_flow_margin: float | None
    guidance: list[RangeMoveOut]
    """The ranges the company gave this time; empty if it gave none."""


class BarOut(BaseModel):
    period_end: dt.date
    revenue: float


class WordOut(BaseModel):
    period_end: dt.date
    verdict: Verdict | None
    """None: no read stored for the quarter."""


class ReadOut(BaseModel):
    isin: str
    name: str
    watched: bool = False
    """True for a company on the watchlist: its page is the watched one."""
    available: bool
    """False where no read is stored: the page says "Not available"."""
    currency: str | None = None
    period_end: dt.date | None = None
    results_out: dt.date | None = None
    report_filed: dt.date | None = None
    written_at: dt.datetime | None = None
    results_url: str | None = None
    report_url: str | None = None
    verdict: Statement | None = None
    word: Verdict | None = None
    kept: list[KeptOut] = []
    reaction: ReactionOut | None = None
    numbers: list[FigureRow] = []
    segments: list[SegmentOut] = []
    customers: CustomersOut | None = None
    money: list[FigureRow] = []
    one_offs: list[OneOffOut] = []
    orders: OrdersOut | None = None
    insider_filings: int | None = None
    """Insider filings at SEC EDGAR since the results came out."""
    guidance: list[RangeOut] = []
    outlook: list[OutlookOut] = []
    reading: list[Statement] = []
    connections: list[ConnectionOut] = []
    changed: ChangedOut | None = None
    revenue_bars: list[BarOut] = []
    """Revenue of up to eight quarters, the read's quarter last."""
    history: list[WordOut] = []
    """The last eight quarters, oldest first."""
    history_kept: int = 0
    history_judged: int = 0
    next_report: NextReportOut | None = None


class LaneOut(BaseModel):
    isin: str
    name: str
    ticker: str | None
    watched: bool = False
    share_pct: float | None
    has_read: bool
    last_report: dt.date | None
    """The day of the newest results at SEC EDGAR; None where it has none."""
    word: Verdict | None
    next_day_pct: float | None
    position_eur: float | None
    next_report: NextReportOut


class SeasonOut(BaseModel):
    companies: int
    read: int
    """Companies whose newest results have a stored read."""
    with_guidance: int
    kept: int
    """Of those, the ones that did what they said or more."""
    next: Named | None
    next_day: dt.date | None


class RecordRow(BaseModel):
    isin: str
    name: str
    watched: bool = False
    cells: list[Verdict | None]
    """One per column of `ReportsOut.quarters`; None: no read stored for that quarter."""
    kept: int
    judged: int
    """Quarters with a read and guidance to hold it against."""


class ReportsOut(BaseModel):
    today: dt.date
    season: SeasonOut
    lanes: list[LaneOut]
    quarters: list[str]
    """The last eight calendar quarters any company has figures for, oldest first."""
    record: list[RecordRow]


# --- held against its own guidance ---


def _value(points: Sequence[figure_rules.Point], end: dt.date) -> float | None:
    return next((p.value for p in points if p.end == end), None)


def _before(company: Company, read: QuarterRead) -> QuarterRead | None:
    """The read of the quarter before."""
    low, high = QUARTER_DAYS
    return next(
        (r for r in company.reads if low <= (read.period_end - r.period_end).days <= high), None
    )


def _held_against(low: float, high: float, did: float, slack: float = 0.0) -> Kept:
    if did > high + slack:
        return "above"
    return "short" if did < low - slack else "as_said"


def kept(company: Company, read: QuarterRead) -> list[KeptOut]:
    """What the company said a quarter earlier against what it then did."""
    before = _before(company, read)
    if before is None:
        return []
    said = before.layout.guidance
    figures = company.figures.figures
    revenue = _value(figures.get("revenue", ()), read.period_end)
    gross = _value(figures.get("gross_profit", ()), read.period_end)
    out: list[KeptOut] = []
    if said.revenue.status == "reported" and revenue is not None:
        low, high = said.revenue.low, said.revenue.high
        out.append(
            KeptOut(
                label="Revenue",
                unit="money",
                low=low,
                high=high,
                did=revenue,
                verdict=_held_against(low, high, revenue),
                quote=said.revenue.quote,
            )
        )
    if said.gross_margin.status == "reported" and revenue and gross is not None:
        low, high, did = said.gross_margin.low, said.gross_margin.high, gross / revenue * 100
        out.append(
            KeptOut(
                label="Gross margin",
                unit="percent",
                low=low,
                high=high,
                did=did,
                verdict=_held_against(low, high, did, MARGIN_SLACK),
                quote=said.gross_margin.quote,
            )
        )
    return out


def word(checks: Sequence[KeptOut]) -> Verdict:
    """One word for a quarter: short if it fell short anywhere, more if it did more
    somewhere, else as said."""
    if not checks:
        return "none"
    if any(c.verdict == "short" for c in checks):
        return "short"
    return "more" if any(c.verdict == "above" for c in checks) else "as_said"


# --- the price around the results ---


def reaction(company: Company, read_day: dt.date, at: dt.datetime | None) -> ReactionOut | None:
    """The first close after the results came out against the close before. Results
    whose time is not known count as out after the close, as most are."""
    prices = list(company.figures.prices)
    after_close = at is None or at.astimezone(EXCHANGE_TZ).time() >= CLOSE
    out_day = read_day if at is None else at.astimezone(EXCHANGE_TZ).date()
    first = out_day + dt.timedelta(days=1) if after_close else out_day
    index = next((i for i, (day, _) in enumerate(prices) if day >= first), None)
    if index is None or index == 0:
        return None
    (before, base), (day, close) = prices[index - 1], prices[index]
    if base <= 0:
        return None
    shares, rate = company.shares_on(before), company.rate(day)
    shown = prices[max(0, index - 1 - AROUND) : index + AROUND]
    return ReactionOut(
        day=day,
        before=before,
        next_day_pct=(close / base - 1) * 100,
        position_eur=shares * (close - base) * rate if shares > 0 and rate else None,
        since_pct=(prices[-1][1] / base - 1) * 100,
        prices=[PricePoint(day=d, close=c) for d, c in shown],
    )


# --- one read ---


def _orders(company: Company, end: dt.date) -> OrdersOut | None:
    points = [p for p in company.figures.figures.get("orders_signed", ()) if p.end <= end]
    now = _value(points, end)
    if now is None:
        return None
    ends = [p.end for p in points]
    year_ago = figure_rules.year_before(ends, end)
    was = _value(points, year_ago) if year_ago else None
    revenue = _value(company.figures.figures.get("revenue", ()), end)
    return OrdersOut(
        row=FigureRow(
            id="orders_signed",
            label="Orders already signed",
            unit="money",
            value=now,
            change=figure_rules.year_on_year("money", now, was, neutral=False),
            trend=[p.value for p in points[-QUARTERS:]],
        ),
        quarters=now / revenue if revenue else None,
    )


def _by_quarter(company: Company, read: QuarterRead, figure: str, own: Number) -> dict[
    dt.date, float
]:  # fmt: skip
    """A figure by quarter end, up to the read's quarter: what the company tagged at
    EDGAR. While EDGAR has nothing for the read's own quarter (the report is not filed
    yet), the number the read took from the announcement stands for it."""
    values = {
        p.end: p.value for p in company.figures.figures.get(figure, ()) if p.end <= read.period_end
    }
    if read.period_end not in values and own.status == "reported":
        values[read.period_end] = own.value
    return values


def _share_of(part: float | None, whole: float | None) -> float | None:
    return part / whole * 100 if part is not None and whole is not None and whole > 0 else None


def _on(now: float | None, was: float | None) -> float | None:
    """The change in percent; None where there is nothing to set it against."""
    return (now / was - 1) * 100 if now is not None and was is not None and was > 0 else None


def changed(company: Company, read: QuarterRead) -> ChangedOut:
    """The read's quarter against the quarter before and the one a year before."""
    end = read.period_end
    revenue = _by_quarter(company, read, "revenue", read.layout.figures.revenue)
    operating = _by_quarter(company, read, "operating_income", read.layout.figures.operating_income)
    low, high = QUARTER_DAYS
    before = next((e for e in revenue if low <= (end - e).days <= high), None)
    year_ago = figure_rules.year_before(sorted(revenue), end)
    now = revenue.get(end)
    margin = _share_of(operating.get(end), now)
    margin_was = _share_of(operating.get(year_ago), revenue.get(year_ago)) if year_ago else None
    stored = company.figures.figures
    from_operations = _value(stored.get("operating_cash_flow", ()), end)
    spent = _value(stored.get("capital_spending", ()), end)
    free = from_operations - spent if from_operations is not None and spent is not None else None
    earlier = _before(company, read)
    moves: list[RangeMoveOut] = []
    for label, unit, name in _GUIDED:
        span = getattr(read.layout.guidance, name)
        if span.status != "reported":
            continue
        was = getattr(earlier.layout.guidance, name) if earlier else None
        if was is not None and was.status != "reported":
            was = None
        moves.append(
            RangeMoveOut(
                label=label,
                unit=unit,
                low=span.low,
                high=span.high,
                was_low=was.low if was else None,
                was_high=was.high if was else None,
            )
        )
    return ChangedOut(
        revenue=now,
        revenue_on_quarter_pct=_on(now, revenue.get(before) if before else None),
        revenue_on_year_pct=_on(now, revenue.get(year_ago) if year_ago else None),
        operating_margin=margin,
        operating_margin_points=(
            margin - margin_was if margin is not None and margin_was is not None else None
        ),
        free_cash_flow=free,
        free_cash_flow_margin=_share_of(free, now),
        guidance=moves,
    )


def revenue_bars(company: Company, read: QuarterRead) -> list[BarOut]:
    """Revenue of the last quarters up to the read's, oldest first."""
    revenue = _by_quarter(company, read, "revenue", read.layout.figures.revenue)
    return [BarOut(period_end=end, revenue=revenue[end]) for end in sorted(revenue)[-QUARTERS:]]


def _history(company: Company) -> list[WordOut]:
    """The last eight quarters EDGAR has figures for, oldest first."""
    ends = sorted({p.end for p in company.figures.figures.get("revenue", ())})[-QUARTERS:]
    by_end = {r.period_end: r for r in company.reads}
    return [
        WordOut(
            period_end=end,
            verdict=word(kept(company, by_end[end])) if end in by_end else None,
        )
        for end in ends
    ]


def calendar_quarter(end: dt.date) -> tuple[int, int]:
    """The calendar quarter most of a company's quarter lies in: one that ends on
    26 July covers May to July and counts as the second quarter."""
    middle = end - dt.timedelta(days=45)
    return middle.year, (middle.month - 1) // 3 + 1


def _record(companies: Sequence[Company]) -> tuple[list[str], list[RecordRow]]:
    """Every company's last quarters side by side, in columns of calendar quarters."""
    histories = {
        c.isin: {calendar_quarter(w.period_end): w for w in _history(c)} for c in companies
    }
    latest = max((q for history in histories.values() for q in history), default=None)
    if latest is None:
        return [], []
    columns: list[tuple[int, int]] = []
    year, quarter = latest
    for _ in range(QUARTERS):
        columns.insert(0, (year, quarter))
        year, quarter = (year, quarter - 1) if quarter > 1 else (year - 1, 4)
    rows: list[RecordRow] = []
    for company in companies:
        history = histories[company.isin]
        cells: list[Verdict | None] = [
            history[q].verdict if q in history else None for q in columns
        ]
        judged = [v for v in cells if v in ("more", "as_said", "short")]
        rows.append(
            RecordRow(
                isin=company.isin,
                name=company.name,
                watched=company.watched,
                cells=cells,
                kept=sum(v != "short" for v in judged),
                judged=len(judged),
            )
        )
    return [f"Q{quarter} {year % 100:02d}" for year, quarter in columns], rows


def _next_report(book: Book, isin: str) -> NextReportOut:
    if book.briefing is None:
        return NextReportOut(available=False, day=None, source_url=None)
    return briefing_rules.next_report(book.briefing, isin)


def read(book: Book, isin: str) -> ReadOut | None:
    """The newest read of a company held or watched; None for something that is not
    one."""
    company = next((c for c in book.companies if c.isin == isin), None)
    if company is None:
        return None
    upcoming = _next_report(book, isin)
    if not company.reads:
        return ReadOut(
            isin=isin,
            name=company.name,
            watched=company.watched,
            available=False,
            next_report=upcoming,
        )
    newest = company.reads[0]
    layout = newest.layout
    rows = {
        row.id: row for block in figure_rules.build(company.figures).blocks for row in block.rows
    }
    latest_figures = max((p.end for p in company.figures.figures.get("revenue", ())), default=None)
    # the figure rows are about EDGAR's latest quarter: shown only if that is this one
    current = latest_figures == newest.period_end
    checks = kept(company, newest)
    total = sum(s.revenue for s in layout.segments)
    history = _history(company)
    judged = [w for w in history if w.verdict in ("more", "as_said", "short")]
    said = layout.guidance
    return ReadOut(
        isin=isin,
        name=company.name,
        watched=company.watched,
        available=True,
        currency=company.figures.currency,
        period_end=newest.period_end,
        results_out=newest.results_day,
        report_filed=newest.report_day,
        written_at=newest.written_at,
        results_url=newest.results_url,
        report_url=newest.report_url,
        verdict=Statement(text=layout.verdict.text, quote=layout.verdict.quote),
        word=word(checks),
        kept=checks,
        reaction=reaction(company, newest.results_day, newest.results_at),
        numbers=[rows[i] for i in NUMBERS if i in rows] if current else [],
        segments=[
            SegmentOut(
                name=s.name,
                revenue=s.revenue,
                change_pct=(
                    (s.revenue / s.year_ago.value - 1) * 100
                    if s.year_ago.status == "reported" and s.year_ago.value > 0
                    else None
                ),
                share_pct=s.revenue / total * 100 if total > 0 else 0.0,
                quote=s.quote,
            )
            for s in layout.segments
        ],
        customers=(
            CustomersOut(
                largest_pct=layout.customers.largest_pct,
                three_largest_pct=layout.customers.three_largest_pct,
                quote=layout.customers.quote,
            )
            if layout.customers.status == "reported"
            else None
        ),
        money=[rows[i] for i in MONEY if i in rows] if current else [],
        one_offs=[
            OneOffOut(label=o.label, amount=o.amount, quote=o.quote) for o in layout.one_offs
        ],
        orders=_orders(company, newest.period_end),
        insider_filings=sum(day >= newest.results_day for day in company.insiders),
        guidance=[
            RangeOut(
                label=label,
                unit=unit,
                low=span.low if span.status == "reported" else None,
                high=span.high if span.status == "reported" else None,
                quote=span.quote if span.status == "reported" else None,
            )
            for label, unit, span in _GUIDED
            for span in (getattr(said, span),)
        ],
        outlook=[
            OutlookOut(
                label=label,
                text=item.text if item.status == "reported" else None,
                quote=item.quote if item.status == "reported" else None,
            )
            for name, label in OUTLOOK
            for item in (getattr(layout.outlook, name),)
        ],
        reading=[Statement(text=s.text, quote=s.quote) for s in layout.reading],
        connections=[
            ConnectionOut(isin=held.isin, name=held.name, tie=c.tie, quote=c.quote)
            for c in layout.connections
            for held in (book.tickers.get(c.ticker.strip().upper()),)
            if held is not None and held.isin != isin
        ],
        changed=changed(company, newest),
        revenue_bars=revenue_bars(company, newest),
        history=history,
        history_kept=sum(w.verdict in ("more", "as_said") for w in judged),
        history_judged=len(judged),
        next_report=upcoming,
    )


# --- the page ---


def page(book: Book) -> ReportsOut:
    lanes: list[LaneOut] = []
    for company in book.companies:
        newest = company.reads[0] if company.reads else None
        # a read counts for the lane only while it is about the newest results
        fresh = newest if newest and newest.results_day == company.last_results else None
        moved = (
            reaction(company, fresh.results_day, fresh.results_at)
            if fresh
            else reaction(company, company.last_results, None)
            if company.last_results
            else None
        )
        lanes.append(
            LaneOut(
                isin=company.isin,
                name=company.name,
                ticker=company.ticker,
                watched=company.watched,
                share_pct=book.share_pct.get(company.isin),
                has_read=fresh is not None,
                last_report=company.last_results,
                word=word(kept(company, fresh)) if fresh else None,
                next_day_pct=moved.next_day_pct if moved else None,
                position_eur=moved.position_eur if moved else None,
                next_report=_next_report(book, company.isin),
            )
        )
    guided = [lane for lane in lanes if lane.word in ("more", "as_said", "short")]
    dated = [lane for lane in lanes if lane.next_report.day is not None]
    soonest = min(dated, key=lambda lane: lane.next_report.day or dt.date.max, default=None)
    quarters, record = _record(book.companies)
    return ReportsOut(
        today=book.today,
        season=SeasonOut(
            companies=len(lanes),
            read=sum(lane.has_read for lane in lanes),
            with_guidance=len(guided),
            kept=sum(lane.word != "short" for lane in guided),
            next=(
                Named(isin=soonest.isin, name=soonest.name, watched=soonest.watched)
                if soonest
                else None
            ),
            next_day=soonest.next_report.day if soonest else None,
        ),
        lanes=lanes,
        quarters=quarters,
        record=record,
    )


# --- from the database ---


def _address(cik: str | None, accession: str, name: str | None) -> str | None:
    if not cik or not name:
        return None
    return edgar.DOCUMENT_URL.format(number=int(cik), folder=accession.replace("-", ""), name=name)


async def _company(
    session: AsyncSession,
    portfolio: Portfolio,
    isin: str,
    name: str,
    ticker: str | None,
    main_symbol: str | None,
    main_currency: str | None,
    *,
    watched: bool,
) -> Company:
    """One company with what the filings check and the reads job stored for it."""
    today = portfolio.day
    prices = portfolio.prices(main_symbol) if main_symbol else []
    figures = await figure_rules.load(
        session, isin, Kind.COMPANY, today, prices, main_currency, held=not watched
    )
    instrument = await session.get(models.Instrument, isin)
    cik = instrument.cik if instrument else None
    filings = {
        f.accession: f
        for f in (
            await session.scalars(select(models.Filing).where(models.Filing.isin == isin))
        ).all()
    }
    stored = await session.scalars(
        select(models.Read)
        .where(models.Read.isin == isin, models.Read.layout.is_not(None))
        .order_by(models.Read.period_end.desc())
    )
    reads: list[QuarterRead] = []
    for item in stored.all():
        results = filings.get(item.results_accession)
        report = filings.get(item.report_accession) if item.report_accession else None
        if results is None or item.layout is None:
            continue
        if report is None and item.report_accession:
            continue
        reads.append(
            QuarterRead(
                period_end=item.period_end,
                results_day=results.filed,
                results_at=results.accepted_at,
                report_day=report.filed if report else None,
                written_at=item.written_at,
                layout=read_rules.ReadLayout.model_validate(item.layout),
                results_url=_address(cik, results.accession, results.exhibit),
                report_url=_address(cik, report.accession, report.document) if report else None,
            )
        )
    lines = portfolio.lines_of(isin)  # none for something watched: no shares on any day
    keys = {line.key for line in lines}
    trades = [t for t in portfolio.trades if t.line in keys]
    held = sum(line.shares for line in lines)
    currency = main_currency or "USD"
    return Company(
        figures=figures,
        name=name,
        ticker=ticker,
        reads=reads,
        shares_on=lambda day: rules.shares_on(trades, held, day),
        rate=lambda day: portfolio.rate(currency, day),
        last_results=max(
            (f.filed for f in filings.values() if f.kind is FilingKind.RESULTS), default=None
        ),
        insiders=[f.filed for f in filings.values() if f.kind is FilingKind.INSIDER],
    )


def _ticker(symbol: str | None) -> str | None:
    """The ticker of a listing at EODHD: `NVDA.US` is `NVDA`."""
    return symbol.rsplit(".", 1)[0].upper() if symbol else None


async def load(session: AsyncSession, portfolio: Portfolio, briefing: Briefing) -> Book:
    """Every company held or watched with what the filings check and the reads job
    stored: what is held first, the largest position first, then what is watched in the
    order it was added."""
    rows = portfolio_rules.positions(portfolio, "1M").positions
    book = Book(
        today=portfolio.day,
        briefing=briefing,
        # by the ticker the reads job names a position with: the main listing's
        tickers={
            (_ticker(portfolio.papers[row.isin].main_symbol) or row.ticker.upper()): Named(
                isin=row.isin, name=row.name
            )
            for row in rows
        },
        share_pct={row.isin: row.share_pct for row in rows},
    )
    for row in rows:
        paper = portfolio.papers[row.isin]
        if paper.kind is Kind.COMPANY:
            book.companies.append(
                await _company(
                    session,
                    portfolio,
                    row.isin,
                    paper.name,
                    row.ticker,
                    paper.main_symbol,
                    paper.main_currency,
                    watched=False,
                )
            )
    for watch in portfolio.watched.values():
        if watch.kind is Kind.COMPANY:
            book.companies.append(
                await _company(
                    session,
                    portfolio,
                    watch.isin,
                    watch.name,
                    _ticker(watch.main_symbol or watch.symbol),
                    watch.main_symbol,
                    watch.main_currency,
                    watched=True,
                )
            )
    return book
