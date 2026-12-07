"""Net worth over time: the data behind the Overview chart.

Step 0 defines the API shape and serves it from demo data. The real series (IBKR's daily
stock value plus Bitcoin, see "Definitions" in docs/build-plan.md) comes with step 1;
until then the answer is "not available".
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


class NetWorthSummary(BaseModel):
    net_worth: float
    change: float
    """Net worth at the end of the range minus net worth at its start, in euros."""
    performance_pct: float
    added: float | None
    """Euros added by the owner in the range; None for ranges within a week."""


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
