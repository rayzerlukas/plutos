"""The blocks that show what the dates job and the news job stored: "Coming up" on the
Overview, the economy calendar on Market, the next report date of a position, and the
news blocks on the Overview, Market and position pages.

One `Briefing` of plain values goes in: the latest lookup of every date and the news
items that have been decided about. `load` fills it from the database, `plutos.demo`
from sample data, so both go through the same code. Nothing here calls Claude and
nothing is worked out beyond sorting and counting: a date is firm or "not announced" as
it was stored, and a block nothing was stored for says "Not available".
"""

import datetime as dt
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plutos import portfolio as portfolio_rules
from plutos.claude.dates import EVENT, EVENTS
from plutos.db import models
from plutos.db.models import DateKind, Kind, NewsScope
from plutos.portfolio import Portfolio

WEEKS = 12
"""How far "Coming up" looks ahead."""
HEAVY_PCT = 10.0
"""A position above this share of net worth is marked in "Coming up"."""
NEWS_DAYS = 14
"""How old a news item may be and still be shown."""
OVERVIEW_ITEMS = 6
MARKET_ITEMS = 4
POSITION_ITEMS = 5

KIND_TAG: dict[Kind, str] = {Kind.COMPANY: "Company", Kind.FUND: "Fund", Kind.BITCOIN: "Bitcoin"}


@dataclass(frozen=True)
class Coming:
    """The latest lookup of one date."""

    kind: DateKind
    subject: str
    """The ISIN of a company or the id of an economy event."""
    day: dt.date | None
    time: dt.time | None = None
    source: str | None = None


@dataclass(frozen=True)
class Story:
    """A news item the news job has decided about."""

    id: int
    published: dt.datetime
    title: str
    link: str
    scope: NewsScope
    topic: str | None
    what: str
    why: str
    isins: tuple[str, ...] = ()


@dataclass
class Briefing:
    today: dt.date
    tz: ZoneInfo
    """The app's time zone: times are shown in it."""
    dates: list[Coming] = field(default_factory=list)
    stories: list[Story] = field(default_factory=list)


# --- dates ---


class ComingEvent(BaseModel):
    day: dt.date
    time: str | None
    """`20:00` in the app's time zone, for a date whose organisation states a time."""
    name: str
    type: Literal["Earnings", "Big picture"]
    isin: str | None
    """The position an earnings date belongs to."""
    weight_pct: float | None
    """The position's share of net worth; None for a date that touches all holdings."""
    heavy: bool
    watched: bool = False
    """True for the report date of a company that is watched, not held: it has no
    weight."""
    """More than a tenth of net worth."""
    source_url: str


class ComingWeek(BaseModel):
    start: dt.date
    """The week's Monday."""
    events: list[ComingEvent]


class Named(BaseModel):
    isin: str
    name: str
    watched: bool = False
    """True for something on the watchlist: its page is the watched one."""


class ComingUpOut(BaseModel):
    available: bool
    """False until the dates job has stored a first lookup."""
    weeks: list[ComingWeek]
    not_announced: list[Named]
    """Companies held whose next report date is not announced."""


class CalendarRow(BaseModel):
    id: str
    name: str
    region: str
    organisation: str
    decision: bool
    """A rate decision."""
    day: dt.date | None
    """None means "Not announced"."""
    time: str | None
    source_url: str | None


class CalendarOut(BaseModel):
    available: bool
    rows: list[CalendarRow]


class NextReportOut(BaseModel):
    available: bool
    """False where no lookup is stored for the position (a fund, a company without a site
    at SEC EDGAR, or the job has not run)."""
    day: dt.date | None
    """None with `available` means "Not announced"."""
    source_url: str | None


def _local(coming: Coming, zone: str, tz: ZoneInfo) -> tuple[dt.date, str | None]:
    """Day and time of a date in the app's time zone. The organisation states its time
    in its own zone; without a time the day stays as announced."""
    assert coming.day is not None
    if coming.time is None:
        return coming.day, None
    there = dt.datetime.combine(coming.day, coming.time, tzinfo=ZoneInfo(zone))
    here = there.astimezone(tz)
    return here.date(), f"{here:%H:%M}"


def _firm(coming: Coming, today: dt.date) -> bool:
    """A stored date still lies ahead. One that has passed since its lookup is open again
    until the next lookup."""
    return coming.day is not None and coming.day >= today and coming.source is not None


def _weights(book: Portfolio) -> dict[str, float | None]:
    return {row.isin: row.share_pct for row in portfolio_rules.positions(book, "1M").positions}


def coming_up(book: Portfolio, briefing: Briefing) -> ComingUpOut:
    """The next twelve weeks, by week: the report dates of what is held or watched and
    the central banks' rate decisions."""
    today = briefing.today
    # the first week is the one of the next weekday: at a weekend, the week ahead
    first = today + dt.timedelta(days=max(0, 7 - today.weekday()) if today.weekday() > 4 else 0)
    monday = first - dt.timedelta(days=first.weekday())
    weeks = [ComingWeek(start=monday + dt.timedelta(weeks=n), events=[]) for n in range(WEEKS)]
    weights = _weights(book)
    open_: list[Named] = []
    events: list[ComingEvent] = []
    for coming in briefing.dates:
        watched = False
        if coming.kind is DateKind.REPORT:
            paper = book.papers.get(coming.subject) if coming.subject in weights else None
            watch = book.watched.get(coming.subject)
            if paper is None and watch is None:
                continue  # sold or taken off the watchlist since the lookup
            watched = paper is None
            named = paper or watch
            assert named is not None
            if not _firm(coming, today):
                open_.append(Named(isin=named.isin, name=named.name, watched=watched))
                continue
            weight = weights.get(coming.subject) if paper else None
            name, type_, isin = named.name, "Earnings", named.isin
            # a company's time is in a zone nobody stated: only the day is shown
            day, time = coming.day, None
        else:
            event = EVENT.get(coming.subject)
            if event is None or not event.decision or not _firm(coming, today):
                continue
            name, type_, isin, weight = f"{event.region}: rate decision", "Big picture", None, None
            day, time = _local(coming, event.zone, briefing.tz)
        assert day is not None and coming.source is not None
        events.append(
            ComingEvent(
                day=day,
                time=time,
                name=name,
                type=type_,
                isin=isin,
                weight_pct=weight,
                heavy=weight is not None and weight > HEAVY_PCT,
                watched=watched,
                source_url=coming.source,
            )
        )
    for event in sorted(events, key=lambda e: (e.day, e.name)):
        index = (event.day - monday).days // 7
        if 0 <= index < WEEKS:
            weeks[index].events.append(event)
    return ComingUpOut(
        available=bool(briefing.dates),
        weeks=weeks,
        not_announced=sorted(open_, key=lambda n: n.name),
    )


def calendar(briefing: Briefing) -> CalendarOut:
    """The economy calendar: the next date of each event, the firm ones first."""
    stored = {c.subject: c for c in briefing.dates if c.kind is DateKind.ECONOMY}
    rows: list[CalendarRow] = []
    for event in EVENTS:
        coming = stored.get(event.id)
        firm = coming is not None and _firm(coming, briefing.today)
        day, time = _local(coming, event.zone, briefing.tz) if coming and firm else (None, None)
        rows.append(
            CalendarRow(
                id=event.id,
                name=event.name,
                region=event.region,
                organisation=event.organisation,
                decision=event.decision,
                day=day,
                time=time,
                source_url=coming.source if coming and firm else None,
            )
        )
    rows.sort(key=lambda r: (r.day is None, r.day or dt.date.max))
    return CalendarOut(available=bool(stored), rows=rows)


def next_report(briefing: Briefing, isin: str) -> NextReportOut:
    coming = next(
        (c for c in briefing.dates if c.kind is DateKind.REPORT and c.subject == isin), None
    )
    if coming is None:
        return NextReportOut(available=False, day=None, source_url=None)
    firm = _firm(coming, briefing.today)
    return NextReportOut(
        available=True,
        day=coming.day if firm else None,
        source_url=coming.source if firm else None,
    )


# --- news ---


class NewsRow(BaseModel):
    id: int
    published_at: dt.datetime
    tag: str
    """"Company", "Fund" or "Bitcoin" for an item about positions; the topic ("Rates",
    "Energy", ...) for one about the whole market."""
    big_picture: bool
    what: str
    why: str
    positions: list[Named]
    """The positions the item is about; empty for one about the whole market."""
    title: str
    """The source's own headline."""
    link: str
    source: str
    """The site the item stands on, `news.example.com`."""


class NewsOut(BaseModel):
    available: bool
    """False until the news job has decided about a first item."""
    items: list[NewsRow]


def _host(link: str) -> str:
    return (urlsplit(link).hostname or "").removeprefix("www.")


def _row(book: Portfolio, story: Story, watched: str | None = None) -> NewsRow | None:
    """`watched` is the ISIN of the watched listing whose page asks: an item about it
    is shown there, with the positions it is also about."""
    held = [book.papers[isin] for isin in story.isins if isin in book.papers]
    seen = watched is not None and watched in story.isins
    watch = book.watched.get(watched) if watched is not None and seen else None
    if story.scope is NewsScope.POSITIONS and not held and watch is None:
        return None  # about something sold since, or only about something watched
    big = story.scope is NewsScope.EVERYTHING
    kind = held[0].kind if held else watch.kind if watch else None
    return NewsRow(
        id=story.id,
        published_at=story.published,
        tag=(story.topic or "Other") if big or kind is None else KIND_TAG[kind],
        big_picture=big,
        what=story.what,
        why=story.why,
        positions=[] if big else [Named(isin=p.isin, name=p.name) for p in held],
        title=story.title,
        link=story.link,
        source=_host(story.link),
    )


def news(
    book: Portfolio,
    briefing: Briefing,
    *,
    isin: str | None = None,
    everything_only: bool = False,
    limit: int = OVERVIEW_ITEMS,
) -> NewsOut:
    """The newest items of the last days: for one position or one watched listing
    (`isin`), about the whole market only, or both kinds together (the Overview). An
    item that is only about something watched shows on that listing's page alone."""
    since = briefing.today - dt.timedelta(days=NEWS_DAYS)
    rows: list[NewsRow] = []
    for story in sorted(briefing.stories, key=lambda s: (s.published, s.id), reverse=True):
        if story.published.date() < since or story.scope is NewsScope.NONE:
            continue
        if isin is not None and isin not in story.isins:
            continue
        if everything_only and story.scope is not NewsScope.EVERYTHING:
            continue
        row = _row(book, story, isin)
        if row is not None:
            rows.append(row)
        if len(rows) == limit:
            break
    return NewsOut(available=bool(briefing.stories), items=rows)


# --- from the database ---


async def load(session: AsyncSession, today: dt.date, tz: ZoneInfo) -> Briefing:
    """What the two jobs stored."""
    briefing = Briefing(today=today, tz=tz)
    for row in (await session.scalars(select(models.ComingDate))).all():
        briefing.dates.append(Coming(row.kind, row.subject, row.day, row.time, row.source_url))
    since = dt.datetime.combine(today - dt.timedelta(days=NEWS_DAYS), dt.time(), tzinfo=dt.UTC)
    links: dict[int, list[str]] = {}
    for news_id, isin in await session.execute(
        select(models.NewsLink.news_id, models.NewsLink.isin)
        .join(models.NewsItem, models.NewsItem.id == models.NewsLink.news_id)
        .where(models.NewsItem.published_at >= since - dt.timedelta(days=1))
    ):
        links.setdefault(news_id, []).append(isin)
    judged = await session.scalars(
        select(models.NewsItem)
        .where(models.NewsItem.judged_at.is_not(None))
        .order_by(models.NewsItem.published_at.desc())
        .limit(500)
    )
    for item in judged.all():
        if item.scope is None:
            continue
        briefing.stories.append(
            Story(
                id=item.id,
                published=item.published_at,
                title=item.title,
                link=item.link,
                scope=item.scope,
                topic=item.topic,
                what=item.what or "",
                why=item.why or "",
                isins=tuple(links.get(item.id, ())),
            )
        )
    return briefing
