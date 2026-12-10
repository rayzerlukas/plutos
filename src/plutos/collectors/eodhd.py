"""EODHD: prices, the latest quotes and exchange rates (`checks/eodhd_check.txt`).

What a run does:

1. **Match.** Each open line without a price listing is looked up by its ISIN. The line
   is priced from the listing on the exchange it is held on, in its own currency; if
   EODHD has none, from the listing the override list names. Otherwise the line has no
   price and the run ends as a warning. There is no automatic fallback and no currency
   conversion. The same lookup finds the main (US) listing and the name.
2. **History.** Once a day, and for every symbol that has none yet: daily closes.
3. **Quotes.** The latest price of every symbol (15 to 20 minutes behind). Every quote
   is also kept as a point of its day (`price_moments`, for a week), so the range "1D"
   shows how the day went.

At the weekend the exchanges are closed. The first run of a Saturday or Sunday is a whole
one all the same (a close the source corrected, a line bought on Friday); the later ones
are short (`refresh_every_day`): they fetch only what trades on every day of the week,
which is told by the exchange a symbol is listed on (EODHD's exchange of
cryptocurrencies, so Bitcoin on the board). A symbol that has no stored price yet, such
as a listing just put on the watchlist, makes the run a whole one again (`unpriced`).

The same run fetches what the Market page shows (`refresh_market`): the board (indices,
the World fund, EUR / USD, gold, silver, Bitcoin, and Brent from the commodities feed)
and the eleven sector funds, whose quotes come in one call. They are more symbols in
`prices` and `quotes`. Gold and silver have daily values only; Brent runs some trading
days behind.

What is on the watchlist (`plutos.watchlist`) is priced by the same run: the listing the
owner picked, its history and its quote, like a held line.

News (`collect_news`) is a run of its own, a few times a day: the newest items for the
main listing of everything held or watched, stored as delivered. The vendor's own ticker tags are
kept but never shown; which positions an item is about is decided by the news job
(`plutos.claude.news`).

The key travels in the request's address because EODHD takes it nowhere else. It is never
logged and never put into an error text.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos.collectors.overrides import Overrides
from plutos.db.models import (
    BitcoinMove,
    ExchangeRate,
    Instrument,
    Listing,
    NewsItem,
    Position,
    Price,
    PriceMoment,
    Quote,
    Watched,
)
from plutos.errors import JobError
from plutos.runs import RunHandle

BASE_URL = "https://eodhd.com/api"
SOURCE = "eodhd"
BASE_CURRENCY = "EUR"

EXCHANGES = {
    "IBIS": "XETRA", "IBIS2": "XETRA", "FWB": "F", "SBF": "PA", "AEB": "AS",
    "LSE": "LSE", "LSEETF": "LSE", "EBS": "SW", "BVME": "MI", "BM": "MC", "SFB": "ST",
    "ENEXT.BE": "BR", "VSE": "VI",
    "NASDAQ": "US", "NYSE": "US", "ARCA": "US", "AMEX": "US", "BATS": "US",
}  # fmt: skip
"""IBKR's exchange codes and the EODHD exchange that carries them."""
MAIN_EXCHANGE = "US"
MAIN_TYPES = ("Common Stock", "ETF")

YARDSTICK = "SPY.US"
"""The market yardstick: a fund on the S&P 500. Its adjusted close reinvests the
dividends; `plutos.portfolio` turns it into euros."""
YARDSTICK_CURRENCY = "USD"

BOARD: dict[str, str] = {
    "sp500": "GSPC.INDX",
    "nasdaq100": "NDX.INDX",
    "world": "URTH.US",  # a fund: EODHD carries no world index
    "europe": "STOXX.INDX",
    "eurusd": "EURUSD.FOREX",
    "gold": "XAUUSD.FOREX",
    "silver": "XAGUSD.FOREX",
    "bitcoin": "BTC-USD.CC",
}
"""The tiles of the Market board that are ordinary symbols, by tile id."""
EVERY_DAY = "CC"
"""EODHD's code of the exchange that trades on every day of the week: cryptocurrencies."""


def trades_every_day(symbol: str) -> bool:
    return symbol.rsplit(".", 1)[-1] == EVERY_DAY


BRENT_CODE = "BRENT"
BRENT = "BRENT.COMMODITY"
"""Brent has no symbol: it comes from the commodities feed (`BRENT_CODE`) and is stored
under this name."""
SECTORS: dict[str, str] = {
    "technology": "XLK.US",
    "financials": "XLF.US",
    "consumer": "XLY.US",
    "health_care": "XLV.US",
    "communication": "XLC.US",
    "industrials": "XLI.US",
    "everyday_goods": "XLP.US",
    "energy": "XLE.US",
    "utilities": "XLU.US",
    "materials": "XLB.US",
    "real_estate": "XLRE.US",
}
"""The eleven sector funds of the US market, by sector id."""

QUOTES_PER_REQUEST = 15
SYMBOL = re.compile(r"^[A-Za-z0-9_-]{1,24}\.[A-Za-z0-9]{1,12}$")


class EodhdError(JobError):
    """EODHD could not be asked or refused; the text is shown on the System page."""


def forex_symbol(currency: str) -> str:
    """The pair that says how many units of `currency` one euro buys."""
    return f"{BASE_CURRENCY}{currency}.FOREX"


# --- the client ---


@dataclass(frozen=True)
class Close:
    day: dt.date
    close: Decimal
    adjusted_close: Decimal


@dataclass(frozen=True)
class Tick:
    price: Decimal
    at: dt.datetime


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None  # EODHD writes "NA" where it has no value
    return number if number.is_finite() else None


LOOKUP_LIMIT = 12
"""Listings asked for per lookup by ticker or name."""


class Client:
    def __init__(
        self, http: httpx.AsyncClient, key: str, run: RunHandle, base: str | None = None
    ) -> None:
        self._http = http
        self._key = key
        self._run = run
        self._base = (base or BASE_URL).rstrip("/")
        """`base` is only set in tests (a stand-in for EODHD)."""

    async def _get(self, path: str, **params: str) -> Any:
        """The JSON answer, or None if EODHD does not know what was asked for (404)."""
        self._run.count(requests=1)
        try:
            response = await self._http.get(
                f"{self._base}/{path}", params={**params, "api_token": self._key, "fmt": "json"}
            )
        except httpx.HTTPError as e:
            # the exception text can hold the address, and the address holds the key
            raise EodhdError(f"EODHD could not be reached ({type(e).__name__}).") from None
        if response.status_code == 404:
            return None
        if response.status_code in (401, 403):
            raise EodhdError(f"EODHD refused the key (HTTP status {response.status_code}).")
        if response.status_code == 429:
            raise EodhdError("EODHD's request limit is reached (HTTP status 429).")
        if response.status_code != 200:
            raise EodhdError(f"EODHD answered with HTTP status {response.status_code}.")
        try:
            return response.json()
        except ValueError:
            raise EodhdError("EODHD's answer was not readable.") from None

    async def news(self, symbol: str, limit: int) -> list["Article"]:
        """The newest news items EODHD files under a symbol."""
        return articles(await self._get("news", s=symbol, limit=str(limit), offset="0"))

    async def search(self, isin: str) -> list[dict[str, Any]]:
        """The listings EODHD knows for an ISIN."""
        found = await self._get(f"search/{isin}", limit="50")
        return [f for f in found if isinstance(f, dict)] if isinstance(found, list) else []

    async def lookup(self, words: str) -> list[dict[str, Any]]:
        """The listings EODHD finds for a ticker or a name, its best matches first."""
        found = await self._get(f"search/{quote(words, safe='')}", limit=str(LOOKUP_LIMIT))
        return [f for f in found if isinstance(f, dict)] if isinstance(found, list) else []

    async def history(self, symbol: str, since: dt.date | None) -> list[Close] | None:
        """Daily closes, oldest first; None if EODHD does not carry the symbol."""
        params = {"from": since.isoformat()} if since else {}
        rows = await self._get(f"eod/{symbol}", **params)
        if rows is None:
            return None
        out: list[Close] = []
        for row in rows if isinstance(rows, list) else []:
            close = _decimal(row.get("close"))
            try:
                day = dt.date.fromisoformat(str(row.get("date")))
            except ValueError:
                continue
            if close is None or close <= 0:
                continue
            adjusted = _decimal(row.get("adjusted_close"))
            out.append(Close(day, close, adjusted if adjusted and adjusted > 0 else close))
        return out

    async def commodity(self, code: str) -> list[Close] | None:
        """Daily values of the commodities feed, oldest first; None if it has no `code`."""
        answer = await self._get(f"commodities/historical/{code}", interval="daily")
        if answer is None:
            return None
        rows = answer.get("data") if isinstance(answer, dict) else None
        out: list[Close] = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            value = _decimal(row.get("value"))
            try:
                day = dt.date.fromisoformat(str(row.get("date")))
            except ValueError:
                continue
            if value is not None and value > 0:
                out.append(Close(day, value, value))
        return sorted(out, key=lambda c: c.day)

    async def quotes(self, symbols: list[str]) -> dict[str, Tick]:
        """The latest quote of each symbol that has one."""
        out: dict[str, Tick] = {}
        for start in range(0, len(symbols), QUOTES_PER_REQUEST):
            first, *rest = symbols[start : start + QUOTES_PER_REQUEST]
            params = {"s": ",".join(rest)} if rest else {}
            answer = await self._get(f"real-time/{first}", **params)
            rows = answer if isinstance(answer, list) else [answer]
            for row in rows:
                if not isinstance(row, dict):
                    continue
                price, stamp = _decimal(row.get("close")), row.get("timestamp")
                if price is None or price <= 0 or not isinstance(stamp, int | float):
                    continue  # no quote: close is "NA" and there is no time stamp
                at = dt.datetime.fromtimestamp(stamp, dt.UTC)
                out[str(row.get("code"))] = Tick(price, at)
        return out


# --- matching a line to a listing ---


def _symbol(found: dict[str, Any]) -> str:
    return f"{found.get('Code')}.{found.get('Exchange')}"


def held_listing(
    found: list[dict[str, Any]], isin: str, exchange: str, currency: str, overrides: Overrides
) -> tuple[str, str] | None:
    """The listing that prices a line and how it was found (`isin` or `override`)."""
    want = EXCHANGES.get(exchange)
    for listing in found:
        if want and listing.get("Exchange") == want and listing.get("Currency") == currency:
            return _symbol(listing), "isin"
    named = overrides.get((isin, exchange))
    for listing in found:
        # an override may only name a listing of the same paper in the same currency
        if named and _symbol(listing) == named and listing.get("Currency") == currency:
            return named, "override"
    return None


def main_listing(found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The US listing of a company or fund, if it has one."""
    for listing in found:
        if listing.get("Exchange") == MAIN_EXCHANGE and listing.get("Type") in MAIN_TYPES:
            return listing
    return None


@dataclass
class Outcome:
    priced: int = 0
    no_price: list[str] | None = None
    """Open lines without a price listing, as "45C on IBIS"."""
    no_data: list[str] | None = None
    """Symbols EODHD answered nothing for."""


async def match(session: AsyncSession, client: Client, overrides: Overrides) -> list[str]:
    """Find the price listing of every open line that has none. Returns the lines that
    still have none, as "symbol on exchange"."""
    rows = (
        await session.execute(
            select(Listing, Instrument)
            .join(Position, Position.listing_id == Listing.id)
            .join(Instrument, Instrument.isin == Listing.isin)
            .where(Listing.price_symbol.is_(None))
            .order_by(Listing.id)
        )
    ).all()
    searched: dict[str, list[dict[str, Any]]] = {}
    missing: list[str] = []
    for listing, instrument in rows:
        if listing.isin not in searched:
            searched[listing.isin] = await client.search(listing.isin)
        found = searched[listing.isin]
        priced_from = held_listing(
            found, listing.isin, listing.exchange, listing.currency, overrides
        )
        if priced_from is None:
            missing.append(f"{listing.symbol} on {listing.exchange}")
        elif SYMBOL.match(priced_from[0]):
            listing.price_symbol, listing.price_from = priced_from
        main = main_listing(found)
        if main is not None and SYMBOL.match(_symbol(main)) and instrument.main_symbol is None:
            instrument.main_symbol = _symbol(main)
            instrument.main_currency = str(main.get("Currency") or "") or None
        named = main or next((f for f in found if _symbol(f) == listing.price_symbol), None)
        if named is not None and named.get("Name"):
            instrument.name = str(named["Name"])[:128]
    await session.commit()
    return missing


async def symbols_to_price(session: AsyncSession) -> tuple[list[str], set[str]]:
    """Every symbol plutos needs a price for, and the currencies it needs a rate for."""
    rows = (
        await session.execute(
            select(Listing.price_symbol, Listing.currency, Instrument.main_symbol,
                   Instrument.main_currency)
            .join(Position, Position.listing_id == Listing.id)
            .join(Instrument, Instrument.isin == Listing.isin)
        )
    ).all()  # fmt: skip
    symbols: set[str] = {YARDSTICK}
    currencies: set[str] = {YARDSTICK_CURRENCY}
    for price_symbol, currency, main_symbol, main_currency in rows:
        currencies.add(currency)
        if price_symbol:
            symbols.add(price_symbol)
        if main_symbol:
            symbols.add(main_symbol)
            currencies.add(main_currency or currency)
    watched = (
        await session.execute(
            select(Watched.symbol, Watched.currency, Instrument.main_symbol,
                   Instrument.main_currency)
            .join(Instrument, Instrument.isin == Watched.isin)
        )
    ).all()  # fmt: skip
    for symbol, currency, main_symbol, main_currency in watched:
        symbols.add(symbol)
        currencies.add(currency)
        if main_symbol:
            symbols.add(main_symbol)
            currencies.add(main_currency or currency)
    currencies.discard(BASE_CURRENCY)
    return sorted(symbols), currencies


async def _store_closes(session: AsyncSession, symbol: str, closes: list[Close]) -> None:
    for start in range(0, len(closes), 2000):
        stmt = insert(Price).values(
            [
                {
                    "symbol": symbol,
                    "day": c.day,
                    "close": c.close,
                    "adjusted_close": c.adjusted_close,
                }
                for c in closes[start : start + 2000]
            ]
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Price.symbol, Price.day],
                set_={"close": stmt.excluded.close, "adjusted_close": stmt.excluded.adjusted_close},
            )
        )


async def _store_rates(session: AsyncSession, currency: str, closes: list[Close]) -> None:
    """A pair's closes as euros per unit. IBKR's rate of a day, where there is one, stays."""
    for start in range(0, len(closes), 2000):
        stmt = insert(ExchangeRate).values(
            [
                {"currency": currency, "day": c.day, "eur_per_unit": 1 / c.close, "source": SOURCE}
                for c in closes[start : start + 2000]
            ]
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[ExchangeRate.currency, ExchangeRate.day],
                set_={"eur_per_unit": stmt.excluded.eur_per_unit},
                where=ExchangeRate.source == SOURCE,
            )
        )


REFETCH_DAYS = 7
"""History is asked for again from this many days before the last stored close, so a
close the source corrected afterwards is corrected here too."""


async def refresh(
    sessions: async_sessionmaker[AsyncSession],
    client: Client,
    overrides: Overrides,
    *,
    with_history: bool,
) -> Outcome:
    """One run: match, history where it is due, quotes."""
    async with sessions() as session:
        no_price = await match(session, client, overrides)
        symbols, currencies = await symbols_to_price(session)
        pairs = {forex_symbol(c): c for c in sorted(currencies)}
        stored: dict[str, dt.date] = {
            symbol: day
            for symbol, day in await session.execute(
                select(Price.symbol, func.max(Price.day)).group_by(Price.symbol)
            )
        }
        rated: dict[str, dt.date] = {
            currency: day
            for currency, day in await session.execute(
                select(ExchangeRate.currency, func.max(ExchangeRate.day))
                .where(ExchangeRate.source == SOURCE)
                .group_by(ExchangeRate.currency)
            )
        }
        no_data: list[str] = []
        for symbol in [*symbols, *pairs]:
            last = rated.get(pairs[symbol]) if symbol in pairs else stored.get(symbol)
            if last is not None and not with_history:
                continue
            since = last - dt.timedelta(days=REFETCH_DAYS) if last else None
            closes = await client.history(symbol, since)
            if closes is None:
                no_data.append(symbol)
            elif symbol in pairs:
                await _store_rates(session, pairs[symbol], closes)
            else:
                await _store_closes(session, symbol, closes)
        await session.commit()

        ticks = await client.quotes([*symbols, *pairs])
        await _store_quotes(session, ticks)
        await session.commit()
    priced = sum(1 for s in symbols if s in ticks)
    return Outcome(priced, no_price, no_data)


MOMENT_DAYS = 7
"""How long the prices during a day are kept."""


async def _store_quotes(session: AsyncSession, ticks: dict[str, Tick]) -> None:
    """The latest quote of each symbol, and the same quote as a point of its day. The
    source's own time is the point's time, so a quote that has not changed since the
    last fetch is not a new point."""
    for symbol, tick in ticks.items():
        stmt = insert(Quote).values(symbol=symbol, price=tick.price, at=tick.at)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Quote.symbol], set_={"price": tick.price, "at": tick.at}
            )
        )
        await session.execute(
            insert(PriceMoment)
            .values(symbol=symbol, at=tick.at, price=tick.price)
            .on_conflict_do_nothing()
        )
    if ticks:
        newest = max(tick.at for tick in ticks.values())
        await session.execute(
            delete(PriceMoment).where(PriceMoment.at < newest - dt.timedelta(days=MOMENT_DAYS))
        )


# --- the Market page: board and sectors ---


@dataclass
class MarketOutcome:
    tiles: int = 0
    """Board tiles that have a value."""
    sectors: int = 0
    nothing: list[str] = field(default_factory=list)
    """Symbols EODHD delivered nothing for: their tiles say "Not available"."""


async def refresh_market(
    sessions: async_sessionmaker[AsyncSession], client: Client, *, with_history: bool
) -> MarketOutcome:
    """Daily values where they are due, then the quotes: the board in one call and the
    eleven sector funds in one call."""
    board, sectors = list(BOARD.values()), list(SECTORS.values())
    wanted = [*board, BRENT, *sectors]
    nothing: list[str] = []
    async with sessions() as session:
        stored: dict[str, dt.date] = {
            symbol: day
            for symbol, day in await session.execute(
                select(Price.symbol, func.max(Price.day))
                .where(Price.symbol.in_(wanted))
                .group_by(Price.symbol)
            )
        }
        for symbol in wanted:
            last = stored.get(symbol)
            if last is not None and not with_history:
                continue
            since = last - dt.timedelta(days=REFETCH_DAYS) if last else None
            if symbol == BRENT:
                closes = await client.commodity(BRENT_CODE)
                if closes and since:  # the feed always answers its whole history
                    closes = [c for c in closes if c.day >= since]
            else:
                closes = await client.history(symbol, since)
            if closes:
                await _store_closes(session, symbol, closes)
                stored[symbol] = closes[-1].day
            elif closes is None or last is None:
                nothing.append(symbol)
        await session.commit()

        ticks = await client.quotes(board)
        ticks |= await client.quotes(sectors)
        await _store_quotes(session, ticks)
        await session.commit()
    have = set(stored) | set(ticks)
    return MarketOutcome(
        tiles=sum(1 for s in [*board, BRENT] if s in have),
        sectors=sum(1 for s in sectors if s in have),
        nothing=nothing,
    )


async def unpriced(session: AsyncSession) -> bool:
    """True if a symbol of a held line or of the watchlist has no stored close yet."""
    symbols, _ = await symbols_to_price(session)
    have = await session.scalars(select(Price.symbol).where(Price.symbol.in_(symbols)).distinct())
    return bool(set(symbols) - set(have.all()))


async def refresh_every_day(
    sessions: async_sessionmaker[AsyncSession], client: Client, *, with_history: bool
) -> tuple[int, int]:
    """The run of a Saturday or Sunday: daily values and the quote of the symbols that
    trade on every day of the week. Returns how many of them got a quote, and how many
    there are."""
    symbols = [symbol for symbol in BOARD.values() if trades_every_day(symbol)]
    async with sessions() as session:
        for symbol in symbols:
            last = await session.scalar(select(func.max(Price.day)).where(Price.symbol == symbol))
            if last is not None and not with_history:
                continue
            closes = await client.history(
                symbol, last - dt.timedelta(days=REFETCH_DAYS) if last else None
            )
            if closes:
                await _store_closes(session, symbol, closes)
        ticks = await client.quotes(symbols)
        await _store_quotes(session, ticks)
        await session.commit()
    return sum(1 for symbol in symbols if symbol in ticks), len(symbols)


def market_summary(outcome: MarketOutcome) -> str:
    """The Market part of the run's line on the System page."""
    text = (
        f"market: {outcome.tiles} of {len(BOARD) + 1} tiles, "
        f"{outcome.sectors} of {len(SECTORS)} sectors"
    )
    if outcome.nothing:
        text += " · nothing delivered for " + ", ".join(outcome.nothing)
    return text


def summary(outcome: Outcome) -> str:
    """The run's line on the System page."""
    parts = [f"{outcome.priced} symbol{'' if outcome.priced == 1 else 's'} priced"]
    if outcome.no_price:
        parts.append("no price for " + ", ".join(outcome.no_price))
    if outcome.no_data:
        parts.append("nothing delivered for " + ", ".join(outcome.no_data))
    return " · ".join(parts)


# --- news ---

NEWS_PER_SYMBOL = 20
"""Items asked for per symbol and run; a run is due a few times a day."""


@dataclass(frozen=True)
class Article:
    link: str
    published_at: dt.datetime
    title: str
    content: str
    symbols: tuple[str, ...]


def articles(body: Any) -> list[Article]:
    """The items of a news answer. One without an address, a title or a readable time
    is left out."""
    out: list[Article] = []
    for row in body if isinstance(body, list) else []:
        if not isinstance(row, dict):
            continue
        link, title = row.get("link"), row.get("title")
        try:
            published = dt.datetime.fromisoformat(str(row.get("date")))
        except ValueError:
            continue
        if not isinstance(link, str) or not link or not isinstance(title, str) or not title:
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=dt.UTC)
        symbols = row.get("symbols")
        out.append(
            Article(
                link=link,
                published_at=published,
                title=title.strip(),
                content=str(row.get("content") or "").strip(),
                symbols=tuple(str(s) for s in symbols) if isinstance(symbols, list) else (),
            )
        )
    return out


@dataclass
class NewsOutcome:
    asked: int = 0
    new: int = 0
    nothing: list[str] = field(default_factory=list)
    """Symbols EODHD has no news for."""


async def collect_news(sessions: async_sessionmaker[AsyncSession], client: Client) -> NewsOutcome:
    """Fetch the newest items for the main listing of everything held or watched and
    store the ones that are new. Something watched that has no main listing is asked
    for under the listing the owner picked. Bitcoin is asked for while the wallet
    holds coins."""
    outcome = NewsOutcome()
    async with sessions() as session:
        rows = await session.scalars(
            select(Instrument.main_symbol)
            .join(Listing, Listing.isin == Instrument.isin)
            .join(Position, Position.listing_id == Listing.id)
        )
        wanted = {symbol for symbol in rows.all() if symbol}
        sats = await session.scalar(select(func.sum(BitcoinMove.sats)).where(BitcoinMove.in_wallet))
        if sats and sats > 0:
            wanted.add(BOARD["bitcoin"])
        watched = await session.execute(
            select(Instrument.main_symbol, Watched.symbol).join(
                Instrument, Instrument.isin == Watched.isin
            )
        )
        wanted |= {main or picked for main, picked in watched}
        symbols = sorted(wanted)
    for symbol in symbols:
        found = await client.news(symbol, NEWS_PER_SYMBOL)
        outcome.asked += 1
        if not found:
            outcome.nothing.append(symbol)
            continue
        async with sessions() as session:
            stmt = (
                insert(NewsItem)
                .values(
                    [
                        {
                            "link": a.link,
                            "published_at": a.published_at,
                            "title": a.title,
                            "content": a.content,
                            "symbols": list(a.symbols),
                            "fetched_for": symbol,
                        }
                        for a in {a.link: a for a in found}.values()
                    ]
                )
                .on_conflict_do_nothing(index_elements=[NewsItem.link])
                .returning(NewsItem.id)
            )
            outcome.new += len((await session.execute(stmt)).all())
            await session.commit()
    return outcome


def news_summary(outcome: NewsOutcome) -> str:
    """The run's line for the System page: "9 symbols asked, 14 new items"."""
    text = (
        f"{outcome.asked} symbol{'' if outcome.asked == 1 else 's'} asked, "
        f"{outcome.new} new item{'' if outcome.new == 1 else 's'}"
    )
    if outcome.nothing:
        text += " · no news for: " + ", ".join(outcome.nothing)
    return text
