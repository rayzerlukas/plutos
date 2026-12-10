"""Net worth over time: the shape of the data behind the Overview chart.

`plutos.portfolio.net_worth` fills it by the rules ("Figures" in
docs/how-it-works.md): IBKR's daily stock value, then today's value from live prices,
and with it the coins in the wallet at each day's Bitcoin price. With nothing collected
yet the answer is "not available".
"""

import datetime as dt
from typing import Literal, get_args

from pydantic import BaseModel

Range = Literal["1D", "1W", "1M", "3M", "6M", "1Y", "5Y", "All"]
RANGES: tuple[Range, ...] = get_args(Range)


class NetWorthPoint(BaseModel):
    t: dt.datetime
    value: float
    """Net worth in euros."""
    performance_pct: float | None
    """Performance since the start of the range in percent, money added left out.
    Two points give the performance between them: (1 + b) / (1 + a) - 1."""
    market_pct: float | None = None
    """The S&P 500 over the same time, as a euro fund that reinvests its dividends."""


class NetWorthSummary(BaseModel):
    net_worth: float
    change: float
    """Net worth at the end of the range minus net worth at its start, in euros."""
    performance_pct: float
    market_pct: float | None = None
    """The yardstick over the range; None where its prices are not there."""
    added: float | None
    """Euros spent on buys minus euros received from sells in the range; None where the
    range is shown by the minute."""


class NetWorthOut(BaseModel):
    range: Range
    available: bool
    intraday: bool
    """Points carry a time of day (ranges 1D and 1W), not only a date."""
    summary: NetWorthSummary | None
    points: list[NetWorthPoint]


def not_available(range_: Range) -> NetWorthOut:
    return NetWorthOut(
        range=range_, available=False, intraday=range_ in ("1D", "1W"), summary=None, points=[]
    )
