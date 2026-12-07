"""company figures and filings

Revision ID: c7b2e0f45a19
Revises: a3c1d94e6b72
Create Date: 2026-12-07 09:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7b2e0f45a19"
down_revision: str | None = "a3c1d94e6b72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("instruments", sa.Column("cik", sa.String(length=10), nullable=True))
    op.create_table(
        "company_figures",
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("figure", sa.String(length=32), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("value", sa.Numeric(precision=28, scale=6), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("tag", sa.String(length=128), nullable=False),
        sa.Column("filed", sa.Date(), nullable=False),
        sa.Column("subtracted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["isin"], ["instruments.isin"], name=op.f("fk_company_figures_isin_instruments")
        ),
        sa.PrimaryKeyConstraint("isin", "figure", "period_end", name=op.f("pk_company_figures")),
    )
    op.create_table(
        "filings",
        sa.Column("accession", sa.String(length=20), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "results", "report", "insider", name="filingkind", native_enum=False, length=16
            ),
            nullable=False,
        ),
        sa.Column("form", sa.String(length=16), nullable=False),
        sa.Column("filed", sa.Date(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period", sa.Date(), nullable=True),
        sa.Column("document", sa.String(length=128), nullable=True),
        sa.Column("exhibit", sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(
            ["isin"], ["instruments.isin"], name=op.f("fk_filings_isin_instruments")
        ),
        sa.PrimaryKeyConstraint("accession", name=op.f("pk_filings")),
    )
    op.create_index("ix_filings_isin_kind_filed", "filings", ["isin", "kind", "filed"])


def downgrade() -> None:
    op.drop_index("ix_filings_isin_kind_filed", table_name="filings")
    op.drop_table("filings")
    op.drop_table("company_figures")
    op.drop_column("instruments", "cik")
