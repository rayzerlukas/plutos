"""The blocks that show stored dates and news, on values written by hand. The positions
are the sample portfolio's (Nvidia 22.0% of net worth, Interactive Brokers 0.5%)."""

import datetime as dt
from zoneinfo import ZoneInfo

from plutos import briefing, demo
from plutos.briefing import Briefing, Coming, Story
from plutos.db.models import ComingDate, DateKind, NewsItem, NewsLink, NewsScope

TZ = ZoneInfo("Europe/Berlin")
TODAY = dt.date(2026, 12, 9)  # a Wednesday
NVIDIA, IBKR, FUND = "US67066G1040", "US45841N1072", "US92189F1066"
MICROSOFT, TESLA = "US5949181045", "US88160R1014"  # watched in the sample portfolio
PAGE = "https://investor.example.com/events"
BOOK = demo.portfolio()


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def report(isin: str, on: str | None) -> Coming:
    return Coming(DateKind.REPORT, isin, day(on) if on else None, None, PAGE if on else None)


def economy(event: str, on: str | None, time: str | None = None) -> Coming:
    at = dt.time.fromisoformat(time) if time else None
    return Coming(DateKind.ECONOMY, event, day(on) if on else None, at, PAGE if on else None)


def brief(*dates: Coming, stories: tuple[Story, ...] = ()) -> Briefing:
    return Briefing(today=TODAY, tz=TZ, dates=list(dates), stories=list(stories))


# --- coming up ---


def test_coming_up_is_twelve_weeks_from_this_weeks_monday():
    out = briefing.coming_up(
        BOOK,
        brief(
            report(NVIDIA, "2026-12-09"),  # today still counts
            report(IBKR, "2027-02-28"),  # the last day of the twelfth week
            report("US02079K3059", "2027-03-01"),  # a day too late to be shown
            report("US0079031078", None),
            report("US0000000000", "2026-12-10"),  # sold since the lookup
            economy("us_rate_decision", "2026-12-16", "14:00"),
            economy("us_inflation", "2026-12-10", "08:30"),  # belongs to the Market page
        ),
    )
    assert out.available and len(out.weeks) == 12
    assert [w.start.isoformat() for w in out.weeks][:2] == ["2026-12-07", "2026-12-14"]
    shown = {w.start.isoformat(): [e.name for e in w.events] for w in out.weeks if w.events}
    assert shown == {
        "2026-12-07": ["Nvidia"],
        "2026-12-14": ["United States: rate decision"],
        "2027-02-22": ["Interactive Brokers"],
    }
    nvidia = out.weeks[0].events[0]
    assert (nvidia.type, nvidia.isin, nvidia.source_url) == ("Earnings", NVIDIA, PAGE)
    assert round(nvidia.weight_pct or 0, 1) == 22.0 and nvidia.heavy
    small = out.weeks[11].events[0]
    assert round(small.weight_pct or 0, 1) == 0.5 and not small.heavy
    decision = out.weeks[1].events[0]
    # two in the afternoon in Washington is eight in the evening here
    assert (decision.day, decision.time) == (day("2026-12-16"), "20:00")
    assert (decision.type, decision.weight_pct, decision.isin) == ("Big picture", None, None)
    assert [n.name for n in out.not_announced] == ["AMD"]


def test_coming_up_has_the_dates_of_watched_companies_without_a_weight():
    out = briefing.coming_up(
        BOOK,
        brief(report(NVIDIA, "2026-12-09"), report(MICROSOFT, "2026-12-10"), report(TESLA, None)),
    )
    held, watched = out.weeks[0].events
    assert (held.name, held.watched) == ("Nvidia", False)
    assert (watched.name, watched.isin, watched.type) == ("Microsoft", MICROSOFT, "Earnings")
    assert (watched.watched, watched.weight_pct, watched.heavy) == (True, None, False)
    assert [(n.name, n.watched) for n in out.not_announced] == [("Tesla", True)]
    # the tile of a watched company's page reads the same stored date
    assert briefing.next_report(brief(report(MICROSOFT, "2026-12-10")), MICROSOFT).day == day(
        "2026-12-10"
    )


def test_at_a_weekend_coming_up_starts_with_the_week_ahead():
    sunday = Briefing(today=day("2026-12-06"), tz=TZ, dates=[report(NVIDIA, "2027-02-25")])
    out = briefing.coming_up(BOOK, sunday)
    assert out.weeks[0].start == day("2026-12-07")
    assert [e.name for e in out.weeks[11].events] == ["Nvidia"]


def test_a_date_that_has_passed_since_its_lookup_is_not_announced_again():
    out = briefing.coming_up(BOOK, brief(report(NVIDIA, "2026-12-08")))
    assert [n.name for n in out.not_announced] == ["Nvidia"]
    assert not any(w.events for w in out.weeks)
    passed = briefing.next_report(brief(report(NVIDIA, "2026-12-08")), NVIDIA)
    assert (passed.available, passed.day) == (True, None)


def test_before_the_first_lookup_the_blocks_are_not_available():
    assert not briefing.coming_up(BOOK, brief()).available
    assert not briefing.calendar(brief()).available
    assert not briefing.next_report(brief(), NVIDIA).available
    assert not briefing.news(BOOK, brief()).available


def test_the_next_report_of_a_position_is_a_date_not_announced_or_not_available():
    stored = brief(report(NVIDIA, "2027-02-25"), report(IBKR, None))
    firm = briefing.next_report(stored, NVIDIA)
    assert (firm.available, firm.day, firm.source_url) == (True, day("2027-02-25"), PAGE)
    open_ = briefing.next_report(stored, IBKR)
    assert (open_.available, open_.day, open_.source_url) == (True, None, None)
    assert not briefing.next_report(stored, FUND).available  # nothing is looked up for a fund


# --- the economy calendar ---


def test_the_calendar_lists_every_event_firm_dates_first_in_local_time():
    out = briefing.calendar(
        brief(
            economy("euro_rate_decision", "2026-12-17", "14:15"),
            economy("us_inflation", "2026-12-10", "08:30"),
            economy("us_rate_decision", "2026-12-08", "14:00"),  # passed since the lookup
            economy("us_unemployment", None),
            economy("euro_inflation", "2026-12-17"),  # a day without a time
        )
    )
    assert out.available
    assert [(r.id, r.day and r.day.isoformat(), r.time) for r in out.rows] == [
        ("us_inflation", "2026-12-10", "14:30"),
        ("euro_rate_decision", "2026-12-17", "14:15"),
        ("euro_inflation", "2026-12-17", None),
        ("us_rate_decision", None, None),
        ("us_unemployment", None, None),
        ("us_consumer_mood", None, None),  # never looked up: not announced either
    ]
    ecb = out.rows[1]
    assert (ecb.name, ecb.region, ecb.decision) == ("Rate decision", "Euro area", True)
    assert ecb.organisation == "European Central Bank" and ecb.source_url == PAGE
    assert out.rows[3].source_url is None


# --- news ---


def story(number: int, back: int, scope: NewsScope, *isins: str, topic: str | None = None) -> Story:
    published = dt.datetime.combine(TODAY - dt.timedelta(days=back), dt.time(15), tzinfo=TZ)
    link = f"https://www.news.example.com/{number}"
    return Story(
        number, published, f"Headline {number}", link, scope, topic, "What.", "Why.", isins
    )


STORIES = (
    story(1, 1, NewsScope.POSITIONS, NVIDIA),
    story(2, 2, NewsScope.EVERYTHING, topic="Rates"),
    story(3, 3, NewsScope.NONE),
    story(4, 4, NewsScope.POSITIONS, FUND, NVIDIA),
    story(5, 5, NewsScope.POSITIONS, "US0000000000"),  # about something sold since
    story(6, 15, NewsScope.POSITIONS, NVIDIA),  # too old
    story(7, 0, NewsScope.EVERYTHING, topic="Energy"),
)


def test_the_overview_shows_news_about_positions_and_about_everything_newest_first():
    out = briefing.news(BOOK, brief(stories=STORIES))
    assert out.available and [n.id for n in out.items] == [7, 1, 2, 4]
    energy, nvidia, _, both = out.items
    assert (energy.tag, energy.big_picture, energy.positions) == ("Energy", True, [])
    assert (nvidia.tag, nvidia.big_picture) == ("Company", False)
    assert [(p.isin, p.name) for p in nvidia.positions] == [(NVIDIA, "Nvidia")]
    assert (nvidia.what, nvidia.why, nvidia.title) == ("What.", "Why.", "Headline 1")
    assert (nvidia.link, nvidia.source) == ("https://www.news.example.com/1", "news.example.com")
    assert both.tag == "Fund" and [p.name for p in both.positions] == ["Gold miners ETF", "Nvidia"]
    assert [n.id for n in briefing.news(BOOK, brief(stories=STORIES), limit=2).items] == [7, 1]


def test_market_shows_only_what_affects_everything_and_a_position_only_its_own():
    stored = brief(stories=STORIES)
    assert [n.id for n in briefing.news(BOOK, stored, everything_only=True).items] == [7, 2]
    assert [n.id for n in briefing.news(BOOK, stored, isin=NVIDIA).items] == [1, 4]
    assert [n.id for n in briefing.news(BOOK, stored, isin=FUND).items] == [4]
    assert briefing.news(BOOK, stored, isin=IBKR).items == []


# --- from the database ---


async def test_the_briefing_is_what_the_two_jobs_stored(sessions, hold):
    await hold(NVIDIA, "Nvidia", "NVDA.US")
    now = dt.datetime(2026, 12, 9, 7, tzinfo=dt.UTC)
    async with sessions() as session:
        session.add(
            ComingDate(
                kind=DateKind.REPORT, subject=NVIDIA, day=day("2027-02-25"), time=None,
                source_url=PAGE, note=None, checked_at=now,
            )
        )  # fmt: skip
        session.add(
            ComingDate(
                kind=DateKind.ECONOMY, subject="us_inflation", day=None, time=None,
                source_url=None, note="Not announced", checked_at=now,
            )
        )  # fmt: skip
        linked = NewsItem(
            link="https://news.example.com/a", published_at=now, title="A", content="Text.",
            symbols=["NVDA.US"], fetched_for="NVDA.US", judged_at=now,
            scope=NewsScope.POSITIONS, what="It happened.", why="It matters.",
        )  # fmt: skip
        waiting = NewsItem(
            link="https://news.example.com/b", published_at=now, title="B", content="Text.",
            symbols=[], fetched_for="NVDA.US",
        )  # fmt: skip
        session.add_all([linked, waiting])
        await session.flush()
        session.add(NewsLink(news_id=linked.id, isin=NVIDIA))
        await session.commit()
        stored = await briefing.load(session, TODAY, TZ)

    assert sorted((c.kind, c.subject, c.day, c.source) for c in stored.dates) == [
        (DateKind.ECONOMY, "us_inflation", None, None),
        (DateKind.REPORT, NVIDIA, day("2027-02-25"), PAGE),
    ]
    (only,) = stored.stories  # an item nobody has decided about is not shown
    assert (only.title, only.scope, only.isins) == ("A", NewsScope.POSITIONS, (NVIDIA,))
    assert (only.what, only.why) == ("It happened.", "It matters.")
