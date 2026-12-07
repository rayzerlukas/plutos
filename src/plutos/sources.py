"""The sources plutos reads from: the sources table of `docs/build-plan.md`.

Fixed data, by kind of source. The System page lists them and joins the runs of each.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    use: str
    """What plutos takes from it, in a few words."""


SOURCES: tuple[Source, ...] = (
    Source("ibkr_flex", "IBKR Flex query", "Positions, trades, dividends, daily stock value"),
    Source("eodhd", "EODHD", "Prices, exchange rates, indices, metals, news"),
    Source("sec_edgar", "SEC EDGAR", "Quarterly figures, reports, insider filings"),
    Source("bitcoin_node", "Bitcoin node", "Coins received by the wallet"),
    Source("statistics", "Official statistics", "Rates, inflation, unemployment, consumer mood"),
    Source("claude", "Claude API", "Reads reports, links news, looks up dates"),
)

SOURCE_IDS = frozenset(s.id for s in SOURCES)
