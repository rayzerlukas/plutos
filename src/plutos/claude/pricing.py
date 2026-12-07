"""Anthropic's list prices, to value each Claude call in US dollars.

From https://platform.claude.com/docs/en/about-claude/pricing, read on 7 Dec 2026.
Prices are per million tokens. Only the models plutos uses are listed; a call with any
other model is refused before it is sent (`price_of`), so no run goes unpriced.
"""

from dataclasses import dataclass
from decimal import Decimal

from anthropic.types import Usage

MILLION = Decimal(1_000_000)
CACHE_WRITE_5M = Decimal("1.25")  # x base input price
CACHE_WRITE_1H = Decimal("2")
BATCH_DISCOUNT = Decimal("0.5")  # Batch API: half price on input and output
WEB_SEARCH_USD = Decimal("0.01")  # 10 dollars per 1,000 searches


@dataclass(frozen=True)
class Rates:
    input: Decimal
    output: Decimal
    cache_read: Decimal


@dataclass(frozen=True)
class ModelPrice:
    rates: Rates
    long_prompt_over: int | None = None
    """Prompts with more input tokens than this (cache reads and writes included) ..."""
    long_prompt_rates: Rates | None = None
    """... pay these rates for the whole request."""


def _rates(input_: str, output: str, cache_read: str) -> Rates:
    return Rates(Decimal(input_), Decimal(output), Decimal(cache_read))


PRICES: dict[str, ModelPrice] = {
    "claude-opus-5-5": ModelPrice(_rates("4", "20", "0.20")),
    "claude-sonnet-5-5": ModelPrice(_rates("2", "10", "0.10")),
    "claude-haiku-5-5": ModelPrice(
        _rates("0.10", "0.50", "0.01"),
        long_prompt_over=100_000,
        long_prompt_rates=_rates("0.50", "2.50", "0.05"),
    ),
}


class UnknownModel(ValueError):
    pass


def price_of(model: str) -> ModelPrice:
    try:
        return PRICES[model]
    except KeyError:
        raise UnknownModel(f"no price listed for model {model!r}") from None


def cost_usd(model: str, usage: Usage, *, batch: bool = False) -> Decimal:
    """What one answer cost, from the token counts it reports."""
    price = price_of(model)
    cache_read = usage.cache_read_input_tokens or 0
    cache_write = usage.cache_creation_input_tokens or 0
    prompt_tokens = usage.input_tokens + cache_read + cache_write
    rates = price.rates
    if price.long_prompt_over is not None and prompt_tokens > price.long_prompt_over:
        assert price.long_prompt_rates is not None
        rates = price.long_prompt_rates

    if usage.cache_creation is not None:
        write_5m = usage.cache_creation.ephemeral_5m_input_tokens
        write_1h = usage.cache_creation.ephemeral_1h_input_tokens
    else:
        write_5m, write_1h = cache_write, 0

    tokens = (
        usage.input_tokens * rates.input
        + write_5m * rates.input * CACHE_WRITE_5M
        + write_1h * rates.input * CACHE_WRITE_1H
        + cache_read * rates.cache_read
        + usage.output_tokens * rates.output
    ) / MILLION
    if batch:
        tokens *= BATCH_DISCOUNT
    searches = usage.server_tool_use.web_search_requests if usage.server_tool_use else 0
    return tokens + searches * WEB_SEARCH_USD
