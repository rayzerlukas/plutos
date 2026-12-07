"""positions and prices

Revision ID: f8d5b2807a03
Revises: e5e3ae1073ff
Create Date: 2026-12-07 01:14:35.949952
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f8d5b2807a03"
down_revision: str | None = "e5e3ae1073ff"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exchange_rates",
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("eur_per_unit", sa.Numeric(precision=20, scale=10), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.PrimaryKeyConstraint("currency", "day", name=op.f("pk_exchange_rates")),
    )
    op.create_table(
        "instruments",
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("company", "fund", name="kind", native_enum=False, length=16),
            nullable=False,
        ),
        sa.Column("main_symbol", sa.String(length=32), nullable=True),
        sa.Column("main_currency", sa.String(length=3), nullable=True),
        sa.PrimaryKeyConstraint("isin", name=op.f("pk_instruments")),
    )
    op.create_table(
        "net_worth_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("stocks", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_net_worth_days")),
    )
    op.create_table(
        "prices",
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("close", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("adjusted_close", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.PrimaryKeyConstraint("symbol", "day", name=op.f("pk_prices")),
    )
    op.create_table(
        "quotes",
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("symbol", name=op.f("pk_quotes")),
    )
    op.create_table(
        "dividends",
        sa.Column("transaction_id", sa.String(length=32), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "dividend", "in_lieu", "tax", name="dividendkind", native_enum=False, length=16
            ),
            nullable=False,
        ),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("amount", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fx_to_eur", sa.Numeric(precision=20, scale=10), nullable=False),
        sa.ForeignKeyConstraint(
            ["isin"], ["instruments.isin"], name=op.f("fk_dividends_isin_instruments")
        ),
        sa.PrimaryKeyConstraint("transaction_id", name=op.f("pk_dividends")),
    )
    op.create_table(
        "listings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("exchange", sa.String(length=16), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("price_symbol", sa.String(length=32), nullable=True),
        sa.Column("price_from", sa.String(length=16), nullable=True),
        sa.ForeignKeyConstraint(
            ["isin"], ["instruments.isin"], name=op.f("fk_listings_isin_instruments")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_listings")),
        sa.UniqueConstraint("isin", "exchange", "currency", name=op.f("uq_listings_isin")),
    )
    op.create_table(
        "positions",
        sa.Column("listing_id", sa.BigInteger(), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("mark_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fx_to_eur", sa.Numeric(precision=20, scale=10), nullable=False),
        sa.ForeignKeyConstraint(
            ["listing_id"], ["listings.id"], name=op.f("fk_positions_listing_id_listings")
        ),
        sa.PrimaryKeyConstraint("listing_id", name=op.f("pk_positions")),
    )
    op.create_table(
        "trades",
        sa.Column("transaction_id", sa.String(length=32), nullable=False),
        sa.Column("listing_id", sa.BigInteger(), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("net_cash", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fx_to_eur", sa.Numeric(precision=20, scale=10), nullable=False),
        sa.ForeignKeyConstraint(
            ["listing_id"], ["listings.id"], name=op.f("fk_trades_listing_id_listings")
        ),
        sa.PrimaryKeyConstraint("transaction_id", name=op.f("pk_trades")),
    )
    op.create_index(
        "ix_trades_listing_id_trade_date", "trades", ["listing_id", "trade_date"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_trades_listing_id_trade_date", table_name="trades")
    op.drop_table("trades")
    op.drop_table("positions")
    op.drop_table("listings")
    op.drop_table("dividends")
    op.drop_table("quotes")
    op.drop_table("prices")
    op.drop_table("net_worth_days")
    op.drop_table("instruments")
    op.drop_table("exchange_rates")
