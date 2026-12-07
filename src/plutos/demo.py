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

from plutos import jobs, rules
from plutos import market as market_rules
from plutos import portfolio as portfolio_rules
from plutos.collectors import eodhd, stats
from plutos.collectors.eodhd import YARDSTICK
from plutos.db.models import Kind, Run, RunStatus
from plutos.networth import NetWorthOut, Range
from plutos.portfolio import Line, Paper, Portfolio, PositionOut, PositionsOut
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
            _CHIPS, ((900, 8), (420, 8), (150, 8), (40, 4))),
    _Sample("US02079K3059", "Alphabet", "GOOGL", "NASDAQ", _C, 3100, (43, 0.02, 0.026, 0),
            _INTERNET, ((1100, 6), (600, 6), (210, 6))),
    _Sample("US0079031078", "AMD", "AMD", "NASDAQ", _C, 2600, (57, 0.02, 0.04, 0),
            _CHIPS, ((700, 8), (330, 7), (95, 5))),
    _Sample("US69608A1088", "Palantir", "PLTR", "NASDAQ", _C, 2300, (61, 0.03, 0.05, -0.053),
            _SOFTWARE, ((520, 10), (260, 10), (70, 5))),
    _Sample("US22788C1053", "CrowdStrike", "CRWD", "NASDAQ", _C, 2100, (67, 0.02, 0.04, 0),
            _SOFTWARE, ((640, 2), (300, 2), (120, 2))),
    _Sample("US8740391003", "TSMC", "TSM", "NYSE", _C, 1900, (73, 0.02, 0.03, 0),
            _CHIPS, ((800, 4), (380, 3), (130, 3))),
    _Sample("US92189F1066", "Gold miners ETF", "GDX", "ARCA", _F, 1200, (79, 0.008, 0.03, 0),
            _GOLD, ((450, 15), (200, 15))),
    _Sample("US84615Q1031", "SpaceX", "SPCX", "NASDAQ", _C, 900, (83, 0.02, 0.04, 0),
            _OTHER, ((160, 6), (60, 6))),
    _Sample("US03703U1079", "Anthropic", "ANT", "NASDAQ", _C, 700, (89, 0.025, 0.045, 0),
            _SOFTWARE, ((110, 3), (30, 2))),
    _Sample("US45841N1072", "Interactive Brokers", "IBKR", "NASDAQ", _C, 100,
            (97, 0.015, 0.025, 0), _OTHER, ((75, 2),)),
)  # fmt: skip
"""The mockup's positions without Bitcoin, which joins in step 2."""

_DOLLARS_PER_EURO = 1.083
_INTRADAY_POINTS = 85


def _day(index: int) -> dt.date:
    return TODAY - dt.timedelta(days=_DAYS - 1 - index)


@cache
def portfolio() -> Portfolio:
    """The sample portfolio, in the shape the collectors would have stored it: every
    position is one line in dollars on its US exchange, bought as the mockup says, with
    daily closes up to yesterday and a quote from a quarter of an hour ago."""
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
        out.papers[sample.isin] = Paper(sample.isin, sample.name, sample.kind, symbol, "USD")
        out.lines.append(line)
        out.closes[symbol] = [(_day(i), dollars[i]) for i in range(last)]
        out.quotes[symbol] = (NOW - dt.timedelta(minutes=15), dollars[last])
        path = _bridge(
            seed + 3, _INTRADAY_POINTS, euros[last - 1], euros[last], euros[last] * 0.002
        )
        out.today[symbol] = [(t, e / rate[last]) for t, e in zip(times, path, strict=True)]
        held = 0
        for back, n in sorted(sample.buys, reverse=True):
            index = last - back
            first_buy = min(first_buy, index)
            out.trades.append(
                rules.Trade(line.key, _day(index), n, -n * dollars[index], rate[index])
            )
        for i in range(_DAYS):
            held += sum(n for back, n in sample.buys if last - back == i)
            worth[i] += held * euros[i]
    out.trades.sort(key=lambda t: t.day)
    # the broker's daily stock value: from the day before the first buy up to yesterday
    out.stock_days = [(_day(i), worth[i]) for i in range(first_buy - 1, last)]
    market = _walk(131, 0.012, 0.014, 100)
    out.market = [(_day(i), market[i]) for i in range(_DAYS)]
    path = _bridge(134, _INTRADAY_POINTS, market[last - 1], market[last], market[last] * 0.002)
    out.today[YARDSTICK] = list(zip(times, path, strict=True))
    return out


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
# the policy rate: the month it changed (0 is January 2024) and the new rate
_US_RATE = ((0, 5.4), (9, 4.9), (11, 4.6), (12, 4.4), (21, 4.1), (23, 3.9), (29, 3.6))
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
            add(back, time, "wallet_check", "bitcoin_node", 0.31, "No new coins", requests=1)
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
