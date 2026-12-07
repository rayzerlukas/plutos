"""a company's industry code and the code of its address

Revision ID: a47c0d9e15b2
Revises: f1a2b7c93d40
Create Date: 2026-12-07 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a47c0d9e15b2"
down_revision: str | None = "f1a2b7c93d40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("instruments", sa.Column("industry_code", sa.String(length=4), nullable=True))
    op.add_column("instruments", sa.Column("address_code", sa.String(length=2), nullable=True))


def downgrade() -> None:
    op.drop_column("instruments", "address_code")
    op.drop_column("instruments", "industry_code")
