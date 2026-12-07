"""What the Overview, Positions and position pages show.

A `Portfolio` is everything the collectors stored, as plain values: the open lines, the
trades, prices, exchange rates and IBKR's daily stock value. The functions here apply the
rules (`plutos.rules`) to it and return the answers of the API. Real mode loads the
portfolio from the database (`load`); demo mode builds one from the mockup's invented
data (`plutos.demo`). Both go through the same functions.

Net worth in step 1 is the value of the open positions; Bitcoin joins in step 2.
"""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos import labels, rules
from plutos.collectors import eodhd
from plutos.db import models
from plutos.db.models import Kind
from plutos.networth import NetWorthOut, NetWorthPoint, NetWorthSummary, Range, not_available
from plutos.rules import Series

BASE_CURRENCY = "EUR"
MAX_POINTS = 240
SPARK_POINTS = 30
TOGETHER_DAYS = 365

SPANS: dict[Range, int | None] = {
    "1D": 1, "1W": 7, "1M": 30, "3M": 90, "6M": 180, "1Y": 365, "5Y": 1826, "All": None,
}  # fmt: skip

EXCHANGE_NAMES = {
    "IBIS": "Xetra", "IBIS2": "Xetra", "FWB": "Frankfurt", "SBF": "Euronext Paris",
    "AEB": "Euronext Amsterdam", "LSE": "London", "LSEETF": "London", "EBS": "SIX Swiss",
    "BVME": "Borsa Italiana", "BM": "Madrid", "SFB": "Stockholm", "ENEXT.BE": "Euronext Brussels",
    "VSE": "Vienna", "NASDAQ": "Nasdaq", "NYSE": "New York Stock Exchange", "ARCA": "NYSE Arca",
    "AMEX": "NYSE American", "BATS": "Cboe",
}  # fmt: skip
CURRENCY_NAMES = {
    "EUR": "Euro", "USD": "US dollar", "GBP": "British pound", "CHF": "Swiss franc",
    "SEK": "Swedish krona", "DKK": "Danish krone", "NOK": "Norwegian krone",
    "JPY": "Japanese yen", "CAD": "Canadian dollar", "HKD": "Hong Kong dollar",
}  # fmt: skip
KIND_NAMES = {Kind.COMPANY: "Companies", Kind.FUND: "Funds"}
SIZE_CURRENCY = "USD"
SIZES = ((1e12, "Above $1tn"), (2e11, "$200bn to $1tn"), (0.0, "Below $200bn"))
"""Company sizes by market value in dollars, as the mockup names them."""
NOT_A_COMPANY = "Not a company"
NOT_AVAILABLE = "Not available"


# --- the portfolio ---


@dataclass(frozen=True)
class Paper:
    """What is held under one ISIN."""

    isin: str
    name: str
    kind: Kind
    main_symbol: str | None = None
    main_currency: str | None = None
    industry_code: str | None = None
    """A company's industry code at SEC EDGAR; `labels.sector` gives the sector."""
    address_code: str | None = None
    """EDGAR's code of the company's business address; `labels.country` the country."""


@dataclass(frozen=True)
class Line:
    """Shares of one paper held on one exchange."""

    isin: str
    exchange: str
    symbol: str
    currency: str
    shares: float
    price_symbol: str | None

    @property
    def key(self) -> str:
        return line_key(self.isin, self.exchange, self.currency)

    @property
    def where(self) -> str:
        return EXCHANGE_NAMES.get(self.exchange, self.exchange)


@dataclass(frozen=True)
class Watch:
    """Something on the watchlist: one listing the owner picked, not held."""

    isin: str
    name: str
    kind: Kind
    symbol: str
    """The EODHD listing, e.g. `SAP.XETRA`: prices and the chart come from it."""
    exchange: str
    """EODHD's code of the listing's exchange."""
    currency: str
    added: dt.date
    main_symbol: str | None = None
    """The company's main listing, where it has one: its figures are valued at that
    listing's price, as for a position."""
    main_currency: str | None = None


def line_key(isin: str, exchange: str, currency: str) -> str:
    return f"{isin}/{exchange}/{currency}"


Moments = rules.Moments


@dataclass
class Portfolio:
    now: dt.datetime
    tz: ZoneInfo
    papers: dict[str, Paper] = field(default_factory=dict)
    lines: list[Line] = field(default_factory=list)
    """The open lines."""
    trades: list[rules.Trade] = field(default_factory=list)
    """Every share trade, of sold positions too; `Trade.line` is a line key."""
    dividends: list[tuple[dt.date, float]] = field(default_factory=list)
    """Euros received per day, tax withheld counted as negative."""
    closes: dict[str, Series] = field(default_factory=dict)
    """Daily closes by price symbol, in the symbol's currency."""
    quotes: dict[str, tuple[dt.datetime, float]] = field(default_factory=dict)
    rates: dict[str, Series] = field(default_factory=dict)
    """Euros for one unit of a currency, by day."""
    stock_days: Series = ()
    """IBKR's own stock value in euros, by day."""
    market: Series = ()
    """The yardstick: a fund on the S&P 500 with dividends reinvested, in euros."""
    today: dict[str, Moments] = field(default_factory=dict)
    """The course of the latest day by symbol, where prices were stored during it
    (`rules.course_of_day`): the close before, then the day's prices."""
    shares_outstanding: dict[str, float] = field(default_factory=dict)
    """The latest number of shares a company has out, by ISIN (from its reports)."""
    watched: dict[str, Watch] = field(default_factory=dict)
    """The watchlist by ISIN, without what is held. It never counts into net worth."""

    @property
    def day(self) -> dt.date:
        return self.now.astimezone(self.tz).date()

    def _rates(self, currency: str) -> Series | None:
        return None if currency == BASE_CURRENCY else self.rates.get(currency, ())

    def rate(self, currency: str, day: dt.date) -> float | None:
        rates = self._rates(currency)
        return 1.0 if rates is None else rules.at_or_before(rates, day)

    def prices(self, symbol: str) -> list[tuple[dt.date, float]]:
        """Daily closes with the latest quote as the newest day."""
        out = list(self.closes.get(symbol, ()))
        quote = self.quotes.get(symbol)
        if quote is not None:
            day = quote[0].astimezone(self.tz).date()
            while out and out[-1][0] >= day:
                out.pop()
            out.append((day, quote[1]))
        return out

    def euros(self, symbol: str, currency: str) -> list[tuple[dt.date, float]]:
        return rules.in_euros(self.prices(symbol), self._rates(currency))

    def value(self, line: Line) -> float | None:
        """A line's value now in euros; None means "no price"."""
        if line.price_symbol is None:
            return None
        prices = self.euros(line.price_symbol, line.currency)
        return line.shares * prices[-1][1] if prices else None

    def market_value(self, isin: str) -> float | None:
        """What the whole company is worth in dollars: the main listing's price times the
        shares it has out. None where one of the two is missing or the price is not in
        dollars."""
        paper = self.papers[isin]
        count = self.shares_outstanding.get(isin)
        if not count or not paper.main_symbol or paper.main_currency != SIZE_CURRENCY:
            return None
        prices = self.prices(paper.main_symbol)
        return prices[-1][1] * count if prices else None

    def size(self, isin: str) -> str | None:
        """The size label of a position; None means "Not available"."""
        if self.papers[isin].kind is not Kind.COMPANY:
            return NOT_A_COMPANY
        worth = self.market_value(isin)
        if worth is None:
            return None
        return next(label for floor, label in SIZES if worth >= floor)

    def sector(self, isin: str) -> str | None:
        """The sector label of a position; None means "Not available"."""
        paper = self.papers[isin]
        if paper.kind is not Kind.COMPANY:
            return NOT_A_COMPANY
        return labels.sector(paper.industry_code)

    def country(self, isin: str) -> str | None:
        """The country label of a position; None means "Not available"."""
        paper = self.papers[isin]
        if paper.kind is not Kind.COMPANY:
            return NOT_A_COMPANY
        return labels.country(paper.address_code)

    def lines_of(self, isin: str) -> list[Line]:
        return [line for line in self.lines if line.isin == isin]

    def chart_listing(self, isin: str) -> tuple[str, str] | None:
        """Symbol and currency of the listing a position's chart uses: the main (US)
        listing, so a company looks the same whichever line is held. A paper without one
        (a fund listed in Europe only) uses the listing it is held on."""
        paper = self.papers[isin]
        if paper.main_symbol and self.prices(paper.main_symbol):
            return paper.main_symbol, paper.main_currency or "USD"
        for line in self.lines_of(isin):
            if line.price_symbol and self.prices(line.price_symbol):
                return line.price_symbol, line.currency
        return None

    def live(self) -> tuple[dt.date, float] | None:
        """Net worth from today's prices, once every open line has a price newer than
        IBKR's last day. Until then the newest value is IBKR's."""
        values = [self.value(line) for line in self.lines]
        if not values or any(v is None for v in values):
            return None
        newest = max(self.prices(line.price_symbol or "")[-1][0] for line in self.lines)
        if self.stock_days and newest <= self.stock_days[-1][0]:
            return None
        return newest, sum(v for v in values if v is not None)

    def history(self) -> list[tuple[dt.date, float]]:
        """Net worth by day: IBKR's daily stock value, then today's from live prices."""
        out = list(self.stock_days)
        live = self.live()
        if live is not None:
            out.append(live)
        return out

    def flows(self, days: Sequence[dt.date]) -> dict[dt.date, rules.Flow]:
        return rules.on_value_days(rules.flows(self.trades, self.dividends), days)


def sample_indexes(count: int, limit: int) -> list[int]:
    """At most about `limit` indexes out of `count`, evenly spread, always with the last."""
    if count <= 0:
        return []
    every = -(-count // limit)
    index = list(range(0, count, every))
    if index[-1] != count - 1:
        index.append(count - 1)
    return index


def midnight(day: dt.date, tz: ZoneInfo) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), tzinfo=tz)


def _start(portfolio: Portfolio, range_: Range, end: dt.date) -> dt.date | None:
    span = SPANS[range_]
    return None if span is None else end - dt.timedelta(days=span)


# --- net worth (Overview chart) ---


def _day_of(portfolio: Portfolio, moments: Moments) -> dt.date:
    return moments[-1][0].astimezone(portfolio.tz).date()


def _course(portfolio: Portfolio, symbol: str, day: dt.date) -> Moments | None:
    """A symbol's prices during `day`: its stored course where that is of this day. A
    symbol whose course is of an earlier day has not traded yet, and stands at its
    latest price for the whole day. None without any price."""
    moments = portfolio.today.get(symbol)
    if moments and _day_of(portfolio, moments) == day:
        return moments
    prices = portfolio.prices(symbol)
    return [(midnight(day, portfolio.tz), prices[-1][1])] if prices else None


def _intraday_worth(portfolio: Portfolio) -> list[tuple[dt.datetime, float]] | None:
    """Net worth during the latest day on which a held line has a course: at every
    moment a price was stored for one of the lines, the value of all of them at the
    prices known by then. None if no line has a course or one has no price at all."""
    courses = [m for line in portfolio.lines if (m := portfolio.today.get(line.price_symbol or ""))]
    if not courses:
        return None
    day = max(_day_of(portfolio, moments) for moments in courses)
    held: list[tuple[float, Moments]] = []
    for line in portfolio.lines:
        course = _course(portfolio, line.price_symbol, day) if line.price_symbol else None
        rate = portfolio.rate(line.currency, day)
        if course is None or rate is None:
            return None
        held.append((line.shares * rate, course))
    times = sorted({at for _, course in held for at, _ in course})
    if len(times) < 2:
        return None
    return [(at, sum(n * rules.at_moment(course, at) for n, course in held)) for at in times]


def _market_course(portfolio: Portfolio, day: dt.date) -> Moments | None:
    """The yardstick during `day`; flat while its exchange has not traded on it."""
    moments = portfolio.today.get(eodhd.YARDSTICK)
    if not moments:
        return None
    if _day_of(portfolio, moments) == day:
        return moments
    return [(midnight(day, portfolio.tz), moments[-1][1])]


def net_worth(portfolio: Portfolio, range_: Range) -> NetWorthOut:
    history = portfolio.history()
    if not history:
        return not_available(range_)
    flows = portfolio.flows([day for day, _ in history])
    market = portfolio.market

    if range_ == "1D":
        moments = _intraday_worth(portfolio)
        if moments is not None:
            first = moments[0][1]
            yardstick = _market_course(portfolio, _day_of(portfolio, moments))
            shown = [moments[i] for i in sample_indexes(len(moments), MAX_POINTS)]
            points = [
                NetWorthPoint(
                    t=at,
                    value=value,
                    performance_pct=(value / first - 1) * 100 if first > 0 else 0.0,
                    market_pct=(rules.at_moment(yardstick, at) / yardstick[0][1] - 1) * 100
                    if yardstick
                    else None,
                )
                for at, value in shown
            ]
            last = points[-1]
            summary = NetWorthSummary(
                net_worth=last.value,
                change=last.value - first,
                performance_pct=last.performance_pct or 0.0,
                market_pct=last.market_pct,
                added=None,
            )
            return NetWorthOut(
                range=range_, available=True, intraday=True, summary=summary, points=points
            )

    start = _start(portfolio, range_, history[-1][0])
    if start is None or start < history[0][0]:
        values = rules.from_the_start(history, flows)
    else:
        values = rules.since(history, start)
    performance = rules.chain(values, flows)
    base = rules.at_or_before(market, values[0][0])
    live = portfolio.live()

    def point(i: int) -> NetWorthPoint:
        day, value = values[i]
        index = rules.at_or_before(market, day)
        at = portfolio.now if live and day == live[0] else midnight(day, portfolio.tz)
        return NetWorthPoint(
            t=at,
            value=value,
            performance_pct=performance[i],
            market_pct=(index / base - 1) * 100 if base and index else None,
        )

    points = [point(i) for i in sample_indexes(len(values), MAX_POINTS)]
    summary = NetWorthSummary(
        net_worth=values[-1][1],
        change=values[-1][1] - values[0][1],
        performance_pct=performance[-1],
        market_pct=points[-1].market_pct,
        added=rules.added(values, flows),
    )
    return NetWorthOut(range=range_, available=True, intraday=False, summary=summary, points=points)


# --- positions (Overview list and Positions page) ---


class PositionRow(BaseModel):
    isin: str
    name: str
    ticker: str
    kind: Kind
    sector: str | None
    """The sector of a company; None for a fund and where it is "Not available"."""
    value: float | None
    """Euros now; None means "no price"."""
    share_pct: float | None
    change_pct: float | None
    """Price change over the range, in euros."""
    spark: list[float]
    """The price over the range, for the small line."""
    paid: float | None
    """What the shares held cost; None where the buys do not add up to the shares."""
    gain: float | None
    gain_pct: float | None
    moved: float | None
    """Euros the position gained or lost from price moves in the range."""


class SplitPart(BaseModel):
    label: str
    value: float
    share_pct: float
    members: list[str]


class Concentration(BaseModel):
    largest: str
    largest_pct: float
    three_largest: list[str]
    three_largest_pct: float
    equal_positions: float
    """As concentrated as this many positions of equal size."""


class Together(BaseModel):
    tickers: list[str]
    names: list[str]
    matrix: list[list[float | None]]
    """How much each pair's daily prices moved together over the last year, 0 to 1;
    None where there are too few days in common."""
    most: list[str]
    """The two positions that move most as one (empty if nothing can be compared)."""
    most_value: float | None
    least: str | None
    """The position that moves least with the rest."""


class PositionsOut(BaseModel):
    range: Range
    available: bool
    net_worth: float
    positions: list[PositionRow]
    by_sector: list[SplitPart]
    """By the sector of the company's industry code; a company whose code the table
    does not know is "Not available", a fund "Not a company"."""
    by_country: list[SplitPart]
    """By the country of the company's business address, with the same two rests."""
    largest_sector: SplitPart | None
    """The largest part of `by_sector` that is a sector."""
    by_kind: list[SplitPart]
    by_currency: list[SplitPart]
    by_size: list[SplitPart]
    """By the market value of the company; a company without one is "Not available"."""
    paid: float | None
    gain: float | None
    gain_pct: float | None
    moved: float | None
    concentration: Concentration | None
    together: Together | None
    no_price: list[str]
    """Open lines without a price, as "45C on Xetra"."""


@dataclass
class _Held:
    """One position, worked out."""

    paper: Paper
    lines: list[Line]
    ticker: str
    value: float | None
    complete: bool
    """Every line of the position has a price."""
    lots: dict[str, list[rules.Lot]]
    paid: float | None

    @property
    def shares(self) -> float:
        return sum(line.shares for line in self.lines)


def _held(portfolio: Portfolio) -> list[_Held]:
    by_line: dict[str, list[rules.Trade]] = defaultdict(list)
    for trade in portfolio.trades:
        by_line[trade.line].append(trade)
    out: list[_Held] = []
    for isin, paper in portfolio.papers.items():
        lines = portfolio.lines_of(isin)
        if not lines:
            continue
        values = [portfolio.value(line) for line in lines]
        priced = [v for v in values if v is not None]
        lots = {line.key: rules.open_lots(by_line[line.key]) for line in lines}
        explained = all(rules.explains(lots[line.key], line.shares) for line in lines)
        symbol = paper.main_symbol or next(
            (line.price_symbol for line in lines if line.price_symbol), None
        )
        out.append(
            _Held(
                paper=paper,
                lines=lines,
                ticker=symbol.rsplit(".", 1)[0] if symbol else lines[0].symbol,
                value=sum(priced) if priced else None,
                complete=len(priced) == len(lines),
                lots=lots,
                paid=sum(lot.cost for held in lots.values() for lot in held) if explained else None,
            )
        )
    out.sort(key=lambda h: (-(h.value or -1.0), h.paper.name))
    return out


def _range_prices(
    portfolio: Portfolio, isin: str, range_: Range, *, whole: bool = False
) -> tuple[list[tuple[dt.datetime, float]], bool]:
    """A position's price in euros over a range, and whether it is by the minute.

    "All" is the time since the first holding of the account; with `whole` (the position
    page's chart) it is the whole stored price history."""
    listing = portfolio.chart_listing(isin)
    if listing is None:
        return [], False
    return listing_prices(portfolio, *listing, range_, whole=whole)


def listing_prices(
    portfolio: Portfolio, symbol: str, currency: str, range_: Range, *, whole: bool = False
) -> tuple[list[tuple[dt.datetime, float]], bool]:
    """One listing's price in euros over a range, and whether it is by the minute."""
    if range_ == "1D" and portfolio.today.get(symbol):
        rate = portfolio.rate(currency, portfolio.day)
        if rate is not None:
            return [(at, price * rate) for at, price in portfolio.today[symbol]], True
    series = portfolio.euros(symbol, currency)
    if not series:
        return [], False
    start = _start(portfolio, range_, series[-1][0])
    if start is None and not whole:
        start = _first_day(portfolio)
    chosen = series if start is None else rules.since(series, start)
    if not chosen:
        return [], False
    out = [(midnight(day, portfolio.tz), value) for day, value in chosen]
    quote = portfolio.quotes.get(symbol)
    if quote is not None and chosen[-1][0] == quote[0].astimezone(portfolio.tz).date():
        out[-1] = (quote[0], out[-1][1])
    return out, False


def _first_day(portfolio: Portfolio) -> dt.date | None:
    """The day the account's history starts from (see `rules.from_the_start`)."""
    history = rules.from_the_start(portfolio.history(), portfolio.flows([]))
    return history[0][0] if history else None


def _moved(portfolio: Portfolio, held: _Held, range_: Range) -> float | None:
    """Euros a position gained from price moves in the range, line by line."""
    total = 0.0
    start = _start(portfolio, range_, portfolio.day)
    for line in held.lines:
        now = portfolio.value(line)
        if now is None or line.price_symbol is None:
            return None
        trades = [t for t in portfolio.trades if t.line == line.key]
        before = rules.shares_on(trades, line.shares, start or dt.date.min)
        worth_before = 0.0
        if abs(before) > 1e-6:
            if start is None:
                return None  # shares from before the first report: their cost is unknown
            price = rules.at_or_before(portfolio.euros(line.price_symbol, line.currency), start)
            if price is None:
                return None
            worth_before = before * price
        total += rules.moved(worth_before, now, trades, start or dt.date.min, portfolio.day)
    return total


def _split(parts: dict[str, tuple[float, list[str]]], total: float) -> list[SplitPart]:
    out = [
        SplitPart(
            label=label,
            value=value,
            share_pct=value / total * 100 if total > 0 else 0.0,
            members=list(dict.fromkeys(members)),
        )
        for label, (value, members) in parts.items()
    ]
    return sorted(out, key=lambda p: -p.value)


def _together(portfolio: Portfolio, held: list[_Held]) -> Together | None:
    since = portfolio.day - dt.timedelta(days=TOGETHER_DAYS)
    series: list[Series] = []
    for position in held:
        listing = portfolio.chart_listing(position.paper.isin)
        # in the listing's own currency: the exchange rate would move every pair alike
        prices = portfolio.prices(listing[0]) if listing else []
        series.append([p for p in prices if p[0] >= since])
    n = len(held)
    if n < 2:
        return None
    matrix: list[list[float | None]] = [[None] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            matrix[i][j] = matrix[j][i] = rules.together(series[i], series[j])
    pairs = [(matrix[i][j], i, j) for i in range(n) for j in range(i + 1, n)]
    known = [(value, i, j) for value, i, j in pairs if value is not None]
    most = max(known, default=None, key=lambda p: p[0])
    averages = []
    for i in range(n):
        row = [v for v in matrix[i] if v is not None]
        if row:
            averages.append((sum(row) / len(row), i))
    least = min(averages, default=None)
    names = [h.paper.name for h in held]
    return Together(
        tickers=[h.ticker for h in held],
        names=names,
        matrix=matrix,
        most=[names[most[1]], names[most[2]]] if most else [],
        most_value=most[0] if most else None,
        least=names[least[1]] if least and len(known) > 1 else None,
    )


def positions(portfolio: Portfolio, range_: Range) -> PositionsOut:
    held = _held(portfolio)
    total = sum(h.value for h in held if h.value is not None)
    rows: list[PositionRow] = []
    by_kind: dict[str, tuple[float, list[str]]] = {}
    by_currency: dict[str, tuple[float, list[str]]] = {}
    by_size: dict[str, tuple[float, list[str]]] = {}
    by_sector: dict[str, tuple[float, list[str]]] = {}
    by_country: dict[str, tuple[float, list[str]]] = {}
    no_price: list[str] = []

    for position in held:
        prices, _ = _range_prices(portfolio, position.paper.isin, range_)
        values = [value for _, value in prices]
        change = (values[-1] / values[0] - 1) * 100 if len(values) > 1 and values[0] > 0 else None
        worth = position.value if position.complete else None
        gain = worth - position.paid if worth is not None and position.paid is not None else None
        rows.append(
            PositionRow(
                isin=position.paper.isin,
                name=position.paper.name,
                ticker=position.ticker,
                kind=position.paper.kind,
                sector=labels.sector(position.paper.industry_code),
                value=position.value,
                share_pct=position.value / total * 100 if position.value and total > 0 else None,
                change_pct=change,
                spark=[values[i] for i in sample_indexes(len(values), SPARK_POINTS)],
                paid=position.paid,
                gain=gain,
                gain_pct=gain / position.paid * 100 if gain is not None and position.paid else None,
                moved=_moved(portfolio, position, range_),
            )
        )
        for line in position.lines:
            value = portfolio.value(line)
            if value is None:
                no_price.append(f"{line.symbol} on {line.where}")
                continue
            for parts, label in (
                (by_kind, KIND_NAMES[position.paper.kind]),
                (by_currency, CURRENCY_NAMES.get(line.currency, line.currency)),
                (by_size, portfolio.size(position.paper.isin) or NOT_AVAILABLE),
                (by_sector, portfolio.sector(position.paper.isin) or NOT_AVAILABLE),
                (by_country, portfolio.country(position.paper.isin) or NOT_AVAILABLE),
            ):
                have = parts.get(label, (0.0, []))
                parts[label] = (have[0] + value, [*have[1], position.paper.name])

    priced = [h for h in held if h.value is not None]
    concentration = None
    equal = rules.equal_positions([h.value or 0.0 for h in priced])
    if priced and equal is not None and total > 0:
        concentration = Concentration(
            largest=priced[0].paper.name,
            largest_pct=(priced[0].value or 0.0) / total * 100,
            three_largest=[h.paper.name for h in priced[:3]],
            three_largest_pct=sum(h.value or 0.0 for h in priced[:3]) / total * 100,
            equal_positions=equal,
        )
    sectors = _split(by_sector, total)
    whole = bool(rows) and all(r.gain is not None for r in rows)
    paid = sum(r.paid or 0.0 for r in rows) if whole else None
    moved = [r.moved for r in rows if r.moved is not None]
    return PositionsOut(
        range=range_,
        available=bool(rows),
        net_worth=total,
        positions=rows,
        by_sector=sectors,
        by_country=_split(by_country, total),
        largest_sector=next(
            (part for part in sectors if part.label not in (NOT_AVAILABLE, NOT_A_COMPANY)), None
        ),
        by_kind=_split(by_kind, total),
        by_currency=_split(by_currency, total),
        by_size=_split(by_size, total),
        paid=paid,
        gain=total - paid if paid is not None else None,
        gain_pct=(total / paid - 1) * 100 if paid else None,
        moved=sum(moved) if moved else None,
        concentration=concentration,
        together=_together(portfolio, held),
        no_price=no_price,
    )


# --- one position ---


class HeldLine(BaseModel):
    symbol: str
    where: str
    """The exchange the line is held on."""
    currency: str
    shares: float
    value: float | None


class PricePoint(BaseModel):
    t: dt.datetime
    value: float


class Buy(BaseModel):
    day: dt.date
    shares: float
    """Shares of this buy that are still held."""
    price: float
    """Euros paid a share, fees included."""
    cost: float
    worth: float | None
    gain_pct: float | None


class PositionOut(BaseModel):
    range: Range
    isin: str
    name: str
    ticker: str
    kind: Kind
    size: str | None
    """The company's size by market value; None means "Not available"."""
    sector: str | None
    """The sector of the company's industry code; None means "Not available"."""
    country: str | None
    """The country of the company's business address; None means "Not available"."""
    lines: list[HeldLine]
    value: float | None
    share_pct: float | None
    net_worth: float
    shares: float
    price: float | None
    """Euros a share now."""
    paid: float | None
    average_buy_price: float | None
    buys_count: int
    gain: float | None
    gain_pct: float | None
    priced_from: str | None
    """The listing the chart shows, e.g. `NVDA.US`."""
    intraday: bool
    points: list[PricePoint]
    """The share price in euros over the range."""
    change_pct: float | None
    buys: list[Buy]
    """The buys still held, newest first."""


def position(portfolio: Portfolio, isin: str, range_: Range) -> PositionOut | None:
    """One open position; None if nothing is held under the ISIN."""
    held = _held(portfolio)
    found = next((h for h in held if h.paper.isin == isin), None)
    if found is None:
        return None
    total = sum(h.value for h in held if h.value is not None)
    prices, intraday = _range_prices(portfolio, isin, range_, whole=True)
    shown = [prices[i] for i in sample_indexes(len(prices), MAX_POINTS)]
    values = [value for _, value in prices]
    worth = found.value if found.complete else None
    shares = found.shares
    gain = worth - found.paid if worth is not None and found.paid is not None else None

    buys: list[Buy] = []
    for line in found.lines:
        now = portfolio.value(line)
        each = now / line.shares if now is not None and line.shares else None
        for lot in found.lots[line.key] if found.paid is not None else []:
            buys.append(
                Buy(
                    day=lot.day,
                    shares=lot.shares,
                    price=lot.price,
                    cost=lot.cost,
                    worth=lot.shares * each if each is not None else None,
                    gain_pct=(each / lot.price - 1) * 100 if each is not None else None,
                )
            )
    buys.sort(key=lambda b: b.day, reverse=True)
    listing = portfolio.chart_listing(isin)
    return PositionOut(
        range=range_,
        isin=isin,
        name=found.paper.name,
        ticker=found.ticker,
        kind=found.paper.kind,
        size=portfolio.size(isin),
        sector=portfolio.sector(isin),
        country=portfolio.country(isin),
        lines=[
            HeldLine(
                symbol=line.symbol,
                where=line.where,
                currency=line.currency,
                shares=line.shares,
                value=portfolio.value(line),
            )
            for line in found.lines
        ],
        value=found.value,
        share_pct=found.value / total * 100 if found.value and total > 0 else None,
        net_worth=total,
        shares=shares,
        price=worth / shares if worth is not None and shares else None,
        paid=found.paid,
        average_buy_price=found.paid / shares if found.paid is not None and shares else None,
        buys_count=len(buys),
        gain=gain,
        gain_pct=gain / found.paid * 100 if gain is not None and found.paid else None,
        priced_from=listing[0] if listing else None,
        intraday=intraday,
        points=[PricePoint(t=at, value=value) for at, value in shown],
        change_pct=(values[-1] / values[0] - 1) * 100
        if len(values) > 1 and values[0] > 0
        else None,
        buys=buys,
    )


# --- loading from the database ---


async def courses(
    session: AsyncSession,
    symbols: Iterable[str],
    closes: Mapping[str, Series],
    tz: ZoneInfo,
) -> dict[str, Moments]:
    """The course of the latest day of each symbol that has one, from the prices the
    fetches stored (`rules.course_of_day`)."""
    stored: dict[str, list[tuple[dt.datetime, float]]] = defaultdict(list)
    rows = await session.execute(
        select(models.PriceMoment.symbol, models.PriceMoment.at, models.PriceMoment.price)
        .where(models.PriceMoment.symbol.in_(list(symbols)))
        .order_by(models.PriceMoment.symbol, models.PriceMoment.at)
    )
    for symbol, at, price in rows:
        stored[symbol].append((at, float(price)))
    out: dict[str, Moments] = {}
    for symbol, moments in stored.items():
        course = rules.course_of_day(moments, closes.get(symbol, ()), tz)
        if course:
            out[symbol] = course
    return out


async def load(session: AsyncSession, now: dt.datetime, tz: ZoneInfo) -> Portfolio:
    """Everything the pages need, as the collectors stored it."""
    portfolio = Portfolio(now=now, tz=tz)
    listings = {li.id: li for li in (await session.scalars(select(models.Listing))).all()}
    held = (await session.scalars(select(models.Position))).all()
    open_isins = {listings[p.listing_id].isin for p in held}
    for paper in (await session.scalars(select(models.Instrument))).all():
        if paper.isin in open_isins:
            portfolio.papers[paper.isin] = Paper(
                paper.isin, paper.name, paper.kind, paper.main_symbol, paper.main_currency,
                paper.industry_code, paper.address_code,
            )  # fmt: skip
    for row in sorted(held, key=lambda p: p.listing_id):
        li = listings[row.listing_id]
        portfolio.lines.append(
            Line(li.isin, li.exchange, li.symbol, li.currency, float(row.quantity), li.price_symbol)
        )

    trades = await session.scalars(
        select(models.Trade).order_by(models.Trade.trade_date, models.Trade.transaction_id)
    )
    for trade in trades.all():
        li = listings[trade.listing_id]
        portfolio.trades.append(
            rules.Trade(
                line_key(li.isin, li.exchange, li.currency),
                trade.trade_date,
                float(trade.quantity),
                float(trade.net_cash),
                float(trade.fx_to_eur),
            )
        )
    for dividend in (await session.scalars(select(models.Dividend))).all():
        portfolio.dividends.append((dividend.day, float(dividend.amount * dividend.fx_to_eur)))

    watched = await session.execute(
        select(models.Watched, models.Instrument)
        .join(models.Instrument, models.Instrument.isin == models.Watched.isin)
        .order_by(models.Watched.added_at, models.Watched.isin)
    )
    for watch, paper in watched:
        if watch.isin not in open_isins:  # what is held is a position, not a watched line
            portfolio.watched[watch.isin] = Watch(
                watch.isin, paper.name, paper.kind, watch.symbol, watch.exchange,
                watch.currency, watch.added_at.astimezone(tz).date(),
                paper.main_symbol, paper.main_currency,
            )  # fmt: skip

    symbols = {line.price_symbol for line in portfolio.lines if line.price_symbol}
    symbols |= {p.main_symbol for p in portfolio.papers.values() if p.main_symbol}
    symbols |= {w.symbol for w in portfolio.watched.values()}
    symbols |= {w.main_symbol for w in portfolio.watched.values() if w.main_symbol}
    closes: dict[str, list[tuple[dt.date, float]]] = defaultdict(list)
    adjusted: list[tuple[dt.date, float]] = []
    wanted = [*symbols, eodhd.YARDSTICK]
    yardstick: list[tuple[dt.date, float]] = []
    rows = await session.execute(
        select(models.Price.symbol, models.Price.day, models.Price.close,
               models.Price.adjusted_close)
        .where(models.Price.symbol.in_(wanted))
        .order_by(models.Price.symbol, models.Price.day)
    )  # fmt: skip
    for symbol, day, close, adjusted_close in rows:
        if symbol in symbols:
            closes[symbol].append((day, float(close)))
        if symbol == eodhd.YARDSTICK:
            adjusted.append((day, float(adjusted_close)))
            yardstick.append((day, float(close)))
    portfolio.closes = dict(closes)
    portfolio.today = await courses(
        session, wanted, {**portfolio.closes, eodhd.YARDSTICK: yardstick}, tz
    )

    rates: dict[str, list[tuple[dt.date, float]]] = defaultdict(list)
    rows = await session.execute(
        select(models.ExchangeRate.currency, models.ExchangeRate.day,
               models.ExchangeRate.eur_per_unit)
        .order_by(models.ExchangeRate.currency, models.ExchangeRate.day)
    )  # fmt: skip
    for currency, day, rate in rows:
        rates[currency].append((day, float(rate)))
    for quote in (await session.scalars(select(models.Quote))).all():
        price = float(quote.price)
        if quote.symbol in symbols:
            portfolio.quotes[quote.symbol] = (quote.at, price)
        for currency, series in rates.items():
            # the pair's quote is today's rate, where it is newer than the last daily one
            day = quote.at.astimezone(tz).date()
            if quote.symbol == eodhd.forex_symbol(currency) and price > 0 and day > series[-1][0]:
                series.append((day, 1 / price))
    portfolio.rates = dict(rates)

    counts = await session.execute(
        select(models.CompanyFigure.isin, models.CompanyFigure.value)
        .where(models.CompanyFigure.figure == "shares")
        .order_by(models.CompanyFigure.isin, models.CompanyFigure.period_end)
    )
    for isin, count in counts:
        if isin in portfolio.papers:
            portfolio.shares_outstanding[isin] = float(count)  # the newest comes last

    days = await session.execute(
        select(models.NetWorthDay.day, models.NetWorthDay.stocks).order_by(models.NetWorthDay.day)
    )
    portfolio.stock_days = [(day, float(stocks)) for day, stocks in days]
    portfolio.market = rules.in_euros(adjusted, rates.get(eodhd.YARDSTICK_CURRENCY, ()))
    return portfolio
