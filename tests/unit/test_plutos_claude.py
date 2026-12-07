"""The Claude plumbing, with a fake client only: no test calls the Anthropic API."""

from decimal import Decimal
from typing import cast

import anthropic
import httpx2
import pytest
from anthropic import AsyncAnthropic
from sqlalchemy import select

from plutos import jobs, runs, worker
from plutos.claude.client import ClaudeClient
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
