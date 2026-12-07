"""The watchlist: what the owner follows without holding it.

Something watched is one listing of an instrument, picked by the owner. It gets prices
like a held line (`plutos.collectors.eodhd`), a page of its own and news, a company also
its key figures (`plutos.figures`, from what the filings check stored). It never counts
into net worth: it is not in `Portfolio.lines`, only in `Portfolio.watched`.

Adding takes two steps, and both ask EODHD from the web process, because the answer
goes straight back to the page. Each is recorded as a run ("Ticker lookup"):

1. `lookup`: the owner types a ticker or a name; EODHD's search names the listings.
   Each comes back with whether it can be watched, by kind and exchange, never by name.
2. `add`: the owner picks one. The listing is looked up again by its ISIN, so that
   nothing the browser sent is stored unchecked, and the same answer names the main
   (US) listing, as it does for a held line.

`rows` and `page` build what the pages show from a `Portfolio`, so real mode and demo
mode go through the same code.
"""

import datetime as dt
import re
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos import portfolio as portfolio_rules
from plutos.collectors import eodhd
from plutos.db.models import Instrument, Kind, Listing, Position, Watched
from plutos.networth import Range
from plutos.portfolio import MAX_POINTS, SPARK_POINTS, Portfolio, PricePoint, Watch

EXCHANGES: dict[str, str] = {
    "US": "United States", "XETRA": "Xetra", "F": "Frankfurt", "PA": "Euronext Paris",
    "AS": "Euronext Amsterdam", "BR": "Euronext Brussels", "LSE": "London",
    "SW": "SIX Swiss", "MI": "Borsa Italiana", "MC": "Madrid", "ST": "Stockholm",
    "VI": "Vienna",
}  # fmt: skip
"""The EODHD exchanges something can be watched on: the ones plutos already prices
held lines from, with the name shown."""
KINDS: dict[str, Kind] = {"Common Stock": Kind.COMPANY, "ETF": Kind.FUND}
"""EODHD's types that are a company or a fund."""

WORDS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .&'-]{0,39}$")
"""What may be typed into the lookup: a ticker, a name or an ISIN."""
ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")

ON_THE_LIST = "On the watchlist"
HELD = "In your positions"
NO_EXCHANGE = "Exchange not covered"
NO_KIND = "Not a share or a fund"
NO_ISIN = "No ISIN at EODHD"
NOT_FOUND = "EODHD does not list this any more."
NOT_WATCHED = "This is not on the watchlist."


class Refused(Exception):
    """A listing that cannot be watched; the text says why."""


# --- looking up and adding ---


class Candidate(BaseModel):
    symbol: str
    """The EODHD listing, `SAP.XETRA`."""
    ticker: str
    name: str
    exchange: str
    """The exchange's name as shown; EODHD's code where plutos has no name for it."""
    currency: str
    isin: str | None
    why_not: str | None
    """None means it can be added; otherwise the reason it cannot."""


class LookupOut(BaseModel):
    words: str
    listings: list[Candidate]


def _why_not(found: dict[str, Any], held: set[str], watched: set[str]) -> str | None:
    isin = found.get("ISIN")
    if isin in watched:
        return ON_THE_LIST
    if isin in held:
        return HELD
    if found.get("Type") not in KINDS:
        return NO_KIND
    if found.get("Exchange") not in EXCHANGES:
        return NO_EXCHANGE
    if not isinstance(isin, str) or not ISIN.match(isin):
        return NO_ISIN
    return None


def candidates(found: list[dict[str, Any]], held: set[str], watched: set[str]) -> list[Candidate]:
    """EODHD's listings in its own order, each with whether it can be watched."""
    out: list[Candidate] = []
    for listing in found:
        symbol = f"{listing.get('Code')}.{listing.get('Exchange')}"
        if not eodhd.SYMBOL.match(symbol) or any(c.symbol == symbol for c in out):
            continue
        isin = listing.get("ISIN")
        exchange = str(listing.get("Exchange"))
        out.append(
            Candidate(
                symbol=symbol,
                ticker=str(listing.get("Code")),
                name=str(listing.get("Name") or listing.get("Code"))[:128],
                exchange=EXCHANGES.get(exchange, exchange),
                currency=str(listing.get("Currency") or ""),
                isin=isin if isinstance(isin, str) and ISIN.match(isin) else None,
                why_not=_why_not(listing, held, watched),
            )
        )
    return out


async def _known(session: AsyncSession) -> tuple[set[str], set[str]]:
    """The ISINs that are held and the ones that are watched."""
    held = await session.scalars(
        select(Listing.isin).join(Position, Position.listing_id == Listing.id)
    )
    watched = await session.scalars(select(Watched.isin))
    return set(held.all()), set(watched.all())


async def lookup(session: AsyncSession, client: eodhd.Client, words: str) -> LookupOut:
    found = await client.lookup(words)
    held, watched = await _known(session)
    return LookupOut(words=words, listings=candidates(found, held, watched))


async def add(session: AsyncSession, client: eodhd.Client, isin: str, symbol: str) -> str:
    """Put one listing on the watchlist; returns its name. Raises `Refused` with the
    reason where it cannot be watched."""
    found = [f for f in await client.search(isin) if f.get("ISIN") == isin]
    picked = next((f for f in found if f"{f.get('Code')}.{f.get('Exchange')}" == symbol), None)
    if picked is None:
        raise Refused(NOT_FOUND)
    held, watched = await _known(session)
    reason = _why_not(picked, held, watched)
    if reason is not None:
        raise Refused(reason)
    main = eodhd.main_listing(found)
    main_symbol = f"{main.get('Code')}.{main.get('Exchange')}" if main else None
    if main_symbol is not None and not eodhd.SYMBOL.match(main_symbol):
        main, main_symbol = None, None
    name = str((main or picked).get("Name") or picked.get("Code"))[:128]
    paper = await session.get(Instrument, isin)
    if paper is None:
        paper = Instrument(isin=isin, name=name, kind=KINDS[str(picked.get("Type"))])
        session.add(paper)
    if paper.main_symbol is None and main is not None:
        paper.main_symbol = main_symbol
        paper.main_currency = str(main.get("Currency") or "") or None
    session.add(
        Watched(
            isin=isin,
            symbol=symbol,
            exchange=str(picked.get("Exchange")),
            currency=str(picked.get("Currency") or "")[:3],
        )
    )
    await session.commit()
    return paper.name


async def remove(session: AsyncSession, isin: str) -> bool:
    """Take something off the watchlist. What was fetched for it stays stored."""
    gone = await session.execute(delete(Watched).where(Watched.isin == isin))
    await session.commit()
    return bool(gone.rowcount)  # type: ignore[attr-defined]


# --- what the pages show ---


class WatchRow(BaseModel):
    isin: str
    name: str
    ticker: str
    exchange: str
    kind: Kind
    change_pct: float | None
    """Price change over the range, in euros; None means "Not available"."""
    spark: list[float]


class WatchlistOut(BaseModel):
    range: Range
    rows: list[WatchRow]


class WatchedOut(BaseModel):
    range: Range
    isin: str
    name: str
    ticker: str
    exchange: str
    kind: Kind
    added: dt.date
    price: float | None
    """Euros a share now; None means "Not available"."""
    priced_from: str
    """The listing the owner picked, e.g. `SAP.XETRA`."""
    intraday: bool
    points: list[PricePoint]
    """The share price in euros over the range."""
    change_pct: float | None


def _ticker(watch: Watch) -> str:
    return watch.symbol.rsplit(".", 1)[0]


def _change(values: list[float]) -> float | None:
    return (values[-1] / values[0] - 1) * 100 if len(values) > 1 and values[0] > 0 else None


def rows(portfolio: Portfolio, range_: Range) -> WatchlistOut:
    """The watchlist in the order things were added."""
    out: list[WatchRow] = []
    for watch in portfolio.watched.values():
        prices, _ = portfolio_rules.listing_prices(portfolio, watch.symbol, watch.currency, range_)
        values = [value for _, value in prices]
        out.append(
            WatchRow(
                isin=watch.isin,
                name=watch.name,
                ticker=_ticker(watch),
                exchange=EXCHANGES.get(watch.exchange, watch.exchange),
                kind=watch.kind,
                change_pct=_change(values),
                spark=[
                    values[i] for i in portfolio_rules.sample_indexes(len(values), SPARK_POINTS)
                ],
            )
        )
    return WatchlistOut(range=range_, rows=out)


def page(portfolio: Portfolio, isin: str, range_: Range) -> WatchedOut | None:
    """The page of one watched listing; None if the ISIN is not on the watchlist."""
    watch = portfolio.watched.get(isin)
    if watch is None:
        return None
    prices, intraday = portfolio_rules.listing_prices(
        portfolio, watch.symbol, watch.currency, range_, whole=True
    )
    values = [value for _, value in prices]
    shown = [prices[i] for i in portfolio_rules.sample_indexes(len(prices), MAX_POINTS)]
    now = portfolio.euros(watch.symbol, watch.currency)
    return WatchedOut(
        range=range_,
        isin=watch.isin,
        name=watch.name,
        ticker=_ticker(watch),
        exchange=EXCHANGES.get(watch.exchange, watch.exchange),
        kind=watch.kind,
        added=watch.added,
        price=now[-1][1] if now else None,
        priced_from=watch.symbol,
        intraday=intraday,
        points=[PricePoint(t=at, value=value) for at, value in shown],
        change_pct=_change(values),
    )
