"""statistics

Revision ID: a3c1d94e6b72
Revises: f8d5b2807a03
Create Date: 2026-12-07 02:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c1d94e6b72"
down_revision: str | None = "f8d5b2807a03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "statistics",
        sa.Column("series", sa.String(length=32), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.PrimaryKeyConstraint("series", "day", name=op.f("pk_statistics")),
    )


def downgrade() -> None:
    op.drop_table("statistics")
