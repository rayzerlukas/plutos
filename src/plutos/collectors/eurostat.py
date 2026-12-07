"""Eurostat: prices in the euro area against the same month a year before, by month.

The data set is `prc_hicp_minr`, the consumer price index in the classification used
since 2026. The older `prc_hicp_manr` ended with December 2025.
"""

import datetime as dt
import math
from typing import Any

import httpx

from plutos.collectors import stats
from plutos.collectors.stats import Delivered, Observation
from plutos.runs import RunHandle

WHO = "Eurostat"
URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr"
PARAMS = {"format": "JSON", "lang": "en", "geo": "EA", "unit": "RCH_A", "coicop18": "TOTAL"}
"""The euro area, the annual rate of change, all items."""


def parse(data: Any) -> list[Observation]:
    """JSON-stat: `value` by position, and the months with their positions under
    `dimension.time`. The request pins every other dimension to one entry."""
    try:
        months, values, size = (
            data["dimension"]["time"]["category"]["index"],
            data["value"],
            data["size"],
        )
        if math.prod(size) != len(months) or not isinstance(values, dict):
            raise stats.unreadable(WHO)
        out: list[Observation] = []
        for month, position in months.items():
            value = stats.number(values.get(str(position)))
            year, _, number = str(month).partition("-")
            if value is not None:
                out.append(Observation(dt.date(int(year), int(number), 1), value))
        return out
    except (KeyError, TypeError, ValueError, AttributeError):
        raise stats.unreadable(WHO) from None


async def fetch(
    http: httpx.AsyncClient, run: RunHandle, today: dt.date, base: str | None
) -> Delivered:
    since = stats.months_back(today, stats.HISTORY_MONTHS)
    params = {**PARAMS, "sinceTimePeriod": f"{since:%Y-%m}"}
    response = await stats.ask(http, run, WHO, "GET", stats.address(base, URL), params=params)
    return stats.delivered(WHO, **{stats.EURO_INFLATION: parse(stats.as_json(response, WHO))})


def summary(delivered: Delivered) -> str:
    return stats.latest("Euro inflation", delivered[stats.EURO_INFLATION], unit="%", monthly=True)
