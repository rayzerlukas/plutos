"""The reads job: proof by quote. The two documents are written by hand
(`samples/edgar/document_*.htm`), Claude is a fake client, and the read it "writes" is
written here by hand from those documents."""

import copy
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from plutos import briefing, jobs, portfolio, reports
from plutos.claude import reads
from plutos.claude.client import ClaudeClient
from plutos.claude.reads import ReadLayout, Rejected
from plutos.collectors import edgar
from plutos.db.models import ClaudeBatch, Filing, FilingKind, FilingText, Read, RunStatus
from plutos.runs import RunHandle

SAMPLES = Path(__file__).parent / "samples" / "edgar"
NOW = dt.datetime(2026, 12, 7, 6, 0, tzinfo=dt.UTC)
NVIDIA = "US67066G1040"
ALPHABET = "US02079K3059"
QUARTER = dt.date(2026, 7, 26)
B = 1_000_000_000

RELEASE = edgar.to_text((SAMPLES / "document_nvda-20260826xex99-1.htm").read_text())
REPORT = edgar.to_text((SAMPLES / "document_nvda-20260726.htm").read_text())
DOCUMENTS = {"release": RELEASE, "report": REPORT}
TAGGED = {
    "revenue": 54.0 * B, "gross_profit": 40.5 * B, "operating_income": 32.4 * B,
    "net_income": 27.0 * B, "eps": 1.12, "research": 5.4 * B, "cash": 22.0 * B,
}  # fmt: skip
"""What the sample company tagged at EDGAR for the quarter."""


def said(text: str, quote: str, doc: str = "release") -> dict[str, Any]:
    return {"text": text, "quote": quote, "doc": doc}


def number(value: float, quote: str, doc: str = "release") -> dict[str, Any]:
    return {"status": "reported", "value": value, "quote": quote, "doc": doc}


def words(text: str, quote: str, doc: str = "report") -> dict[str, Any]:
    return {"status": "reported", "text": text, "quote": quote, "doc": doc}


def span(low: float, high: float, quote: str) -> dict[str, Any]:
    return {"status": "reported", "low": low, "high": high, "quote": quote, "doc": "release"}


def segment(name: str, revenue: float, year_ago: float, quote: str) -> dict[str, Any]:
    return {
        "name": name, "revenue": revenue * B,
        "year_ago": {"status": "reported", "value": year_ago * B},
        "quote": quote, "doc": "report",
    }  # fmt: skip


NO_NUMBER = {"status": "not reported", "value": 0, "quote": "", "doc": "release"}
NO_SPAN = {"status": "not reported", "low": 0, "high": 0, "quote": "", "doc": "release"}
NO_WORDS = {"status": "not reported", "text": "", "quote": "", "doc": "release"}

GOOD: dict[str, Any] = {
    "verdict": said(
        "Revenue rose 59% on a year ago to a record $54.0 billion.",
        "Record quarterly revenue of $54.0 billion, up 13% from the previous quarter and up "
        "59% from a year ago",
    ),
    "figures": {
        "revenue": number(54.0 * B, "Revenue | $54,000 | $48,000 | $34,000"),
        "gross_profit": number(40.5 * B, "Gross profit | $40,500 | $35,500 | $24,800"),
        "operating_income": number(32.4 * B, "Operating income | 32,400 | 19,000", "report"),
        "net_income": number(27.0 * B, "Net income | $27,000 | $23,500 | $16,000"),
        "eps_diluted": number(1.12, "GAAP earnings per diluted share were $1.12"),
        "research": number(5.4 * B, "Research and development | 5,400 | 4,100", "report"),
        "cash": number(
            22.0 * B,
            "Cash and cash equivalents were $22,000 million as of July 26, 2026.",
            "report",
        ),
    },
    "segments": [
        segment("Data Center", 47, 33, "Data Center | $ | 47,000 | $ | 33,000"),
        segment("Gaming", 5, 4.8, "Gaming | 5,000 | 4,800"),
        segment("Automotive and other", 2, 2.2, "Automotive and other | 2,000 | 2,200"),
    ],
    "customers": {
        "status": "reported",
        "largest_pct": 21,
        "three_largest_pct": 48,
        "quote": "One direct customer accounted for 21% of total revenue and our three largest "
        "direct customers together accounted for 48% of total revenue",
        "doc": "report",
    },
    "one_offs": [
        {
            "label": "Closing a design site",
            "amount": -0.3 * B,
            "quote": "recorded a restructuring charge of $300 million, which we do not expect "
            "to recur",
            "doc": "report",
        }
    ],
    "guidance": {
        "revenue": span(
            56.84 * B, 59.16 * B, "Revenue is expected to be $58.0 billion, plus or minus 2%."
        ),
        "gross_margin": span(
            74.5, 75.5, "GAAP gross margin is expected to be between 74.5% and 75.5%."
        ),
    },
    "outlook": {
        "full_year": words(
            "Revenue is expected to grow faster than the year before.",
            "For the full fiscal year we expect revenue to grow faster than in fiscal year 2026.",
        ),
        "demand": words(
            "Demand for data centre systems is expected to stay above supply all year.",
            "The company expects demand for its data center systems to exceed supply through "
            "the end of the fiscal year.",
            "release",
        ),
        "costs": words(
            "Operating expenses are to grow in the mid-teens percent as it hires engineers.",
            "We expect operating expenses to grow in the mid-teens percent for the full fiscal "
            "year as we hire engineers.",
        ),
        "spending": words(
            "About $1.6 billion next quarter, mostly test equipment and its own data centres.",
            "Capital expenditures are expected to be approximately $1.6 billion, mostly for "
            "test equipment and our own data centers.",
            "release",
        ),
        "risks": words(
            "Few customers carry much of the revenue; export controls may limit sales to China.",
            "We depend on a small number of customers for a large share of our revenue",
        ),
        "changed": words(
            "Supply is now expected to stay short for two quarters longer.",
            "we now expect supply to stay short for two quarters longer",
        ),
    },
    "reading": [
        said(
            "Revenue was $54.0 billion, 59% more than a year ago.",
            "of $54.0 billion, up 13% from the previous quarter and up 59% from a year ago",
        ),
        said(
            "The company puts it down to large cloud providers buying more of its systems.",
            "Data Center revenue grew because large cloud providers",
            "report",
        ),
        said(
            "Nearly half of revenue comes from three customers.",
            "our three largest direct customers together accounted for 48% of total revenue",
            "report",
        ),
    ],
    "connections": [
        {
            "ticker": "GOOGL",
            "tie": "buys its systems",
            "quote": "large cloud providers, including Alphabet Inc., bought more of our "
            "accelerated computing systems",
            "doc": "report",
        }
    ],
}


def changed(**paths: Any) -> dict[str, Any]:
    """`GOOD` with some places replaced: `changed(figures__revenue=...)`."""
    out = copy.deepcopy(GOOD)
    for path, value in paths.items():
        *way, last = path.split("__")
        node = out
        for step in way:
            node = node[int(step) if step.isdigit() else step]
        node[int(last) if last.isdigit() else last] = value
    return out


def check(answer: dict[str, Any], others=("GOOGL",), tagged=TAGGED) -> None:
    reads.check(ReadLayout.model_validate(answer), DOCUMENTS, tagged, set(others))


# --- the layout ---


def _objects(schema: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            found.append(schema)
        for value in schema.values():
            found.extend(_objects(value))
    elif isinstance(schema, list):
        for value in schema:
            found.extend(_objects(value))
    return found


def test_the_layout_has_no_optional_field_and_no_alternative():
    """Structured outputs allow only a few optional fields and unions; the read's layout
    has none: an absent item is the value "not reported", never a missing field."""
    schema = reads.ReadLayout.model_json_schema()
    text = json.dumps(schema)
    assert "anyOf" not in text and "oneOf" not in text and '"null"' not in text
    objects = _objects(schema)
    assert len(objects) > 10
    for found in objects:
        assert sorted(found["required"]) == sorted(found["properties"])
        assert found["additionalProperties"] is False


def test_the_read_written_by_hand_passes_every_check():
    check(GOOD)
    assert len(reads.quotes_of(GOOD)) == 25


# --- proof by quote ---


def test_a_quote_may_differ_in_spacing_bars_case_and_typographic_marks():
    assert reads.squash("Revenue |  $54,000 |\n$48,000") == "revenue $54,000 $48,000"
    # the document has a curly apostrophe, a long dash and a hard space
    check(
        changed(
            verdict__quote="Sample Chips' outlook for the third quarter of fiscal 2027 is as "
            "follows:",
            reading__0__quote="Aug. 26, 2026 - Sample Chips Corporation today reported revenue",
        )
    )


@pytest.mark.parametrize(
    "place",
    [
        {"verdict__quote": "Record quarterly revenue of $55.0 billion, up 13% from the quarter"},
        {"figures__net_income__quote": "Net income | $27,000 | $23,500 | $17,000"},
        # words that are in the other document
        {"figures__operating_income__doc": "release"},
        # two passages joined into one
        {"reading__2__quote": "One direct customer accounted for 21% of total revenue ... the "
         "loss of any of them would harm our results."},
        {"connections__0__quote": "Alphabet Inc. is our largest customer"},
        {"segments__1__quote": "Gaming | 5,100 | 4,800"},
        {"outlook__risks__quote": "We face intense competition in all of our markets"},
    ],
)  # fmt: skip
def test_a_quote_that_is_not_in_the_document_rejects_the_read(place):
    with pytest.raises(Rejected, match="A quote is not in the document it names"):
        check(changed(**place))


def test_a_quote_too_short_to_prove_anything_rejects_the_read():
    with pytest.raises(Rejected, match="too short"):
        check(changed(figures__revenue__quote="54,000"))
    with pytest.raises(Rejected, match="too short"):
        check(changed(verdict__quote=""))


def test_not_reported_is_a_value_and_needs_no_quote():
    absent = changed(
        figures__gross_profit=NO_NUMBER,
        guidance__gross_margin=NO_SPAN,
        outlook__full_year=NO_WORDS,
        customers={
            "status": "not reported",
            "largest_pct": 0,
            "three_largest_pct": 0,
            "quote": "",
            "doc": "report",
        },
        segments=[],
        one_offs=[],
        connections=[],
    )
    check(absent)
    assert len(reads.quotes_of(absent)) == 16


# --- the other checks in code ---


@pytest.mark.parametrize(
    ("figure", "value"),
    [
        ("revenue", 54.0 * B * 1.01),  # one percent off
        ("revenue", 54_000.0),  # millions instead of dollars
        ("net_income", 23.5 * B),  # the quarter before, from the same table row
        ("eps_diluted", 1.21),
    ],
)
def test_a_headline_number_that_differs_from_edgars_rejects_the_read(figure, value):
    with pytest.raises(Rejected, match="differs from the figure the company tagged"):
        check(changed(**{f"figures__{figure}__value": value}))


def test_a_rounded_number_and_a_figure_edgar_does_not_have_pass():
    check(changed(figures__revenue__value=54.02 * B))  # the report rounds to a decimal
    untagged = {k: v for k, v in TAGGED.items() if k != "revenue"}
    check(changed(figures__revenue__value=53.0 * B), tagged=untagged)


def test_a_connection_to_something_that_is_not_held_rejects_the_read():
    with pytest.raises(Rejected, match="not held"):
        check(GOOD, others=("AMD",))


def test_a_read_needs_a_verdict_and_three_or_four_sentences():
    with pytest.raises(Rejected, match="three or four"):
        check(changed(reading=GOOD["reading"][:2]))
    with pytest.raises(Rejected, match="verdict"):
        check(changed(verdict__text=" "))


# --- which quarters can be read ---


def filing(kind: FilingKind, accession: str, filed: str, period: str | None = None) -> Filing:
    report = kind is FilingKind.REPORT
    return Filing(
        accession=accession, isin=NVIDIA, kind=kind, form="10-Q" if report else "8-K",
        filed=dt.date.fromisoformat(filed),
        period=dt.date.fromisoformat(period) if period else None,
        document=f"{accession}.htm", exhibit=None if report else f"{accession}-ex99.htm",
    )  # fmt: skip


def test_a_quarter_needs_its_report_and_the_announcement_that_came_with_it():
    found = reads.quarters(
        [
            filing(FilingKind.RESULTS, "r-nov", "2026-11-17"),  # no report yet for October
            filing(FilingKind.REPORT, "q-jul", "2026-08-26", "2026-07-26"),
            filing(FilingKind.REPORT, "q-jul-amended", "2026-09-30", "2026-07-26"),
            filing(FilingKind.RESULTS, "r-aug", "2026-08-26"),
            filing(FilingKind.REPORT, "q-apr", "2026-05-20", "2026-04-26"),
            filing(FilingKind.RESULTS, "r-may", "2026-05-20"),
            filing(FilingKind.REPORT, "q-jan", "2026-02-25", "2026-01-25"),  # no announcement
        ]
    )
    assert [(q.period_end.isoformat(), q.results, q.report) for q in found] == [
        ("2026-07-26", "r-aug", "q-jul-amended"),
        ("2026-04-26", "r-may", "q-apr"),
    ]
    assert found[0].request_id == "US67066G1040_20260726"


# --- a run ---


@pytest.fixture
async def filed(hold, fake_edgar, fake_anthropic, claude_context, work):
    """Two companies held, and what the filings check stored about them from the samples."""
    await hold(NVIDIA, "Nvidia", "NVDA.US")
    await hold(ALPHABET, "Alphabet", "GOOGL.US")
    ctx = await claude_context(fake_anthropic(), http=fake_edgar.client)
    row = await work(ctx, jobs.FILINGS_CHECK)
    assert row.status is RunStatus.OK
    fake_edgar.requests.clear()


async def read_rows(sessions) -> dict[tuple[str, dt.date], Read]:
    async with sessions() as session:
        rows = (await session.scalars(select(Read))).all()
    return {(row.isin, row.period_end): row for row in rows}


async def test_the_job_writes_the_read_of_the_latest_quarter_from_the_two_documents(
    sessions, filed, fake_edgar, fake_anthropic, layout_answer, claude_context, work
):
    answer = layout_answer(GOOD, model="claude-sonnet-5-5", input_tokens=60_000, output_tokens=4000)
    fake = fake_anthropic(answer)
    ctx = await claude_context(fake, on=("reads_job",), http=fake_edgar.client)

    row = await work(ctx, jobs.REPORT_READS)

    assert row.status is RunStatus.OK, row.error
    assert row.result == "1 read written: Nvidia (26 Jul 2026)"
    assert (row.source, row.model) == ("claude", "claude-sonnet-5-5")
    # 60,000 tokens in at $2 and 4,000 out at $10 per million
    assert row.cost_usd == Decimal("0.16")
    stored = (await read_rows(sessions))[NVIDIA, QUARTER]
    assert ReadLayout.model_validate(stored.layout) == ReadLayout.model_validate(GOOD)
    assert (stored.model, stored.attempts, stored.error) == ("claude-sonnet-5-5", 1, None)
    assert stored.results_accession == "0001045810-26-008046"
    assert stored.report_accession == "0001045810-26-008025"

    # one request, without tools, in the fixed layout, holding both documents
    (call,) = fake.messages.calls
    assert call["model"] == "claude-sonnet-5-5" and "tools" not in call
    assert call["output_config"]["format"]["type"] == "json_schema"
    asked = call["messages"][0]["content"]
    assert "Company: Nvidia (NVDA)" in asked and "Quarter ended: 2026-07-26" in asked
    assert "Other positions held:\nGOOGL: Alphabet" in asked
    assert f"<release>\n{RELEASE}\n</release>" in asked
    assert f"<report>\n{REPORT}\n</report>" in asked
    assert "hidden tagging values" not in asked

    # the documents came from EDGAR once and are kept
    assert len(fake_edgar.asked("nvda-20260826xex99-1.htm")) == 1
    assert len(fake_edgar.asked("nvda-20260726.htm")) == 1
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(FilingText)) == 2

    # the next run has nothing to do for this quarter and does not ask Claude again
    again = await work(ctx, jobs.REPORT_READS)
    assert (again.status, again.result) == (RunStatus.OK, "Nothing new to read")
    assert len(fake.messages.calls) == 1
    assert len(fake_edgar.asked("nvda-20260726.htm")) == 1


async def test_a_read_with_a_quote_that_is_not_in_the_document_is_not_stored(
    sessions, filed, fake_edgar, fake_anthropic, layout_answer, claude_context, work
):
    invented = changed(verdict__quote="Record quarterly revenue of $55.0 billion, a new high")
    fake = fake_anthropic(layout_answer(invented, model="claude-sonnet-5-5"))
    ctx = await claude_context(fake, on=("reads_job",), http=fake_edgar.client)

    row = await work(ctx, jobs.REPORT_READS)

    assert row.status is RunStatus.FAILED
    assert row.error == (
        "No read stored. Nvidia (26 Jul 2026): A quote is not in the document it names: "
        "“Record quarterly revenue of $55.0 billion, a new high”"
    )
    assert row.cost_usd  # the answer was paid for and is on the run
    stored = (await read_rows(sessions))[NVIDIA, QUARTER]
    assert stored.layout is None and stored.attempts == 1
    assert stored.error is not None and "A quote is not in the document" in stored.error

    # it is tried once more, and then left alone
    await work(ctx, jobs.REPORT_READS)
    assert (await read_rows(sessions))[NVIDIA, QUARTER].attempts == 2
    third = await work(ctx, jobs.REPORT_READS)
    assert (third.status, third.result) == (RunStatus.OK, "Nothing new to read")
    assert len(fake.messages.calls) == 2


@pytest.mark.parametrize("kind", ["no layout", "declined", "cut off", "a field missing"])
async def test_an_answer_that_is_declined_or_does_not_match_stores_no_read(
    sessions, filed, fake_edgar, fake_anthropic, message, layout_answer, claude_context, work, kind
):
    missing = {k: v for k, v in GOOD.items() if k != "connections"}
    answer = {
        "no layout": message(text="The quarter was strong."),
        "declined": message(text="", stop_reason="refusal"),
        "cut off": message(text=json.dumps(GOOD)[:900], stop_reason="max_tokens"),
        "a field missing": layout_answer(missing),
    }[kind]
    ctx = await claude_context(fake_anthropic(answer), on=("reads_job",), http=fake_edgar.client)

    row = await work(ctx, jobs.REPORT_READS)

    assert row.status is RunStatus.FAILED
    expected = "Claude declined to answer." if kind == "declined" else "Claude's answer"
    assert row.error is not None and expected in row.error
    stored = (await read_rows(sessions))[NVIDIA, QUARTER]
    assert stored.layout is None and stored.error is not None


async def test_a_read_that_differs_from_edgars_figures_is_not_stored(
    sessions, filed, fake_edgar, fake_anthropic, layout_answer, claude_context, work
):
    wrong = changed(figures__net_income__value=23.5 * B)
    ctx = await claude_context(
        fake_anthropic(layout_answer(wrong)), on=("reads_job",), http=fake_edgar.client
    )
    row = await work(ctx, jobs.REPORT_READS)
    assert row.status is RunStatus.FAILED
    assert row.error is not None and "net income differs from the figure" in row.error
    assert (await read_rows(sessions))[NVIDIA, QUARTER].layout is None


# --- the quarters before, through the Batch API ---


def blank(answer: dict[str, Any]) -> dict[str, Any]:
    """A read without headline numbers: fits any quarter of the sample company."""
    out = copy.deepcopy(answer)
    out["figures"] = dict.fromkeys(GOOD["figures"], NO_NUMBER)
    return out


async def test_earlier_quarters_are_read_once_through_the_batch_api(
    sessions, filed, fake_anthropic, layout_answer
):
    asked: list[str] = []

    async def fetch(cik: str, accession: str, name: str) -> str | None:
        asked.append(name)
        if cik != "0001045810":
            return None  # the other company's documents are not at EDGAR yet
        return REPORT if name.startswith("nvda-") and "xex99" not in name else RELEASE

    fake = fake_anthropic(layout_answer(GOOD, model="claude-sonnet-5-5"))
    client = ClaudeClient(fake)
    batches = fake.messages.batches

    async def run(now: dt.datetime) -> tuple[reads.Outcome, RunHandle]:
        handle = RunHandle(1, jobs.REPORT_READS)
        return await reads.run_job(sessions, client, handle, fetch, now), handle

    # the first run reads the latest quarter itself and hands in the six before it that
    # have both documents
    first, _ = await run(NOW)
    assert first.written == ["Nvidia (26 Jul 2026)"] and first.submitted == 6
    assert reads.summary(first).endswith("6 earlier quarters handed to the Batch API")
    ((batch_id, requests),) = batches.created.items()
    ids = [r["custom_id"] for r in requests]
    assert ids[0] == "US67066G1040_20260426" and ids[-1] == "US67066G1040_20250126"
    assert all(r["params"]["model"] == "claude-sonnet-5-5" for r in requests)
    assert "Quarter ended: 2026-04-26" in requests[0]["params"]["messages"][0]["content"]
    assert len(fake.messages.calls) == 1

    # while the batch is being worked on, nothing is handed in again
    batches.ended = False
    waiting, _ = await run(NOW + dt.timedelta(hours=1))
    assert waiting.waiting and not waiting.submitted and not waiting.written
    assert reads.summary(waiting) == "earlier quarters still at the Batch API"
    assert len(batches.created) == 1 and batches.collected == []

    # once it has ended: four good reads, one with an invented quote, one that expired
    def answer(request: dict[str, Any]) -> Any:
        quarter = request["custom_id"].rsplit("_", 1)[1]
        if quarter == "20250126":
            return None
        read = blank(changed(verdict__quote="An invented sentence about the quarter's result"))
        usage = {"model": "claude-sonnet-5-5", "input_tokens": 100_000, "output_tokens": 10_000}
        return layout_answer(read if quarter == "20250427" else blank(GOOD), **usage)

    batches.ended, batches.answer = True, answer
    later = NOW + dt.timedelta(hours=2)
    collected, handle = await run(later)

    assert len(collected.written) == 4 and len(collected.rejected) == 2
    assert any("no answer for this request" in why for why in collected.rejected)
    assert any("A quote is not in the document" in why for why in collected.rejected)
    # five answers of 100,000 tokens in and 10,000 out, at half of $2 and $10 per million
    assert handle.cost_usd == Decimal("0.75")
    rows = await read_rows(sessions)
    assert len(rows) == 7
    assert sum(row.layout is not None for row in rows.values()) == 5
    assert rows[NVIDIA, dt.date(2025, 4, 27)].layout is None
    async with sessions() as session:
        batch = await session.get_one(ClaudeBatch, batch_id)
    assert batch.collected_at == later and batches.collected == [batch_id]

    # and that was it: no quarter goes to a batch twice
    after, _ = await run(NOW + dt.timedelta(days=1))
    assert reads.summary(after) == "Nothing new to read"
    assert len(batches.created) == 1 and len(fake.messages.calls) == 1


# --- the announcement first, the report later ---

EARLY_RELEASE = edgar.to_text((SAMPLES / "early_nvda-20261117xex99-1.htm").read_text())
EARLY_QUARTER = dt.date(2026, 10, 25)
LATER_REPORT = edgar.to_text(
    "<html><body><p>Quarterly report for the period ended October 25, 2026.</p>"
    "<p>One direct customer accounted for 23% of total revenue and our three largest direct "
    "customers together accounted for 51% of total revenue.</p>"
    "<p>Every name, date and figure in this document is made up.</p></body></html>"
)
NO_CUSTOMERS = {
    "status": "not reported", "largest_pct": 0, "three_largest_pct": 0, "quote": "",
    "doc": "release",
}  # fmt: skip
EARLY: dict[str, Any] = {
    "verdict": said(
        "Revenue rose 71% on a year ago to a record $60.0 billion.",
        "Record quarterly revenue of $60.0 billion, up 11% from the previous quarter and up "
        "71% from a year ago",
    ),
    "figures": {
        "revenue": number(60.0 * B, "Revenue | $60,000 | $54,000 | $35,000"),
        "gross_profit": number(45.3 * B, "Gross profit | $45,300 | $40,500 | $25,700"),
        "operating_income": number(36.3 * B, "Operating income | $36,300 | $32,400 | $19,700"),
        "net_income": number(30.3 * B, "Net income | $30,300 | $27,000 | $16,600"),
        "eps_diluted": number(1.25, "GAAP earnings per diluted share were $1.25"),
        "research": number(5.9 * B, "Research and development | $5,900 | $5,400 | $4,300"),
        "cash": number(
            24.5 * B, "Cash and cash equivalents were $24,500 million at the end of the quarter."
        ),
    },
    "segments": [],
    "customers": NO_CUSTOMERS,
    "one_offs": [],
    "guidance": {
        "revenue": span(
            63.7 * B, 66.3 * B, "Revenue is expected to be $65.0 billion, plus or minus 2%."
        ),
        "gross_margin": span(
            75.0, 76.0, "GAAP gross margin is expected to be between 75.0% and 76.0%."
        ),
    },
    "outlook": {
        "full_year": NO_WORDS,
        "demand": words(
            "Its newest systems are sold out into next summer.",
            "Our new systems are sold out into next summer.",
            "release",
        ),
        "costs": NO_WORDS,
        "spending": words(
            "About $1.8 billion next quarter, mostly for its own data centres.",
            "Capital expenditures are expected to be approximately $1.8 billion, mostly for "
            "our own data centers.",
            "release",
        ),
        "risks": NO_WORDS,
        "changed": NO_WORDS,
    },
    "reading": [
        said(
            "Revenue was $60.0 billion, 71% more than a year ago.",
            "of $60.0 billion, up 11% from the previous quarter and up 71% from a year ago",
        ),
        said(
            "The company says every large customer is building faster than a year ago.",
            "Every large customer is building faster than a year ago",
        ),
        said(
            "Supply of the newest systems is expected to stay short into next year.",
            "expects supply of its newest systems to stay short through the first half of "
            "next fiscal year",
        ),
    ],
    "connections": [],
}
WITH_REPORT = {
    **EARLY,
    "customers": {
        "status": "reported",
        "largest_pct": 23,
        "three_largest_pct": 51,
        "quote": "One direct customer accounted for 23% of total revenue and our three "
        "largest direct customers together accounted for 51% of total revenue",
        "doc": "report",
    },
}


def test_the_quarter_of_an_announcement_is_the_one_date_a_quarter_after_the_last():
    last, out = dt.date(2026, 7, 26), dt.date(2026, 11, 17)
    # the sample names 17 Nov 2026 (the day it came out) and 25 Oct 2026
    assert reads.quarter_end(EARLY_RELEASE, last, out) == EARLY_QUARTER
    for text in (
        "for the quarter ended Oct. 25, 2026, of",
        "the three months ended 25 October 2026 and 26 October 2025",
        "ended\xa0October\xa025,\xa02026",
        "the 13 weeks ended OCTOBER 25, 2026",
    ):
        assert reads.quarter_end(text, last, out) == EARLY_QUARTER, text
    # calendar quarters: three months after the end of June
    assert reads.quarter_end(
        "ended September 30, 2026", dt.date(2026, 6, 30), dt.date(2026, 10, 22)
    ) == dt.date(2026, 9, 30)
    for text in (
        "the quarter ended July 26, 2026",  # the quarter before
        "ended October 25, 2026, and a dividend payable on October 30, 2026",  # two dates
        "ended October 25, 2025",  # a year before
        "ended Octember 25, 2026 and February 30, 2026",  # no dates
        "results for the third quarter",
        "",
    ):
        assert reads.quarter_end(text, last, out) is None, text
    # a date on or after the day the announcement came out is not a quarter's end
    assert reads.quarter_end("November 1, 2026", last, dt.date(2026, 11, 1)) is None


def test_an_announcement_after_the_newest_report_is_about_a_quarter_without_one():
    jul = filing(FilingKind.REPORT, "q-jul", "2026-08-26", "2026-07-26")
    apr = filing(FilingKind.REPORT, "q-apr", "2026-05-20", "2026-04-26")
    aug = filing(FilingKind.RESULTS, "r-aug", "2026-08-26")
    nov = filing(FilingKind.RESULTS, "r-nov", "2026-11-17")
    found = reads.announced([apr, aug, nov, jul])
    assert found is not None
    assert (found[0].accession, found[1]) == ("r-nov", dt.date(2026, 7, 26))
    # the announcement that came with the newest report is that report's
    assert reads.announced([apr, aug, jul]) is None
    # once the report of the new quarter is filed, nothing is ahead of it
    oct_ = filing(FilingKind.REPORT, "q-oct", "2026-11-24", "2026-10-25")
    assert reads.announced([apr, aug, nov, jul, oct_]) is None
    # without any report there is no quarter to count from
    assert reads.announced([nov]) is None
    # an announcement whose file is not known yet cannot be read
    nov.exhibit = None
    assert reads.announced([apr, aug, nov, jul]) is None


@pytest.fixture
def early(sessions, filed, fake_anthropic, layout_answer):
    """The reads job on the sample filings, where the newest announcement (17 Nov 2026)
    has no report yet. `documents` is what EDGAR has; `answers` what Claude says next."""

    class Early:
        def __init__(self) -> None:
            self.documents = {"nvda-20260826xex99-1.htm": RELEASE, "nvda-20260726.htm": REPORT}
            self.answers: list[dict[str, Any]] = []
            self.fake = fake_anthropic()
            self.asked: list[str] = []

        async def fetch(self, cik: str, accession: str, name: str) -> str | None:
            self.asked.append(name)
            return self.documents.get(name)

        async def run(self, now: dt.datetime = NOW) -> reads.Outcome:
            self.fake.messages.answer = [
                layout_answer(a, model="claude-sonnet-5-5") for a in self.answers
            ]
            handle = RunHandle(1, jobs.REPORT_READS)
            return await reads.run_job(sessions, ClaudeClient(self.fake), handle, self.fetch, now)

        @property
        def requests(self) -> list[str]:
            return [call["messages"][0]["content"] for call in self.fake.messages.calls]

    return Early()


async def file_the_report(sessions) -> None:
    """The report for the quarter to 25 Oct 2026 arrives a week after the announcement."""
    async with sessions() as session:
        session.add(
            Filing(
                accession="0001045810-26-011099", isin=NVIDIA, kind=FilingKind.REPORT,
                form="10-Q", filed=dt.date(2026, 11, 24), period=EARLY_QUARTER,
                document="nvda-20261025.htm",
            )
        )  # fmt: skip
        await session.commit()


async def test_a_read_is_written_from_the_announcement_and_again_with_the_report(sessions, early):
    # the quarter of the newest report was read when its documents came
    early.answers = [GOOD]
    assert (await early.run()).written == ["Nvidia (26 Jul 2026)"]

    # the next announcement is out, its report is not
    early.documents["nvda-20261117xex99-1.htm"] = EARLY_RELEASE
    early.answers = [EARLY]
    first = await early.run(NOW + dt.timedelta(days=1))
    assert first.written == ["Nvidia (25 Oct 2026, from the announcement)"]
    assert reads.summary(first) == ("1 read written: Nvidia (25 Oct 2026, from the announcement)")
    row = (await read_rows(sessions))[NVIDIA, EARLY_QUARTER]
    assert ReadLayout.model_validate(row.layout) == ReadLayout.model_validate(EARLY)
    assert (row.results_accession, row.report_accession) == ("0001045810-26-011053", None)
    assert (row.attempts, row.refresh_attempts, row.error) == (1, 0, None)
    asked = early.requests[-1]
    assert "Quarter ended: 2026-10-25" in asked
    assert f"<release>\n{EARLY_RELEASE}\n</release>" in asked
    assert "<report>" not in asked
    assert asked.endswith(
        "The report for this quarter is not filed yet: there is only the release."
    )

    # nothing changes until the report is filed: no second request for the same documents
    again = await early.run(NOW + dt.timedelta(days=2))
    assert reads.summary(again) == "Nothing new to read" and len(early.requests) == 2

    # the report follows: the read is written again from both
    await file_the_report(sessions)
    early.documents["nvda-20261025.htm"] = LATER_REPORT
    early.answers = [WITH_REPORT]
    later = NOW + dt.timedelta(days=8)
    second = await early.run(later)
    assert (second.written, second.refreshed) == ([], ["Nvidia (25 Oct 2026)"])
    assert reads.summary(second) == "written again with the report: Nvidia (25 Oct 2026)"
    row = (await read_rows(sessions))[NVIDIA, EARLY_QUARTER]
    assert row.layout is not None and row.layout["customers"]["largest_pct"] == 23
    assert row.report_accession == "0001045810-26-011099"
    assert (row.attempts, row.written_at, row.error) == (1, later, None)
    assert f"<report>\n{LATER_REPORT}\n</report>" in early.requests[-1]

    # and that was it for this quarter
    after = await early.run(NOW + dt.timedelta(days=9))
    assert reads.summary(after) == "Nothing new to read" and len(early.requests) == 3
    assert len(await read_rows(sessions)) == 2


async def test_the_reports_page_shows_a_read_from_the_announcement_without_a_report(
    sessions, early
):
    early.documents = {"nvda-20261117xex99-1.htm": EARLY_RELEASE}
    early.answers = [EARLY]
    await early.run()
    zone = ZoneInfo("Europe/Berlin")
    async with sessions() as session:
        held = await portfolio.load(session, NOW, zone)
        book = await reports.load(session, held, await briefing.load(session, held.day, zone))
    out = reports.read(book, NVIDIA)
    assert out is not None and out.available
    assert (out.period_end, out.results_out) == (EARLY_QUARTER, dt.date(2026, 11, 17))
    assert (out.report_filed, out.report_url) == (None, None)
    assert out.results_url is not None and out.results_url.endswith("nvda-20261117xex99-1.htm")
    assert out.verdict is not None and out.verdict.text == EARLY["verdict"]["text"]
    # EDGAR's tagged figures come with the report: the number rows wait for it
    assert out.numbers == []
    assert [g.low for g in out.guidance][:1] == [EARLY["guidance"]["revenue"]["low"]]
    # the newest results are read now
    assert (reports.page(book).season.companies, reports.page(book).season.read) == (2, 1)


async def test_a_second_read_that_fails_a_check_leaves_the_first_one(sessions, early):
    early.documents = {"nvda-20261117xex99-1.htm": EARLY_RELEASE}
    early.answers = [EARLY]
    written = NOW
    assert (await early.run(written)).written == ["Nvidia (25 Oct 2026, from the announcement)"]

    await file_the_report(sessions)
    early.documents["nvda-20261025.htm"] = LATER_REPORT
    invented = copy.deepcopy(WITH_REPORT)
    invented["customers"]["quote"] = "One direct customer accounted for 29% of total revenue"
    early.answers = [invented, invented, invented]
    with pytest.raises(jobs.JobError) as failed:
        await early.run(NOW + dt.timedelta(days=8))
    assert str(failed.value) == (
        "No read stored. Nvidia (25 Oct 2026): A quote is not in the document it names: "
        "“One direct customer accounted for 29% of total revenue” "
        "(the read from the announcement stays)"
    )
    row = (await read_rows(sessions))[NVIDIA, EARLY_QUARTER]
    assert ReadLayout.model_validate(row.layout) == ReadLayout.model_validate(EARLY)
    assert (row.report_accession, row.written_at) == (None, written)
    assert (row.attempts, row.refresh_attempts) == (1, 1)
    assert row.error is not None and "A quote is not in the document" in row.error

    # it is tried once more with the report, and then left alone
    with pytest.raises(jobs.JobError):
        await early.run(NOW + dt.timedelta(days=9))
    assert (await read_rows(sessions))[NVIDIA, EARLY_QUARTER].refresh_attempts == 2
    count = len(early.requests)
    third = await early.run(NOW + dt.timedelta(days=10))
    assert len(early.requests) == count and not third.rejected
    assert (await read_rows(sessions))[NVIDIA, EARLY_QUARTER].layout is not None


async def test_a_read_from_the_announcement_cannot_quote_a_report(sessions, early):
    early.documents = {"nvda-20261117xex99-1.htm": EARLY_RELEASE}
    early.answers = [WITH_REPORT]  # it names the report that is not there
    with pytest.raises(jobs.JobError, match="A quote is not in the document it names"):
        await early.run()
    row = (await read_rows(sessions))[NVIDIA, EARLY_QUARTER]
    assert (row.layout, row.attempts, row.report_accession) == (None, 1, None)
    # the second try is a good one
    early.answers = [EARLY]
    assert (await early.run()).written == ["Nvidia (25 Oct 2026, from the announcement)"]


async def test_announcement_tries_that_failed_do_not_count_against_the_report(sessions, early):
    early.documents = {"nvda-20261117xex99-1.htm": EARLY_RELEASE}
    early.answers = [WITH_REPORT, WITH_REPORT]
    for _ in range(2):
        with pytest.raises(jobs.JobError):
            await early.run()
    assert (await read_rows(sessions))[NVIDIA, EARLY_QUARTER].attempts == 2
    count = len(early.requests)
    await early.run()
    assert len(early.requests) == count  # left alone while there is only the announcement

    await file_the_report(sessions)
    early.documents["nvda-20261025.htm"] = LATER_REPORT
    early.answers = [WITH_REPORT]
    assert (await early.run()).written == ["Nvidia (25 Oct 2026)"]
    row = (await read_rows(sessions))[NVIDIA, EARLY_QUARTER]
    assert (row.attempts, row.report_accession) == (1, "0001045810-26-011099")


async def test_an_announcement_that_names_no_single_quarter_end_waits_for_the_report(
    sessions, early
):
    early.documents["nvda-20261117xex99-1.htm"] = EARLY_RELEASE.replace(
        "October 25, 2026", "the last Sunday of October"
    )
    early.answers = [GOOD]
    # the quarter of the newest report is read; the announcement stays unread
    assert (await early.run()).written == ["Nvidia (26 Jul 2026)"]
    assert list(await read_rows(sessions)) == [(NVIDIA, QUARTER)]
    # its text was fetched once and is kept
    await early.run()
    assert early.asked.count("nvda-20261117xex99-1.htm") == 1


async def test_a_report_with_another_last_day_than_the_rule_found_replaces_the_early_read(
    sessions, early
):
    early.documents = {"nvda-20261117xex99-1.htm": EARLY_RELEASE}
    early.answers = [EARLY]
    await early.run()
    async with sessions() as session:  # the report says the quarter ended a day later
        session.add(
            Filing(
                accession="0001045810-26-011099", isin=NVIDIA, kind=FilingKind.REPORT,
                form="10-Q", filed=dt.date(2026, 11, 24), period=dt.date(2026, 10, 26),
                document="nvda-20261025.htm",
            )
        )  # fmt: skip
        await session.commit()
    early.documents["nvda-20261025.htm"] = LATER_REPORT
    early.answers = [WITH_REPORT]
    assert (await early.run()).written == ["Nvidia (26 Oct 2026)"]
    assert list(await read_rows(sessions)) == [(NVIDIA, dt.date(2026, 10, 26))]


async def test_behind_a_quarter_that_is_only_announced_the_newest_reports_goes_to_the_batch(
    sessions, early
):
    early.documents["nvda-20261117xex99-1.htm"] = EARLY_RELEASE
    early.answers = [EARLY]
    first = await early.run()
    assert first.written == ["Nvidia (25 Oct 2026, from the announcement)"]
    # the one earlier quarter whose two documents EDGAR has here
    assert first.submitted == 1
    ((_, requests),) = early.fake.messages.batches.created.items()
    assert [r["custom_id"] for r in requests] == ["US67066G1040_20260726"]


# --- a company that is watched, not held ---


async def test_a_watched_company_is_read_like_one_held(
    sessions, hold, watch, fake_edgar, fake_anthropic, layout_answer, claude_context, work
):
    await watch(NVIDIA, "Nvidia", "NVDA.US")
    await watch("US0079031078", "AMD", "AMD.US")
    await hold(ALPHABET, "Alphabet", "GOOGL.US")
    ctx = await claude_context(fake_anthropic(), http=fake_edgar.client)
    assert (await work(ctx, jobs.FILINGS_CHECK)).status is RunStatus.OK
    fake = fake_anthropic(layout_answer(GOOD))
    ctx = await claude_context(fake, on=("reads_job",), http=fake_edgar.client)

    row = await work(ctx, jobs.REPORT_READS)

    assert row.status is RunStatus.OK, row.error
    assert "Nvidia (26 Jul 2026)" in (row.result or "")
    stored = (await read_rows(sessions))[NVIDIA, QUARTER]
    assert ReadLayout.model_validate(stored.layout) == ReadLayout.model_validate(GOOD)
    # a read may name the positions held, never something else that is only watched
    asked = next(
        c["messages"][0]["content"]
        for c in fake.messages.calls
        if "Company: Nvidia (NVDA)" in c["messages"][0]["content"]
    )
    assert "Other positions held:\nGOOGL: Alphabet\n\n<release>" in asked

    zone = ZoneInfo("Europe/Berlin")
    async with sessions() as session:
        book = await portfolio.load(session, NOW, zone)
        stored_dates = await briefing.load(session, book.day, zone)
        reads_book = await reports.load(session, book, stored_dates)
    # what is held comes first, then what is watched, without a weight
    page = reports.page(reads_book)
    assert [(lane.name, lane.watched) for lane in page.lanes] == [
        ("Alphabet", False),
        ("Nvidia", True),
        ("AMD", True),
    ]
    assert all(lane.share_pct is None and lane.position_eur is None for lane in page.lanes[1:])
    out = reports.read(reads_book, NVIDIA)
    assert out is not None and out.available and out.watched
    assert out.verdict is not None and out.verdict.text == GOOD["verdict"]["text"]
    assert [(c.isin, c.name) for c in out.connections] == [(ALPHABET, "Alphabet")]
    # nothing that needs shares: no euros gained or lost after the results
    assert out.reaction is None or out.reaction.position_eur is None
    assert "your_dividends" not in {row.id for row in out.money}


# --- what the Reports page gets ---


async def test_the_reports_page_shows_the_read_the_job_stored(
    sessions, filed, fake_edgar, fake_anthropic, layout_answer, claude_context, work
):
    ctx = await claude_context(
        fake_anthropic(layout_answer(GOOD)), on=("reads_job",), http=fake_edgar.client
    )
    assert (await work(ctx, jobs.REPORT_READS)).status is RunStatus.OK
    zone = ZoneInfo("Europe/Berlin")
    async with sessions() as session:
        held = await portfolio.load(session, NOW, zone)
        stored = await briefing.load(session, held.day, zone)
        book = await reports.load(session, held, stored)

    page = reports.page(book)
    assert (page.season.companies, page.season.read) == (2, 0)  # newer results are out
    out = reports.read(book, NVIDIA)
    assert out is not None and out.available
    assert (out.name, out.period_end, out.currency) == ("Nvidia", QUARTER, "USD")
    assert out.verdict is not None and out.verdict.text == GOOD["verdict"]["text"]
    assert out.results_url == (
        "https://www.sec.gov/Archives/edgar/data/1045810/000104581026008046/"
        "nvda-20260826xex99-1.htm"
    )
    assert out.report_url == (
        "https://www.sec.gov/Archives/edgar/data/1045810/000104581026008025/nvda-20260726.htm"
    )
    assert [(row.label, row.value) for row in out.numbers][:1] == [("Revenue, quarter", 54.0 * B)]
    assert [g.low for g in out.guidance][:1] == [GOOD["guidance"]["revenue"]["low"]]
    assert not out.next_report.available  # the dates job has stored nothing
    other = reports.read(book, ALPHABET)
    assert other is not None and not other.available
