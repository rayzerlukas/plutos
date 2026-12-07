"""The dates job: the next report date of each company held and the economy calendar.

For every date there are two requests on the cheapest model (docs/build-plan.md,
"Which model for which job"):

1. A search with the API's web search tool, restricted to the sites a date may come
   from. For a company that is the site SEC EDGAR names for it and the three release
   services in `WIRES`, where companies publish their own releases; for the calendar
   the site of the central bank or statistics office in `EVENTS`, and nothing else.
2. A request without tools that puts the finding into the fixed layout `DateAnswer`:
   an announced date with the address it stands on, or "not announced".

What comes back is checked here before it is stored (`judge`): the date must lie in the
future, and the address must be on one of those sites and among the pages the search
really returned. A date read anywhere else is stored as "not announced". A declined answer
or one that does not match the layout stores nothing for that date.

The job reads no keys and holds no model of its own beyond these two requests; whether
it runs at all is decided by its switch in Settings (`plutos.jobs`).
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos.claude import holdings
from plutos.claude.client import ClaudeClient, ClaudeError, Found, Layout, NoMatch
from plutos.db.models import ComingDate, DateKind, Kind
from plutos.runs import RunHandle

MODEL = "claude-haiku-5-5"
SEARCHES = 3
"""Searches allowed per date."""
MAX_TOKENS = 4000


class DateAnswer(Layout):
    found: Literal["announced", "not announced"]
    date: str
    """`YYYY-MM-DD`; empty when not announced."""
    time: str
    """`HH:MM` in 24 hours at the organisation's place, if the page states it; else empty."""
    source: str
    """The address of the page the date stands on; empty when not announced."""


@dataclass(frozen=True)
class Event:
    """A date of the economy calendar and the one site that announces it."""

    id: str
    name: str
    region: str
    organisation: str
    site: str
    zone: str
    """The time zone the organisation states its times in."""
    wanted: str
    decision: bool = False
    """A rate decision."""


EVENTS: tuple[Event, ...] = (
    Event(
        "us_rate_decision", "Rate decision", "United States", "Federal Reserve",
        "federalreserve.gov", "America/New_York",
        "the day of the next interest rate decision of the Federal Open Market Committee "
        "(the second day of its next scheduled meeting)", decision=True,
    ),
    Event(
        "us_inflation", "Inflation", "United States", "US Bureau of Labor Statistics",
        "bls.gov", "America/New_York",
        "the next release of the Consumer Price Index",
    ),
    Event(
        "us_unemployment", "Unemployment", "United States", "US Bureau of Labor Statistics",
        "bls.gov", "America/New_York",
        "the next release of the Employment Situation report",
    ),
    Event(
        "us_consumer_mood", "Consumer mood", "United States", "University of Michigan",
        "sca.isr.umich.edu", "America/New_York",
        "the next final monthly release of the Index of Consumer Sentiment",
    ),
    Event(
        "euro_rate_decision", "Rate decision", "Euro area", "European Central Bank",
        "ecb.europa.eu", "Europe/Berlin",
        "the day of the next monetary policy decision of the Governing Council", decision=True,
    ),
    Event(
        "euro_inflation", "Inflation", "Euro area", "Eurostat",
        "ec.europa.eu/eurostat", "Europe/Luxembourg",
        "the next release of euro area annual inflation (flash estimate or final figure)",
    ),
)  # fmt: skip
EVENT: dict[str, Event] = {e.id: e for e in EVENTS}

WIRES: tuple[str, ...] = ("businesswire.com", "prnewswire.com", "globenewswire.com")
"""The release services a company's own release counts on, besides its own site:
Business Wire, PR Newswire and GlobeNewswire. The list is closed; a copy of a release
on any other host does not count."""

REPORT_WANTED = (
    "the day the company will publish its next quarterly results, as the company itself "
    "has announced it on its own site or in a release it issued itself"
)

SEARCH_SYSTEM = """\
You look up one date for a private finance page. Use the web search tool; it searches \
only the sites named in the request.

Report a date only if the organisation itself has announced it for exactly the event \
asked about, and the date lies after today. On a release service only a release that \
the organisation itself issued counts. A date of an earlier period, an estimate, a \
pattern from earlier years, another party's release or calendar does not count: then \
say plainly that the date is not announced. Do not guess.

Answer in two or three sentences: the date, the time of day if the page states one, and \
the full address of the page the date stands on."""

LAYOUT_SYSTEM = """\
Put the finding you are given into the fixed layout. Change nothing and add nothing.

- found: "announced" only if the finding names one firm date that the organisation \
itself announced; otherwise "not announced".
- date: that date as YYYY-MM-DD; empty if not announced.
- time: the time of day as HH:MM (24 hours), only if the finding states one; else empty.
- source: the address of the page the date stands on, copied exactly from the list of \
addresses the search returned; empty if not announced or if the page is not in the list."""

NOT_ANNOUNCED = "Not announced"
IN_THE_PAST = "The date found is not in the future"
NOT_ACCEPTED = "The date was not found on a site that counts"


@dataclass(frozen=True)
class Subject:
    kind: DateKind
    id: str
    """The ISIN of a company, or the id of an event."""
    organisation: str
    sites: tuple[str, ...]
    wanted: str


@dataclass(frozen=True)
class Finding:
    day: dt.date | None = None
    time: dt.time | None = None
    source: str | None = None
    note: str | None = None
    """Why there is no date."""


def on_site(address: str, sites: tuple[str, ...]) -> bool:
    """True if `address` is a page of one of `sites` (`example.com`, optionally with a
    path) or of a subdomain of it."""
    try:
        parts = urlsplit(address.strip())
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        return False
    for site in sites:
        domain, _, path = site.lower().partition("/")
        if host != domain and not host.endswith("." + domain):
            continue
        if not path or parts.path.lower().lstrip("/").startswith(path):
            return True
    return False


def _same(address: str) -> str:
    """An address without what does not change the page: scheme, `www.`, fragment and a
    closing slash."""
    address = re.sub(r"^https?://(www\.)?", "", address.strip().lower())
    return address.split("#", 1)[0].rstrip("/")


def judge(answer: DateAnswer, found: Found, sites: tuple[str, ...], today: dt.date) -> Finding:
    """The checks in code: a date counts only if it lies in the future and stands on a
    page of one of `sites` that the search returned."""
    if answer.found != "announced":
        return Finding(note=NOT_ANNOUNCED)
    try:
        day = dt.date.fromisoformat(answer.date)
        time = dt.time.fromisoformat(answer.time) if answer.time else None
    except ValueError:
        raise NoMatch from None
    if day <= today:
        return Finding(note=IN_THE_PAST)
    returned = {_same(address) for address in found.addresses}
    if not on_site(answer.source, sites) or _same(answer.source) not in returned:
        return Finding(note=NOT_ACCEPTED)
    return Finding(day=day, time=time, source=answer.source.strip())


async def look_up(
    client: ClaudeClient, run: RunHandle, subject: Subject, today: dt.date
) -> Finding:
    """One date: search, put into the layout, check."""
    found = await client.search(
        run,
        model=MODEL,
        system=SEARCH_SYSTEM,
        content=(
            f"Today is {today.isoformat()}.\n"
            f"Organisation: {subject.organisation}.\n"
            f"Sites searched: {', '.join(subject.sites)}.\n"
            f"Wanted: {subject.wanted}."
        ),
        sites=list(subject.sites),
        max_uses=SEARCHES,
        max_tokens=MAX_TOKENS,
    )
    addresses = "\n".join(found.addresses) or "(none)"
    answer = await client.ask(
        run,
        model=MODEL,
        layout=DateAnswer,
        system=LAYOUT_SYSTEM,
        content=(
            f"Today is {today.isoformat()}. Wanted: {subject.wanted}, "
            f"of {subject.organisation}.\n\n"
            f"Finding:\n{found.text}\n\nAddresses the search returned:\n{addresses}"
        ),
        max_tokens=MAX_TOKENS,
    )
    return judge(answer, found, subject.sites, today)


@dataclass
class Outcome:
    firm: dict[DateKind, int] = field(default_factory=lambda: dict.fromkeys(DateKind, 0))
    open: dict[DateKind, int] = field(default_factory=lambda: dict.fromkeys(DateKind, 0))
    failed: list[str] = field(default_factory=list)
    """The dates whose answer could not be used, by organisation."""


async def subjects(session: AsyncSession) -> list[Subject]:
    """Every date to look up: the next report of every company held or watched, and the
    events of the calendar. A company is searched on its own site, where SEC EDGAR names
    one, and on the release services; an event on its organisation's site only."""
    out: list[Subject] = []
    for holding in await holdings.followed(session):
        if holding.kind is Kind.COMPANY:
            sites = (*holding.sites, *WIRES)
            out.append(Subject(DateKind.REPORT, holding.isin, holding.name, sites, REPORT_WANTED))
    out.extend(Subject(DateKind.ECONOMY, e.id, e.organisation, (e.site,), e.wanted) for e in EVENTS)
    return out


async def run_job(
    sessions: async_sessionmaker[AsyncSession],
    client: ClaudeClient,
    run: RunHandle,
    now: dt.datetime,
    today: dt.date,
) -> Outcome:
    """Look up every date and store what passed the checks. A date whose answer cannot
    be used stores nothing and does not stop the others."""
    outcome = Outcome()
    async with sessions() as session:
        wanted = await subjects(session)
    last_error: ClaudeError | None = None
    for subject in wanted:
        try:
            finding = await look_up(client, run, subject, today)
        except ClaudeError as error:
            outcome.failed.append(subject.organisation)
            last_error = error
            continue
        async with sessions() as session:
            await session.merge(
                ComingDate(
                    kind=subject.kind,
                    subject=subject.id,
                    day=finding.day,
                    time=finding.time,
                    source_url=finding.source,
                    note=finding.note,
                    checked_at=now,
                )
            )
            await session.commit()
        (outcome.firm if finding.day else outcome.open)[subject.kind] += 1
    if last_error is not None and len(outcome.failed) == len(wanted):
        raise last_error
    return outcome


def summary(outcome: Outcome) -> str:
    """The run's line for the System page."""
    parts = []
    for kind, label in ((DateKind.REPORT, "report dates"), (DateKind.ECONOMY, "economy dates")):
        firm, none = outcome.firm[kind], outcome.open[kind]
        parts.append(f"{firm + none} {label}: {firm} firm, {none} not announced")
    if outcome.failed:
        parts.append("no usable answer: " + ", ".join(outcome.failed))
    return " · ".join(parts)
