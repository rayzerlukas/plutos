"""dates, news, reads and what the Claude jobs need

Revision ID: d41f7a9c2e56
Revises: c7b2e0f45a19
Create Date: 2026-12-07 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d41f7a9c2e56"
down_revision: str | None = "c7b2e0f45a19"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("instruments", sa.Column("website", sa.String(length=128), nullable=True))
    op.create_table(
        "dates",
        sa.Column(
            "kind",
            sa.Enum("report", "economy", name="datekind", native_enum=False, length=16),
            nullable=False,
        ),
        sa.Column("subject", sa.String(length=32), nullable=False),
        sa.Column("day", sa.Date(), nullable=True),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("kind", "subject", name=op.f("pk_dates")),
    )
    op.create_table(
        "news",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("link", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("symbols", JSON, nullable=False),
        sa.Column("fetched_for", sa.String(length=32), nullable=False),
        sa.Column("judged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "scope",
            sa.Enum(
                "positions", "everything", "none", name="newsscope", native_enum=False, length=16
            ),
            nullable=True,
        ),
        sa.Column("topic", sa.String(length=32), nullable=True),
        sa.Column("what", sa.Text(), nullable=True),
        sa.Column("why", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_news")),
        sa.UniqueConstraint("link", name=op.f("uq_news_link")),
    )
    op.create_index("ix_news_published_at", "news", ["published_at"])
    op.create_table(
        "news_links",
        sa.Column("news_id", sa.BigInteger(), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.ForeignKeyConstraint(
            ["isin"], ["instruments.isin"], name=op.f("fk_news_links_isin_instruments")
        ),
        sa.ForeignKeyConstraint(
            ["news_id"], ["news.id"], name=op.f("fk_news_links_news_id_news"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("news_id", "isin", name=op.f("pk_news_links")),
    )
    op.create_table(
        "filing_texts",
        sa.Column("accession", sa.String(length=20), nullable=False),
        sa.Column("document", sa.String(length=128), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["accession"], ["filings.accession"], name=op.f("fk_filing_texts_accession_filings")
        ),
        sa.PrimaryKeyConstraint("accession", "document", name=op.f("pk_filing_texts")),
    )
    op.create_table(
        "reads",
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("results_accession", sa.String(length=20), nullable=False),
        sa.Column("report_accession", sa.String(length=20), nullable=False),
        sa.Column("layout", JSON, nullable=True),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["isin"], ["instruments.isin"], name=op.f("fk_reads_isin_instruments")
        ),
        sa.ForeignKeyConstraint(
            ["report_accession"],
            ["filings.accession"],
            name=op.f("fk_reads_report_accession_filings"),
        ),
        sa.ForeignKeyConstraint(
            ["results_accession"],
            ["filings.accession"],
            name=op.f("fk_reads_results_accession_filings"),
        ),
        sa.PrimaryKeyConstraint("isin", "period_end", name=op.f("pk_reads")),
    )
    op.create_table(
        "claude_batches",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("job", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requests", JSON, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claude_batches")),
    )


def downgrade() -> None:
    op.drop_table("claude_batches")
    op.drop_table("reads")
    op.drop_table("filing_texts")
    op.drop_table("news_links")
    op.drop_index("ix_news_published_at", table_name="news")
    op.drop_table("news")
    op.drop_table("dates")
    op.drop_column("instruments", "website")
