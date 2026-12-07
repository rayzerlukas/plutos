"""a read written from the announcement alone, refreshed by the report

Revision ID: b58d1e0a26c3
Revises: a47c0d9e15b2
Create Date: 2026-12-07 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b58d1e0a26c3"
down_revision: str | None = "a47c0d9e15b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("reads", "report_accession", existing_type=sa.String(length=20), nullable=True)
    op.add_column(
        "reads",
        sa.Column("refresh_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.alter_column("reads", "refresh_attempts", server_default=None)


def downgrade() -> None:
    op.drop_column("reads", "refresh_attempts")
    op.execute("DELETE FROM reads WHERE report_accession IS NULL")
    op.alter_column("reads", "report_accession", existing_type=sa.String(length=20), nullable=False)
