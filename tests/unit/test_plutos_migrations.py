from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from plutos.app import build_parser
from plutos.db.models import Base


async def test_migrations_match_models(migrated_db):
    """Fails if a model changed without a matching Alembic migration."""
    engine = create_async_engine(migrated_db)

    def diff(conn):
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        return compare_metadata(ctx, Base.metadata)

    async with engine.connect() as conn:
        changes = await conn.run_sync(diff)
    await engine.dispose()
    assert changes == [], f"models and migrations differ, create a migration: {changes}"


async def test_only_the_known_tables_exist(migrated_db):
    """A new table is added here together with its migration."""
    engine = create_async_engine(migrated_db)
    async with engine.connect() as conn:
        tables = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
    await engine.dispose()
    base = {"runs", "settings", "alembic_version"}
    positions_and_prices = {
        "instruments",
        "listings",
        "trades",
        "dividends",
        "positions",
        "prices",
        "quotes",
        "exchange_rates",
        "net_worth_days",
    }
    wallet = {"bitcoin_moves"}
    statistics = {"statistics"}
    company_figures = {"company_figures", "filings"}
    claude_jobs = {"dates", "news", "news_links", "reads", "filing_texts", "claude_batches"}
    watchlist = {"watchlist"}
    course_of_a_day = {"price_moments"}
    assert tables == (
        base
        | positions_and_prices
        | wallet
        | statistics
        | company_figures
        | claude_jobs
        | watchlist
        | course_of_a_day
    )


def test_cli_commands():
    parser = build_parser()
    assert parser.parse_args([]).command is None
    assert parser.parse_args(["web"]).command == "web"
    assert parser.parse_args(["health", "worker"]).component == "worker"
    assert parser.parse_args(["collect", "ibkr-flex"]).collector == "ibkr-flex"
    assert parser.parse_args(["collect", "prices"]).collector == "prices"
    for office in ("us-rate", "us-prices-and-unemployment", "consumer-mood", "euro-rate",
                   "euro-inflation"):  # fmt: skip
        assert parser.parse_args(["collect", office]).collector == office
