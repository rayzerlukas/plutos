"""Demo mode: a fixed sample data set behind the same API.

The values are the mockup's (`design/mockup/*.dc.html`): its invented positions, buys and
prices (the same seeded random walks, ported from its JavaScript) and its sample runs,
renamed to the jobs of the build plan. Positions, trades and prices are put into a
`Portfolio`, so the pages are computed by the same rules as with real data. Everything is
invented; the demo clock stands still at `NOW`.
"""

import datetime as dt
import math
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from zoneinfo import ZoneInfo

from plutos import briefing as briefing_rules
from plutos import figures as figure_rules
from plutos import jobs, rules
from plutos import market as market_rules
from plutos import portfolio as portfolio_rules
from plutos import reports as report_rules
from plutos.claude import dates as dates_job
from plutos.claude import reads as read_job
from plutos.collectors import eodhd, stats
from plutos.collectors.eodhd import YARDSTICK
from plutos.db.models import BITCOIN_ID, DateKind, Kind, NewsScope, Run, RunStatus
from plutos.networth import NetWorthOut, Range
from plutos.portfolio import Line, Paper, Portfolio, PositionOut, PositionsOut, Watch
from plutos.secrets import FIELDS, SecretStatus

TZ = ZoneInfo("Europe/Berlin")
NOW = dt.datetime(2026, 12, 6, 22, 6, tzinfo=TZ)
TODAY = NOW.date()

_M = 2147483647
_DAYS = 2200


def _js_round(x: float) -> int:
    return math.floor(x + 0.5)


# --- positions, trades and prices (Main, Positions and Position .dc.html) ---


def _noise(seed: int) -> list[float]:
    """The mockup's random numbers: `_DAYS` values between -0.5 and 0.5 from one seed."""
    out: list[float] = []
    for _ in range(_DAYS):
        seed = (seed * 16807) % _M
        out.append(seed / _M - 0.5)
    return out


def _walk(
    seed: int,
    drift: float,
    vol: float,
    end: float,
    last_move: float = 0.0,
    shared: tuple[tuple[float, int], ...] = (),
) -> list[float]:
    """The mockup's seeded random walk: one value a day for `_DAYS` days, ending at `end`.

    `shared` mixes in other walks' daily moves (weight and seed each), so that positions
    of one kind move together as the mockup's "What moves together" says they do. The
    weights are shares of the variance; what is left is the walk's own move."""
    own = 1 - sum(weight for weight, _ in shared)
    parts = [(math.sqrt(own), _noise(seed)), *((math.sqrt(w), _noise(sd)) for w, sd in shared)]
    value = 1.0
    out: list[float] = []
    for day in range(_DAYS):
        move = sum(weight * noise[day] for weight, noise in parts)
        value *= 1 + (move + drift) * vol
        out.append(value)
    if last_move:
        out[-1] = out[-2] * (1 + last_move)
    k = end / out[-1]
    return [x * k for x in out]


def _bridge(seed: int, points: int, start: float, end: float, amp: float) -> list[float]:
    """A random path from `start` to `end`, for the prices within a day."""
    walk = [0.0]
    for _ in range(1, points):
        seed = (seed * 16807) % _M
        walk.append(walk[-1] + (seed / _M - 0.5))
    last = walk[-1]
    return [
        start + (end - start) * (i / (points - 1)) + (x - last * (i / (points - 1))) * amp
        for i, x in enumerate(walk)
    ]


@dataclass(frozen=True)
class _Sample:
    isin: str
    name: str
    ticker: str
    exchange: str
    kind: Kind
    value: float
    """Euros held now."""
    walk: tuple[int, float, float, float]
    """Seed, drift, volatility and last day's move of the price walk."""
    moves_with: tuple[tuple[float, int], ...]
    """What the price shares its daily moves with: weight and seed (see `_walk`)."""
    buys: tuple[tuple[int, int], ...]
    """Days back and shares of each buy."""
    codes: tuple[str, str] | None = None
    """The industry code and the address code EDGAR would name for the company."""
    abroad: tuple[str, str, str] | None = None
    """Where the shares are held, if not on the US exchange: IBKR's exchange, the
    ticker there and the listing at EODHD. Such a line is held and paid in euros."""


_C, _F = Kind.COMPANY, Kind.FUND
# what moves together, as in the mockup: everything a little with the market, technology
# more with each other, and chip makers or software companies most with their own kind
_MARKET, _TECH, _CHIPS_ONLY, _SOFTWARE_ONLY = (0.4, 401), (0.2, 409), (0.2, 419), (0.2, 421)
_CHIPS = (_MARKET, _TECH, _CHIPS_ONLY)
_SOFTWARE = (_MARKET, _TECH, _SOFTWARE_ONLY)
_INTERNET = (_MARKET, _TECH)
_OTHER = (_MARKET,)
_GOLD = ((0.025, 401),)
_SAMPLES: tuple[_Sample, ...] = (
    _Sample("US67066G1040", "Nvidia", "NVDA", "NASDAQ", _C, 4200, (29, 0.03, 0.036, 0),
            _CHIPS, ((900, 8), (420, 8), (150, 8), (40, 4)), ("3674", "CA")),
    _Sample("US02079K3059", "Alphabet", "GOOGL", "NASDAQ", _C, 3100, (43, 0.02, 0.026, 0),
            _INTERNET, ((1100, 6), (600, 6), (210, 6)), ("7370", "CA")),
    _Sample("US0079031078", "AMD", "AMD", "NASDAQ", _C, 2600, (57, 0.02, 0.04, 0),
            _CHIPS, ((700, 8), (330, 7), (95, 5)), ("3674", "CA")),
    _Sample("US69608A1088", "Palantir", "PLTR", "NASDAQ", _C, 2300, (61, 0.03, 0.05, -0.053),
            _SOFTWARE, ((520, 10), (260, 10), (70, 5)), ("7372", "CO")),
    _Sample("US22788C1053", "CrowdStrike", "CRWD", "NASDAQ", _C, 2100, (67, 0.02, 0.04, 0),
            _SOFTWARE, ((640, 2), (300, 2), (120, 2)), ("7372", "TX"),
            ("IBIS", "45C", "45C.XETRA")),
    _Sample("US8740391003", "TSMC", "TSM", "NYSE", _C, 1900, (73, 0.02, 0.03, 0),
            _CHIPS, ((800, 4), (380, 3), (130, 3)), ("3674", "F5")),
    _Sample("US92189F1066", "Gold miners ETF", "GDX", "ARCA", _F, 1200, (79, 0.008, 0.03, 0),
            _GOLD, ((450, 15), (200, 15))),
    _Sample("US84615Q1031", "SpaceX", "SPCX", "NASDAQ", _C, 900, (83, 0.02, 0.04, 0),
            _OTHER, ((160, 6), (60, 6)), ("3760", "TX")),
    _Sample("US03703U1079", "Anthropic", "ANT", "NASDAQ", _C, 700, (89, 0.025, 0.045, 0),
            _SOFTWARE, ((110, 3), (30, 2)), ("7372", "CA")),
    _Sample("US45841N1072", "Interactive Brokers", "IBKR", "NASDAQ", _C, 100,
            (97, 0.015, 0.025, 0), _OTHER, ((75, 2),), ("6211", "CT")),
)  # fmt: skip
"""The mockup's positions at the broker. Bitcoin is the wallet's (`_COINS`)."""

_COIN_WALK = (71, 0.03, 0.05)
"""Seed, drift and volatility of the mockup's Bitcoin price."""
_COIN_PRICE = 80065.0
"""Euros for one bitcoin now."""
_COIN_VALUE = 4900.0
"""Euros of Bitcoin held now, as on the mockup's Positions page."""
_COIN_WEEKS = 38
_COIN_FIRST_BACK = 2
"""The mockup's wallet: coins arrived every week for 38 weeks, the latest two days ago."""
_COIN_TYPED = {1: 118.0, 3: 117.5}
"""Arrivals (0 is the latest) whose cost the owner corrected, and the euros typed in.
All the others are estimated from that day's price."""

_WATCHED: tuple[tuple[str, str, str, Kind, float, int], ...] = (
    ("US5949181045", "Microsoft", "MSFT", _C, 440.0, 21),
    ("USN070592100", "ASML Holding", "ASML", _C, 830.0, 14),
    ("US88160R1014", "Tesla", "TSLA", _C, 310.0, 6),
)
"""The mockup's watchlist: ISIN, name, ticker, kind, euros a share now and the days
since it was added. All three are watched on their US listing."""


def _watched_seed(ticker: str) -> int:
    """The mockup's seed of a watched line: its id, letter by letter."""
    return 200 + sum(ord(c) * (i + 1) for i, c in enumerate(f"{ticker}@Nasdaq"))


_DOLLARS_PER_EURO = 1.083
_INTRADAY_POINTS = 85


def _day(index: int) -> dt.date:
    return TODAY - dt.timedelta(days=_DAYS - 1 - index)


@cache
def portfolio() -> Portfolio:
    """The sample portfolio, in the shape the collectors would have stored it: every
    position is one line, bought as the mockup says, with daily closes up to yesterday
    and a quote from a quarter of an hour ago. All lines but one are held in dollars on
    their US exchange; that one is held in euros on Xetra, and like every company it
    has its main (US) listing for the chart and the company's size. The wallet's coins
    arrived week by week and are put in by `portfolio.hold_coins`, as from the database."""
    last = _DAYS - 1
    # euros for one dollar, from the mockup's EUR / USD walk
    rate = [1 / (x * _DOLLARS_PER_EURO) for x in _walk(137, 0.012, 0.006, 1)]
    midnight = dt.datetime.combine(TODAY, dt.time(), tzinfo=TZ)
    minutes = [
        480 + _js_round(i / (_INTRADAY_POINTS - 1) * 168) * 5 for i in range(_INTRADAY_POINTS)
    ]
    times = [midnight + dt.timedelta(minutes=m) for m in minutes]

    out = Portfolio(now=NOW, tz=TZ)
    out.rates = {"USD": [(_day(i), rate[i]) for i in range(_DAYS)]}
    worth = [0.0] * _DAYS
    first_buy = last
    for sample in _SAMPLES:
        shares = sum(n for _, n in sample.buys)
        seed, drift, vol, last_move = sample.walk
        euros = _walk(seed, drift, vol, sample.value / shares, last_move, sample.moves_with)
        dollars = [e / r for e, r in zip(euros, rate, strict=True)]
        symbol = f"{sample.ticker}.US"
        line = Line(sample.isin, sample.exchange, sample.ticker, "USD", shares, symbol)
        if sample.abroad:
            exchange, ticker, listing = sample.abroad
            line = Line(sample.isin, exchange, ticker, "EUR", shares, listing)
            out.closes[listing] = [(_day(i), euros[i]) for i in range(last)]
            out.quotes[listing] = (NOW - dt.timedelta(minutes=15), euros[last])
        out.papers[sample.isin] = Paper(
            sample.isin, sample.name, sample.kind, symbol, "USD", *(sample.codes or (None, None))
        )
        out.lines.append(line)
        out.closes[symbol] = [(_day(i), dollars[i]) for i in range(last)]
        out.quotes[symbol] = (NOW - dt.timedelta(minutes=15), dollars[last])
        path = _bridge(
            seed + 3, _INTRADAY_POINTS, euros[last - 1], euros[last], euros[last] * 0.002
        )
        out.today[symbol] = [(t, e / rate[last]) for t, e in zip(times, path, strict=True)]
        if sample.abroad:
            out.today[line.price_symbol or ""] = list(zip(times, path, strict=True))
        held = 0
        for back, n in sorted(sample.buys, reverse=True):
            index = last - back
            first_buy = min(first_buy, index)
            paid = (-n * euros[index], 1.0) if sample.abroad else (-n * dollars[index], rate[index])
            out.trades.append(rules.Trade(line.key, _day(index), n, *paid))
        books = _BOOKS.get(sample.isin)
        if books:  # as many shares as give the mockup's market value at today's price
            out.shares_outstanding[sample.isin] = books.market_value * 1e9 / dollars[last]
        for i in range(_DAYS):
            held += sum(n for back, n in sample.buys if last - back == i)
            worth[i] += held * euros[i]
    for isin, name, ticker, kind, price, days in _WATCHED:
        symbol = f"{ticker}.US"
        seed = _watched_seed(ticker)
        euros = _walk(seed, 0.012, 0.03, price, 0.0, _INTERNET)
        dollars = [e / r for e, r in zip(euros, rate, strict=True)]
        out.watched[isin] = Watch(
            isin, name, kind, symbol, "US", "USD", TODAY - dt.timedelta(days=days), symbol, "USD"
        )
        books = _BOOKS.get(isin)
        if books:
            out.shares_outstanding[isin] = books.market_value * 1e9 / dollars[last]
        out.closes[symbol] = [(_day(i), dollars[i]) for i in range(last)]
        out.quotes[symbol] = (NOW - dt.timedelta(minutes=15), dollars[last])
        path = _bridge(
            seed + 3, _INTRADAY_POINTS, euros[last - 1], euros[last], euros[last] * 0.002
        )
        out.today[symbol] = [(t, e / rate[last]) for t, e in zip(times, path, strict=True)]
    # the wallet: every week the same number of euros' worth of coins, as many as add up
    # to the mockup's value at today's price
    seed, drift, vol = _COIN_WALK
    euros = _walk(seed, drift, vol, _COIN_PRICE)
    dollars = [e / r for e, r in zip(euros, rate, strict=True)]
    out.closes[portfolio_rules.COIN_PRICE] = [(_day(i), dollars[i]) for i in range(last)]
    out.quotes[portfolio_rules.COIN_PRICE] = (NOW - dt.timedelta(minutes=15), dollars[last])
    path = _bridge(seed + 3, _INTRADAY_POINTS, euros[last - 1], euros[last], euros[last] * 0.002)
    out.today[portfolio_rules.COIN_PRICE] = [
        (t, e / rate[last]) for t, e in zip(times, path, strict=True)
    ]
    arrived = [last - (_COIN_FIRST_BACK + 7 * week) for week in range(_COIN_WEEKS)]
    each = _COIN_VALUE / _COIN_PRICE / sum(1 / euros[index] for index in arrived)
    portfolio_rules.hold_coins(
        out,
        [
            rules.CoinMove(
                ref=_COIN_WEEKS - week,
                day=_day(index),
                coins=each / euros[index],
                worth=round(each, 2),
                typed=_COIN_TYPED.get(week),
            )
            for week, index in enumerate(arrived)
        ],
    )
    out.trades.sort(key=lambda t: t.day)
    # the broker's daily stock value: from the day before the first buy up to yesterday
    out.stock_days = [(_day(i), worth[i]) for i in range(first_buy - 1, last)]
    market = _walk(131, 0.012, 0.014, 100)
    out.market = [(_day(i), market[i]) for i in range(_DAYS)]
    path = _bridge(134, _INTRADAY_POINTS, market[last - 1], market[last], market[last] * 0.002)
    out.today[YARDSTICK] = list(zip(times, path, strict=True))
    return out


# --- company figures (the key figures of Position.dc.html) ---


@dataclass(frozen=True)
class _Books:
    """The mockup's figures of one company: the latest quarter and how it got there.
    Amounts in billions of dollars, shares and margins in percent of revenue."""

    revenue: float
    growth: float
    """Revenue against the year before, in percent."""
    gross: float
    operating: float
    net: float
    free_cash: float
    equipment: float
    stock_pay: float
    research: float
    cash: float
    debt: float
    market_value: float
    value_growth: float
    dividend_yield: float
    share_change: float
    buybacks: float
    """Over twelve months."""
    past_valuation: float
    """How the valuation of the last five years compares with today's."""
    reported: int
    """Days since the latest report."""
    missing: tuple[str, ...] = ()
    """Figures the company does not report (the known gaps of the build plan)."""
    only: tuple[int, ...] = tuple(range(8))
    """Which of the last eight quarters it has reported on."""


_NO_MARGINS = ("gross_profit", "operating_income", "net_income", "capital_spending", "research",
               "debt", "current_assets", "current_liabilities")  # fmt: skip
_BOOKS: dict[str, _Books] = {
    "US67066G1040": _Books(39, 58, 72, 61, 52, 53, 3, 4, 9, 60, 15, 3600, 31, 0.03, -0.9, 40,
                           1.3, 17),
    "US02079K3059": _Books(96, 13, 58, 32, 27, 20, 16, 6, 13, 100, 14, 2300, 22, 0.45, -2.1, 62,
                           1.1, 40, missing=("gross_profit",)),
    "US0079031078": _Books(7.4, 24, 51, 11, 10, 13, 2, 5, 24, 5.5, 2.2, 230, 12, 0, 0.6, 1.2,
                           1.2, 33),
    "US69608A1088": _Books(0.9, 34, 80, 18, 20, 34, 1, 20, 15, 5.2, 0, 230, 80, 0, 3.5, 0.1,
                           0.6, 34),
    "US22788C1053": _Books(1.1, 26, 75, 4, 5, 28, 6, 22, 26, 4.3, 0.7, 90, 25, 0, 1.8, 0,
                           1.4, 4),
    "US84615Q1031": _Books(4.2, 38, 34, 12, 8, 6, 22, 7, 12, 9, 6, 380, 15, 0, 1.2, 0,
                           1.15, 24, missing=("gross_profit",), only=(2, 3, 6, 7)),
    "US45841N1072": _Books(1.4, 18, 90, 72, 58, 60, 1, 2, 0, 4, 0, 85, 40, 0.5, 0.3, 0,
                           0.9, 47, missing=_NO_MARGINS),
    "US5949181045": _Books(78, 15, 69, 45, 36, 30, 22, 4, 12, 80, 45, 3300, 14, 0.7, -0.4, 20,
                           1.05, 40),
    "US88160R1014": _Books(26, 4, 18, 6, 5, 5, 10, 2, 5, 37, 6, 1050, 20, 0, 1.0, 0,
                           0.8, 45),
}  # fmt: skip
"""The mockup's companies with figures. TSMC (quarterly figures are not available),
Anthropic (no quarterly report yet) and the fund have none, as the build plan says;
SpaceX has reported on four quarters. The last two are watched, not held; the third
watched company has no quarterly figures, like TSMC."""

_ORDERS: dict[str, float] = {
    "US02079K3059": 1.6,
    "US69608A1088": 2.6,
    "US22788C1053": 5.5,
    "US84615Q1031": 4.0,
}
"""The mockup's signed orders, as a multiple of quarterly revenue."""
_HISTORY = 24
"""Quarters of history, so that the 5-year averages have their five years."""
_PAYOUT_DAYS = (30, 120, 210, 300)


def _quarter(index: int) -> tuple[dt.date, dt.date]:
    """First and last day of a calendar quarter; 7 is the latest (July to September 2026)."""
    month = 2026 * 12 + 8 - 3 * (7 - index)  # the quarter's last month, counted from zero
    first = dt.date((month - 2) // 12, (month - 2) % 12 + 1, 1)
    after = dt.date((month + 1) // 12, (month + 1) % 12 + 1, 1)
    return first, after - dt.timedelta(days=1)


@cache
def company(isin: str) -> figure_rules.Company | None:
    """A sample company in the shape the EDGAR collector would have stored it: the
    mockup's eight quarters (the same seeded numbers, ported from its JavaScript) as
    single figures per quarter, and a plain history before them."""
    book = portfolio()
    paper = book.papers.get(isin) or book.watched.get(isin)
    if paper is None:
        return None
    sample = next((s for s in _SAMPLES if s.isin == isin), None)
    prices = book.prices(paper.main_symbol) if paper.main_symbol else []
    out = figure_rules.Company(
        isin, paper.kind, TODAY, prices=prices, price_currency="USD", held=sample is not None
    )
    spec = _BOOKS.get(isin)
    if spec is None:
        return out

    seed = sample.walk[0] if sample else _watched_seed((paper.main_symbol or "").split(".")[0])
    state = seed * 7919

    def rand() -> float:
        nonlocal state
        state = (state * 16807) % _M
        return state / _M

    def grown(latest: float, yearly: float, wobble: float) -> list[float]:
        step = (1 + yearly) ** 0.25
        return [
            latest / step ** (7 - i) * (1 + (0 if i in (3, 7) else (rand() - 0.5) * wobble))
            for i in range(8)
        ]

    def drifted(latest: float, change: float, wobble: float) -> list[float]:
        return [
            latest - change * (7 - i) / 4 + (0 if i in (3, 7) else (rand() - 0.5) * wobble)
            for i in range(8)
        ]

    # the mockup's order of random numbers, kept so that the figures are its figures
    revenue = grown(spec.revenue, spec.growth / 100, 0.03)
    gross = drifted(spec.gross, rand() * 3 - 1, 0.6)
    operating = drifted(spec.operating, rand() * 5 - 1.5, 1)
    net = drifted(spec.net, rand() * 5 - 1.5, 1.2)
    free_cash = drifted(spec.free_cash, rand() * 6 - 2, 2)
    research = drifted(
        spec.research, rand() * 2 - 1.2 if spec.research else 0, 0.4 if spec.research else 0
    )
    equipment = [max(0.2, x) for x in drifted(spec.equipment, rand() * 2 - 0.5, 0.5)]
    stock_pay = [max(0.2, x) for x in drifted(spec.stock_pay, rand() - 0.6, 0.3)]
    grown(spec.market_value, spec.value_growth / 100, 0.08)  # here the price decides
    grown(1.0, 0.0, 0.0)  # the mockup's share count: ours follows from the price
    cash = grown(spec.cash, 0.12, 0.06)
    debt = grown(spec.debt, 0.03, 0.04) if spec.debt else [0.0] * 8
    grown(1.5 + rand() * 3, rand() * 0.2 - 0.1, 0.05)  # the current ratio: no source
    buybacks = grown(spec.buybacks, 0.1, 0.1) if spec.buybacks else [0.0] * 8
    dividend_yield = drifted(spec.dividend_yield, 0, spec.dividend_yield * 0.1)

    back = _HISTORY - 8
    shares_now = book.shares_outstanding[isin] / 1e9
    share_step = (1 + spec.share_change / 100) ** 0.25
    quarters = [_quarter(i) for i in range(-back, 8)]

    def shares_at(i: int) -> float:
        return shares_now / share_step ** (7 - i)

    def worth_at(i: int) -> float:
        """The market value at the end of a quarter, in billions."""
        price = rules.at_or_before(prices, quarters[i + back][1])
        return (price or prices[0][1]) * shares_at(i)

    def before(series: list[float], i: int, yearly: float = 0.0) -> float:
        """A series continued backwards from its first quarter."""
        return series[i] if i >= 0 else series[0] / (1 + yearly) ** (-i / 4)

    step = (1 + spec.growth / 100) ** 0.25
    sales_ratio = spec.market_value / sum(revenue[4:]) * spec.past_valuation

    def revenue_at(i: int) -> float:
        if i >= 0:
            return revenue[i]
        if i >= -3:
            return revenue[0] / step**-i  # the year before the eight quarters
        return worth_at(i) / sales_ratio / 4  # further back: valued as the mockup says

    rows: dict[str, list[figure_rules.Point]] = {}
    # current assets for one unit due within a year: the more cash, the more
    liquidity = 1.5 + 3 * spec.cash / (spec.cash + spec.debt + spec.revenue)

    def put(name: str, i: int, value: float, *, moment: bool = False) -> None:
        if name in spec.missing or (i >= 0 and i not in spec.only):
            return
        first, last_day = quarters[i + back]
        rows.setdefault(name, []).append(
            figure_rules.Point(None if moment else first, last_day, value * 1e9)
        )

    for i in range(-back, 8):
        if spec.only != tuple(range(8)) and i < 0:
            continue  # a company with a short history has nothing before it
        sales = revenue_at(i)
        free = sales * before(free_cash, i) / 100
        spent = sales * before(equipment, i) / 100
        earned = sales * before(net, i) / 100
        put("revenue", i, sales)
        put("gross_profit", i, sales * before(gross, i) / 100)
        put("operating_income", i, sales * before(operating, i) / 100)
        put("net_income", i, earned)
        put("eps", i, earned / shares_at(i) / 1e9)
        put("operating_cash_flow", i, free + spent)
        put("capital_spending", i, spent)
        put("research", i, sales * before(research, i) / 100)
        put("stock_pay", i, sales * before(stock_pay, i) / 100)
        put("shares", i, shares_at(i), moment=True)
        # the mockup's "cash and investments": the company's own total; two fifths of
        # it are cash, and what is due within a year is three fifths of a quarter's sales
        holdings = before(cash, i, 0.12)
        put("cash_and_investments", i, holdings, moment=True)
        put("cash", i, holdings * 0.4, moment=True)
        put("current_liabilities", i, sales * 0.6, moment=True)
        put("current_assets", i, sales * 0.6 * liquidity * (1 + i / 100), moment=True)
        put("debt", i, before(debt, i, 0.03), moment=True)
        put("buybacks", i, before(buybacks, i, 0.1) / 4)
        put("dividends_paid", i, before(dividend_yield, i) / 100 * spec.market_value / 4)
    multiple = _ORDERS.get(isin)
    if multiple:  # orders already signed, as a multiple of the quarter's revenue
        grow = (1 + spec.growth / 100 + 0.06) ** 0.25
        rows["orders_signed"] = [
            figure_rules.Point(
                None, quarters[i + back][1], revenue[7] * multiple / grow ** (7 - i) * 1e9
            )
            for i in spec.only
        ]
    out.figures = rows
    out.currency = "USD"
    out.filed = TODAY - dt.timedelta(days=spec.reported)

    # what the owner received: a payment a quarter on the shares held that day
    euros = book.euros(paper.main_symbol or "", "USD")
    received: list[tuple[dt.date, float]] = []
    buys = sample.buys if sample else ()  # nothing is received on what is only watched
    for days_back in _PAYOUT_DAYS if spec.dividend_yield and buys else ():
        day = TODAY - dt.timedelta(days=days_back)
        held = sum(n for bought, n in buys if bought >= days_back)
        price = rules.at_or_before(euros, day)
        if held and price:
            received.append((day, held * price * spec.dividend_yield / 100 / 4))
    out.dividends = received
    return out


@cache
def figures(isin: str) -> figure_rules.FiguresOut | None:
    found = company(isin)
    return figure_rules.build(found) if found else None


@cache
def net_worth(range_: Range) -> NetWorthOut:
    return portfolio_rules.net_worth(portfolio(), range_)


@cache
def positions(range_: Range) -> PositionsOut:
    return portfolio_rules.positions(portfolio(), range_)


@cache
def position(isin: str, range_: Range) -> PositionOut | None:
    return portfolio_rules.position(portfolio(), isin, range_)


# --- the market (Market.dc.html) ---

_FRIDAY = TODAY - dt.timedelta(days=2)
"""The demo clock stands on a Sunday: the exchanges closed on Friday evening."""
_FRIDAY_CLOSE = dt.datetime.combine(_FRIDAY, dt.time(22, 0), tzinfo=TZ)
_BRENT_DAY = TODAY - dt.timedelta(days=5)
"""Brent's feed runs three trading days behind."""
_DAY_POINTS = 30

# tile id: seed, drift and volatility of the mockup's walk, and the level it ends at
_BOARD: dict[str, tuple[int, float, float, float]] = {
    "sp500": (157, 0.012, 0.014, 6912),
    "nasdaq100": (163, 0.014, 0.018, 25480),
    "world": (131, 0.012, 0.014, 4318),
    "europe": (167, 0.01, 0.012, 592),
    "eurusd": (137, 0.012, 0.006, 1.164),
    "gold": (139, 0.012, 0.013, 3100),
    "silver": (149, 0.012, 0.022, 36.40),
    "brent": (151, 0.012, 0.026, 68.20),
    "bitcoin": (71, 0.03, 0.05, 93196),
}
_DAILY_ONLY = ("gold", "silver", "brent")
# sector id: seed, drift and volatility; technology moves like the Nasdaq 100
_SECTORS: dict[str, tuple[int, float, float]] = {
    "technology": (163, 0.014, 0.018),
    "financials": (191, 0.011, 0.013),
    "consumer": (193, 0.011, 0.015),
    "health_care": (197, 0.011, 0.012),
    "communication": (199, 0.011, 0.016),
    "industrials": (211, 0.011, 0.012),
    "everyday_goods": (223, 0.011, 0.008),
    "energy": (227, 0.011, 0.02),
    "utilities": (229, 0.011, 0.009),
    "materials": (239, 0.011, 0.013),
    "real_estate": (233, 0.011, 0.012),
}
# the policy rate: the month it changed (0 is January 2024) and the new rate. For the
# United States the upper end of the target range, which is a quarter point wide.
_US_RATE = ((0, 5.5), (9, 5.0), (11, 4.75), (12, 4.5), (21, 4.25), (23, 4.0), (29, 3.75))
_US_RANGE = 0.25
_EURO_RATE = ((0, 4.0), (5, 3.75), (8, 3.5), (9, 3.25), (11, 3.0), (12, 2.75), (14, 2.5),
              (15, 2.25), (17, 2.0))  # fmt: skip
_MONTHS = 36


def _month(index: int) -> dt.date:
    """The first of a month; 0 is January 2024, as in the mockup."""
    return dt.date(2024 + index // 12, index % 12 + 1, 1)


def _steps(steps: tuple[tuple[int, float], ...]) -> list[float]:
    return [next(rate for month, rate in reversed(steps) if month <= i) for i in range(_MONTHS)]


def _inflation(seed: int, start: float, end: float) -> list[float]:
    """The mockup's inflation line: from `start` to `end` with a little noise."""
    out: list[float] = []
    for i in range(_MONTHS):
        seed = (seed * 16807) % _M
        noise = 0.0 if i == _MONTHS - 1 else (seed / _M - 0.5) * 0.3
        out.append(start + (end - start) * (i / (_MONTHS - 1)) ** 0.7 + noise)
    return out


def _price_index(inflation: list[float]) -> list[tuple[dt.date, float]]:
    """A price index whose change on a year ago is `inflation`: the year before the
    three shown is invented, every later month follows from it."""
    index = [300 * 1.003**month for month in range(12)]
    for value in inflation:
        index.append(index[-12] * (1 + value / 100))
    return [(_month(i - 12), value) for i, value in enumerate(index)]


@cache
def _market() -> market_rules.Market:
    """The mockup's Market page, in the shape the collectors would have stored it: daily
    values up to the day before the latest quote, gold, silver and Brent without a
    quote, Bitcoin trading now and everything else closed since Friday."""
    out = market_rules.Market(now=NOW, tz=TZ)
    last = _DAYS - 1

    def put(symbol: str, walk: list[float], seed: int, kind: str) -> None:
        end = {"bitcoin": TODAY, "brent": _BRENT_DAY}.get(kind, _FRIDAY)
        days = [end - dt.timedelta(days=last - i) for i in range(_DAYS)]
        if kind in _DAILY_ONLY:
            out.closes[symbol] = list(zip(days, walk, strict=True))
            return
        out.closes[symbol] = list(zip(days[:last], walk[:last], strict=True))
        path = _bridge(seed + 3, _DAY_POINTS, walk[last - 1], walk[last], walk[last] * 0.002)
        if kind == "bitcoin":
            at = NOW - dt.timedelta(minutes=1)
            opened = dt.datetime.combine(TODAY, dt.time(), tzinfo=TZ)
        else:
            at = _FRIDAY_CLOSE
            opened = dt.datetime.combine(_FRIDAY, dt.time(15, 30), tzinfo=TZ)
        step = (at - opened) / (_DAY_POINTS - 1)
        out.quotes[symbol] = (at, walk[last])
        out.today[symbol] = [(opened + step * i, price) for i, price in enumerate(path)]

    symbols = {tile.id: tile.symbol for tile in market_rules.TILES}
    for tile, (seed, drift, vol, level) in _BOARD.items():
        put(symbols[tile], _walk(seed, drift, vol, level), seed, tile)
    for sector, (seed, drift, vol) in _SECTORS.items():
        put(eodhd.SECTORS[sector], _walk(seed, drift, vol, 100), seed, "sector")

    months = [_month(i) for i in range(_MONTHS)]
    us_rate, euro_rate = _steps(_US_RATE), _steps(_EURO_RATE)
    out.statistics = {
        # the rate of the first of each month, and of the last day the bank published
        stats.US_RATE: [*zip(months, us_rate, strict=True), (_FRIDAY, us_rate[-1])],
        stats.US_RATE_LOW: [
            *zip(months, (rate - _US_RANGE for rate in us_rate), strict=True),
            (_FRIDAY, us_rate[-1] - _US_RANGE),
        ],
        stats.EURO_RATE: [*zip(months, euro_rate, strict=True), (TODAY, euro_rate[-1])],
        stats.US_PRICES: _price_index(_inflation(311, 3.2, 2.6)),
        stats.EURO_INFLATION: list(zip(months, _inflation(313, 2.8, 2.1), strict=True)),
    }
    # the economy rows share one stream of random numbers, in the mockup's order
    seed = 331
    for series, start, end, noise in (
        (stats.US_UNEMPLOYMENT, 3.9, 4.4, 0.15),
        (stats.US_CONSUMER_MOOD, 66.0, 71.0, 5.0),
    ):
        values: list[float] = []
        for i in range(_MONTHS):
            wobble = 0.0
            if i != _MONTHS - 1:
                seed = (seed * 16807) % _M
                wobble = (seed / _M - 0.5) * noise
            values.append(start + (end - start) * i / (_MONTHS - 1) + wobble)
        out.statistics[series] = list(zip(months, values, strict=True))
    return out


@cache
def market(range_: Range) -> market_rules.MarketOut:
    return market_rules.build(_market(), range_)


# --- dates, news and reads (step 5) ---
#
# Demo mode runs no Claude job: what the three jobs would have stored is written here.
# Dates and numbers are the mockup's; where the mockup has a placeholder in square
# brackets for a sentence only a read could supply, the placeholder is kept.

_NEXT_REPORT: dict[str, int | None] = {
    "US67066G1040": 81,
    "US02079K3059": 53,
    "US0079031078": 59,
    "US69608A1088": 65,
    "US22788C1053": 87,
    "US8740391003": 39,
    "US84615Q1031": None,
    "US03703U1079": None,
    "US45841N1072": 45,
    "US5949181045": 51,
    "USN070592100": 44,
    "US88160R1014": None,
}
"""Days until the next report (Reports.dc.html); None: not announced. The last three
are the watched companies."""

_ECONOMY: dict[str, tuple[int, str, str]] = {
    "us_rate_decision": (3, "14:00", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    "us_inflation": (4, "08:30", "https://www.bls.gov/schedule/news_release/cpi.htm"),
    "euro_rate_decision": (11, "14:15", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"),
    "euro_inflation": (11, "11:00", "https://ec.europa.eu/eurostat/news/release-calendar"),
    "us_consumer_mood": (12, "10:00", "https://www.sca.isr.umich.edu/"),
}  # fmt: skip
"""Days ahead, the organisation's own time and its page. The next US jobs report is left
"not announced"."""

_PLACEHOLDER_QUOTE = "[THE EXACT WORDS OF THE DOCUMENT]"

_NEWS: tuple[tuple[int, str, str | None, tuple[str, ...], str, str], ...] = (
    (2, "positions", None, ("US69608A1088",),
     "[WHAT HAPPENED AT PALANTIR, IN ONE SENTENCE.]",
     "[WHY IT MATTERS FOR THE POSITION, IN ONE SENTENCE.]"),
    (3, "everything", "Rates", (),
     "US inflation for November came in lower than the month before.",
     "Lower inflation makes a rate cut more likely. That tends to lift shares and gold and to "
     "weaken the dollar."),
    (4, "positions", None, ("US22788C1053",),
     "CrowdStrike reported its third quarter. [ONE-LINE VERDICT]",
     "[WHAT CHANGED AGAINST LAST QUARTER, IN ONE LINE.]"),
    (5, "everything", "Energy", (),
     "Oil producers extended their output limits into next year.",
     "Less supply lifts the oil price. Energy companies gain, and everyone who burns fuel pays "
     "more."),
    (9, "positions", None, ("US0079031078", "US67066G1040"),
     "[NEWS ABOUT A SHARED CUSTOMER OR SUPPLIER]",
     "[ONE LINE ON WHY IT TOUCHES BOTH.]"),
    (10, "everything", "Currencies", (),
     "The dollar fell to its lowest level against the euro this year.",
     "US shares are priced in dollars, so the same share is worth fewer euros."),
    (12, "positions", None, ("US67066G1040",),
     "[WHAT HAPPENED AT NVIDIA, IN ONE SENTENCE.]",
     "[WHY IT MATTERS FOR THE POSITION, IN ONE SENTENCE.]"),
    (11, "positions", None, (BITCOIN_ID,),
     "[NEWS ABOUT FUNDS OR LARGE HOLDERS OF BITCOIN, IN ONE SENTENCE.]",
     "[ONE LINE ON WHY IT MATTERS FOR YOUR BITCOIN.]"),
)  # fmt: skip
"""Days back, scope, topic, positions, what happened, why it matters."""


@cache
def briefing() -> briefing_rules.Briefing:
    out = briefing_rules.Briefing(today=TODAY, tz=TZ)
    tickers = {s.isin: s.ticker for s in _SAMPLES} | {w[0]: w[2] for w in _WATCHED}
    for isin, days in _NEXT_REPORT.items():
        ticker = tickers[isin].lower()
        out.dates.append(
            briefing_rules.Coming(
                DateKind.REPORT,
                isin,
                TODAY + dt.timedelta(days=days) if days is not None else None,
                None,
                f"https://investor.example.com/{ticker}/events" if days is not None else None,
            )
        )
    for event in dates_job.EVENTS:
        days, time, page = _ECONOMY.get(event.id, (None, "", None))
        out.dates.append(
            briefing_rules.Coming(
                DateKind.ECONOMY,
                event.id,
                TODAY + dt.timedelta(days=days) if days is not None else None,
                dt.time.fromisoformat(time) if time else None,
                page,
            )
        )
    for number, (back, scope, topic, isins, what, why) in enumerate(_NEWS, start=1):
        out.stories.append(
            briefing_rules.Story(
                id=number,
                published=dt.datetime.combine(
                    TODAY - dt.timedelta(days=back), dt.time(15, 30), tzinfo=TZ
                ),
                title="[HEADLINE OF THE SOURCE]",
                link=f"https://news.example.com/item-{number}",
                scope=NewsScope(scope),
                topic=topic,
                what=what,
                why=why,
                isins=isins,
            )
        )
    return out


_GUIDES: dict[str, tuple[float, float]] = {
    "US67066G1040": (3.4, 0.3),
    "US0079031078": (0.6, -0.2),
    "US69608A1088": (4.1, 1.2),
    "US22788C1053": (2.6, 0.2),
    "US84615Q1031": (-3.2, -1.1),
    "US5949181045": (1.4, 0.2),
}
"""Companies that guide: the latest quarter's revenue against the guided midpoint in
percent, and its gross margin against it in points (Reports.dc.html)."""
_CUSTOMERS: dict[str, tuple[float, float]] = {
    "US67066G1040": (13, 36),
    "US0079031078": (16, 38),
    "US84615Q1031": (28, 51),
}
_CONNECTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "US67066G1040": (
        ("TSM", "makes its chips"),
        ("AMD", "competes in the same market"),
        ("GOOGL", "buys its chips"),
    ),
    "US0079031078": (("TSM", "makes its chips"), ("NVDA", "competes in the same market")),
    "US02079K3059": (("NVDA", "sells it chips"),),
}
_OUTLOOK = {
    "full_year": "[WHAT THE COMPANY SAYS ABOUT THE FULL YEAR.]",
    "demand": "[WHAT IT EXPECTS FROM CUSTOMERS AND ORDERS.]",
    "costs": "[WHAT IT EXPECTS TO SPEND AND TO KEEP.]",
    "spending": "[ITS PLANS FOR FACTORIES, DATA CENTRES, HIRING AND BUYBACKS.]",
    "risks": "[THE TWO OR THREE RISKS IT PUTS FIRST.]",
    "changed": "[WHAT IT SAYS DIFFERENTLY FROM THE QUARTER BEFORE.]",
}
_READING = (
    "[WHAT HAPPENED IN THE QUARTER.]",
    "[WHAT IS BEHIND IT, ACCORDING TO THE COMPANY.]",
    "[WHAT THAT CHANGES FOR SOMEONE WHO HOLDS THE SHARES.]",
)


def _sample_read(
    isin: str, index: int, revenue: dict[int, float], margin: dict[int, float], seed: int
) -> read_job.ReadLayout:
    """The read of one sample quarter. `revenue` and `margin` are what the company then
    reported, by quarter index; the guidance it "gave" for the next quarter is set so
    that the mockup's verdicts come out."""
    state = seed * 104729 + index * 15485863

    def rand() -> float:
        nonlocal state
        state = (state * 16807) % _M
        return state / _M

    rand()  # neighbouring seeds start with nearly the same number
    quote, doc = _PLACEHOLDER_QUOTE, "release"
    none = {"status": "not reported", "quote": "", "doc": doc}
    no_number = {**none, "value": 0}
    no_span = {**none, "low": 0, "high": 0}

    guide = _GUIDES.get(isin)
    said_revenue, said_margin = no_span, no_span
    if guide:
        later = index + 1
        if later in revenue:  # held against what it then did
            x = rand()
            beat = guide[0] if later == 7 else 3.5 if x < 0.42 else 0.5 if x < 0.86 else -3.5
            mid = revenue[later] / (1 + beat / 100)
            points = guide[1] if later == 7 else 0.0
        else:  # the quarter that has not been reported yet
            growth = _BOOKS[isin].growth
            mid, points = revenue[index] * (1 + growth / 100) ** 0.25, 0.0
            later = index
        said_revenue = {
            "status": "reported", "low": mid * 0.98, "high": mid * 1.02, "quote": quote,
            "doc": doc,
        }  # fmt: skip
        if later in margin:
            centre = margin[later] - points
            said_margin = {
                "status": "reported", "low": centre - 0.5, "high": centre + 0.5,
                "quote": quote, "doc": doc,
            }  # fmt: skip

    count = 2 + seed % 3
    weights = sorted((0.25 + rand() * (0.6 if n else 2.2) for n in range(count)), reverse=True)
    growth = _BOOKS[isin].growth
    segments = []
    for n, weight in enumerate(weights):
        part = revenue[index] * weight / sum(weights)
        change = growth + (rand() - 0.5) * 30
        segments.append(
            {
                "name": f"[BUSINESS {'ABCD'[n]}]",
                "revenue": part,
                "year_ago": {"status": "reported", "value": part / (1 + change / 100)},
                "quote": quote,
                "doc": "report",
            }
        )
    customers = _CUSTOMERS.get(isin)
    one_offs = [
        {
            "label": f"[ONE-OFF ITEM {'AB'[n]}]",
            "amount": (-1 if rand() < 0.6 else 1) * revenue[index] * (0.002 + rand() * 0.01),
            "quote": quote,
            "doc": "report",
        }
        for n in range(int(rand() * 3))
    ]
    return read_job.ReadLayout.model_validate(
        {
            "verdict": {"text": "[ONE-LINE VERDICT OF THE QUARTER.]", "quote": quote, "doc": doc},
            "figures": dict.fromkeys(read_job.TAGGED, no_number),
            "segments": segments,
            "customers": (
                {
                    "status": "reported",
                    "largest_pct": customers[0],
                    "three_largest_pct": customers[1],
                    "quote": quote,
                    "doc": "report",
                }
                if customers
                else {**none, "largest_pct": 0, "three_largest_pct": 0}
            ),
            "one_offs": one_offs,
            "guidance": {"revenue": said_revenue, "gross_margin": said_margin},
            "outlook": {
                name: {"status": "reported", "text": text, "quote": quote, "doc": doc}
                for name, text in _OUTLOOK.items()
            },
            "reading": [{"text": text, "quote": quote, "doc": doc} for text in _READING],
            "connections": [
                {"ticker": ticker, "tie": tie, "quote": quote, "doc": "report"}
                for ticker, tie in _CONNECTIONS.get(isin, ())
            ],
        }
    )


@cache
def reports_book() -> report_rules.Book:
    """Every sample company, held or watched, with the reads the reads job would have
    stored. TSMC, Anthropic and the watched ASML have none (no quarterly reports at SEC
    EDGAR), as with real data."""
    book = portfolio()
    samples = {s.isin: s for s in _SAMPLES}
    # the positions at the broker: Bitcoin files no reports and no read names it
    rows = [r for r in portfolio_rules.positions(book, "1M").positions if r.isin in samples]
    out = report_rules.Book(
        today=TODAY,
        briefing=briefing(),
        tickers={
            samples[row.isin].ticker: briefing_rules.Named(isin=row.isin, name=row.name)
            for row in rows
        },
        share_pct={row.isin: row.share_pct for row in rows},
    )
    # what is held, largest first, then what is watched: isin, name, ticker, seed, buys
    wanted: list[tuple[str, str, str, int, tuple[tuple[int, int], ...]]] = [
        (s.isin, s.name, s.ticker, s.walk[0], s.buys)
        for s in (samples[row.isin] for row in rows)
        if s.kind is Kind.COMPANY
    ]
    wanted += [
        (isin, name, ticker, _watched_seed(ticker), ())
        for isin, name, ticker, kind, _, _ in _WATCHED
        if kind is Kind.COMPANY
    ]
    for isin, name, ticker, seed, buys in wanted:
        found = company(isin)
        if found is None:
            continue
        spec = _BOOKS.get(isin)
        reads: list[report_rules.QuarterRead] = []
        if spec is not None:
            ends = {_quarter(i)[1]: i for i in spec.only}
            revenue = {ends[p.end]: p.value for p in found.figures["revenue"] if p.end in ends}
            gross = {
                ends[p.end]: p.value for p in found.figures.get("gross_profit", ()) if p.end in ends
            }
            margin = {i: gross[i] / revenue[i] * 100 for i in gross}
            out_day = TODAY - dt.timedelta(days=spec.reported)
            for i in sorted(spec.only, reverse=True):
                if any(later not in spec.only for later in range(i, 8)):
                    break  # figures of a year before, from before the company reported
                day = out_day - dt.timedelta(days=91 * (7 - i))
                reads.append(
                    report_rules.QuarterRead(
                        period_end=_quarter(i)[1],
                        results_day=day,
                        results_at=dt.datetime.combine(day, dt.time(22, 20), tzinfo=TZ),
                        # the report follows within a week of the announcement
                        report_day=day if (TODAY - day).days >= 7 else None,
                        written_at=dt.datetime.combine(
                            day + dt.timedelta(days=1), dt.time(6, 0), tzinfo=TZ
                        ),
                        layout=_sample_read(isin, i, revenue, margin, seed),
                        results_url=f"https://www.sec.gov/Archives/edgar/data/sample/{ticker.lower()}-release.htm",
                        report_url=(
                            f"https://www.sec.gov/Archives/edgar/data/sample/{ticker.lower()}-report.htm"
                            if (TODAY - day).days >= 7
                            else None
                        ),
                    )
                )
        filed = range(1, 2 + seed % 4) if reads else ()
        insiders = [reads[0].results_day + dt.timedelta(days=3 * n) for n in filed]
        out.companies.append(
            report_rules.Company(
                figures=found,
                name=name,
                ticker=ticker,
                reads=reads,
                shares_on=lambda day, buys=buys: float(
                    sum(n for back, n in buys if TODAY - dt.timedelta(days=back) <= day)
                ),
                rate=lambda day: book.rate("USD", day),
                last_results=reads[0].results_day if reads else None,
                insiders=[day for day in insiders if day <= TODAY],
            )
        )
    return out


# --- runs (System.dc.html) ---


def _money(x: float) -> Decimal:
    return Decimal(f"{x:.4f}")


@cache
def _costs() -> dict[int, tuple[Decimal, Decimal, Decimal]]:
    """Per day back from today: the mockup's cost of the morning run, the news scans and
    an earnings read."""
    seed = 37
    reads = {25: 0.88, 23: 0.79, 16: 0.93, 3: 0.84}
    out: dict[int, tuple[Decimal, Decimal, Decimal]] = {}
    for back in range(29, -1, -1):
        seed = (seed * 16807) % _M
        morning = 0.16 + seed / _M * 0.1
        seed = (seed * 16807) % _M
        news = 0.14 + seed / _M * 0.12
        out[back] = (_money(morning), _money(news), _money(reads.get(back, 0.0)))
    return out


@cache
def runs() -> tuple[Run, ...]:
    """Sample runs of the last 14 days, oldest first."""
    out: list[Run] = []

    def add(
        back: int,
        time: str,
        job: str,
        source: str | None,
        seconds: float,
        result: str,
        *,
        status: RunStatus = RunStatus.OK,
        detail: str | None = None,
        requests: int = 0,
        model: str | None = None,
        cost: Decimal | None = None,
    ) -> None:
        hour, minute = (int(x) for x in time.split(":"))
        started = dt.datetime.combine(
            TODAY - dt.timedelta(days=back), dt.time(hour, minute), tzinfo=TZ
        )
        if started > NOW:
            return
        failed = status is RunStatus.FAILED
        out.append(
            Run(
                id=len(out) + 1,
                job=job,
                source=source,
                detail=detail,
                status=status,
                queued_at=started,
                started_at=started,
                finished_at=started + dt.timedelta(seconds=seconds),
                result=None if failed else result,
                error=result if failed else None,
                model=model,
                usage={"requests": requests} if requests else {},
                cost_usd=cost,
            )
        )

    warn, fail = RunStatus.WARNING, RunStatus.FAILED
    for back in range(13, -1, -1):
        morning, news, read = _costs()[back]
        add(back, "03:00", "backup", None, 4, f"plutos-{TODAY - dt.timedelta(days=back)}.dump")
        if back == 4:  # 2 Dec: the broker report came late
            add(back, "05:30", "ibkr_flex_report", "ibkr_flex", 252,
                "Report arrived 4 minutes late", status=warn, requests=3)  # fmt: skip
        else:
            add(back, "05:30", "ibkr_flex_report", "ibkr_flex", 2.1, "11 positions read",
                requests=1)  # fmt: skip
        add(back, "05:31", "filings_check", "sec_edgar", 14,
            "9 companies checked, 1 new filing" if back == 0 else "9 companies checked",
            requests=9)  # fmt: skip
        add(back, "05:32", "statistics", "statistics", 3, "6 series checked", requests=6)
        if back == 3:
            add(back, "01:10", "read_report", "claude", 570, "Read written",
                detail="CrowdStrike", requests=2, model="claude-sonnet-5-5", cost=read)  # fmt: skip
        if (TODAY - dt.timedelta(days=back)).isoweekday() == 1:
            add(back, "05:35", "look_up_dates", "claude", 65, "15 lookups, 2 new dates",
                requests=15, model="claude-haiku-5-5", cost=morning)  # fmt: skip
        for i, time in enumerate(("06:00", "12:00", "18:00")):
            slow = (back == 0 and time == "12:00") or (back in (10, 7) and time == "18:00")
            if slow:
                add(back, time, "news_fetch", "eodhd", 24, "Slow, answered after 2 retries",
                    status=warn, requests=3)  # fmt: skip
            else:
                add(back, time, "news_fetch", "eodhd", 10, "31 items", requests=1)
            linked = "31 items read, 1 linked" if slow else "31 items read, 2 linked"
            share = (Decimal("0.31"), Decimal("0.36"), Decimal("0.33"))[i]
            hour = int(time[:2])
            cost = (news * share).quantize(Decimal("0.0001"))
            add(back, f"{hour:02d}:01", "link_news", "claude", 72 if slow else 58, linked,
                requests=2, model="claude-haiku-5-5", cost=cost)  # fmt: skip
        for quarter in range(1, 57):  # 08:15 to 22:00
            minutes = 480 + quarter * 15
            time = f"{minutes // 60:02d}:{minutes % 60:02d}"
            add(
                back,
                time,
                "wallet_check",
                "bitcoin_node",
                0.31,
                "No new coins · 38 in all",
                requests=1,
            )
            if back == 3 and time == "16:15":
                add(back, time, "price_refresh", "eodhd", 30, "No answer after 3 tries",
                    status=fail, requests=3)  # fmt: skip
            else:
                add(back, time, "price_refresh", "eodhd", 3, "19 symbols priced", requests=19)
    return tuple(out)


DEMO_JOB_INFO: dict[str, jobs.JobInfo] = {
    "ibkr_flex_report": jobs.JobInfo("IBKR Flex report", "ibkr_flex"),
    "filings_check": jobs.JobInfo("Filings check", "sec_edgar"),
    "statistics": jobs.JobInfo("Statistics", "statistics"),
    "read_report": jobs.JobInfo("Read a report", "claude"),
    "look_up_dates": jobs.JobInfo("Look up dates", "claude"),
    "news_fetch": jobs.JobInfo("News fetch", "eodhd"),
    "link_news": jobs.JobInfo("Link news", "claude"),
    "price_refresh": jobs.JobInfo("Price refresh", "eodhd"),
    "wallet_check": jobs.JobInfo("Wallet check", "bitcoin_node"),
}
"""The jobs of later steps, as far as the sample runs need their names."""


# --- keys (Settings.dc.html) ---

_ENDINGS: dict[str, str | None] = {
    "eodhd_api_key": "3f9a",
    "ibkr_flex_token": "71c2",
    "ibkr_flex_query_id": None,
    "sec_contact": None,
    "wallet_public_key": "k9w2",
    "anthropic_api_key": "9d2e",
}


def secrets() -> list[SecretStatus]:
    return [SecretStatus(field, True, _ENDINGS[field.name]) for field in FIELDS]
