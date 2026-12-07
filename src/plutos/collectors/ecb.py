"""The European Central Bank: the deposit facility rate, one value per day.

Of the ECB's three key rates this is the one it steers by.
"""

import csv
import datetime as dt
import io

import httpx

from plutos.collectors import stats
from plutos.collectors.stats import Delivered, Observation
from plutos.runs import RunHandle

WHO = "The ECB"
URL = "https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.DFR.LEV"


def parse(text: str) -> list[Observation]:
    """A table with the columns `TIME_PERIOD` and `OBS_VALUE` among others."""
    reader = csv.DictReader(io.StringIO(text))
    if not {"TIME_PERIOD", "OBS_VALUE"} <= set(reader.fieldnames or ()):
        raise stats.unreadable(WHO)
    out: list[Observation] = []
    for row in reader:
        value = stats.number(row.get("OBS_VALUE"))
        try:
            day = dt.date.fromisoformat(str(row.get("TIME_PERIOD")))
        except ValueError:
            continue
        if value is not None:
            out.append(Observation(day, value))
    return out


async def fetch(
    http: httpx.AsyncClient, run: RunHandle, today: dt.date, base: str | None
) -> Delivered:
    params = {
        "startPeriod": stats.months_back(today, stats.HISTORY_MONTHS).isoformat(),
        "format": "csvdata",
        "detail": "dataonly",
    }
    response = await stats.ask(http, run, WHO, "GET", stats.address(base, URL), params=params)
    return stats.delivered(WHO, **{stats.EURO_RATE: parse(response.text)})


def summary(delivered: Delivered) -> str:
    return stats.latest("Euro rate", delivered[stats.EURO_RATE], unit="%", monthly=False)
