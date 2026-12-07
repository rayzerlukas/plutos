"""The reads job: one read per company and quarter, in the fixed layout of the Reports
page.

Input is fixed: the results announcement and the quarterly (or annual) report of one
quarter, both from SEC EDGAR as plain text (`filing_texts`), and the list of the other
positions held. The model gets no tools. Output is `ReadLayout`.

What "proof by quote" means here (docs/build-plan.md, "Claude"): every statement and
every number of a read carries the exact words it came from and the document they stand
in. `check` looks each quote up in that document and rejects the read if one is not
there. An item the documents do not state has the status "not reported"; it carries no
quote and nothing is put in its place. Two more checks need no judgement and so are done
in code as well: the read's headline numbers must equal the figures the company tagged
at EDGAR for that quarter, and a connection may only name a position that is held.

A read that fails a check is not stored. The row then only records the try and the
reason, so the same quarter is not paid for again and again (`MAX_ATTEMPTS`).

A run does three things, in this order:

1. If requests are waiting at the Batch API and have finished, their answers are
   collected, checked and stored.
2. For every company whose latest quarter has both documents and no read yet, the read
   is written directly.
3. The seven quarters before that are read once through the Batch API, at half price:
   with the latest one the last eight quarters, which fill "Do they keep their word?".
   A quarter is handed to a batch only once.
"""

import datetime as dt
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plutos.claude import holdings
from plutos.claude.client import (
    BatchRequest,
    ClaudeClient,
    ClaudeError,
    Layout,
    NoMatch,
    read,
)
from plutos.claude.holdings import Holding
from plutos.db.models import (
    ClaudeBatch,
    CompanyFigure,
    Filing,
    FilingKind,
    FilingText,
    Kind,
    Read,
)
from plutos.errors import JobError
from plutos.runs import RunHandle

JOB = "report_reads"
MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 24000
MIN_QUOTE = 12
"""A quote shorter than this (letters and digits) proves nothing."""
MAX_CHARS = 2_500_000
"""Both documents together; beyond this they do not fit one request."""
TOLERANCE = 0.006
"""Reports state millions with one decimal: a headline number may be this far (as a
share) from EDGAR's tagged figure."""
MAX_ATTEMPTS = 2
PAST_QUARTERS = 7
"""With the latest quarter: the last eight."""
RESULTS_WITHIN = dt.timedelta(days=100)
"""A results announcement belongs to a quarter if it came out within this time after
the quarter's last day."""

Status = Literal["reported", "not reported"]
Doc = Literal["release", "report"]


class Statement(Layout):
    text: str
    quote: str
    doc: Doc


class Number(Layout):
    status: Status
    value: float
    quote: str
    doc: Doc


class Span(Layout):
    """A range: from `low` to `high`."""

    status: Status
    low: float
    high: float
    quote: str
    doc: Doc


class Words(Layout):
    status: Status
    text: str
    quote: str
    doc: Doc


class YearAgo(Layout):
    status: Status
    value: float


class Segment(Layout):
    name: str
    revenue: float
    year_ago: YearAgo
    quote: str
    doc: Doc


class Customers(Layout):
    status: Status
    largest_pct: float
    three_largest_pct: float
    quote: str
    doc: Doc


class OneOff(Layout):
    label: str
    amount: float
    quote: str
    doc: Doc


class Figures(Layout):
    revenue: Number
    gross_profit: Number
    operating_income: Number
    net_income: Number
    eps_diluted: Number
    research: Number
    cash: Number


class Guidance(Layout):
    revenue: Span
    gross_margin: Span


class Outlook(Layout):
    full_year: Words
    demand: Words
    costs: Words
    spending: Words
    risks: Words
    changed: Words


class Connection(Layout):
    ticker: str
    tie: str
    quote: str
    doc: Doc


class ReadLayout(Layout):
    verdict: Statement
    figures: Figures
    segments: list[Segment]
    customers: Customers
    one_offs: list[OneOff]
    guidance: Guidance
    outlook: Outlook
    reading: list[Statement]
    connections: list[Connection]


TAGGED: dict[str, str] = {
    "revenue": "revenue",
    "gross_profit": "gross_profit",
    "operating_income": "operating_income",
    "net_income": "net_income",
    "eps_diluted": "eps",
    "research": "research",
    "cash": "cash",
}
"""A headline number of the read and the figure of `plutos.collectors.edgar.FIGURES` it
is held against."""

SYSTEM = """\
You read one company's quarterly results for the page of a private investor who holds \
its shares. You get two documents from SEC EDGAR: the results announcement ("release") \
and the quarterly or annual report ("report"). Fill the fixed layout from these two \
documents and from nothing else.

Rules for every field:
- Use nothing you know from elsewhere. Where the documents do not state an item, its \
status is "not reported": then value, low and high are 0 and text and quote are empty. \
Never estimate and never calculate a figure the documents do not state themselves.
- Every statement and every number carries "quote": the exact words it comes from, \
copied character for character from one passage of one document, about 5 to 40 words, \
without omissions and without "...". "doc" names the document the words stand in: \
"release" or "report". For a number, quote the sentence or the table row that states it.
- Figures are for the single quarter that ended on the date given, as reported under the \
accounting rules (GAAP or IFRS). Not adjusted ("non-GAAP") figures and not the sum since \
the start of the year. In an annual report the quarter's own figures often stand only in \
the release.
- Money is in whole units of the reporting currency: "$39.3 billion" is 39300000000. \
Percentages are plain numbers: 72.4% is 72.4.
- Plain English, short sentences. No advice to buy, sell or hold, and no forecast of the \
share price.

The fields:
- verdict: one sentence saying what the quarter showed.
- figures: revenue; gross_profit; operating_income; net_income (the part that belongs to \
the company's shareholders); eps_diluted; research (research and development expense); \
cash (cash and cash equivalents at the end of the quarter).
- segments: the quarter's revenue by business as the company reports it, each with the \
same quarter a year ago if the same table states it. An empty list if the company \
reports no split.
- customers: the share of the quarter's revenue that came from the largest customer and \
from the three largest together, in percent, if the documents state it.
- one_offs: items the company itself calls unusual or one-time in this quarter (a \
restructuring, a write-down, a settlement, a gain on a sale), each with its amount, \
negative for a charge. An empty list if there are none.
- guidance: the ranges the company gives for the next quarter: revenue, and gross margin \
in percent, both as reported. A single number with "plus or minus" becomes low and \
high. If the company gives only adjusted figures or none, the status is "not reported".
- outlook: one or two sentences each, in the company's own sense: full_year (what it \
says about the full year), demand (what it expects from customers and orders), costs \
(what it expects to spend and to keep), spending (plans for factories, data centres, \
hiring, buybacks), risks (the two or three it puts first), changed (what it says \
differently from the quarter before, only where the documents say so themselves).
- reading: three or four sentences in this order: what happened in the quarter; what is \
behind it according to the company; what that changes for someone who holds the shares \
(facts only: growth, margins, cash, commitments).
- connections: other positions from the list given that these documents name as a \
customer, supplier, competitor or partner: the ticker as in the list, the tie in a few \
words ("makes its chips"), and the quote. An empty list if none is named."""


class Rejected(ClaudeError):
    """A read that matched the layout but failed a check in code."""


_TYPOGRAPHIC = (
    ("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'),
    ("\u2013", "-"), ("\u2014", "-"),
)  # fmt: skip


def squash(text: str) -> str:
    """Text without what a copy may change: spacing, table bars, typographic quotes and
    dashes, upper and lower case."""
    for found, plain in _TYPOGRAPHIC:
        text = text.replace(found, plain)
    return re.sub(r"[\s|]+", " ", text.replace("\xa0", " ")).strip().lower()


def quotes_of(node: Any, found: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
    """Every (quote, doc) of a read. An item with the status "not reported" has none."""
    found = [] if found is None else found
    if isinstance(node, dict):
        if node.get("status") == "not reported":
            return found
        if isinstance(node.get("quote"), str):
            found.append((node["quote"], str(node.get("doc"))))
        for value in node.values():
            quotes_of(value, found)
    elif isinstance(node, list):
        for value in node:
            quotes_of(value, found)
    return found


def _short(quote: str) -> str:
    quote = " ".join(quote.split())
    return quote if len(quote) <= 80 else quote[:77] + "..."


def check(
    answer: ReadLayout,
    documents: dict[str, str],
    tagged: dict[str, float],
    others: set[str],
) -> None:
    """The checks in code; raises `Rejected` at the first that fails.

    `documents` are the two texts by name ("release", "report"), `tagged` the figures the
    company tagged at EDGAR for the quarter (by the names of `TAGGED`), `others` the
    tickers of the other positions held.
    """
    if not answer.verdict.text.strip() or not 3 <= len(answer.reading) <= 4:
        raise Rejected("The read does not have a verdict and three or four sentences.")
    squashed = {name: squash(text) for name, text in documents.items()}
    for quote, doc in quotes_of(answer.model_dump()):
        wanted = squash(quote)
        if len(re.sub(r"[^a-z0-9]", "", wanted)) < MIN_QUOTE:
            raise Rejected(f"A quote is too short to prove anything: “{_short(quote)}”")
        if wanted not in squashed.get(doc, ""):
            raise Rejected(f"A quote is not in the document it names: “{_short(quote)}”")
    for connection in answer.connections:
        if connection.ticker.strip().upper() not in others:
            raise Rejected("A connection names a position that is not held.")
    for name, figure in TAGGED.items():
        number: Number = getattr(answer.figures, name)
        official = tagged.get(figure)
        if number.status != "reported" or official is None:
            continue
        if abs(number.value - official) > max(TOLERANCE * abs(official), 0.005):
            raise Rejected(
                f"The read's {name.replace('_', ' ')} differs from the figure the company "
                "tagged at SEC EDGAR for the quarter."
            )


# --- what to read ---


@dataclass(frozen=True)
class Quarter:
    isin: str
    period_end: dt.date
    results: str
    """Accession number of the results announcement."""
    release: str
    """File name of the announcement itself (exhibit 99)."""
    report: str
    document: str

    @property
    def request_id(self) -> str:
        return f"{self.isin}_{self.period_end:%Y%m%d}"


def quarters(filings: list[Filing]) -> list[Quarter]:
    """The quarters of one company that can be read, newest first: a report and the
    results announcement that came out within 100 days after the quarter's last day."""
    reports = sorted(
        (f for f in filings if f.kind is FilingKind.REPORT and f.period and f.document),
        key=lambda f: (f.period, f.filed),
        reverse=True,
    )
    results = sorted(
        (f for f in filings if f.kind is FilingKind.RESULTS and f.exhibit), key=lambda f: f.filed
    )
    out: list[Quarter] = []
    for report in reports:
        assert report.period is not None and report.document is not None
        if any(q.period_end == report.period for q in out):
            continue  # an amended report: the first filed one is kept
        period = report.period
        release = next((r for r in results if period < r.filed <= period + RESULTS_WITHIN), None)
        if release is None or release.exhibit is None:
            continue
        out.append(
            Quarter(
                report.isin, report.period, release.accession, release.exhibit,
                report.accession, report.document,
            )
        )  # fmt: skip
    return out


def content(
    holding: Holding, quarter: Quarter, others: list[Holding], texts: dict[str, str]
) -> str:
    """The request's text: the company, the quarter, the other positions, the documents."""
    listed = "\n".join(f"{h.ticker}: {h.name}" for h in others if h.ticker) or "(none)"
    return (
        f"Company: {holding.name} ({holding.ticker})\n"
        f"Quarter ended: {quarter.period_end.isoformat()}\n\n"
        f"Other positions held:\n{listed}\n\n"
        f"<release>\n{texts['release']}\n</release>\n\n"
        f"<report>\n{texts['report']}\n</report>"
    )


Fetch = Callable[[str, str, str], Awaitable[str | None]]
"""Fetches a filing's document as text: (EDGAR number, accession number, file name)."""


async def _text(
    sessions: async_sessionmaker[AsyncSession], fetch: Fetch, cik: str, accession: str, name: str
) -> str | None:
    """A document's text: what is stored, else fetched from EDGAR and stored."""
    async with sessions() as session:
        stored = await session.get(FilingText, (accession, name))
        if stored is not None:
            return stored.text
    text = await fetch(cik, accession, name)
    if not text:
        return None
    async with sessions() as session:
        await session.merge(FilingText(accession=accession, document=name, text=text))
        await session.commit()
    return text


async def _texts(
    sessions: async_sessionmaker[AsyncSession], fetch: Fetch, cik: str, quarter: Quarter
) -> dict[str, str] | None:
    release = await _text(sessions, fetch, cik, quarter.results, quarter.release)
    report = await _text(sessions, fetch, cik, quarter.report, quarter.document)
    if not release or not report:
        return None
    if len(release) + len(report) > MAX_CHARS:
        raise Rejected("The two documents are too long for one request.")
    return {"release": release, "report": report}


async def _tagged(session: AsyncSession, quarter: Quarter) -> dict[str, float]:
    rows = await session.execute(
        select(CompanyFigure.figure, CompanyFigure.value).where(
            CompanyFigure.isin == quarter.isin, CompanyFigure.period_end == quarter.period_end
        )
    )
    return {figure: float(value) for figure, value in rows.all()}


async def _record(
    sessions: async_sessionmaker[AsyncSession],
    quarter: Quarter,
    now: dt.datetime,
    layout: ReadLayout | None,
    error: str | None,
) -> None:
    async with sessions() as session:
        row = await session.get(Read, (quarter.isin, quarter.period_end))
        if row is None:
            row = Read(isin=quarter.isin, period_end=quarter.period_end, attempts=0)
            session.add(row)
        row.results_accession = quarter.results
        row.report_accession = quarter.report
        row.layout = layout.model_dump() if layout is not None else None
        row.model = MODEL
        row.written_at = now
        row.attempts = (row.attempts or 0) + 1
        row.error = error
        await session.commit()


@dataclass
class Outcome:
    written: list[str] = field(default_factory=list)
    """What was read and stored: "Nvidia (26 Oct 2026)"."""
    rejected: list[str] = field(default_factory=list)
    """What was read and not stored, with the reason."""
    submitted: int = 0
    """Quarters handed to the Batch API in this run."""
    waiting: bool = False
    """A batch is still being worked on."""


def _label(holding: Holding, quarter: Quarter) -> str:
    end = quarter.period_end
    return f"{holding.name} ({end.day} {end:%b %Y})"


async def _judge(
    sessions: async_sessionmaker[AsyncSession],
    holding: Holding,
    others: list[Holding],
    quarter: Quarter,
    texts: dict[str, str],
    answer: Callable[[], Awaitable[ReadLayout]],
    now: dt.datetime,
    outcome: Outcome,
) -> None:
    """Take one answer, check it and store the read or the reason there is none."""
    label = _label(holding, quarter)
    try:
        layout = await answer()
        async with sessions() as session:
            tagged = await _tagged(session, quarter)
        check(layout, texts, tagged, {h.ticker for h in others if h.ticker})
    except ClaudeError as error:
        await _record(sessions, quarter, now, None, str(error))
        outcome.rejected.append(f"{label}: {error}")
        return
    await _record(sessions, quarter, now, layout, None)
    outcome.written.append(label)


async def _collect(
    sessions: async_sessionmaker[AsyncSession],
    client: ClaudeClient,
    run: RunHandle,
    batch: ClaudeBatch,
    companies: dict[str, Holding],
    plans: dict[str, list[Quarter]],
    now: dt.datetime,
    outcome: Outcome,
) -> None:
    answers = await client.collect(run, batch.id, batch.model)
    for request_id in batch.requests:
        isin = request_id.split("_", 1)[0]
        holding = companies.get(isin)
        quarter = next((q for q in plans.get(isin, []) if q.request_id == request_id), None)
        if holding is None or quarter is None:
            continue  # sold since
        async with sessions() as session:
            release = await session.get(FilingText, (quarter.results, quarter.release))
            report = await session.get(FilingText, (quarter.report, quarter.document))
        if release is None or report is None:
            continue
        message = answers.get(request_id)

        async def answer(message: Any = message) -> ReadLayout:
            if message is None:
                raise NoMatch("The Batch API returned no answer for this request.")
            return read(message, ReadLayout)

        others = [h for h in companies.values() if h.isin != isin]
        texts = {"release": release.text, "report": report.text}
        await _judge(sessions, holding, others, quarter, texts, answer, now, outcome)
    async with sessions() as session:
        row = await session.get(ClaudeBatch, batch.id)
        if row is not None:
            row.collected_at = now
            await session.commit()


async def run_job(
    sessions: async_sessionmaker[AsyncSession],
    client: ClaudeClient,
    run: RunHandle,
    fetch: Fetch,
    now: dt.datetime,
) -> Outcome:
    outcome = Outcome()
    async with sessions() as session:
        held = await holdings.held(session)
        companies = {h.isin: h for h in held if h.kind is Kind.COMPANY and h.cik}
        plans: dict[str, list[Quarter]] = {}
        for isin in companies:
            filed = (await session.scalars(select(Filing).where(Filing.isin == isin))).all()
            plans[isin] = quarters(list(filed))
        tried = {(r.isin, r.period_end): r for r in (await session.scalars(select(Read))).all()}
        batches = (await session.scalars(select(ClaudeBatch).where(ClaudeBatch.job == JOB))).all()
    batched = {request_id for batch in batches for request_id in batch.requests}
    waiting = next((b for b in batches if b.collected_at is None), None)

    # 1. answers of a batch that has finished
    if waiting is not None:
        if await client.ended(waiting.id):
            await _collect(sessions, client, run, waiting, companies, plans, now, outcome)
            waiting = None
        else:
            outcome.waiting = True

    # what follows sends requests: not once the month's cap is reached. (Answers of a
    # batch are collected all the same: they are paid for when the batch is worked on.)
    await client.allowed(run)

    # 2. the latest quarter of each company, directly
    for isin, holding in companies.items():
        if not plans[isin]:
            continue
        quarter = plans[isin][0]
        before = tried.get((isin, quarter.period_end))
        if before is not None and (before.layout is not None or before.attempts >= MAX_ATTEMPTS):
            continue
        if quarter.request_id in batched:
            continue
        assert holding.cik is not None
        others = [h for h in held if h.isin != isin]
        try:
            texts = await _texts(sessions, fetch, holding.cik, quarter)
        except Rejected as error:
            await _record(sessions, quarter, now, None, str(error))
            outcome.rejected.append(f"{_label(holding, quarter)}: {error}")
            continue
        if texts is None:
            continue  # EDGAR does not have a document yet: the next run looks again

        async def answer(
            holding: Holding = holding,
            quarter: Quarter = quarter,
            others: list[Holding] = others,
            texts: dict[str, str] = texts,
        ) -> ReadLayout:
            return await client.ask(
                run,
                model=MODEL,
                layout=ReadLayout,
                system=SYSTEM,
                content=content(holding, quarter, others, texts),
                max_tokens=MAX_TOKENS,
            )

        await _judge(sessions, holding, others, quarter, texts, answer, now, outcome)

    # 3. the quarters before, once, through the Batch API
    if waiting is None and not outcome.waiting:
        requests: list[BatchRequest] = []
        for isin, holding in companies.items():
            assert holding.cik is not None
            others = [h for h in held if h.isin != isin]
            for quarter in plans[isin][1 : 1 + PAST_QUARTERS]:
                if (isin, quarter.period_end) in tried or quarter.request_id in batched:
                    continue
                try:
                    texts = await _texts(sessions, fetch, holding.cik, quarter)
                except Rejected:
                    continue
                if texts is None:
                    continue
                requests.append(
                    BatchRequest(
                        quarter.request_id, SYSTEM, content(holding, quarter, others, texts)
                    )
                )
        if requests:
            batch_id = await client.submit(
                run, model=MODEL, layout=ReadLayout, requests=requests, max_tokens=MAX_TOKENS
            )
            async with sessions() as session:
                session.add(
                    ClaudeBatch(
                        id=batch_id,
                        job=JOB,
                        model=MODEL,
                        submitted_at=now,
                        requests={r.id: True for r in requests},
                    )
                )
                await session.commit()
            outcome.submitted = len(requests)

    if outcome.rejected and not outcome.written and not outcome.submitted:
        raise JobError("No read stored. " + " · ".join(outcome.rejected))
    return outcome


def summary(outcome: Outcome) -> str:
    """The run's line for the System page."""
    parts: list[str] = []
    if outcome.written:
        parts.append(
            f"{len(outcome.written)} read{'' if len(outcome.written) == 1 else 's'} written: "
            + ", ".join(outcome.written)
        )
    if outcome.rejected:
        parts.append("not stored: " + " · ".join(outcome.rejected))
    if outcome.submitted:
        parts.append(f"{outcome.submitted} earlier quarters handed to the Batch API")
    if outcome.waiting:
        parts.append("earlier quarters still at the Batch API")
    return " · ".join(parts) or "Nothing new to read"
