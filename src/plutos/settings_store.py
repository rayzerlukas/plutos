"""Non-secret settings from the Settings page, stored in the `settings` table.

Each setting is one row; a missing row means the default.

- How often prices are fetched.
- One switch per Claude job, off by default: a job that is off never calls Claude,
  whatever keys are set. The owner switches a job on after its part of the model test
  has passed (docs/build-plan.md, "Claude").
- The monthly cap for Claude in US dollars, below the budget set in the Claude Console.
"""

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plutos.db.models import Setting

PriceRefresh = Literal["daily", "60min", "15min"]


class AppSettings(BaseModel):
    price_refresh: PriceRefresh = "15min"
    """How often share prices are fetched while markets are open."""
    dates_job: bool = False
    """Look up dates: the next report date of each company and the economy calendar."""
    news_job: bool = False
    """Link news: which positions an item is really about, and why it matters."""
    reads_job: bool = False
    """Read reports: one read per company and quarter."""
    claude_cap_usd: float = Field(default=150.0, ge=0, le=200)
    """Once Claude has cost this much in a month, the jobs stop until the next month."""


async def load(session: AsyncSession) -> AppSettings:
    rows = (await session.execute(select(Setting.key, Setting.value))).all()
    known = {key: value for key, value in rows if key in AppSettings.model_fields}
    return AppSettings.model_validate(known)


class SettingsChange(BaseModel):
    """What the Settings page sends: only the settings that change."""

    price_refresh: PriceRefresh | None = None
    dates_job: bool | None = None
    news_job: bool | None = None
    reads_job: bool | None = None
    claude_cap_usd: float | None = Field(default=None, ge=0, le=200)


async def save(session: AsyncSession, settings: AppSettings | SettingsChange) -> AppSettings:
    """Store the settings given and return all of them. A change stores only the
    settings it names; the others stay as they are."""
    values = settings.model_dump(exclude_none=True)
    for key, value in values.items():
        stmt = insert(Setting).values(key=key, value=value)
        stmt = stmt.on_conflict_do_update(index_elements=[Setting.key], set_={"value": value})
        await session.execute(stmt)
    await session.commit()
    return await load(session)
