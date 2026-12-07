"""The New York Fed: the Federal Reserve's target range for the federal funds rate, one
row per business day.

The answer is the New York Fed's table of the effective federal funds rate. Each row
also states the target range that applied that day (`targetRateFrom`, `targetRateTo`),
and that range is what plutos shows: the rate the Federal Reserve decided, not the rate
banks actually paid each other. The paid rate (`percentRate`) is not stored.
"""

import datetime as dt
from typing import Any

import httpx

from plutos.collectors import stats
from plutos.collectors.stats import Delivered, Observation
from plutos.runs import RunHandle

WHO = "The New York Fed"
URL = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"


def parse(data: Any) -> Delivered:
    """`refRates`: one row per day with `effectiveDate`, `targetRateFrom` and
    `targetRateTo`. A row without both ends of the range is left out."""
    rows = data.get("refRates") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise stats.unreadable(WHO)
    low: list[Observation] = []
    high: list[Observation] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != "EFFR":
            continue
        start = stats.number(row.get("targetRateFrom"))
        end = stats.number(row.get("targetRateTo"))
        try:
            day = dt.date.fromisoformat(str(row.get("effectiveDate")))
        except ValueError:
            continue
        if start is not None and end is not None:
            low.append(Observation(day, start))
            high.append(Observation(day, end))
    return {stats.US_RATE: high, stats.US_RATE_LOW: low}


async def fetch(
    http: httpx.AsyncClient, run: RunHandle, today: dt.date, base: str | None
) -> Delivered:
    params = {
        "startDate": stats.months_back(today, stats.HISTORY_MONTHS).isoformat(),
        "endDate": today.isoformat(),
        "type": "rate",
    }
    response = await stats.ask(http, run, WHO, "GET", stats.address(base, URL), params=params)
    return stats.delivered(WHO, **parse(stats.as_json(response, WHO)))


def summary(delivered: Delivered) -> str:
    """ "US rate 3.75% to 4.00% on 3 Dec 2026"."""
    low = max(delivered[stats.US_RATE_LOW], key=lambda o: o.day)
    high = max(delivered[stats.US_RATE], key=lambda o: o.day)
    day = high.day
    return f"US rate {low.value:.2f}% to {high.value:.2f}% on {day.day} {day:%b %Y}"
