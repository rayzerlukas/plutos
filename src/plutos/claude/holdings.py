"""What is held, as the Claude jobs need it: one row per position with an open line,
and Bitcoin while the wallet holds coins.
`followed` adds what is on the watchlist: the jobs treat a watched company like one
held. Only the other positions a read may name as connected are the ones held."""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos.db.models import (
    BITCOIN_ID,
    BitcoinMove,
    Instrument,
    Kind,
    Listing,
    Position,
    Watched,
)


@dataclass(frozen=True)
class Holding:
    isin: str
    name: str
    kind: Kind
    symbol: str | None
    """The main listing at EODHD, `NVDA.US`."""
    cik: str | None
    sites: tuple[str, ...]
    """The company's own sites as SEC EDGAR names them, hosts only."""

    @property
    def ticker(self) -> str | None:
        """The ticker of the main listing: `NVDA.US` is `NVDA`."""
        return self.symbol.rsplit(".", 1)[0].upper() if self.symbol else None


async def coins_held(session: AsyncSession) -> bool:
    """True while the wallet holds coins: Bitcoin is then a position like the others."""
    sats = await session.scalar(select(func.sum(BitcoinMove.sats)).where(BitcoinMove.in_wallet))
    return bool(sats and sats > 0)


async def held(session: AsyncSession) -> list[Holding]:
    rows = await session.execute(
        select(Instrument)
        .join(Listing, Listing.isin == Instrument.isin)
        .join(Position, Position.listing_id == Listing.id)
        .distinct()
        .order_by(Instrument.isin)
    )
    found = list(rows.scalars().all())
    if await coins_held(session):
        bitcoin = await session.get(Instrument, BITCOIN_ID)
        if bitcoin is not None:
            found.append(bitcoin)
    return [
        Holding(
            isin=i.isin,
            name=i.name,
            kind=i.kind,
            symbol=i.main_symbol,
            cik=i.cik,
            sites=tuple(s for s in (i.website or "").split(",") if s),
        )
        for i in found
    ]


async def followed(session: AsyncSession) -> list[Holding]:
    """What is held and, after it, what is watched without being held. Something
    watched that has no main listing goes by the listing the owner picked."""
    out = await held(session)
    have = {h.isin for h in out}
    rows = await session.execute(
        select(Instrument, Watched.symbol)
        .join(Watched, Watched.isin == Instrument.isin)
        .order_by(Instrument.isin)
    )
    for i, picked in rows:
        if i.isin not in have:
            out.append(
                Holding(
                    isin=i.isin, name=i.name, kind=i.kind, symbol=i.main_symbol or picked,
                    cik=i.cik, sites=tuple(s for s in (i.website or "").split(",") if s),
                )
            )  # fmt: skip
    return out
