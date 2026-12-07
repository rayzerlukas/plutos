"""The one place where plutos calls Claude.

A thin wrapper around the official `anthropic` package (Messages API, async client).
Every call is made for a run and puts on its `RunHandle` what the answer reports: the
model, the token counts and the cost at list prices. `plutos.runs.finish` stores them.
"""

from collections.abc import Iterable
from typing import Any

from anthropic import AsyncAnthropic
from anthropic.types import Message, MessageParam

from plutos.claude.pricing import cost_usd, price_of
from plutos.runs import RunHandle


class ClaudeClient:
    def __init__(self, client: AsyncAnthropic) -> None:
        self._client = client

    @classmethod
    def from_key(cls, api_key: str, base_url: str | None = None) -> "ClaudeClient":
        """A client for plutos' own key. `base_url` is only set in tests (fake API)."""
        return cls(AsyncAnthropic(api_key=api_key, base_url=base_url))

    async def create(
        self,
        run: RunHandle,
        *,
        model: str,
        max_tokens: int,
        messages: Iterable[MessageParam],
        batch: bool = False,
        **params: Any,
    ) -> Message:
        """Send one Messages request and record its usage on `run`.

        `params` are passed on unchanged (`system`, `output_config`, `tools`, ...).
        A model without a listed price is refused before anything is sent.
        """
        price_of(model)
        message = await self._client.messages.create(
            model=model, max_tokens=max_tokens, messages=messages, **params
        )
        record(run, model, message, batch=batch)
        return message

    async def close(self) -> None:
        await self._client.close()


def record(run: RunHandle, model: str, message: Message, *, batch: bool = False) -> None:
    usage = message.usage
    run.model = model
    run.count(
        requests=1,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens or 0,
        cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
        web_search_requests=(
            usage.server_tool_use.web_search_requests if usage.server_tool_use else 0
        ),
    )
    run.add_cost(cost_usd(model, usage, batch=batch))
