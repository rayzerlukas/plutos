"""The US labour statistics office (BLS): consumer prices and unemployment, by month.

Its public interface needs no key. It answers the published index and rate only, no
changes on a year ago, and writes a dash for a month it did not publish (October 2025).
"""

import datetime as dt
from typing import Any

import httpx

from plutos.collectors import stats
from plutos.collectors.stats import Delivered, Observation
from plutos.runs import RunHandle

WHO = "The labour statistics office"
URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
SERIES = {"CUUR0000SA0": stats.US_PRICES, "LNS14000000": stats.US_UNEMPLOYMENT}
"""The office's series ids: prices for all urban consumers (all items, not seasonally
adjusted, the series inflation is quoted from) and the unemployment rate."""
YEARS_BACK = 4
"""Inflation over three years needs the index of the year before as well."""


def parse(data: Any) -> dict[str, list[Observation]]:
    """`Results.series[]`: per series the months as `year`, `period` ("M10") and `value`."""
    if not isinstance(data, dict):
        raise stats.unreadable(WHO)
    if data.get("status") != "REQUEST_SUCCEEDED":
        status = str(data.get("status"))[:40]
        raise stats.StatisticsError(f"{WHO} did not process the request ({status}).")
    results = data.get("Results")
    rows = results.get("series") if isinstance(results, dict) else None
    if not isinstance(rows, list):
        raise stats.unreadable(WHO)
    out: dict[str, list[Observation]] = {name: [] for name in SERIES.values()}
    for series in rows:
        if not isinstance(series, dict):
            continue
        name, months = SERIES.get(str(series.get("seriesID"))), series.get("data")
        if name is None or not isinstance(months, list):
            continue
        for row in months:
            if not isinstance(row, dict):
                continue
            period, value = str(row.get("period")), stats.number(row.get("value"))
            if value is None or len(period) != 3 or not period[1:].isdigit():
                continue
            try:
                day = dt.date(int(str(row.get("year"))), int(period[1:]), 1)
            except ValueError:
                continue  # "M13" is the year's average
            out[name].append(Observation(day, value))
    return out


async def fetch(
    http: httpx.AsyncClient, run: RunHandle, today: dt.date, base: str | None
) -> Delivered:
    body = {
        "seriesid": list(SERIES),
        "startyear": str(today.year - YEARS_BACK),
        "endyear": str(today.year),
    }
    response = await stats.ask(http, run, WHO, "POST", stats.address(base, URL), json=body)
    return stats.delivered(WHO, **parse(stats.as_json(response, WHO)))


def summary(delivered: Delivered) -> str:
    prices = stats.latest("Price index", delivered[stats.US_PRICES], monthly=True)
    jobless = stats.latest("unemployment", delivered[stats.US_UNEMPLOYMENT], unit="%", monthly=True)
    return f"{prices} · {jobless}"
