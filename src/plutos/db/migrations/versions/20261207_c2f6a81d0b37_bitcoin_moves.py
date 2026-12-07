"""the wallet's moves

Revision ID: c2f6a81d0b37
Revises: b58d1e0a26c3
Create Date: 2026-12-07 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c2f6a81d0b37"
down_revision: str | None = "b58d1e0a26c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bitcoin_moves",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("txid", sa.String(length=64), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sats", sa.BigInteger(), nullable=False),
        sa.Column("estimated_eur", sa.Numeric(precision=20, scale=2), nullable=True),
        sa.Column("typed_eur", sa.Numeric(precision=20, scale=2), nullable=True),
        sa.Column("in_wallet", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bitcoin_moves")),
        sa.UniqueConstraint("txid", name=op.f("uq_bitcoin_moves_txid")),
    )


def downgrade() -> None:
    op.drop_table("bitcoin_moves")
