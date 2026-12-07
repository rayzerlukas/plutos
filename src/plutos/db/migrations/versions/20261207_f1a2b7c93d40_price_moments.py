"""prices during a day

Revision ID: f1a2b7c93d40
Revises: e83a51c07d24
Create Date: 2026-12-07 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1a2b7c93d40"
down_revision: str | None = "e83a51c07d24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_moments",
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.PrimaryKeyConstraint("symbol", "at", name=op.f("pk_price_moments")),
    )


def downgrade() -> None:
    op.drop_table("price_moments")
