"""News: the collector on EODHD's sample answers, and the news job with a fake Claude
whose verdicts are written here by hand."""

import datetime as dt
import json
from typing import Any

import pytest
from sqlalchemy import select

from plutos import jobs
from plutos.claude import news
from plutos.claude.client import ClaudeClient, NoMatch
from plutos.collectors import eodhd
from plutos.db.models import Kind, NewsItem, NewsLink, NewsScope, RunStatus
from plutos.runs import RunHandle

NOW = dt.datetime(2026, 12, 7, 7, 10, tzinfo=dt.UTC)
NVIDIA = "US67066G1040"
ALPHABET = "US02079K3059"
EODHD_KEY = "made-up-eodhd-key-0123456789abcdef"  # the one the stand-in accepts

FORECAST = "Sample chip maker lifts its forecast after record data centre orders"
ROUND_UP = "Wall Street round-up: indexes close higher, chip makers and cloud names lead"
FED = "Federal Reserve holds its rate and signals one cut next year"
CONTRACT = "Alphabet's cloud unit signs a ten-year contract with a European bank"


@pytest.fixture
async def held(hold):
    await hold(NVIDIA, "Nvidia", "NVDA.US")
    await hold(ALPHABET, "Alphabet", "GOOGL.US")
    await hold("FR0000000001", "A gold fund", "GDX.PA", Kind.FUND)  # EODHD has no news for it


async def collect(sessions, fake_eodhd) -> tuple[eodhd.NewsOutcome, RunHandle]:
    run = RunHandle(1, jobs.NEWS_COLLECT)
    async with fake_eodhd.client() as http:
        outcome = await eodhd.collect_news(sessions, eodhd.Client(http, EODHD_KEY, run))
    return outcome, run


async def items(sessions) -> dict[str, NewsItem]:
    async with sessions() as session:
        rows = (await session.scalars(select(NewsItem))).all()
    return {row.title: row for row in rows}


async def links(sessions) -> dict[str, list[str]]:
    """The positions each item is linked to, by title."""
    async with sessions() as session:
        rows = await session.execute(
            select(NewsItem.title, NewsLink.isin).join(NewsLink, NewsLink.news_id == NewsItem.id)
        )
        out: dict[str, list[str]] = {}
        for title, isin in rows.all():
            out.setdefault(title, []).append(isin)
    return out


# --- the collector ---


async def test_the_collector_stores_each_item_once(sessions, held, fake_eodhd):
    outcome, run = await collect(sessions, fake_eodhd)

    assert eodhd.news_summary(outcome) == "3 symbols asked, 4 new items · no news for: GDX.PA"
    stored = await items(sessions)
    # the round-up came under both symbols; items without an address or a time are left out
    assert set(stored) == {FORECAST, ROUND_UP, FED, CONTRACT}
    contract = stored[CONTRACT]
    assert contract.published_at == dt.datetime(2026, 12, 6, 12, tzinfo=dt.UTC)
    assert contract.symbols == ["GOOGL.US", "GOOG.US"]
    assert (contract.fetched_for, contract.judged_at, contract.scope) == ("GOOGL.US", None, None)
    assert [r.url.params["s"] for r in fake_eodhd.requests] == ["GDX.PA", "GOOGL.US", "NVDA.US"]
    assert run.usage == {"requests": 3}

    again, _ = await collect(sessions, fake_eodhd)
    assert eodhd.news_summary(again) == "3 symbols asked, 0 new items · no news for: GDX.PA"
    assert len(await items(sessions)) == 4


async def test_the_collector_as_a_job_keeps_the_key_out_of_the_run(
    held, fake_eodhd, fake_anthropic, claude_context, work
):
    ctx = await claude_context(fake_anthropic(), http=fake_eodhd.client)
    row = await work(ctx, jobs.NEWS_COLLECT)
    assert (row.status, row.source) == (RunStatus.OK, "eodhd")
    assert row.result == "3 symbols asked, 4 new items · no news for: GDX.PA"
    assert EODHD_KEY not in f"{row.result}{row.error}{row.usage}"

    fake_eodhd.status = 401
    refused = await work(ctx, jobs.NEWS_COLLECT)
    assert (refused.status, refused.error) == (
        RunStatus.FAILED, "EODHD refused the key (HTTP status 401).",
    )  # fmt: skip


# --- the checks in code ---


def verdict(item: int | str, about=(), everything="no", topic="none", what="", why="") -> dict:
    return {
        "id": str(item), "about": list(about), "everything": everything, "topic": topic,
        "what": what, "why": why,
    }  # fmt: skip


def check(*verdicts: dict, ids=(1, 2), tickers=("NVDA", "GOOGL")) -> dict[int, news.Decision]:
    return news.check(news.Answer(items=list(verdicts)), list(ids), set(tickers))


def test_an_item_is_about_positions_about_everything_or_about_nothing():
    decided = check(
        verdict(1, ["nvda"], what="It lifted its forecast.", why="Orders came early."),
        verdict(2, [], "yes", "Rates", "The Fed held.", "Rates move every share."),
        verdict(3),
        ids=(1, 2, 3),
    )
    assert decided[1] == news.Decision(
        NewsScope.POSITIONS, ("NVDA",), None, "It lifted its forecast.", "Orders came early."
    )
    assert decided[2].scope is NewsScope.EVERYTHING and decided[2].topic == "Rates"
    assert decided[3] == news.Decision(NewsScope.NONE, (), None, None, None)


@pytest.mark.parametrize(
    ("verdicts", "why"),
    [
        ([verdict(1)], "every news item exactly once"),  # one left out
        ([verdict(1), verdict(1)], "every news item exactly once"),  # one twice
        ([verdict(1), verdict(2), verdict(7)], "every news item exactly once"),  # one invented
        ([verdict(1, ["MSFT"], what="a", why="b"), verdict(2)], "not on the list"),
        ([verdict(1, ["NVDA"], what="It rose."), verdict(2)], "what happened or why"),
        ([verdict(1, [], "yes", "none", "a", "b"), verdict(2)], "no topic"),
    ],
)
def test_an_answer_that_fails_a_check_does_not_match(verdicts, why):
    with pytest.raises(NoMatch, match=why):
        check(*verdicts)


# --- a run ---


class Desk:
    """Claude for the news job: answers every item of a request by its title."""

    def __init__(self, layout_answer) -> None:
        self._layout = layout_answer
        self.by_title: dict[str, dict[str, Any]] = {}
        self.requests: list[list[dict[str, Any]]] = []

    def __call__(self, request: dict[str, Any]) -> Any:
        asked = request["messages"][0]["content"]
        rows = json.loads(asked.split("News items:\n", 1)[1])
        self.requests.append(rows)
        return self._layout(
            {"items": [{**verdict(r["id"]), **self.by_title.get(r["title"], {})} for r in rows]},
            input_tokens=30_000,
            output_tokens=900,
        )


@pytest.fixture
def desk(layout_answer) -> Desk:
    desk = Desk(layout_answer)
    desk.by_title = {
        FORECAST: {
            "about": ["NVDA"],
            "what": "Nvidia raised its revenue forecast for the current quarter.",
            "why": "Two large customers brought purchases forward.",
        },
        # names Nvidia and Alphabet among the day's movers: about neither
        ROUND_UP: {},
        FED: {
            "everything": "yes",
            "topic": "Rates",
            "what": "The Federal Reserve left its rate unchanged and signalled one cut.",
            "why": "Fewer cuts than expected weigh on all share prices.",
        },
        CONTRACT: {
            "about": ["GOOGL"],
            "what": "Alphabet's cloud unit signed a ten-year contract with a bank.",
            "why": "It adds long-term revenue to the cloud business.",
        },
    }
    return desk


async def judge(sessions, fake, now=NOW) -> tuple[news.Outcome, RunHandle]:
    run = RunHandle(2, jobs.NEWS_LINK)
    outcome = await news.run_job(sessions, ClaudeClient(fake), run, now)
    return outcome, run


async def test_a_run_links_each_item_to_the_positions_it_is_really_about(
    sessions, held, fake_eodhd, fake_anthropic, desk
):
    await collect(sessions, fake_eodhd)
    fake = fake_anthropic(desk)

    outcome, run = await judge(sessions, fake)

    assert news.summary(outcome) == "4 items read: 2 about a position, 1 about the whole market"
    assert await links(sessions) == {FORECAST: [NVIDIA], CONTRACT: [ALPHABET]}
    stored = await items(sessions)
    assert stored[FORECAST].scope is NewsScope.POSITIONS
    assert stored[FORECAST].what == "Nvidia raised its revenue forecast for the current quarter."
    assert stored[FORECAST].why == "Two large customers brought purchases forward."
    assert (stored[FED].scope, stored[FED].topic) == (NewsScope.EVERYTHING, "Rates")
    assert all(row.judged_at == NOW for row in stored.values())

    # one request on the cheapest model, without tools, in the fixed layout
    (call,) = fake.messages.calls
    assert call["model"] == "claude-haiku-5-5" and "tools" not in call
    assert call["output_config"]["format"]["type"] == "json_schema"
    asked = call["messages"][0]["content"]
    assert "NVDA: Nvidia (company)" in asked and "GDX: A gold fund (fund)" in asked
    assert run.usage["input_tokens"] == 30_000  # far below the 100,000 that cost five times

    # nothing is asked twice
    again, _ = await judge(sessions, fake_anthropic(desk))
    assert news.summary(again) == "No new items"
    assert len(desk.requests) == 1


async def test_an_item_that_only_mentions_a_holding_in_passing_is_linked_to_nothing(
    sessions, held, fake_eodhd, fake_anthropic, desk
):
    await collect(sessions, fake_eodhd)
    stored = await items(sessions)
    # the vendor files the round-up under both holdings
    assert {"NVDA.US", "GOOGL.US"} <= set(stored[ROUND_UP].symbols)

    fake = fake_anthropic(desk)
    await judge(sessions, fake)

    # Claude does not get the vendor's tags, only the item itself
    asked = fake.messages.calls[0]["messages"][0]["content"]
    assert "symbols" not in asked and "AMD.US" not in asked and "MARKETS" not in asked
    round_up = (await items(sessions))[ROUND_UP]
    assert (round_up.scope, round_up.what, round_up.why) == (NewsScope.NONE, None, None)
    assert ROUND_UP not in await links(sessions)


async def add_items(sessions, count: int, published: dt.datetime) -> None:
    async with sessions() as session:
        session.add_all(
            NewsItem(
                link=f"https://news.example.com/item-{published:%d}-{n}",
                published_at=published - dt.timedelta(minutes=n),
                title=f"Item {published:%d}-{n}",
                content="x" * 10_000,
                symbols=[],
                fetched_for="NVDA.US",
            )
            for n in range(count)
        )
        await session.commit()


async def test_items_go_in_chunks_of_twenty_with_their_text_cut(
    sessions, held, fake_anthropic, desk
):
    await add_items(sessions, 45, NOW - dt.timedelta(hours=1))
    await add_items(sessions, 3, NOW - dt.timedelta(days=4))  # too old to be new

    outcome, _ = await judge(sessions, fake_anthropic(desk))

    assert [len(rows) for rows in desk.requests] == [20, 20, 5]
    assert all(len(row["text"]) == 6000 for rows in desk.requests for row in rows)
    assert outcome.judged == 45
    stored = await items(sessions)
    assert sum(row.judged_at is None for row in stored.values()) == 3


async def test_a_chunk_whose_answer_cannot_be_used_stores_nothing(
    sessions, held, fake_anthropic, desk, message, layout_answer
):
    await add_items(sessions, 25, NOW - dt.timedelta(hours=1))
    answers = [
        message(text="", stop_reason="refusal"),  # the first twenty: declined
        desk,  # the other five: fine
    ]
    fake = fake_anthropic(
        lambda request: (a := answers.pop(0)) and (a(request) if a is desk else a)
    )

    outcome, _ = await judge(sessions, fake)

    assert (outcome.judged, outcome.failed) == (5, 20)
    assert news.summary(outcome).endswith("no usable answer for 20")
    stored = await items(sessions)
    assert sum(row.judged_at is None for row in stored.values()) == 20

    # the twenty wait for the next run; an answer that leaves one out is no better
    def one_short(request: dict[str, Any]) -> Any:
        full = json.loads(desk(request).content[0].text)
        return layout_answer({"items": full["items"][1:]})

    with pytest.raises(NoMatch, match="exactly once"):
        await judge(sessions, fake_anthropic(one_short))
    assert sum(row.judged_at is None for row in (await items(sessions)).values()) == 20


async def test_a_link_to_something_that_is_not_held_stores_nothing(
    sessions, held, fake_eodhd, fake_anthropic, desk
):
    await collect(sessions, fake_eodhd)
    desk.by_title[ROUND_UP] = {"about": ["MSFT"], "what": "Shares rose.", "why": "It rose too."}
    with pytest.raises(NoMatch, match="not on the list"):
        await judge(sessions, fake_anthropic(desk))
    assert await links(sessions) == {}
    assert all(row.judged_at is None for row in (await items(sessions)).values())


async def test_the_job_through_the_worker(
    sessions, held, fake_eodhd, fake_anthropic, desk, claude_context, work
):
    await collect(sessions, fake_eodhd)
    async with sessions() as session:  # the job goes by the real clock
        for row in (await session.scalars(select(NewsItem))).all():
            row.published_at = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
        await session.commit()
    fake = fake_anthropic(desk)
    row = await work(await claude_context(fake, on=("news_job",)), jobs.NEWS_LINK)
    assert row.status is RunStatus.OK
    assert row.result == "4 items read: 2 about a position, 1 about the whole market"
    assert (row.model, row.usage["requests"]) == ("claude-haiku-5-5", 1)
    assert row.cost_usd and fake.closed
