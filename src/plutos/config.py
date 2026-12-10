import datetime as dt
from pathlib import Path

from pydantic_settings import SettingsConfigDict

from plutos.common.config import BaseAppSettings


class Settings(BaseAppSettings):
    # Merged with the base config by pydantic; only the prefix changes.
    model_config = SettingsConfigDict(env_prefix="PLUTOS_")

    database_url: str = "postgresql+asyncpg://plutos:plutos@localhost:5442/plutos"

    data_dir: Path = Path("/data")
    """The app's data directory: the secrets file written by the Settings page
    (`secrets.json`), the owner's listing override list (`listing_overrides.yaml`) and
    the database backups (`backups/`)."""

    timezone: str = "Europe/Berlin"
    """Timezone for scheduled times and for the times shown in the pages."""

    demo: bool = False
    """Demo mode: the API serves the fixed sample data set instead of the database.
    No key is needed, nothing is fetched, no Claude job runs. For development and tests;
    the released stack does not set it."""

    # --- web (API and frontend) ---
    web_host: str = "127.0.0.1"
    """Address of the web process. No authentication of its own: it is reached through
    the Umbrel login inside the tailnet, never exposed publicly."""
    web_port: int = 8090
    web_dir: Path = Path("/opt/plutos/web")
    """The built frontend (`web/dist`). If the directory is missing, only the API is served."""

    # --- worker ---
    backup_time: dt.time = dt.time(3, 0)
    """Local time of the daily database backup into `<data_dir>/backups`."""

    flex_time: dt.time = dt.time(5, 30)
    """Local time from which the day's IBKR Flex report is fetched."""

    edgar_time: dt.time = dt.time(5, 40)
    """Local time from which SEC EDGAR is asked for filings and figures, once a day:
    after the broker's report, so a company bought the day before is already known."""

    reads_time: dt.time = dt.time(6, 0)
    """Local time from which the reads job looks for reports to read, once a day: after
    the filings check. Only if the job is switched on in Settings."""

    dates_time: dt.time = dt.time(6, 20)
    """Local time from which the dates job runs, on Mondays. Only if switched on."""

    statistics_time: dt.time = dt.time(16, 30)
    """Local time from which the statistics offices are asked, once a day: after the
    day's releases in Europe and the morning ones in the US."""

    electrum_server: str | None = None
    """The owner's own Electrum server, which the wallet check asks for the wallet's
    transactions: `host:port` or `tcp://host:port`, a plain connection inside the home
    network. Not set: the wallet check never runs. There is no default and no public
    server is ever asked: the wallet's addresses must not leave the house."""

    anthropic_base_url: str | None = None
    """Claude API server. Only changed for tests (fake Anthropic API)."""

    statistics_base_url: str | None = None
    """One server that stands in for every statistics office. Only set for tests."""

    edgar_base_url: str | None = None
    """One server that stands in for SEC EDGAR. Only set for tests."""

    eodhd_base_url: str | None = None
    """One server that stands in for EODHD. Only set for tests."""
