"""The University of Michigan: the index of consumer sentiment, by month."""

import csv
import datetime as dt
import io

import httpx

from plutos.collectors import stats
from plutos.collectors.stats import Delivered, Observation
from plutos.runs import RunHandle

WHO = "The University of Michigan"
URL = "https://www.sca.isr.umich.edu/files/tbmics.csv"
MONTHS = {
    name: number
    for number, name in enumerate(
        ("January", "February", "March", "April", "May", "June", "July", "August",
         "September", "October", "November", "December"),
        start=1,
    )
}  # fmt: skip


def parse(text: str) -> list[Observation]:
    """A table of month name, year and index, under one head line."""
    out: list[Observation] = []
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 3 or row[0].strip() not in MONTHS:
            continue
        value = stats.number(row[2])
        try:
            day = dt.date(int(row[1]), MONTHS[row[0].strip()], 1)
        except ValueError:
            continue
        if value is not None:
            out.append(Observation(day, value))
    return out


async def fetch(
    http: httpx.AsyncClient, run: RunHandle, today: dt.date, base: str | None
) -> Delivered:
    response = await stats.ask(http, run, WHO, "GET", stats.address(base, URL))
    return stats.delivered(WHO, **{stats.US_CONSUMER_MOOD: parse(response.text)})


def summary(delivered: Delivered) -> str:
    return stats.latest("Consumer mood", delivered[stats.US_CONSUMER_MOOD], monthly=True)
