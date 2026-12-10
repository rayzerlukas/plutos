"""The news job: which positions a news item is really about, what happened and why it
matters.

Input is what the news collector stored (`plutos.collectors.eodhd.collect_news`): the
items of the last days that nobody has decided about yet. They go to the cheapest model
in chunks of about 20, so that a request stays far below 100,000 tokens (above that the
model costs five times as much). The vendor's own ticker tags are not passed on: they
name every company an item mentions, and the point of the job is to tell a subject from
a passing mention.

The job gets no tools, only the items and the list of what is held or watched. The
answer has the fixed layout `Answer` and is checked here before anything is stored
(`check`): every item of the chunk answered exactly once, and only tickers of the list.
A chunk whose answer was declined or does not pass stores nothing; its items wait for
the next run.
"""

import datetime as dt
import json
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos.claude import holdings
from plutos.claude.client import ClaudeClient, ClaudeError, Layout, NoMatch
from plutos.claude.holdings import Holding
from plutos.db.models import NewsItem, NewsLink, NewsScope
from plutos.runs import RunHandle

MODEL = "claude-haiku-5-5"
CHUNK = 20
TEXT_MAX = 6000
"""Characters of an item's text that are passed on. 20 items of this length are about
35,000 tokens."""
WINDOW = dt.timedelta(days=3)
"""Older items are not decided about any more: news that old is not shown as new."""
MAX_ITEMS = 200
"""Items per run, newest first."""
MAX_TOKENS = 12000

Topic = Literal[
    "Rates", "Prices", "Jobs", "Currencies", "Energy", "Trade", "Politics", "Other", "none"
]


class Verdict(Layout):
    id: str
    about: list[str]
    """Tickers of the positions the item is really about; empty if none."""
    everything: Literal["yes", "no"]
    """Whether the item is about something that moves the whole market."""
    topic: Topic
    what: str
    why: str


class Answer(Layout):
    items: list[Verdict]


SYSTEM = """\
You sort news items for the page of a private investor. You get the positions held \
or watched (ticker, name, kind) and a list of news items (id, date, title, text). Decide for each \
item, from the item alone:

- about: the tickers of the positions the item is really about. That is the case when \
the company, the fund or Bitcoin itself is the subject, or when the item reports something that \
directly changes its business: a customer, supplier, competitor or authority acting on \
it. A position that is only mentioned in passing, in a list of tickers, as a comparison \
or inside a round-up of the market is not what the item is about. Use only tickers from \
the list of positions. Leave it empty if the item is about none of them.
- everything: "yes" if the item is about something that moves the whole market: a \
central bank's decision, figures on prices or jobs, currencies, energy prices, trade \
rules. Otherwise "no".
- topic: for an item with everything "yes" one of Rates, Prices, Jobs, Currencies, \
Energy, Trade, Politics, Other. Otherwise "none".
- what: what happened, in one plain sentence.
- why: why it matters for the positions named, or for the market if everything is \
"yes", in one plain sentence. Leave it empty if about is empty and everything is "no".

Answer every item exactly once, under its id. State nothing the item does not say. \
Give no advice and no forecast of a price."""


@dataclass(frozen=True)
class Item:
    id: int
    published_at: dt.datetime
    title: str
    content: str


def content(items: list[Item], held: list[Holding]) -> str:
    """The request's text: what is held, then the items."""
    positions = "\n".join(f"{h.ticker}: {h.name} ({h.kind.value})" for h in held if h.ticker)
    rows = [
        {
            "id": str(item.id),
            "date": item.published_at.date().isoformat(),
            "title": item.title,
            "text": item.content[:TEXT_MAX],
        }
        for item in items
    ]
    items_json = json.dumps(rows, ensure_ascii=False)
    return f"Positions held or watched:\n{positions}\n\nNews items:\n{items_json}"


@dataclass(frozen=True)
class Decision:
    scope: NewsScope
    about: tuple[str, ...]
    topic: str | None
    what: str | None
    why: str | None


def check(answer: Answer, ids: list[int], tickers: set[str]) -> dict[int, Decision]:
    """The checks in code. Raises `NoMatch` unless every item is answered exactly once,
    only held tickers are named and every item that is shown says what and why."""
    given = [verdict.id for verdict in answer.items]
    if sorted(given) != sorted(str(i) for i in ids):
        raise NoMatch("Claude did not answer every news item exactly once.")
    out: dict[int, Decision] = {}
    for verdict in answer.items:
        about = tuple(dict.fromkeys(t.strip().upper() for t in verdict.about))
        if not set(about) <= tickers:
            raise NoMatch("Claude linked a news item to a ticker that is not on the list.")
        if about:
            scope, topic = NewsScope.POSITIONS, None
        elif verdict.everything == "yes":
            scope, topic = NewsScope.EVERYTHING, verdict.topic
            if topic == "none":
                raise NoMatch("Claude named no topic for a news item about the market.")
        else:
            out[int(verdict.id)] = Decision(NewsScope.NONE, (), None, None, None)
            continue
        what, why = verdict.what.strip(), verdict.why.strip()
        if not what or not why:
            raise NoMatch("Claude left out what happened or why it matters.")
        out[int(verdict.id)] = Decision(scope, about, topic, what, why)
    return out


@dataclass
class Outcome:
    judged: int = 0
    linked: int = 0
    """Items that are about at least one position."""
    everything: int = 0
    failed: int = 0
    """Items of chunks whose answer could not be used."""


async def _waiting(session: AsyncSession, now: dt.datetime) -> list[Item]:
    rows = await session.execute(
        select(NewsItem.id, NewsItem.published_at, NewsItem.title, NewsItem.content)
        .where(NewsItem.judged_at.is_(None), NewsItem.published_at >= now - WINDOW)
        .order_by(NewsItem.published_at.desc(), NewsItem.id.desc())
        .limit(MAX_ITEMS)
    )
    return [Item(*row) for row in rows.all()]


async def _store(
    session: AsyncSession, decisions: dict[int, Decision], isin_of: dict[str, str],
    now: dt.datetime,
) -> None:  # fmt: skip
    for item_id, decision in decisions.items():
        row = await session.get(NewsItem, item_id)
        if row is None:
            continue
        row.judged_at = now
        row.scope = decision.scope
        row.topic = decision.topic
        row.what = decision.what
        row.why = decision.why
        await session.execute(delete(NewsLink).where(NewsLink.news_id == item_id))
        session.add_all(NewsLink(news_id=item_id, isin=isin_of[t]) for t in decision.about)
    await session.commit()


async def run_job(
    sessions: async_sessionmaker[AsyncSession],
    client: ClaudeClient,
    run: RunHandle,
    now: dt.datetime,
) -> Outcome:
    """Decide about the waiting items, chunk by chunk."""
    outcome = Outcome()
    async with sessions() as session:
        held = [h for h in await holdings.followed(session) if h.ticker]
        waiting = await _waiting(session, now)
    isin_of = {h.ticker: h.isin for h in held if h.ticker}
    last_error: ClaudeError | None = None
    for start in range(0, len(waiting), CHUNK):
        chunk = waiting[start : start + CHUNK]
        try:
            answer = await client.ask(
                run,
                model=MODEL,
                layout=Answer,
                system=SYSTEM,
                content=content(chunk, held),
                max_tokens=MAX_TOKENS,
            )
            decisions = check(answer, [item.id for item in chunk], set(isin_of))
        except ClaudeError as error:
            outcome.failed += len(chunk)
            last_error = error
            continue
        async with sessions() as session:
            await _store(session, decisions, isin_of, now)
        outcome.judged += len(decisions)
        outcome.linked += sum(d.scope is NewsScope.POSITIONS for d in decisions.values())
        outcome.everything += sum(d.scope is NewsScope.EVERYTHING for d in decisions.values())
    if last_error is not None and not outcome.judged:
        raise last_error
    return outcome


def summary(outcome: Outcome) -> str:
    """The run's line for the System page."""
    if not outcome.judged and not outcome.failed:
        return "No new items"
    text = (
        f"{outcome.judged} item{'' if outcome.judged == 1 else 's'} read: "
        f"{outcome.linked} about a position, {outcome.everything} about the whole market"
    )
    if outcome.failed:
        text += f" · no usable answer for {outcome.failed}"
    return text
