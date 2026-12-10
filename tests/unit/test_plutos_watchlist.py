"""The watchlist: looking a ticker up, adding the listing picked, prices, the page and
news for it. EODHD is answered from hand-written samples (tests/unit/samples/eodhd)."""

import datetime as dt
import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from plutos import briefing, demo, jobs, watchlist
from plutos.claude import holdings
from plutos.collectors import eodhd, flex
from plutos.config import Settings
from plutos.db.models import Instrument, Kind, NewsScope, Price, Run, RunStatus, Watched
from plutos.portfolio import Paper, Portfolio, Watch
from plutos.runs import RunHandle
from plutos.secrets import SecretStore
from plutos.web.api import create_app

SAMPLES = Path(__file__).parent / "samples"
SAP = "DE0007164600"
MICROSOFT = "US5949181045"
NVIDIA = "US67066G1040"
OVERRIDES = {("US22788C1053", "IBIS"): "45C.F"}


def found(name: str) -> list[dict]:
    return json.loads((SAMPLES / "eodhd" / f"search_{name}.json").read_text())


@pytest.fixture
async def api(sessions, tmp_path, fake_eodhd) -> AsyncIterator[httpx.AsyncClient]:
    """The API with the EODHD key set and EODHD answered from the samples."""
    secrets = SecretStore(tmp_path)
    secrets.set("eodhd_api_key", fake_eodhd.key)
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend")
    app = create_app(settings, sessions, secrets, http=fake_eodhd.client)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://plutos.test") as client:
        yield client


async def refresh(sessions, fake) -> eodhd.Outcome:
    """One price refresh, as the worker runs it."""
    async with fake.client() as http:
        client = eodhd.Client(http, fake.key, RunHandle(1, jobs.PRICE_REFRESH))
        return await eodhd.refresh(sessions, client, OVERRIDES, with_history=True)


async def runs_of(sessions, job: str) -> list[Run]:
    async with sessions() as session:
        return list((await session.scalars(select(Run).where(Run.job == job))).all())


# --- which listings can be watched ---


def test_a_listing_can_be_watched_by_its_kind_and_exchange():
    listed = watchlist.candidates(found("SAP"), held=set(), watched=set())
    assert [(c.symbol, c.exchange, c.currency, c.why_not) for c in listed] == [
        ("SAP.XETRA", "Xetra", "EUR", None),
        ("SAP.US", "United States", "USD", None),
        ("SAP.F", "Frankfurt", "EUR", None),
        ("SAP.TO", "TO", "CAD", "Exchange not covered"),
        ("SAPA.LSE", "London", "GBX", "No ISIN at EODHD"),
        ("SAP-USD.CC", "CC", "USD", "Not a share or a fund"),
    ]
    assert (listed[0].ticker, listed[0].name, listed[0].isin) == ("SAP", "SAP SE", SAP)


def test_what_is_held_or_watched_already_cannot_be_added_again():
    listed = watchlist.candidates(found("SAP"), held={"US8030542042"}, watched={SAP})
    assert [c.why_not for c in listed[:3]] == [
        "On the watchlist",
        "In your positions",
        "On the watchlist",
    ]


# --- looking up and adding ---


async def test_a_lookup_names_the_listings_and_is_recorded_as_a_run(api, sessions, fake_eodhd):
    answer = await api.get("/api/watchlist/lookup", params={"words": "SAP"})
    assert answer.status_code == 200
    body = answer.json()
    assert body["words"] == "SAP"
    assert [c["symbol"] for c in body["listings"]][:2] == ["SAP.XETRA", "SAP.US"]
    assert fake_eodhd.paths("search") == ["SAP"]
    assert fake_eodhd.requests[0].url.params["limit"] == str(eodhd.LOOKUP_LIMIT)

    (run,) = await runs_of(sessions, jobs.TICKER_LOOKUP)
    assert (run.status, run.source, run.detail) == (RunStatus.OK, "eodhd", "SAP")
    assert (run.result, run.usage) == ("6 listings found", {"requests": 1})
    system = (await api.get("/api/system")).json()
    assert system["runs"][0]["label"] == "Ticker lookup, SAP"


async def test_a_name_is_looked_up_like_a_ticker_and_nothing_found_is_an_empty_list(
    api, fake_eodhd
):
    named = (await api.get("/api/watchlist/lookup", params={"words": "Microsoft"})).json()
    assert [c["symbol"] for c in named["listings"]] == ["MSFT.US", "MSF.XETRA", "MSF.F"]
    nothing = (await api.get("/api/watchlist/lookup", params={"words": "Nosuchname"})).json()
    assert nothing == {"words": "Nosuchname", "listings": []}
    for words in ("", "a/b", "x" * 41, "?key"):
        refused = await api.get("/api/watchlist/lookup", params={"words": words})
        assert refused.status_code == 422, words
    assert fake_eodhd.paths("search") == ["Microsoft", "Nosuchname"]


async def test_the_listing_picked_is_watched_and_priced_at_the_next_refresh(
    api, sessions, fake_eodhd
):
    added = await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    assert added.status_code == 201
    (row,) = added.json()["rows"]
    assert (row["name"], row["ticker"], row["exchange"], row["kind"]) == (
        "SAP SE", "SAP", "Xetra", "company",
    )  # fmt: skip
    assert (row["change_pct"], row["spark"]) == (None, [])  # no price yet

    # the listing was looked up again by its ISIN, and a price refresh is waiting
    assert fake_eodhd.paths("search") == [SAP]
    assert [r.status for r in await runs_of(sessions, jobs.PRICE_REFRESH)] == [RunStatus.QUEUED]
    (run,) = await runs_of(sessions, jobs.TICKER_LOOKUP)
    assert (run.status, run.detail, run.result) == (
        RunStatus.OK, "SAP.XETRA", "SAP SE added to the watchlist",
    )  # fmt: skip
    async with sessions() as session:
        paper = await session.get_one(Instrument, SAP)
        watched = await session.get_one(Watched, SAP)
    assert (paper.name, paper.kind, paper.main_symbol) == ("SAP SE", Kind.COMPANY, None)
    assert (watched.symbol, watched.exchange, watched.currency) == ("SAP.XETRA", "XETRA", "EUR")

    outcome = await refresh(sessions, fake_eodhd)
    assert eodhd.summary(outcome) == "2 symbols priced"  # the yardstick and SAP
    async with sessions() as session:
        days = (await session.scalars(select(Price.day).where(Price.symbol == "SAP.XETRA"))).all()
    assert (min(days), max(days), len(days)) == (dt.date(2026, 11, 20), dt.date(2026, 12, 4), 11)


async def test_the_page_of_a_watched_listing_shows_its_price_in_euros(api, sessions, fake_eodhd):
    await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    await refresh(sessions, fake_eodhd)
    # a fresh app: the loaded portfolio is reused for some seconds
    page = watchlist.page(await _book(sessions), SAP, "1M")
    assert page is not None
    assert (page.name, page.ticker, page.exchange, page.kind) == (
        "SAP SE", "SAP", "Xetra", Kind.COMPANY,
    )  # fmt: skip
    assert (page.price, page.priced_from) == (191.5, "SAP.XETRA")
    # eleven closes from 180 to 190, then the quote
    assert [p.value for p in page.points][:2] == [180.0, 181.0]
    assert page.points[-1].value == 191.5
    assert page.change_pct == pytest.approx((191.5 / 180 - 1) * 100)
    rows = watchlist.rows(await _book(sessions), "1M").rows
    assert rows[0].change_pct == pytest.approx(page.change_pct)
    assert rows[0].spark[-1] == 191.5

    missing = await api.get(f"/api/watchlist/{NVIDIA}")
    assert (missing.status_code, missing.json()) == (
        404, {"detail": "This is not on the watchlist."},
    )  # fmt: skip


async def _book(sessions) -> Portfolio:
    from plutos import portfolio

    async with sessions() as session:
        return await portfolio.load(session, dt.datetime.now(dt.UTC), ZoneInfo("Europe/Berlin"))


async def test_a_listing_abroad_keeps_the_main_listing_for_news(api, sessions, fake_eodhd):
    await api.post("/api/watchlist", json={"isin": MICROSOFT, "symbol": "MSF.XETRA"})
    await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    async with sessions() as session:
        paper = await session.get_one(Instrument, MICROSOFT)
    assert (paper.name, paper.main_symbol, paper.main_currency) == (
        "Microsoft Corporation", "MSFT.US", "USD",
    )  # fmt: skip

    # prices: the listing picked and the main listing, and the dollar for it
    async with sessions() as session:
        symbols, currencies = await eodhd.symbols_to_price(session)
    assert symbols == ["MSF.XETRA", "MSFT.US", "SAP.XETRA", "SPY.US"]
    assert currencies == {"USD"}

    # news: under the main listing, and under the listing picked where there is none
    fake_eodhd.requests.clear()
    async with fake_eodhd.client() as http:
        client = eodhd.Client(http, fake_eodhd.key, RunHandle(1, jobs.NEWS_COLLECT))
        outcome = await eodhd.collect_news(sessions, client)
    assert [r.url.params["s"] for r in fake_eodhd.requests] == ["MSFT.US", "SAP.XETRA"]
    assert eodhd.news_summary(outcome) == "2 symbols asked, 2 new items"

    # the news job gets both to choose from, by the ticker of the listing asked
    async with sessions() as session:
        followed = await holdings.followed(session)
    assert [(h.ticker, h.name, h.isin) for h in followed] == [
        ("SAP", "SAP SE", SAP),
        ("MSFT", "Microsoft Corporation", MICROSOFT),
    ]


@pytest.mark.parametrize(
    ("isin", "symbol", "why"),
    [
        (SAP, "SAP.US", "EODHD does not list this any more."),  # another paper's listing
        (SAP, "SAP.STU", "Exchange not covered"),
        (NVIDIA, "NVDA.US", "In your positions"),
    ],
)
async def test_a_listing_that_cannot_be_watched_is_refused_with_the_reason(
    api, sessions, fake_eodhd, hold, isin, symbol, why
):
    await hold(NVIDIA, "Nvidia", "NVDA.US")
    refused = await api.post("/api/watchlist", json={"isin": isin, "symbol": symbol})
    assert (refused.status_code, refused.json()) == (409, {"detail": why})
    async with sessions() as session:
        assert (await session.scalars(select(Watched))).all() == []
    (run,) = await runs_of(sessions, jobs.TICKER_LOOKUP)
    assert (run.status, run.result) == (RunStatus.OK, why)
    assert await runs_of(sessions, jobs.PRICE_REFRESH) == []


async def test_adding_twice_and_bad_input_are_refused(api, fake_eodhd):
    assert (await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})).is_success
    twice = await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    assert (twice.status_code, twice.json()) == (409, {"detail": "On the watchlist"})
    asked = len(fake_eodhd.requests)
    for body in (
        {"isin": "not-an-isin", "symbol": "SAP.XETRA"},
        {"isin": SAP, "symbol": "SAP"},
        {"isin": SAP, "symbol": "../secrets.XETRA"},
        {"isin": SAP},
    ):
        assert (await api.post("/api/watchlist", json=body)).status_code == 422, body
    assert len(fake_eodhd.requests) == asked  # bad input never reaches EODHD


async def test_something_watched_can_be_removed_again(api, sessions):
    await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    removed = await api.delete(f"/api/watchlist/{SAP}")
    assert (removed.status_code, removed.json()["rows"]) == (200, [])
    assert (await api.get("/api/watchlist")).json()["rows"] == []
    again = await api.delete(f"/api/watchlist/{SAP}")
    assert (again.status_code, again.json()) == (404, {"detail": "This is not on the watchlist."})
    async with sessions() as session:
        symbols, _ = await eodhd.symbols_to_price(session)
    assert symbols == ["SPY.US"]  # nothing is fetched for it any more


# --- it never counts into net worth ---


async def test_what_is_watched_never_counts_into_net_worth(api, sessions, fake_eodhd):
    async with sessions() as session:
        await flex.store(session, flex.parse((SAMPLES / "flex_report.xml").read_bytes()))
    await refresh(sessions, fake_eodhd)
    before = await _book(sessions)
    worth = before.live() or before.history()[-1]
    tickers = [h.ticker for h in await _held(sessions)]

    await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    await api.post("/api/watchlist", json={"isin": MICROSOFT, "symbol": "MSF.XETRA"})
    await refresh(sessions, fake_eodhd)

    after = await _book(sessions)
    assert sorted(after.watched) == [SAP, MICROSOFT]
    assert (after.live() or after.history()[-1]) == worth
    assert [h.ticker for h in await _held(sessions)] == tickers
    assert not {SAP, MICROSOFT} & set(after.papers)
    assert all(line.isin not in (SAP, MICROSOFT) for line in after.lines)
    body = (await api.get("/api/net-worth", params={"range": "All"})).json()
    assert body["summary"]["net_worth"] == 4539.74  # as before anything was watched


async def _held(sessions):
    async with sessions() as session:
        return await holdings.held(session)


async def test_something_watched_that_is_bought_becomes_a_position(api, sessions, hold):
    await api.post("/api/watchlist", json={"isin": MICROSOFT, "symbol": "MSF.XETRA"})
    assert sorted((await _book(sessions)).watched) == [MICROSOFT]
    async with sessions() as session:  # the broker's report would not add the paper again
        await session.delete(await session.get_one(Watched, MICROSOFT))
        await session.delete(await session.get_one(Instrument, MICROSOFT))
        await session.commit()
    await hold(MICROSOFT, "Microsoft", "MSFT.US")
    async with sessions() as session:
        session.add(Watched(isin=MICROSOFT, symbol="MSF.XETRA", exchange="XETRA", currency="EUR"))
        await session.commit()
    book = await _book(sessions)
    assert book.watched == {} and MICROSOFT in book.papers
    async with sessions() as session:
        assert [h.isin for h in await holdings.followed(session)] == [MICROSOFT]  # once


# --- keys and failures ---


async def test_without_a_key_nothing_is_asked(sessions, tmp_path, fake_eodhd):
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend")
    app = create_app(settings, sessions, SecretStore(tmp_path), http=fake_eodhd.client)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://plutos.test") as api:
        for answer in (
            await api.get("/api/watchlist/lookup", params={"words": "SAP"}),
            await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"}),
        ):
            assert (answer.status_code, answer.json()) == (
                409, {"detail": "No EODHD API key is set."},
            )  # fmt: skip
        assert (await api.get("/api/watchlist")).json() == {"range": "6M", "rows": []}
    assert fake_eodhd.requests == []
    assert await runs_of(sessions, jobs.TICKER_LOOKUP) == []


async def test_a_failed_lookup_is_worded_without_the_key(
    api, sessions, fake_eodhd, caplog, app_logging
):
    caplog.set_level(logging.DEBUG)
    fake_eodhd.status = 401
    refused = await api.get("/api/watchlist/lookup", params={"words": "SAP"})
    assert (refused.status_code, refused.json()) == (
        502, {"detail": "EODHD refused the key (HTTP status 401)."},
    )  # fmt: skip
    fake_eodhd.status = 429
    limited = await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    assert limited.json() == {"detail": "EODHD's request limit is reached (HTTP status 429)."}

    first, second = await runs_of(sessions, jobs.TICKER_LOOKUP)
    assert (first.status, second.status) == (RunStatus.FAILED, RunStatus.FAILED)
    shown = (await api.get("/api/system")).text
    for text in (refused.text, limited.text, shown, caplog.text, f"{first.error}{second.error}"):
        assert fake_eodhd.key not in text
    async with sessions() as session:
        assert (await session.scalars(select(Watched))).all() == []


# --- news ---


def test_news_about_something_watched_shows_on_its_page_only():
    tz = ZoneInfo("Europe/Berlin")
    today = dt.date(2026, 12, 6)
    book = Portfolio(now=dt.datetime(2026, 12, 6, 12, tzinfo=tz), tz=tz)
    book.papers[NVIDIA] = Paper(NVIDIA, "Nvidia", Kind.COMPANY, "NVDA.US", "USD")
    book.watched[SAP] = Watch(SAP, "SAP SE", Kind.COMPANY, "SAP.XETRA", "XETRA", "EUR", today)
    at = dt.datetime(2026, 12, 5, 8, tzinfo=dt.UTC)

    def story(number: int, *isins: str) -> briefing.Story:
        return briefing.Story(
            number, at, f"Item {number}", "https://news.example.com/item",
            NewsScope.POSITIONS, None, "What happened.", "Why it matters.", isins,
        )  # fmt: skip

    stored = briefing.Briefing(
        today=today, tz=tz, stories=[story(1, SAP), story(2, SAP, NVIDIA), story(3, NVIDIA)]
    )

    overview = briefing.news(book, stored)
    assert [row.id for row in overview.items] == [3, 2]  # nothing that is only about SAP
    page = briefing.news(book, stored, isin=SAP)
    assert [(row.id, row.tag, [p.name for p in row.positions]) for row in page.items] == [
        (2, "Company", ["Nvidia"]),
        (1, "Company", []),
    ]
    held_page = briefing.news(book, stored, isin=NVIDIA)
    assert [row.id for row in held_page.items] == [3, 2]


async def test_the_brief_of_a_watched_listing_says_not_available_before_the_news_job_ran(api):
    await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"})
    brief = (await api.get(f"/api/watchlist/{SAP}/brief")).json()
    assert brief["news"] == {"available": False, "items": []}
    # the dates job and the reads job have not run either
    assert brief["next_report"] == {"available": False, "day": None, "source_url": None}
    assert (brief["read"]["available"], brief["read"]["watched"]) == (False, True)
    assert (await api.get(f"/api/watchlist/{NVIDIA}/brief")).status_code == 404


# --- demo mode ---


async def test_demo_mode_shows_the_mockups_watchlist_and_changes_nothing(sessions, tmp_path):
    secrets = SecretStore(tmp_path)
    secrets.set("eodhd_api_key", "a-real-looking-made-up-key-0001")
    settings = Settings(data_dir=tmp_path, web_dir=tmp_path / "no-frontend", demo=True)

    def no_source() -> httpx.AsyncClient:
        pytest.fail("demo mode asks no source")

    app = create_app(settings, sessions, secrets, http=no_source)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://plutos.test") as api:
        rows = (await api.get("/api/watchlist", params={"range": "1M"})).json()["rows"]
        assert [(r["name"], r["ticker"], r["exchange"]) for r in rows] == [
            ("Microsoft", "MSFT", "United States"),
            ("ASML Holding", "ASML", "United States"),
            ("Tesla", "TSLA", "United States"),
        ]
        assert all(r["change_pct"] is not None and len(r["spark"]) > 5 for r in rows)
        page = (await api.get(f"/api/watchlist/{MICROSOFT}")).json()
        assert (page["name"], page["price"], page["priced_from"]) == ("Microsoft", 440.0, "MSFT.US")
        assert len(page["points"]) > 100
        brief = (await api.get(f"/api/watchlist/{MICROSOFT}/brief")).json()
        assert brief["news"]["items"] == []
        assert brief["next_report"]["day"] == "2027-01-26"
        assert brief["read"]["available"] and brief["read"]["watched"]
        assert brief["read"]["changed"]["revenue"] and len(brief["read"]["revenue_bars"]) == 8
        # the full read of a watched company is on the Reports page like any other
        read = (await api.get(f"/api/reports/{MICROSOFT}")).json()
        assert (read["name"], read["watched"], read["available"]) == ("Microsoft", True, True)
        lanes = (await api.get("/api/reports")).json()["lanes"]
        assert [(lane["name"], lane["share_pct"]) for lane in lanes if lane["watched"]] == [
            ("Microsoft", None),
            ("ASML Holding", None),
            ("Tesla", None),
        ]
        figures = (await api.get(f"/api/watchlist/{MICROSOFT}/figures")).json()
        assert figures["available"] and figures["blocks"][0]["title"] == "Growth"
        assert (await api.get(f"/api/watchlist/{SAP}/figures")).status_code == 404
        for refused in (
            await api.get("/api/watchlist/lookup", params={"words": "SAP"}),
            await api.post("/api/watchlist", json={"isin": SAP, "symbol": "SAP.XETRA"}),
            await api.delete(f"/api/watchlist/{MICROSOFT}"),
        ):
            assert refused.status_code == 409
            assert refused.json() == {
                "detail": "Demo mode shows sample data and cannot be changed."
            }
        # what is watched is not a position and not in net worth
        held = (await api.get("/api/positions")).json()["positions"]
        assert len(held) == 11 and "MSFT" not in [p["ticker"] for p in held]
    async with sessions() as session:
        assert await session.scalar(select(Run.id)) is None
    assert set(demo.portfolio().watched) == {MICROSOFT, "USN070592100", "US88160R1014"}
