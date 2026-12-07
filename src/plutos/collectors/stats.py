"""Official statistics: what the five collectors share.

Each statistics office has its own module (`nyfed`, `bls`, `umich`, `ecb`, `eurostat`)
with the address it asks, a parser for the office's format and a line for the System
page. All of them are public and need no key. What they deliver goes into `statistics`
as it was published: one value per series and day, the first of the month for a monthly
series. Nothing is computed here; the Market page works out inflation from the price
index (`plutos.rules.change_on_a_year`).

A request's failure is worded here, like the other collectors do, so that the System
page reads the same for every source.
"""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plutos.db.models import Statistic
from plutos.errors import JobError
from plutos.runs import RunHandle

SOURCE = "statistics"

US_RATE = "us_rate"
"""The upper end of the Federal Reserve's target range for the federal funds rate, in
percent, by day (New York Fed)."""
US_RATE_LOW = "us_rate_low"
"""The lower end of that range."""
US_PRICES = "us_prices"
"""The consumer price index for all urban consumers, by month (labour statistics office)."""
US_UNEMPLOYMENT = "us_unemployment"
"""The unemployment rate in percent, by month (labour statistics office)."""
US_CONSUMER_MOOD = "us_consumer_mood"
"""The index of consumer sentiment, by month (University of Michigan)."""
EURO_RATE = "euro_rate"
"""The ECB's deposit facility rate in percent, by day."""
EURO_INFLATION = "euro_inflation"
"""Prices in the euro area against the same month a year before, in percent (Eurostat)."""

HISTORY_MONTHS = 38
"""How far back the daily series are asked for: the three years the page shows, and a
little more."""


class StatisticsError(JobError):
    """A statistics office could not be asked or answered something unreadable; the text
    is shown on the System page."""


@dataclass(frozen=True)
class Observation:
    day: dt.date
    value: Decimal


Delivered = dict[str, list[Observation]]
"""What one collector delivered: the values of each of its series, oldest first."""


class Collector(Protocol):
    """One statistics office (a module of this package)."""

    async def fetch(
        self, http: httpx.AsyncClient, run: RunHandle, today: dt.date, base: str | None
    ) -> Delivered: ...

    def summary(self, delivered: Delivered) -> str: ...


def number(value: Any) -> Decimal | None:
    """A published value, or None where the office wrote a dash or nothing."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def months_back(today: dt.date, months: int) -> dt.date:
    """The first day of the month `months` months before `today`'s."""
    index = today.year * 12 + today.month - 1 - months
    return dt.date(index // 12, index % 12 + 1, 1)


def address(base: str | None, url: str) -> str:
    """Where a request goes. `base` is only set in tests: one server that stands in for
    every office, with the office's host as the first part of the path."""
    if not base:
        return url
    parts = urlsplit(url)
    return f"{base.rstrip('/')}/{parts.netloc}{parts.path}"


async def ask(
    http: httpx.AsyncClient,
    run: RunHandle,
    who: str,
    method: str,
    url: str,
    **request: Any,
) -> httpx.Response:
    """One request to an office; any failure in plutos' own words."""
    run.count(requests=1)
    try:
        response = await http.request(method, url, **request)
    except httpx.HTTPError as e:
        raise StatisticsError(f"{who} could not be reached ({type(e).__name__}).") from None
    if response.status_code != 200:
        raise StatisticsError(f"{who} answered with HTTP status {response.status_code}.")
    return response


def unreadable(who: str) -> StatisticsError:
    return StatisticsError(f"{who} answered something unreadable.")


def as_json(response: httpx.Response, who: str) -> Any:
    try:
        return response.json()
    except ValueError:
        raise unreadable(who) from None


def delivered(who: str, **series: Iterable[Observation]) -> Delivered:
    """The series of one answer, each oldest first. An answer without a single value for
    one of them counts as a failure: the page would have nothing new to show."""
    out: Delivered = {}
    for name, observations in series.items():
        out[name] = sorted(observations, key=lambda o: o.day)
        if not out[name]:
            raise StatisticsError(f"{who} delivered no values.")
    return out


async def store(session: AsyncSession, series: str, observations: list[Observation]) -> None:
    """Write a series; a value the office revised replaces the stored one."""
    for start in range(0, len(observations), 2000):
        stmt = insert(Statistic).values(
            [
                {"series": series, "day": o.day, "value": o.value}
                for o in observations[start : start + 2000]
            ]
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Statistic.series, Statistic.day],
                set_={"value": stmt.excluded.value},
            )
        )


def latest(label: str, observations: list[Observation], *, unit: str = "", monthly: bool) -> str:
    """The newest value of a series as the office wrote it, for the System page:
    "Euro rate 2.5% on 7 Dec 2026", "Consumer mood 51.5 for Nov 2026"."""
    newest = observations[-1]
    when = f"for {newest.day:%b %Y}" if monthly else f"on {newest.day.day} {newest.day:%b %Y}"
    return f"{label} {newest.value}{unit} {when}"
