"""What the Market page shows: the board, the sectors, rates and inflation, the economy.

A `Market` is what the collectors stored for the page, as plain values: daily values and
the latest quotes of the board's symbols and the sector funds (EODHD), and the series of
the statistics offices. `build` turns it into the answer of the API. Real mode loads it
from the database (`load`), demo mode builds one from the mockup's invented values
(`plutos.demo`). Both go through the same function.

Every value carries the moment it is from. A symbol or series nothing was stored for has
no value: the page says "Not available" there.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos import rules
from plutos.collectors import eodhd, stats
from plutos.db import models
from plutos.networth import Range
from plutos.portfolio import SPANS, SPARK_POINTS, Moments, courses, midnight, sample_indexes
from plutos.rules import Series

MONTHS_SHOWN = 36
LIVE_WITHIN = dt.timedelta(hours=1)
"""A quote younger than this counts as still moving (the green dot)."""
SLACK_DAYS = 30
"""How much more than a range is loaded: a tile that runs behind, holidays."""


# --- what the page is made of ---


@dataclass(frozen=True)
class Tile:
    id: str
    name: str
    what: str
    symbol: str
    prefix: str = ""
    decimals: int = 0
    """Digits behind the point for values below a thousand."""


TILES: tuple[Tile, ...] = (
    Tile("sp500", "S&P 500", "The 500 largest US companies", eodhd.BOARD["sp500"]),
    Tile(
        "nasdaq100",
        "Nasdaq 100",
        "The 100 largest on the technology exchange",
        eodhd.BOARD["nasdaq100"],
    ),
    Tile(
        "world",
        "World",
        "A fund of about 1,400 companies in 23 countries",
        eodhd.BOARD["world"],
        "$",
        2,
    ),
    Tile("europe", "Europe", "The 600 largest European companies", eodhd.BOARD["europe"]),
    Tile("eurusd", "EUR / USD", "Dollars for one euro", eodhd.BOARD["eurusd"], "", 3),
    Tile("gold", "Gold", "Dollars per ounce", eodhd.BOARD["gold"], "$"),
    Tile("silver", "Silver", "Dollars per ounce", eodhd.BOARD["silver"], "$", 2),
    Tile("brent", "Oil (Brent)", "Dollars per barrel", eodhd.BRENT, "$", 2),
    Tile("bitcoin", "Bitcoin", "Dollars per coin", eodhd.BOARD["bitcoin"], "$"),
)

SECTOR_NAMES: dict[str, str] = {
    "technology": "Technology",
    "financials": "Financials",
    "consumer": "Consumer goods and services",
    "health_care": "Health care",
    "communication": "Communication",
    "industrials": "Industrials",
    "everyday_goods": "Everyday goods",
    "energy": "Energy",
    "utilities": "Utilities",
    "materials": "Materials",
    "real_estate": "Real estate",
}
"""The sectors in the order they are shown, by the ids of `eodhd.SECTORS`."""

SYMBOLS: tuple[str, ...] = (*(t.symbol for t in TILES), *eodhd.SECTORS.values())


@dataclass
class Market:
    now: dt.datetime
    tz: ZoneInfo
    closes: dict[str, Series] = field(default_factory=dict)
    """Daily values by symbol, oldest first."""
    quotes: dict[str, tuple[dt.datetime, float]] = field(default_factory=dict)
    today: dict[str, Moments] = field(default_factory=dict)
    """The course of the latest day by symbol, where prices were stored during it
    (`rules.course_of_day`): the close before, then the day's prices."""
    statistics: dict[str, Series] = field(default_factory=dict)
    """The statistics series (`plutos.collectors.stats`), oldest first."""


# --- the answer ---


class TileOut(BaseModel):
    id: str
    name: str
    what: str
    prefix: str
    decimals: int
    value: float | None
    """None: the source delivered nothing, the tile says "Not available"."""
    change_pct: float | None
    spark: list[float]
    as_of: dt.datetime | None
    """The moment the value is from."""
    daily: bool
    """The value is a day's value: `as_of` is a day, not a time."""
    live: bool
    """The value is a quote from the last hour."""


class SectorOut(BaseModel):
    id: str
    name: str
    change_pct: float | None


class Latest(BaseModel):
    value: float
    day: dt.date
    """The day the value is for; the first of the month for a monthly series."""


class MonthOut(BaseModel):
    month: dt.date
    rate: float | None
    """The policy rate at the end of the month; where the central bank sets a range,
    its upper end."""
    rate_low: float | None
    """The lower end of the range, where the central bank sets one."""
    inflation: float | None


class RegionOut(BaseModel):
    id: str
    name: str
    bank: str
    months: list[MonthOut]
    """The last 36 months, oldest first."""
    rate: Latest | None
    rate_low: Latest | None
    """Set where the policy rate is a range: `rate_low` to `rate`."""
    inflation: Latest | None


class EconomyRow(BaseModel):
    id: str
    label: str
    what: str
    unit: Literal["percent", "index"]
    latest: Latest | None
    change_on_year: float | None
    """The latest value minus the same month a year before, in points."""
    spark: list[float]
    """The last three years."""


class EconomyBlock(BaseModel):
    name: str
    rows: list[EconomyRow]


class MarketOut(BaseModel):
    as_of: dt.datetime
    """The server's clock; in demo mode the fixed moment of the sample data."""
    range: Range
    board: list[TileOut]
    sectors: list[SectorOut]
    sectors_as_of: dt.datetime | None
    sectors_daily: bool
    rates: list[RegionOut]
    economy: list[EconomyBlock]


# --- board and sectors ---


@dataclass(frozen=True)
class _Reading:
    value: float
    change_pct: float | None
    spark: list[float]
    as_of: dt.datetime
    daily: bool


def _reading(market: Market, symbol: str, range_: Range) -> _Reading | None:
    """A symbol's latest value, its change over the range and the line between the two.

    The latest quote counts as the newest day where it is not older than the last daily
    value. "1D" is the last value against the one before it: the last trading day."""
    series = list(market.closes.get(symbol, ()))
    quote = market.quotes.get(symbol)
    quoted = False
    if quote is not None:
        day = quote[0].astimezone(market.tz).date()
        if not series or day >= series[-1][0]:
            series = [point for point in series if point[0] < day]
            series.append((day, quote[1]))
            quoted = True
    if not series:
        return None
    end, value = series[-1]
    if range_ == "1D":
        chosen = series[-2:]
        moments = market.today.get(symbol) if quoted else None
        spark = [price for _, price in moments] if moments else [v for _, v in chosen]
    else:
        span = SPANS[range_]
        chosen = series if span is None else rules.since(series, end - dt.timedelta(days=span))
        spark = [chosen[i][1] for i in sample_indexes(len(chosen), SPARK_POINTS)]
    start = chosen[0][1]
    change = (value / start - 1) * 100 if len(chosen) > 1 and start > 0 else None
    as_of = quote[0] if quote is not None and quoted else midnight(end, market.tz)
    return _Reading(value, change, spark, as_of, not quoted)


def _tile(market: Market, tile: Tile, range_: Range) -> TileOut:
    reading = _reading(market, tile.symbol, range_)
    shown = {"id": tile.id, "name": tile.name, "what": tile.what, "prefix": tile.prefix}
    if reading is None:
        return TileOut(
            **shown,
            decimals=tile.decimals,
            value=None,
            change_pct=None,
            spark=[],
            as_of=None,
            daily=False,
            live=False,
        )
    return TileOut(
        **shown,
        decimals=tile.decimals,
        value=reading.value,
        change_pct=reading.change_pct,
        spark=reading.spark,
        as_of=reading.as_of,
        daily=reading.daily,
        live=not reading.daily and market.now - reading.as_of < LIVE_WITHIN,
    )


# --- rates, inflation and the economy ---


@dataclass(frozen=True)
class _Region:
    id: str
    name: str
    bank: str
    rate: str
    """The series of the policy rate."""
    inflation: str | None
    """The series of inflation, where the office publishes it."""
    prices: str | None = None
    """The price index inflation is worked out from, where it publishes that."""
    rate_low: str | None = None
    """The series of the lower end, where the policy rate is a range."""


REGIONS: tuple[_Region, ...] = (
    _Region(
        "us",
        "United States",
        "Federal Reserve · 8 meetings a year",
        stats.US_RATE,
        None,
        stats.US_PRICES,
        stats.US_RATE_LOW,
    ),
    _Region(
        "euro",
        "Euro area",
        "European Central Bank · 8 meetings a year",
        stats.EURO_RATE,
        stats.EURO_INFLATION,
    ),
)


def _months(today: dt.date, count: int) -> list[dt.date]:
    """The first days of the last `count` months, ending with today's."""
    return [stats.months_back(today, back) for back in range(count - 1, -1, -1)]


def _month_end(month: dt.date) -> dt.date:
    return stats.months_back(month, -1) - dt.timedelta(days=1)


def _latest(series: Series) -> Latest | None:
    return Latest(value=series[-1][1], day=series[-1][0]) if series else None


def _region(market: Market, region: _Region, months: list[dt.date]) -> RegionOut:
    rate = market.statistics.get(region.rate, ())
    if region.inflation is not None:
        inflation: Series = market.statistics.get(region.inflation, ())
    else:
        inflation = rules.change_on_a_year(market.statistics.get(region.prices or "", ()))
    by_month = dict(inflation)
    low: Series = market.statistics.get(region.rate_low, ()) if region.rate_low else ()

    def at_the_end(series: Series, month: dt.date) -> float | None:
        """The value a month ended with; none for a month the series does not reach."""
        if not series or series[-1][0] < month:
            return None
        return rules.at_or_before(series, _month_end(month))

    return RegionOut(
        id=region.id,
        name=region.name,
        bank=region.bank,
        months=[
            MonthOut(
                month=month,
                rate=at_the_end(rate, month),
                rate_low=at_the_end(low, month),
                inflation=by_month.get(month),
            )
            for month in months
        ],
        rate=_latest(rate),
        rate_low=_latest(low),
        inflation=_latest(inflation),
    )


@dataclass(frozen=True)
class _Row:
    id: str
    label: str
    what: str
    series: str
    unit: Literal["percent", "index"]


ECONOMY: tuple[tuple[str, tuple[_Row, ...]], ...] = (
    (
        "United States",
        (
            _Row(
                "unemployment",
                "Unemployment",
                "people looking for work",
                stats.US_UNEMPLOYMENT,
                "percent",
            ),
            _Row("consumer_mood", "Consumer mood", "survey index", stats.US_CONSUMER_MOOD, "index"),
        ),
    ),
)
"""The economy rows by region."""


def _economy_row(market: Market, months: list[dt.date], row: _Row) -> EconomyRow:
    series = market.statistics.get(row.series, ())
    values = dict(series)
    latest = _latest(series)
    before = values.get(latest.day.replace(year=latest.day.year - 1)) if latest else None
    return EconomyRow(
        id=row.id,
        label=row.label,
        what=row.what,
        unit=row.unit,
        latest=latest,
        change_on_year=latest.value - before if latest and before is not None else None,
        spark=[values[month] for month in months if month in values],
    )


def build(market: Market, range_: Range) -> MarketOut:
    today = market.now.astimezone(market.tz).date()
    months = _months(today, MONTHS_SHOWN)
    sectors = {id_: _reading(market, symbol, range_) for id_, symbol in eodhd.SECTORS.items()}
    newest = max(
        (reading for reading in sectors.values() if reading is not None),
        key=lambda reading: reading.as_of,
        default=None,
    )
    return MarketOut(
        as_of=market.now,
        range=range_,
        board=[_tile(market, tile, range_) for tile in TILES],
        sectors=[
            SectorOut(
                id=id_,
                name=name,
                change_pct=reading.change_pct if (reading := sectors.get(id_)) else None,
            )
            for id_, name in SECTOR_NAMES.items()
        ],
        sectors_as_of=newest.as_of if newest else None,
        sectors_daily=newest.daily if newest else False,
        rates=[_region(market, region, months) for region in REGIONS],
        economy=[
            EconomyBlock(name=name, rows=[_economy_row(market, months, row) for row in rows])
            for name, rows in ECONOMY
        ],
    )


# --- from the database ---


async def load(session: AsyncSession, now: dt.datetime, tz: ZoneInfo, range_: Range) -> Market:
    """What the page needs for one range, as the collectors stored it."""
    market = Market(now=now, tz=tz)
    today = now.astimezone(tz).date()
    span = SPANS[range_]
    query = (
        select(models.Price.symbol, models.Price.day, models.Price.close)
        .where(models.Price.symbol.in_(SYMBOLS))
        .order_by(models.Price.symbol, models.Price.day)
    )
    if span is not None:
        query = query.where(models.Price.day >= today - dt.timedelta(days=span + SLACK_DAYS))
    closes: dict[str, list[tuple[dt.date, float]]] = defaultdict(list)
    for symbol, day, close in await session.execute(query):
        closes[symbol].append((day, float(close)))
    market.closes = dict(closes)
    quotes = await session.scalars(select(models.Quote).where(models.Quote.symbol.in_(SYMBOLS)))
    market.quotes = {quote.symbol: (quote.at, float(quote.price)) for quote in quotes.all()}
    market.today = await courses(session, SYMBOLS, market.closes, tz)

    # three years shown, and the year before them for the change on a year ago
    since = stats.months_back(today, MONTHS_SHOWN + 13)
    series: dict[str, list[tuple[dt.date, float]]] = defaultdict(list)
    rows = await session.execute(
        select(models.Statistic.series, models.Statistic.day, models.Statistic.value)
        .where(models.Statistic.day >= since)
        .order_by(models.Statistic.series, models.Statistic.day)
    )
    for name, day, value in rows:
        series[name].append((day, float(value)))
    market.statistics = dict(series)
    return market
