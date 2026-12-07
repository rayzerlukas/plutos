"""Database models.

Step 0 has two tables: `runs` (every collector and pipeline run; also the job queue)
and `settings` (non-secret settings chosen on the Settings page). Secrets are not in
the database: they live in the data directory (`plutos.secrets`).
"""

import datetime as dt
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Enum,
    Identity,
    Index,
    MetaData,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

JsonValue = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _str_enum(enum: type[StrEnum]) -> Enum:
    """Store enums as plain strings (no native Postgres enum types to migrate)."""
    return Enum(
        enum,
        native_enum=False,
        length=16,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )


class RunStatus(StrEnum):
    QUEUED = "queued"  # waiting for the worker
    RUNNING = "running"
    OK = "ok"
    WARNING = "warning"  # finished, but slow, retried or incomplete
    FAILED = "failed"


FINISHED = (RunStatus.OK, RunStatus.WARNING, RunStatus.FAILED)


class Run(Base):
    """One run of a collector or pipeline job. The System page reads only this table.

    A row is also the queue entry: the web process inserts it as `queued`, the worker
    claims it, runs the job and writes the outcome.
    """

    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_status", "status"),
        Index("ix_runs_queued_at", "queued_at"),
        Index("ix_runs_source_queued_at", "source", "queued_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    job: Mapped[str] = mapped_column(String(64))
    """Which job ran, e.g. `claude_connection_test` (see `plutos.jobs`)."""
    source: Mapped[str | None] = mapped_column(String(32))
    """The source the run talked to (an id from `plutos.sources`), if any."""
    detail: Mapped[str | None] = mapped_column(String(128))
    """What the run was about, where a job runs for many things (e.g. a company)."""
    status: Mapped[RunStatus] = mapped_column(_str_enum(RunStatus))
    queued_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(Text)
    """One line for the System page: what the run delivered."""
    error: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(64))
    """The Claude model, for runs that called Claude."""
    usage: Mapped[dict[str, Any]] = mapped_column(JsonValue, default=dict)
    """Counters: `requests` to the source; for Claude also the token counts."""
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    """Claude cost of the run in US dollars at list prices; null for runs without Claude."""

    @property
    def duration(self) -> dt.timedelta | None:
        if self.started_at is None or self.finished_at is None:
            return None
        return self.finished_at - self.started_at


class Setting(Base):
    """A non-secret setting from the Settings page, one row per key."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JsonValue)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
