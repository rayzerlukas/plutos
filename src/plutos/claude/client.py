"""The one place where plutos calls Claude.

A thin wrapper around the official `anthropic` package (Messages API, async client).
Every call is made for a run and puts on its `RunHandle` what the answer reports: the
model, the token counts and the cost at list prices. `plutos.runs.finish` stores them.

Three kinds of request, as the jobs of `docs/build-plan.md` need them:

- `ask`: text in, an answer in a fixed layout out. The layout is a pydantic model; its
  JSON schema goes to the API as `output_config.format` (structured outputs) and the
  answer is checked against the model again here. An answer the model declined
  (`stop_reason` "refusal"), one that was cut off, and one that does not match the
  layout are errors: the job fails and stores nothing.
- `search`: a question answered with the API's web search tool, restricted to the sites
  named. The tool's answers always carry citations, which the API does not combine with
  a fixed layout, so a search returns plain text plus the addresses it found, and the
  caller puts it into a layout with a second `ask`.
- `submit` / `collect`: the same requests as `ask` through the Batch API, at half price,
  for work that can wait.

`before` is called ahead of every request that costs money; the jobs hang the monthly
cap on it (`plutos.claude.budget`).

Checked against the official documentation on 7 Dec 2026 (structured outputs, web search
tool, batch processing; `anthropic` 2.17).
"""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from anthropic import AsyncAnthropic, transform_schema
from anthropic.types import Message, MessageParam
from pydantic import BaseModel, ConfigDict, ValidationError

from plutos.claude.pricing import cost_usd, price_of
from plutos.errors import JobError
from plutos.runs import RunHandle

WEB_SEARCH_TOOL = "web_search_20250305"
"""The basic web search tool: every model plutos uses supports it."""
MAX_CONTINUATIONS = 2
"""How often a search the API paused (`pause_turn`) is taken up again."""


class ClaudeError(JobError):
    """An answer that cannot be used. The text is shown on the System page."""


class Declined(ClaudeError):
    def __init__(self) -> None:
        super().__init__("Claude declined to answer.")


class NoMatch(ClaudeError):
    def __init__(self, why: str = "Claude's answer did not match the fixed layout.") -> None:
        super().__init__(why)


class Layout(BaseModel):
    """Base of every fixed output layout: no field may be missing and none added."""

    model_config = ConfigDict(extra="forbid")


def output_config(layout: type[Layout]) -> dict[str, Any]:
    """The request parameter that fixes the answer to `layout`."""
    return {"format": {"type": "json_schema", "schema": transform_schema(layout)}}


def text_of(message: Message) -> str:
    """The answer's text (thinking and tool blocks left out)."""
    return "".join(block.text for block in message.content if block.type == "text")


def read[T: Layout](message: Message, layout: type[T]) -> T:
    """The answer as `layout`, or the reason it cannot be used."""
    if message.stop_reason == "refusal":
        raise Declined
    if message.stop_reason != "end_turn":
        raise NoMatch(f"Claude's answer was not complete ({message.stop_reason}).")
    try:
        return layout.model_validate_json(text_of(message))
    except ValidationError:
        raise NoMatch from None


@dataclass(frozen=True)
class Found:
    """What a web search came back with."""

    text: str
    addresses: tuple[str, ...]
    """The address of every page the search returned."""


@dataclass(frozen=True)
class BatchRequest:
    id: str
    """Letters, digits, hyphens and underscores, at most 64."""
    system: str
    content: str


class ClaudeClient:
    def __init__(self, client: AsyncAnthropic) -> None:
        self._client = client
        self.before: Callable[[RunHandle], Awaitable[None]] | None = None
        """Called ahead of every request; raises to stop it (the monthly cap)."""

    @classmethod
    def from_key(cls, api_key: str, base_url: str | None = None) -> "ClaudeClient":
        """A client for plutos' own key. `base_url` is only set in tests (fake API)."""
        return cls(AsyncAnthropic(api_key=api_key, base_url=base_url))

    async def allowed(self, run: RunHandle) -> None:
        """Raises what `before` raises. For a job to ask ahead of work that is only worth
        doing if a request may follow."""
        if self.before is not None:
            await self.before(run)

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
        await self.allowed(run)
        message = await self._client.messages.create(
            model=model, max_tokens=max_tokens, messages=messages, **params
        )
        record(run, model, message, batch=batch)
        return message

    async def ask[T: Layout](
        self,
        run: RunHandle,
        *,
        model: str,
        layout: type[T],
        system: str,
        content: str,
        max_tokens: int,
    ) -> T:
        """One request without tools whose answer must be `layout`."""
        message = await self.create(
            run,
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config=output_config(layout),
        )
        return read(message, layout)

    async def search(
        self,
        run: RunHandle,
        *,
        model: str,
        system: str,
        content: str,
        sites: list[str],
        max_uses: int,
        max_tokens: int,
    ) -> Found:
        """One question answered with the web search tool, on `sites` only."""
        tool = {
            "type": WEB_SEARCH_TOOL,
            "name": "web_search",
            "max_uses": max_uses,
            "allowed_domains": sites,
        }
        messages: list[Any] = [{"role": "user", "content": content}]
        addresses: list[str] = []
        texts: list[str] = []
        stopped: str | None = None
        for _ in range(MAX_CONTINUATIONS + 1):
            message = await self.create(
                run,
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                tools=[tool],
            )
            for block in message.content:
                if block.type == "web_search_tool_result" and isinstance(block.content, list):
                    addresses.extend(result.url for result in block.content)
            texts.append(text_of(message))
            stopped = message.stop_reason
            if stopped != "pause_turn":
                break
            # a long search turn was paused: hand the answer back unchanged to go on
            messages.append({"role": "assistant", "content": message.content})
        if stopped == "refusal":
            raise Declined
        if stopped != "end_turn":
            raise NoMatch(f"Claude's search was not complete ({stopped}).")
        return Found("".join(texts), tuple(dict.fromkeys(addresses)))

    async def submit(
        self,
        run: RunHandle,
        *,
        model: str,
        layout: type[Layout],
        requests: list[BatchRequest],
        max_tokens: int,
    ) -> str:
        """Hand requests to the Batch API; returns the batch's id. Nothing is charged
        until the answers are there (`collect` records it)."""
        price_of(model)
        await self.allowed(run)
        batch = await self._client.messages.batches.create(
            requests=[
                {
                    "custom_id": request.id,
                    "params": {
                        "model": model,
                        "max_tokens": max_tokens,
                        "system": request.system,
                        "messages": [{"role": "user", "content": request.content}],
                        "output_config": output_config(layout),  # type: ignore[typeddict-item]
                    },
                }
                for request in requests
            ]
        )
        run.model = model
        run.count(requests=1, batch_requests=len(requests))
        return batch.id

    async def ended(self, batch_id: str) -> bool:
        """True once every request of the batch has finished."""
        batch = await self._client.messages.batches.retrieve(batch_id)
        return batch.processing_status == "ended"

    async def collect(self, run: RunHandle, batch_id: str, model: str) -> dict[str, Message | None]:
        """The answers of a finished batch by request id, with their usage recorded on
        `run` at batch prices. None for a request that errored, expired or was
        cancelled."""
        answers: dict[str, Message | None] = {}
        results = await self._client.messages.batches.results(batch_id)
        async for item in results:
            if item.result.type == "succeeded":
                answers[item.custom_id] = item.result.message
                record(run, model, item.result.message, batch=True)
            else:
                answers[item.custom_id] = None
        return answers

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
