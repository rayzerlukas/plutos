"""The New York Fed: the effective federal funds rate, one value per business day."""

import datetime as dt
from typing import Any

import httpx

from plutos.collectors import stats
from plutos.collectors.stats import Delivered, Observation
from plutos.runs import RunHandle

WHO = "The New York Fed"
URL = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"


def parse(data: Any) -> list[Observation]:
    """`refRates`: one row per day with `effectiveDate` and `percentRate`."""
    rows = data.get("refRates") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise stats.unreadable(WHO)
    out: list[Observation] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != "EFFR":
            continue
        value = stats.number(row.get("percentRate"))
        try:
            day = dt.date.fromisoformat(str(row.get("effectiveDate")))
        except ValueError:
            continue
        if value is not None:
            out.append(Observation(day, value))
    return out


async def fetch(
    http: httpx.AsyncClient, run: RunHandle, today: dt.date, base: str | None
) -> Delivered:
    params = {
        "startDate": stats.months_back(today, stats.HISTORY_MONTHS).isoformat(),
        "endDate": today.isoformat(),
        "type": "rate",
    }
    response = await stats.ask(http, run, WHO, "GET", stats.address(base, URL), params=params)
    return stats.delivered(WHO, **{stats.US_RATE: parse(stats.as_json(response, WHO))})


def summary(delivered: Delivered) -> str:
    return stats.latest("US rate", delivered[stats.US_RATE], unit="%", monthly=False)
