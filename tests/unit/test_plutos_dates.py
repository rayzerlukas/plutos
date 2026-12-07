"""The dates job: a firm date with its source, or "not announced". Claude is a fake
client; what it "finds" is written here by hand."""

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import select

from plutos import jobs
from plutos.claude import dates
from plutos.claude.client import ClaudeClient, Found, NoMatch
from plutos.claude.dates import DateAnswer
from plutos.db.models import ComingDate, DateKind, Kind, RunStatus
from plutos.runs import RunHandle

TODAY = dt.date(2026, 12, 7)
NOW = dt.datetime(2026, 12, 7, 6, 20, tzinfo=dt.UTC)
NVIDIA = "US67066G1040"
ALPHABET = "US02079K3059"
OWN_SITES = ("sample-chips.example", "investor.sample-chips.example")
SITES = (*OWN_SITES, *dates.WIRES)
"""Where a company's date may come from: its own site and the three release services."""
WIRE_PAGE = "https://www.businesswire.com/news/home/20261201000000/en/Sample-Chips-Sets-Date"
EVENTS_PAGE = "https://investor.sample-chips.example/events"
FED_PAGE = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"

NOTHING = {"found": "not announced", "date": "", "time": "", "source": ""}


def announced(date: str, source: str, time: str = "") -> dict[str, str]:
    return {"found": "announced", "date": date, "time": time, "source": source}


class Web:
    """Claude for the dates job. `say` fixes, for the date whose request holds `mark`,
    what the search returns and what the second request answers. Every other date is
    "not announced"."""

    def __init__(self, search_answer, layout_answer) -> None:
        self._search, self._layout = search_answer, layout_answer
        self.said: dict[str, tuple[Any, Any]] = {}

    def say(self, mark: str, pages: list[str], answer: Any, text: str = "Found it.") -> None:
        self.said[mark] = (self._search(text, pages), answer)

    def __call__(self, request: dict[str, Any]) -> Any:
        asked = request["messages"][0]["content"]
        found, answer = next(
            (said for mark, said in self.said.items() if mark in asked),
            (self._search("Not announced.", []), NOTHING),
        )
        if "tools" in request:
            return found
        return self._layout(answer) if isinstance(answer, dict) else answer


@pytest.fixture
def web(search_answer, layout_answer) -> Web:
    return Web(search_answer, layout_answer)


@pytest.fixture
async def held(hold):
    await hold(NVIDIA, "Nvidia", "NVDA.US", cik="0001045810", website=",".join(OWN_SITES))
    await hold(ALPHABET, "Alphabet", "GOOGL.US", cik="0001652044")  # EDGAR names no site
    await hold("US92189F1066", "A gold fund", "GDX.US", Kind.FUND)


async def look(sessions, fake_anthropic, web) -> tuple[dates.Outcome, RunHandle, Any]:
    fake = fake_anthropic(web)
    run = RunHandle(1, jobs.DATES_LOOKUP)
    client = ClaudeClient(fake)
    outcome = await dates.run_job(sessions, client, run, NOW, TODAY)
    return outcome, run, fake


async def stored(sessions) -> dict[str, ComingDate]:
    async with sessions() as session:
        rows = (await session.scalars(select(ComingDate))).all()
    return {row.subject: row for row in rows}


# --- the checks in code ---


def judge(answer: dict[str, str], pages: list[str], sites=SITES) -> dates.Finding:
    return dates.judge(DateAnswer(**answer), Found("text", tuple(pages)), sites, TODAY)


def test_a_future_date_on_the_organisations_own_site_counts():
    finding = judge(announced("2027-02-24", EVENTS_PAGE, "14:20"), [EVENTS_PAGE])
    assert finding == dates.Finding(dt.date(2027, 2, 24), dt.time(14, 20), EVENTS_PAGE)


@pytest.mark.parametrize(
    "page",
    [
        WIRE_PAGE,
        "https://www.prnewswire.com/news-releases/sample-chips-sets-date-302000000.html",
        "https://www.globenewswire.com/news-release/2026/12/01/3000000/0/en/Sample-Chips.html",
    ],
)
def test_a_companys_date_in_a_release_on_one_of_the_three_services_counts(page):
    finding = judge(announced("2027-02-24", page), [page])
    assert (finding.day, finding.source, finding.note) == (dt.date(2027, 2, 24), page, None)


def test_the_release_services_are_exactly_three():
    assert dates.WIRES == ("businesswire.com", "prnewswire.com", "globenewswire.com")


def test_an_event_of_the_calendar_counts_on_its_organisations_site_only():
    finding = judge(announced("2026-12-09", WIRE_PAGE), [WIRE_PAGE], ("federalreserve.gov",))
    assert (finding.day, finding.note) == (None, dates.NOT_ACCEPTED)


@pytest.mark.parametrize("date", ["2026-11-17", "2026-12-07", "2025-02-24"])
def test_a_date_that_is_not_in_the_future_is_not_announced(date):
    finding = judge(announced(date, EVENTS_PAGE), [EVENTS_PAGE])
    assert (finding.day, finding.source, finding.note) == (None, None, dates.IN_THE_PAST)


@pytest.mark.parametrize(
    "source",
    [
        "https://www.marketcalendar.example/nvda/earnings",  # another party's calendar
        "https://finance.yahoo.example/news/sample-chips-sets-date",  # a copy of the release
        "https://www.accesswire.example/sample-chips-sets-date",  # a fourth release service
        "https://businesswire.com.copies.example/sample-chips",  # a look-alike of a service
        "https://investor.sample-chips.example.dates.example/events",  # a look-alike host
        "https://notsample-chips.example/events",
        "investor.sample-chips.example/events",  # not an address
        "",
    ],
)
def test_a_date_from_a_foreign_address_is_not_announced(source):
    finding = judge(announced("2027-02-24", source), [source, EVENTS_PAGE])
    assert (finding.day, finding.source, finding.note) == (None, None, dates.NOT_ACCEPTED)


def test_an_address_the_search_did_not_return_is_not_believed():
    other = "https://investor.sample-chips.example/made-up-page"
    finding = judge(announced("2027-02-24", other), [EVENTS_PAGE])
    assert finding.note == dates.NOT_ACCEPTED
    # the same page written slightly differently is the same page
    finding = judge(
        announced("2027-02-24", EVENTS_PAGE + "/"), [EVENTS_PAGE.replace("s://", "://")]
    )
    assert finding.day == dt.date(2027, 2, 24)


def test_not_announced_stays_not_announced():
    assert judge(NOTHING, []) == dates.Finding(note=dates.NOT_ANNOUNCED)


@pytest.mark.parametrize("date", ["24 February 2027", "2027-02-30", ""])
def test_an_unreadable_date_is_an_answer_that_does_not_match(date):
    with pytest.raises(NoMatch):
        judge(announced(date, EVENTS_PAGE), [EVENTS_PAGE])


def test_a_site_with_a_path_covers_only_that_path():
    site = ("ec.europa.eu/eurostat",)
    assert dates.on_site("https://ec.europa.eu/eurostat/news/release-calendar", site)
    assert not dates.on_site("https://ec.europa.eu/commission/presscorner", site)
    assert dates.on_site("https://www.bls.gov/schedule/news_release/cpi.htm", ("bls.gov",))
    assert not dates.on_site("ftp://www.bls.gov/schedule", ("bls.gov",))


def test_the_calendar_asks_only_the_offices_whose_series_plutos_shows():
    assert [e.id for e in dates.EVENTS] == [
        "us_rate_decision", "us_inflation", "us_unemployment", "us_consumer_mood",
        "euro_rate_decision", "euro_inflation",
    ]  # fmt: skip
    assert all("://" not in e.site and not e.site.startswith("www.") for e in dates.EVENTS)


# --- a run ---


async def test_a_run_stores_firm_dates_with_their_source_and_the_rest_as_not_announced(
    sessions, held, fake_anthropic, web
):
    web.say("Nvidia", [EVENTS_PAGE], announced("2027-02-24", EVENTS_PAGE))
    web.say("Federal Open Market", [FED_PAGE], announced("2026-12-09", FED_PAGE, "14:00"))

    outcome, run, fake = await look(sessions, fake_anthropic, web)

    rows = await stored(sessions)
    assert set(rows) == {NVIDIA, ALPHABET, *dates.EVENT}
    nvidia = rows[NVIDIA]
    assert (nvidia.kind, nvidia.day, nvidia.source_url) == (
        DateKind.REPORT, dt.date(2027, 2, 24), EVENTS_PAGE,
    )  # fmt: skip
    assert (nvidia.time, nvidia.note, nvidia.checked_at) == (None, None, NOW)
    fed = rows["us_rate_decision"]
    assert (fed.kind, fed.day, fed.time) == (DateKind.ECONOMY, dt.date(2026, 12, 9), dt.time(14))
    assert fed.source_url == FED_PAGE
    inflation = rows["us_inflation"]
    assert (inflation.day, inflation.source_url, inflation.note) == (None, None, "Not announced")
    assert dates.summary(outcome) == (
        "2 report dates: 1 firm, 1 not announced · 6 economy dates: 1 firm, 5 not announced"
    )

    # two requests per date on the cheapest model: a search on the sites that count, then
    # the layout
    assert len(fake.messages.calls) == 16
    assert {call["model"] for call in fake.messages.calls} == {"claude-haiku-5-5"}
    first = next(i for i, c in enumerate(fake.messages.calls) if "Nvidia" in str(c["messages"]))
    search, layout = fake.messages.calls[first], fake.messages.calls[first + 1]
    # a company: its own site and the three release services, and nothing else
    assert search["tools"][0]["allowed_domains"] == [*OWN_SITES, *dates.WIRES]
    assert (
        "businesswire.com, prnewswire.com, globenewswire.com" in (search["messages"][0]["content"])
    )
    # a company for which EDGAR names no site: the release services only
    alphabet = next(c for c in fake.messages.calls if "Alphabet" in str(c["messages"]))
    assert alphabet["tools"][0]["allowed_domains"] == list(dates.WIRES)
    assert search["tools"][0]["type"].startswith("web_search_")
    assert "Today is 2026-12-07" in search["messages"][0]["content"]
    assert "tools" not in layout and layout["output_config"]["format"]["type"] == "json_schema"
    assert EVENTS_PAGE in layout["messages"][0]["content"]
    fed_search = next(c for c in fake.messages.calls if "Federal Open" in str(c["messages"]))
    assert fed_search["tools"][0]["allowed_domains"] == ["federalreserve.gov"]
    assert run.usage["web_search_requests"] == 8
    assert run.cost_usd


async def test_a_watched_company_gets_its_date_like_one_held(
    sessions, held, watch, fake_anthropic, web
):
    amd = "US0079031078"
    await watch(amd, "AMD", "AMD.US", cik="0000002488", website="ir.amd.example")
    await watch("IE00B4L5Y983", "A watched fund", "IWDA.US", Kind.FUND)
    page = "https://ir.amd.example/events"
    web.say("AMD", [page], announced("2027-02-02", page))

    outcome, _, fake = await look(sessions, fake_anthropic, web)

    rows = await stored(sessions)
    assert set(rows) == {NVIDIA, ALPHABET, amd, *dates.EVENT}  # nothing for a fund
    assert (rows[amd].kind, rows[amd].day, rows[amd].source_url) == (
        DateKind.REPORT, dt.date(2027, 2, 2), page,
    )  # fmt: skip
    search = next(c for c in fake.messages.calls if "AMD" in str(c["messages"]))
    assert search["tools"][0]["allowed_domains"] == ["ir.amd.example", *dates.WIRES]
    assert dates.summary(outcome).startswith("3 report dates: 1 firm, 2 not announced")


async def test_a_date_in_the_past_is_stored_as_not_announced(sessions, held, fake_anthropic, web):
    web.say("Nvidia", [EVENTS_PAGE], announced("2026-11-17", EVENTS_PAGE))
    await look(sessions, fake_anthropic, web)
    row = (await stored(sessions))[NVIDIA]
    assert (row.day, row.source_url, row.note) == (None, None, dates.IN_THE_PAST)


async def test_a_date_from_a_foreign_address_is_stored_as_not_announced(
    sessions, held, fake_anthropic, web
):
    foreign = "https://www.marketcalendar.example/nvda/earnings"
    web.say("Nvidia", [foreign], announced("2027-02-24", foreign))
    await look(sessions, fake_anthropic, web)
    row = (await stored(sessions))[NVIDIA]
    assert (row.day, row.source_url, row.note) == (None, None, dates.NOT_ACCEPTED)


async def test_an_answer_that_cannot_be_used_stores_nothing_for_that_date(
    sessions, held, fake_anthropic, web, message
):
    web.say("Nvidia", [EVENTS_PAGE], announced("2027-02-24", EVENTS_PAGE))
    await look(sessions, fake_anthropic, web)

    # a week later: no layout for Nvidia, a declined answer for the Fed
    web.say("Nvidia", [EVENTS_PAGE], message(text="The date is 24 February."))
    web.say("Federal Open Market", [FED_PAGE], message(text="", stop_reason="refusal"))
    later = NOW + dt.timedelta(days=7)
    fake = fake_anthropic(web)
    run = RunHandle(2, jobs.DATES_LOOKUP)
    outcome = await dates.run_job(sessions, ClaudeClient(fake), run, later, TODAY)

    rows = await stored(sessions)
    assert outcome.failed == ["Nvidia", "Federal Reserve"]
    # what was stored before stays as it was; the others were looked up again
    assert (rows[NVIDIA].day, rows[NVIDIA].checked_at) == (dt.date(2027, 2, 24), NOW)
    assert rows["us_rate_decision"].checked_at == NOW
    assert rows["us_inflation"].checked_at == later
    assert dates.summary(outcome).endswith("no usable answer: Nvidia, Federal Reserve")


async def test_a_run_without_a_single_usable_answer_fails(sessions, held, fake_anthropic, message):
    fake = fake_anthropic(lambda request: message(text="", stop_reason="refusal"))
    with pytest.raises(jobs.JobError, match="declined"):
        await dates.run_job(
            sessions, ClaudeClient(fake), RunHandle(1, jobs.DATES_LOOKUP), NOW, TODAY
        )
    assert await stored(sessions) == {}


async def test_the_job_through_the_worker(held, fake_anthropic, web, claude_context, work):
    soon = dt.date.today() + dt.timedelta(days=60)  # the job goes by the real clock
    web.say("Nvidia", [EVENTS_PAGE], announced(soon.isoformat(), EVENTS_PAGE))
    fake = fake_anthropic(web)
    row = await work(await claude_context(fake, on=("dates_job",)), jobs.DATES_LOOKUP)
    assert row.status is RunStatus.OK
    assert row.result is not None and row.result.startswith("2 report dates: 1 firm")
    assert (row.source, row.model) == ("claude", "claude-haiku-5-5")
    assert row.usage["requests"] == 16 and row.cost_usd
    assert fake.closed
