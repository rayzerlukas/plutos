"""Key figures of a company, for its position page.

`build` turns one `Company` of plain values into the blocks of the page. `load` fills the
company from what the EDGAR collector stored, `plutos.demo` from the sample
figures, so both go through the same code.

Everything here is a rule. What EDGAR delivers is a handful of figures per quarter
(`plutos.collectors.edgar.FIGURES`); the rest follows from them:

- **A margin** is a figure as a share of the same quarter's revenue.
- **Free cash flow** is cash from operations less spending on equipment.
- **Net cash** is cash less long-term debt.
- **12 months** is the sum of four quarters that follow each other and cover a year.
- **Market value** is the main listing's price times the shares outstanding, only where
  the price and the company's figures are in the same currency. Valuation sets today's
  market value against the last 12 months; its trend sets the price at the end of each
  quarter against the 12 months up to it.
- **Year on year** compares with the quarter that ended a year before, found by its
  date. A company with too short a history has none.
- **5-year average** is the average of the quarter ends of the last five years, only
  where the history covers them.

A figure the company does not report, or a row that needs one, has no value: the page
says "Not available".
"""

import datetime as dt
import itertools
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos import rules
from plutos.db import models
from plutos.db.models import DividendKind, Kind
from plutos.rules import Series

QUARTERS_SHOWN = 8
YEAR_DAYS = (350, 380)
"""How far apart two quarter ends a year from each other lie, in days: 52 or 53 weeks, or
a calendar year."""
AVERAGE_YEARS = 5
AVERAGE_QUARTERS = 16
"""A 5-year average needs at least this many quarters with a value."""
AVERAGE_SLACK_DAYS = 100
"""The history covers five years if it starts at most this many days into them."""
RATIO_LIMIT = 2000
"""A valuation ratio at or above this says nothing (earnings near zero): "none"."""

Unit = Literal["money", "per_share", "percent", "percent2", "times", "shares", "euros"]
"""How a row's value is written: `$39.0bn`, `$2.46`, `61.0%`, `0.03%`, `47.2`,
`24.10bn`, `€1.26`."""


@dataclass(frozen=True)
class Point:
    start: dt.date | None
    """The first day of the quarter; None for a value at a point in time."""
    end: dt.date
    value: float


@dataclass
class Company:
    """What is known about one paper's company, as plain values."""

    isin: str
    kind: Kind
    today: dt.date
    figures: dict[str, list[Point]] = field(default_factory=dict)
    """EDGAR's figures by id, each oldest first."""
    currency: str | None = None
    """The currency the company reports in, as EDGAR names it (`USD`)."""
    filed: dt.date | None = None
    """When the report on the latest quarter was filed."""
    prices: Series = ()
    """Daily prices of the main listing, the latest quote last."""
    price_currency: str | None = None
    dividends: Sequence[tuple[dt.date, float]] = ()
    """Euros received from this paper by day, before tax."""
    held: bool = True
    """False for a company that is watched: the card then has no row about the owner's
    own dividends."""


class Change(BaseModel):
    kind: Literal["percent", "points", "was", "average", "none", "note"]
    """`percent`: changed by so many percent. `points`: a percentage changed by so many
    points. `was`: the earlier value, where a percent change would say nothing (a loss
    turned into a profit). `average`: the 5-year average. `none`: nothing then and
    nothing now. `note`: a word instead of a number."""
    value: float | None = None
    note: str | None = None
    tone: Literal["up", "down", "flat"] = "flat"


class FigureRow(BaseModel):
    id: str
    label: str
    unit: Unit
    value: float | None
    """None means "Not available"."""
    change: Change | None
    """The second column; None means "Not available"."""
    trend: list[float]
    """Up to eight quarters, oldest first."""


class FigureBlock(BaseModel):
    id: str
    title: str
    column: str
    """What the second column holds: "Year on year" or "5-year average"."""
    rows: list[FigureRow]


class FiguresOut(BaseModel):
    isin: str
    available: bool
    """False where there are no company figures at all (a fund, a company without
    quarterly reports): the page says "Not available" once, for the whole card."""
    quarter_end: dt.date | None
    """The last day of the latest quarter the figures are for."""
    filed: dt.date | None
    currency: str | None
    quarters: int
    """How many quarters the trends show."""
    blocks: list[FigureBlock]


Quarters = dict[dt.date, float]
"""A value per quarter end."""


def _quarters(points: Sequence[Point]) -> Quarters:
    return {p.end: p.value for p in points}


def _both(
    a: Sequence[Point], b: Sequence[Point], fn: Callable[[float, float], float]
) -> list[Point]:
    """A figure made of two others, for the quarters both have."""
    other = _quarters(b)
    return [Point(p.start, p.end, fn(p.value, other[p.end])) for p in a if p.end in other]


def _cash_and_investments(figures: Mapping[str, Sequence[Point]]) -> Sequence[Point]:
    """Cash with the short-term investments, as far as the company reports them: its
    own total of the two where it reports one; else its cash plus its short-term
    investments, for the quarters it reports both; else its cash."""
    total = figures.get("cash_and_investments")
    if total:
        return total
    cash, invested = figures.get("cash", ()), figures.get("short_term_investments")
    return _both(cash, invested, lambda a, b: a + b) if invested else cash


def _share(part: Sequence[Point], whole: Sequence[Point]) -> Quarters:
    """`part` as a percentage of `whole`, where `whole` is above zero."""
    base = _quarters(whole)
    return {p.end: p.value / base[p.end] * 100 for p in part if base.get(p.end, 0) > 0}


def twelve_months(points: Sequence[Point]) -> Quarters:
    """The sum of the four quarters up to each quarter end, where the four follow each
    other without a gap and cover a year."""
    out: Quarters = {}
    day = dt.timedelta(days=1)
    for i in range(3, len(points)):
        four = points[i - 3 : i + 1]
        first = four[0].start
        if first is None or any(
            later.start != earlier.end + day for earlier, later in itertools.pairwise(four)
        ):
            continue
        if YEAR_DAYS[0] <= (four[3].end - first).days + 1 <= YEAR_DAYS[1]:
            out[four[3].end] = sum(p.value for p in four)
    return out


def year_before(ends: Sequence[dt.date], end: dt.date) -> dt.date | None:
    """The quarter end a year before `end`, among the quarter ends there are."""
    for other in ends:
        if YEAR_DAYS[0] <= (end - other).days <= YEAR_DAYS[1]:
            return other
    return None


def _years_back(day: dt.date, years: int) -> dt.date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February
        return day.replace(year=day.year - years, day=28)


def average(series: Quarters, today: dt.date, *, positive: bool) -> float | None:
    """The average over the quarter ends of the last five years; None where the history
    does not cover them."""
    if not series:
        return None
    start = _years_back(today, AVERAGE_YEARS)
    if min(series) > start + dt.timedelta(days=AVERAGE_SLACK_DAYS):
        return None
    inside = [v for end, v in series.items() if start < end <= today]
    if positive:
        inside = [v for v in inside if 0 < v < RATIO_LIMIT]
    return sum(inside) / len(inside) if len(inside) >= AVERAGE_QUARTERS else None


def year_on_year(unit: Unit, now: float, was: float | None, *, neutral: bool) -> Change | None:
    """The year-on-year column: a change in percent, in points, or the value a year before."""
    if was is None:
        return None
    if not now and not was:
        return Change(kind="none")
    diff = now - was
    tone: Literal["up", "down", "flat"] = "flat" if neutral else "up" if diff >= 0 else "down"
    if unit in ("percent", "percent2"):
        flat = abs(diff) < 0.05
        return Change(kind="points", value=0.0 if flat else diff, tone="flat" if flat else tone)
    if now > 0 and was > 0:
        percent = (now / was - 1) * 100
        return Change(kind="percent", value=percent, tone="flat" if abs(percent) < 0.05 else tone)
    return Change(kind="was", value=was, tone=tone)


@dataclass
class _Frame:
    """The quarters a company's rows are about."""

    ends: list[dt.date]
    """The quarter ends shown in the trends, oldest first; the last is the latest."""
    year_ago: dt.date | None

    @property
    def latest(self) -> dt.date:
        return self.ends[-1]

    def row(
        self,
        id_: str,
        label: str,
        unit: Unit,
        series: Quarters,
        *,
        neutral: bool = False,
        now: float | None = None,
        five_years: tuple[dt.date, bool] | None = None,
    ) -> FigureRow:
        """One row. `now` replaces the latest quarter's value (a value at today's
        price). `five_years` (today, positive only) makes the second column the 5-year
        average."""
        value = now if now is not None else series.get(self.latest)
        trend = [series[end] for end in self.ends if end in series]
        if now is not None:  # today's value stands for the latest quarter
            trend = [*trend[: -1 if self.latest in series else None], now]
        if unit == "times":
            trend = [v for v in trend if 0 < v < RATIO_LIMIT]
        change: Change | None = None
        if value is not None and five_years is not None:
            mean = average(series, five_years[0], positive=five_years[1])
            change = Change(kind="average", value=mean) if mean is not None else None
        elif value is not None:
            was = series.get(self.year_ago) if self.year_ago else None
            change = year_on_year(unit, value, was, neutral=neutral)
        return FigureRow(id=id_, label=label, unit=unit, value=value, change=change, trend=trend)


def build(company: Company) -> FiguresOut:
    """The key figures of one company, in the blocks of the position page."""
    f = company.figures
    ends = sorted({p.end for points in f.values() for p in points})
    if company.kind is not Kind.COMPANY or not ends:
        return FiguresOut(
            isin=company.isin,
            available=False,
            quarter_end=None,
            filed=None,
            currency=None,
            quarters=0,
            blocks=[],
        )
    frame = _Frame(ends[-QUARTERS_SHOWN:], year_before(ends, ends[-1]))
    row = frame.row

    def get(name: str) -> list[Point]:
        return f.get(name, [])

    revenue, shares = get("revenue"), get("shares")
    free_cash_flow = _both(get("operating_cash_flow"), get("capital_spending"), lambda a, b: a - b)
    cash = _cash_and_investments(f)
    net_cash = _both(cash, get("debt"), lambda a, b: a - b)
    liabilities = _quarters(get("current_liabilities"))
    current_ratio = {
        p.end: p.value / liabilities[p.end]
        for p in get("current_assets")
        if liabilities.get(p.end, 0) > 0
    }
    per_share = _both(free_cash_flow, shares, lambda a, b: a / b if b > 0 else 0.0)
    share_count = _quarters(shares)

    # market value: the price at each quarter's end, and today's on the latest shares
    same_currency = bool(company.currency) and company.currency == company.price_currency
    value_at: Quarters = {}
    value_now: float | None = None
    if same_currency and company.prices:
        for end, count in share_count.items():
            price = rules.at_or_before(company.prices, end)
            if price is not None and count > 0:
                value_at[end] = price * count
        if share_count.get(frame.latest, 0) > 0:
            value_now = company.prices[-1][1] * share_count[frame.latest]

    def against(base: Quarters, *, less: Quarters | None = None, yield_: bool = False) -> Quarters:
        """Market value set against a 12-month sum, per quarter end."""
        out: Quarters = {}
        for end, worth in value_at.items():
            if end not in base or (less is not None and end not in less):
                continue
            top = worth - (less[end] if less is not None else 0.0)
            if yield_:
                out[end] = base[end] / worth * 100
            elif base[end] > 0:
                out[end] = top / base[end]
            else:
                out[end] = 0.0  # no earnings to set the price against: "none"
        return out

    def today(base: Quarters, *, less: Quarters | None = None,
              yield_: bool = False) -> float | None:  # fmt: skip
        """The same ratio at today's price."""
        end = frame.latest
        if value_now is None or end not in base or (less is not None and end not in less):
            return None
        if yield_:
            return base[end] / value_now * 100
        top = value_now - (less[end] if less is not None else 0.0)
        return top / base[end] if base[end] > 0 else 0.0

    sums = {
        name: twelve_months(points)
        for name, points in (
            ("revenue", revenue),
            ("net_income", get("net_income")),
            ("operating_income", get("operating_income")),
            ("free_cash_flow", free_cash_flow),
            ("buybacks", get("buybacks")),
            ("dividends_paid", get("dividends_paid")),
        )
    }
    cash_less_debt = _quarters(net_cash)
    ratios = {
        "pe": (against(sums["net_income"]), sums["net_income"], None, False),
        "ps": (against(sums["revenue"]), sums["revenue"], None, False),
        "p_fcf": (against(sums["free_cash_flow"]), sums["free_cash_flow"], None, False),
        "ev_oi": (
            against(sums["operating_income"], less=cash_less_debt),
            sums["operating_income"],
            cash_less_debt,
            False,
        ),
        "fcf_yield": (
            against(sums["free_cash_flow"], yield_=True),
            sums["free_cash_flow"],
            None,
            True,
        ),
        "dividend_yield": (
            against(sums["dividends_paid"], yield_=True),
            sums["dividends_paid"],
            None,
            True,
        ),
    }

    def ratio(id_: str, label: str, unit: Unit, *, averaged: bool = True) -> FigureRow:
        series, base, less, yield_ = ratios[id_]
        return row(
            id_,
            label,
            unit,
            series,
            neutral=True,
            now=today(base, less=less, yield_=yield_),
            five_years=(company.today, unit == "times") if averaged else None,
        )

    since = company.today - dt.timedelta(days=365)
    received = sum(euros for day, euros in company.dividends if since < day <= company.today)
    yours = FigureRow(
        id="your_dividends",
        label="Your dividends, 12 months",
        unit="euros",
        value=received,
        change=Change(kind="note", note="before tax" if received > 0 else "none received"),
        trend=[],
    )

    year, five = "Year on year", "5-year average"
    blocks = [
        FigureBlock(
            id="growth",
            title="Growth",
            column=year,
            rows=[
                row("revenue_quarter", "Revenue, quarter", "money", _quarters(revenue)),
                row("revenue_12m", "Revenue, 12 months", "money", sums["revenue"]),
                row("operating_income", "Operating income", "money",
                    _quarters(get("operating_income"))),
                row("net_income", "Net income", "money", _quarters(get("net_income"))),
                row("eps", "Earnings per share", "per_share", _quarters(get("eps"))),
            ],
        ),
        FigureBlock(
            id="margins",
            title="Margins",
            column=year,
            rows=[
                row("gross_margin", "Gross margin", "percent",
                    _share(get("gross_profit"), revenue)),
                row("operating_margin", "Operating margin", "percent",
                    _share(get("operating_income"), revenue)),
                row("net_margin", "Net margin", "percent", _share(get("net_income"), revenue)),
                row("fcf_margin", "Free cash flow margin", "percent",
                    _share(free_cash_flow, revenue)),
                row("research_share", "Research, share of revenue", "percent",
                    _share(get("research"), revenue), neutral=True),
            ],
        ),
        FigureBlock(
            id="cash",
            title="Cash",
            column=year,
            rows=[
                row("operating_cash_flow", "Operating cash flow", "money",
                    _quarters(get("operating_cash_flow"))),
                row("capital_spending", "Capital spending", "money",
                    _quarters(get("capital_spending")), neutral=True),
                row("free_cash_flow", "Free cash flow", "money", _quarters(free_cash_flow)),
                row("stock_pay", "Stock-based pay", "money", _quarters(get("stock_pay")),
                    neutral=True),
                row("fcf_per_share", "Free cash flow per share", "per_share",
                    _quarters(per_share)),
            ],
        ),
        FigureBlock(
            id="balance_sheet",
            title="Balance sheet",
            column=year,
            rows=[
                row("cash", "Cash and investments", "money", _quarters(cash)),
                row("debt", "Debt", "money", _quarters(get("debt")), neutral=True),
                row("net_cash", "Net cash", "money", cash_less_debt),
                row("current_ratio", "Current ratio", "times", current_ratio, neutral=True),
            ],
        ),
        FigureBlock(
            id="valuation",
            title="Valuation",
            column=five,
            rows=[
                ratio("pe", "Price to earnings", "times"),
                ratio("ps", "Price to sales", "times"),
                ratio("p_fcf", "Price to free cash flow", "times"),
                ratio("ev_oi", "Company value to operating income", "times"),
                ratio("fcf_yield", "Free cash flow yield", "percent"),
            ],
        ),
        FigureBlock(
            id="shares_and_payouts",
            title="Shares and payouts",
            column=year,
            rows=[
                row("market_value", "Market value", "money", value_at, now=value_now),
                row("shares", "Shares outstanding", "shares", share_count, neutral=True),
                row("buybacks_12m", "Buybacks, 12 months", "money", sums["buybacks"],
                    neutral=True),
                ratio("dividend_yield", "Dividend yield", "percent2", averaged=False),
                *([yours] if company.held else []),
            ],
        ),
    ]  # fmt: skip
    return FiguresOut(
        isin=company.isin,
        available=True,
        quarter_end=frame.latest,
        filed=company.filed,
        currency=company.currency,
        quarters=len(frame.ends),
        blocks=blocks,
    )


# --- loading from the database ---

_MONEY = re.compile(r"^[A-Z]{3}$")


async def load(
    session: AsyncSession,
    isin: str,
    kind: Kind,
    today: dt.date,
    prices: Series,
    price_currency: str | None,
    *,
    held: bool = True,
) -> Company:
    """A company as the EDGAR collector and the broker's report stored it."""
    company = Company(isin, kind, today, prices=prices, price_currency=price_currency, held=held)
    rows = (
        await session.scalars(
            select(models.CompanyFigure)
            .where(models.CompanyFigure.isin == isin)
            .order_by(models.CompanyFigure.figure, models.CompanyFigure.period_end)
        )
    ).all()
    for row in rows:
        company.figures.setdefault(row.figure, []).append(
            Point(row.period_start, row.period_end, float(row.value))
        )
        if company.currency is None and _MONEY.match(row.unit):
            company.currency = row.unit
    if rows:
        latest = max(row.period_end for row in rows)
        company.filed = max(row.filed for row in rows if row.period_end == latest)
    paid = await session.scalars(
        select(models.Dividend).where(
            models.Dividend.isin == isin,
            models.Dividend.kind.in_((DividendKind.DIVIDEND, DividendKind.IN_LIEU)),
        )
    )
    company.dividends = [(d.day, float(d.amount * d.fx_to_eur)) for d in paid.all()]
    return company
