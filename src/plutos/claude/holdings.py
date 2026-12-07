"""What is held, as the Claude jobs need it: one row per position with an open line."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos.db.models import Instrument, Kind, Listing, Position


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


async def held(session: AsyncSession) -> list[Holding]:
    rows = await session.execute(
        select(Instrument)
        .join(Listing, Listing.isin == Instrument.isin)
        .join(Position, Position.listing_id == Listing.id)
        .distinct()
        .order_by(Instrument.isin)
    )
    return [
        Holding(
            isin=i.isin,
            name=i.name,
            kind=i.kind,
            symbol=i.main_symbol,
            cik=i.cik,
            sites=tuple(s for s in (i.website or "").split(",") if s),
        )
        for i in rows.scalars().all()
    ]
