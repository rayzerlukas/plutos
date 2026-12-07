"""The Claude plumbing, with a fake client only: no test calls the Anthropic API."""

from decimal import Decimal
from typing import cast

import anthropic
import httpx2
import pytest
from anthropic import AsyncAnthropic
from sqlalchemy import select

from plutos import jobs, runs, worker
from plutos.claude.client import BatchRequest, ClaudeClient, Declined, Layout, NoMatch
from plutos.claude.pricing import UnknownModel, cost_usd
from plutos.config import Settings
from plutos.db.models import Run, RunStatus
from plutos.secrets import SecretStore

KEY = "sk-test-made-up-key-0000"  # made up; never sent anywhere


# --- price list ---


def test_cost_at_list_prices(message):
    usage = message(input_tokens=1_000_000, output_tokens=1_000_000).usage
    assert cost_usd("claude-opus-5-5", usage) == Decimal("24")
    assert cost_usd("claude-sonnet-5-5", usage) == Decimal("12")


def test_haiku_costs_five_times_as_much_above_100k_prompt_tokens(message):
    short = message(input_tokens=100_000, output_tokens=1000).usage
    assert cost_usd("claude-haiku-5-5", short) == Decimal("0.0105")
    long = message(input_tokens=100_001, output_tokens=1000).usage
    assert cost_usd("claude-haiku-5-5", long) == Decimal("0.0525005")
    # cache reads count towards the prompt length
    cached = message(input_tokens=1, output_tokens=0, cache_read_input_tokens=100_000).usage
    assert cost_usd("claude-haiku-5-5", cached) == Decimal("0.0050005")


def test_cache_tokens_have_their_own_prices(message):
    usage = message(
        input_tokens=0,
        output_tokens=0,
        cache_read_input_tokens=1_000_000,
        cache_creation_input_tokens=2_000_000,
        cache_creation={
            "ephemeral_5m_input_tokens": 1_000_000,
            "ephemeral_1h_input_tokens": 1_000_000,
        },
    ).usage
    # read 0.10 + 5-minute write 2 * 1.25 + 1-hour write 2 * 2
    assert cost_usd("claude-sonnet-5-5", usage) == Decimal("6.60")
    plain = message(input_tokens=0, output_tokens=0, cache_creation_input_tokens=1_000_000).usage
    assert cost_usd("claude-opus-5-5", plain) == Decimal("5")  # no breakdown: 5-minute price


def test_web_searches_and_the_batch_discount(message):
    usage = message(
        input_tokens=1_000_000, output_tokens=0, server_tool_use={"web_search_requests": 3,
        "web_fetch_requests": 0},
    ).usage  # fmt: skip
    assert cost_usd("claude-haiku-5-5", usage) == Decimal("0.53")
    assert cost_usd("claude-haiku-5-5", usage, batch=True) == Decimal("0.28")


def test_a_model_without_a_listed_price_is_refused(message):
    with pytest.raises(UnknownModel):
        cost_usd("claude-made-up-9", message().usage)


# --- client wrapper ---


async def test_a_call_records_model_tokens_and_cost_on_the_run(fake_anthropic, message):
    fake = fake_anthropic(message(input_tokens=1200, output_tokens=300, cache_read_input_tokens=50))
    client = ClaudeClient(cast(AsyncAnthropic, fake))
    run = runs.RunHandle(1, "some_job")

    answer = await client.create(
        run,
        model="claude-sonnet-5-5",
        max_tokens=1000,
        messages=[{"role": "user", "content": "hello"}],
        system="be brief",
    )

    assert answer.content[0].type == "text"
    assert fake.messages.calls == [
        {
            "model": "claude-sonnet-5-5",
            "max_tokens": 1000,
            "messages": [{"role": "user", "content": "hello"}],
            "system": "be brief",
        }
    ]
    assert run.model == "claude-sonnet-5-5"
    assert run.usage == {
        "requests": 1,
        "input_tokens": 1200,
        "output_tokens": 300,
        "cache_read_input_tokens": 50,
    }
    assert run.cost_usd == Decimal("0.005405")  # 1200 * 2 + 300 * 10 + 50 * 0.10, per million


async def test_several_calls_in_one_run_add_up(fake_anthropic, message):
    client = ClaudeClient(
        cast(AsyncAnthropic, fake_anthropic(message(input_tokens=10, output_tokens=2)))
    )
    run = runs.RunHandle(1, "some_job")
    for _ in range(3):
        await client.create(run, model="claude-haiku-5-5", max_tokens=10, messages=[])
    assert run.usage == {"requests": 3, "input_tokens": 30, "output_tokens": 6}
    assert run.cost_usd == Decimal("0.000006")


async def test_an_unpriced_model_is_never_sent(fake_anthropic):
    fake = fake_anthropic()
    client = ClaudeClient(cast(AsyncAnthropic, fake))
    with pytest.raises(UnknownModel):
        await client.create(
            runs.RunHandle(1, "j"), model="claude-made-up-9", max_tokens=1, messages=[]
        )
    assert fake.messages.calls == []


def test_from_key_builds_the_sdk_client_without_calling_it():
    client = ClaudeClient.from_key(KEY, base_url="http://fake-anthropic.test:8089")
    sdk = client._client
    assert isinstance(sdk, AsyncAnthropic)
    assert str(sdk.base_url).startswith("http://fake-anthropic.test:8089")


# --- the connection test job, through the worker ---


def context(sessions, tmp_path, fake) -> jobs.JobContext:
    return jobs.JobContext(
        settings=Settings(data_dir=tmp_path),
        sessions=sessions,
        secrets=SecretStore(tmp_path),
        claude=lambda key: ClaudeClient(cast(AsyncAnthropic, fake)),
    )


async def run_connection_test(sessions, ctx) -> Run:
    async with sessions() as session:
        await runs.enqueue(session, jobs.CLAUDE_CONNECTION_TEST, "claude")
    claimed = await runs.claim_next(sessions)
    assert claimed is not None
    await worker.execute(ctx, claimed)
    async with sessions() as session:
        row = await session.scalar(select(Run))
    assert row is not None
    return row


async def test_connection_test_records_a_run_with_usage_and_cost(
    sessions, tmp_path, fake_anthropic, message
):
    fake = fake_anthropic(message(input_tokens=14, output_tokens=5))
    ctx = context(sessions, tmp_path, fake)
    ctx.secrets.set("anthropic_api_key", KEY)

    row = await run_connection_test(sessions, ctx)

    assert row.status is RunStatus.OK
    assert (row.source, row.model) == ("claude", "claude-haiku-5-5")
    assert row.usage == {"requests": 1, "input_tokens": 14, "output_tokens": 5}
    assert row.cost_usd == Decimal("0.000004")  # 14 * 0.10 + 5 * 0.50, per million, rounded
    assert row.result == "Answered (end_turn) · 14 tokens in, 5 out"
    assert row.started_at is not None and row.finished_at is not None
    assert fake.messages.calls[0]["model"] == "claude-haiku-5-5"
    assert fake.closed


async def test_connection_test_without_a_key_fails_and_calls_nothing(
    sessions, tmp_path, fake_anthropic
):
    fake = fake_anthropic()
    row = await run_connection_test(sessions, context(sessions, tmp_path, fake))
    assert (row.status, row.error) == (RunStatus.FAILED, "No Claude API key is set.")
    assert fake.messages.calls == []
    assert row.cost_usd is None


async def test_a_refused_key_is_a_failed_run_that_does_not_show_the_key(
    sessions, tmp_path, fake_anthropic
):
    response = httpx2.Response(401, request=httpx2.Request("POST", "http://fake.test/v1/messages"))
    refused = anthropic.AuthenticationError("invalid x-api-key", response=response, body=None)
    fake = fake_anthropic(refused)
    ctx = context(sessions, tmp_path, fake)
    ctx.secrets.set("anthropic_api_key", KEY)

    row = await run_connection_test(sessions, ctx)

    assert row.status is RunStatus.FAILED
    assert row.error == "AuthenticationError: invalid x-api-key"
    assert KEY not in (row.error or "")
    assert fake.closed


async def test_an_unknown_job_fails_cleanly(sessions, tmp_path, fake_anthropic):
    async with sessions() as session:
        await runs.enqueue(session, "no_such_job")
    claimed = await runs.claim_next(sessions)
    assert claimed is not None
    await worker.execute(context(sessions, tmp_path, fake_anthropic()), claimed)
    async with sessions() as session:
        row = await session.scalar(select(Run))
    assert row is not None and row.error == "Unknown job 'no_such_job'."


# --- an answer in a fixed layout ---


class Pair(Layout):
    name: str
    count: int


def client_on(fake) -> ClaudeClient:
    return ClaudeClient(cast(AsyncAnthropic, fake))


async def ask(fake, run: runs.RunHandle | None = None) -> Pair:
    return await client_on(fake).ask(
        run or runs.RunHandle(1, "some_job"),
        model="claude-haiku-5-5",
        layout=Pair,
        system="Fill the layout.",
        content="one pair, please",
        max_tokens=500,
    )


async def test_ask_sends_the_layout_as_a_json_schema_and_reads_the_answer(
    fake_anthropic, layout_answer
):
    fake = fake_anthropic(layout_answer({"name": "a", "count": 2}))
    assert await ask(fake) == Pair(name="a", count=2)
    (call,) = fake.messages.calls
    wanted = call["output_config"]["format"]
    assert wanted["type"] == "json_schema"
    assert wanted["schema"]["additionalProperties"] is False
    assert sorted(wanted["schema"]["required"]) == ["count", "name"]
    assert "tools" not in call
    assert call["system"] == "Fill the layout."
    assert call["messages"] == [{"role": "user", "content": "one pair, please"}]


@pytest.mark.parametrize(
    "text",
    [
        "Here is the pair: a, 2",
        '{"name": "a"}',
        '{"name": "a", "count": "two"}',
        '{"name": "a", "count": 2, "more": true}',
        "",
    ],
)
async def test_an_answer_that_does_not_match_the_layout_is_an_error(fake_anthropic, message, text):
    run = runs.RunHandle(1, "some_job")
    with pytest.raises(NoMatch, match="did not match the fixed layout"):
        await ask(fake_anthropic(message(text=text)), run)
    assert run.usage["requests"] == 1  # it was paid for all the same
    assert run.cost_usd


async def test_a_declined_answer_is_an_error(fake_anthropic, message):
    with pytest.raises(Declined, match="declined"):
        await ask(fake_anthropic(message(text="", stop_reason="refusal")))


async def test_an_answer_that_was_cut_off_is_an_error(fake_anthropic, message):
    cut = message(text='{"name": "a", "cou', stop_reason="max_tokens")
    with pytest.raises(NoMatch, match="not complete"):
        await ask(fake_anthropic(cut))


# --- a web search ---


async def search(fake, run: runs.RunHandle | None = None):
    return await client_on(fake).search(
        run or runs.RunHandle(1, "some_job"),
        model="claude-haiku-5-5",
        system="Look it up.",
        content="When?",
        sites=["example.org", "example.com/news"],
        max_uses=3,
        max_tokens=500,
    )


async def test_a_search_uses_the_api_tool_on_the_named_sites_only(fake_anthropic, search_answer):
    pages = ["https://example.org/a", "https://example.org/b", "https://example.org/a"]
    fake = fake_anthropic(search_answer("On 3 March.", pages, searches=2))
    run = runs.RunHandle(1, "some_job")

    found = await search(fake, run)

    assert found.text == "On 3 March."
    assert found.addresses == ("https://example.org/a", "https://example.org/b")
    (call,) = fake.messages.calls
    assert call["tools"] == [
        {
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": 3,
            "allowed_domains": ["example.org", "example.com/news"],
        }
    ]
    assert "output_config" not in call  # a search answers with citations, not in a layout
    assert run.usage["web_search_requests"] == 2
    # 9,000 tokens in, 120 out and two searches at $10 per 1,000
    assert run.cost_usd == Decimal("0.02096")


async def test_a_paused_search_is_taken_up_again_with_the_answer_so_far(
    fake_anthropic, search_answer
):
    first = search_answer("Looking", ["https://example.org/a"], stop_reason="pause_turn")
    second = search_answer(" further: on 3 March.", ["https://example.org/c"])
    fake = fake_anthropic([first, second])

    found = await search(fake)

    assert found.text == "Looking further: on 3 March."
    assert found.addresses == ("https://example.org/a", "https://example.org/c")
    again = fake.messages.calls[1]["messages"]
    assert [m["role"] for m in again] == ["user", "assistant"]
    assert again[1]["content"] == first.content


async def test_a_search_that_never_finishes_is_an_error(fake_anthropic, search_answer):
    paused = search_answer("Looking", [], stop_reason="pause_turn")
    fake = fake_anthropic(paused)
    with pytest.raises(NoMatch, match="not complete"):
        await search(fake)
    assert len(fake.messages.calls) == 3


async def test_a_declined_search_is_an_error(fake_anthropic, search_answer):
    with pytest.raises(Declined):
        await search(fake_anthropic(search_answer("", [], stop_reason="refusal")))


# --- the check ahead of every request ---


async def test_what_before_raises_stops_the_request(fake_anthropic, layout_answer):
    fake = fake_anthropic(layout_answer({"name": "a", "count": 2}))
    client = client_on(fake)

    async def stop(run: runs.RunHandle) -> None:
        raise jobs.JobError("stop")

    client.before = stop
    with pytest.raises(jobs.JobError, match="stop"):
        await client.ask(
            runs.RunHandle(1, "j"), model="claude-haiku-5-5", layout=Pair, system="s",
            content="c", max_tokens=10,
        )  # fmt: skip
    with pytest.raises(jobs.JobError, match="stop"):
        await client.submit(
            runs.RunHandle(1, "j"), model="claude-haiku-5-5", layout=Pair,
            requests=[BatchRequest("a_1", "s", "c")], max_tokens=10,
        )  # fmt: skip
    assert fake.messages.calls == []
    assert fake.messages.batches.created == {}


# --- the Batch API ---


async def test_a_batch_is_handed_in_collected_and_charged_at_half_price(
    fake_anthropic, layout_answer
):
    fake = fake_anthropic()
    client = client_on(fake)
    run = runs.RunHandle(1, "some_job")
    requests = [BatchRequest("a_1", "system", "first"), BatchRequest("a_2", "system", "second")]

    batch_id = await client.submit(
        run, model="claude-sonnet-5-5", layout=Pair, requests=requests, max_tokens=700
    )

    sent = fake.messages.batches.created[batch_id]
    assert [r["custom_id"] for r in sent] == ["a_1", "a_2"]
    params = sent[0]["params"]
    assert (params["model"], params["max_tokens"]) == ("claude-sonnet-5-5", 700)
    assert params["messages"] == [{"role": "user", "content": "first"}]
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert run.cost_usd is None  # nothing is charged until the answers are there
    assert run.usage == {"requests": 1, "batch_requests": 2}

    fake.messages.batches.ended = False
    assert not await client.ended(batch_id)
    fake.messages.batches.ended = True
    assert await client.ended(batch_id)

    answer = layout_answer(
        {"name": "a", "count": 2}, model="claude-sonnet-5-5", input_tokens=1_000_000,
        output_tokens=100_000,
    )  # fmt: skip
    fake.messages.batches.answer = lambda r: answer if r["custom_id"] == "a_1" else None
    collected = runs.RunHandle(2, "some_job")
    answers = await client.collect(collected, batch_id, "claude-sonnet-5-5")

    assert answers["a_1"] is not None and answers["a_2"] is None  # the second one expired
    # 1m tokens in at $2 and 100k out at $10, at half price
    assert collected.cost_usd == Decimal("1.5")
    assert collected.model == "claude-sonnet-5-5"
