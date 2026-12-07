"""Non-secret settings from the Settings page, stored in the `settings` table.

Each setting is one row; a missing row means the default. Step 0 has one setting: how
often prices are fetched (it takes effect with the price collector of step 1).
"""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plutos.db.models import Setting

PriceRefresh = Literal["daily", "60min", "15min"]


class AppSettings(BaseModel):
    price_refresh: PriceRefresh = "15min"
    """How often share prices are fetched while markets are open."""


async def load(session: AsyncSession) -> AppSettings:
    rows = (await session.execute(select(Setting.key, Setting.value))).all()
    known = {key: value for key, value in rows if key in AppSettings.model_fields}
    return AppSettings.model_validate(known)


async def save(session: AsyncSession, settings: AppSettings) -> AppSettings:
    for key, value in settings.model_dump().items():
        stmt = insert(Setting).values(key=key, value=value)
        stmt = stmt.on_conflict_do_update(index_elements=[Setting.key], set_={"value": value})
        await session.execute(stmt)
    await session.commit()
    return settings
