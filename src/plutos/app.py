import argparse
import asyncio
import sys

from plutos import backup, jobs, runs, worker
from plutos.common.logging import configure_logging, get_logger
from plutos.common.version import app_version
from plutos.config import Settings
from plutos.db import migrate
from plutos.db.session import create_engine, create_sessionmaker
from plutos.secrets import SecretStore

log = get_logger("plutos")


def _serve_web(settings: Settings) -> None:
    import uvicorn

    from plutos.web.api import create_app

    engine = create_engine(settings.database_url)
    app = create_app(settings, create_sessionmaker(engine), SecretStore(settings.data_dir))
    log.info("web listening", host=settings.web_host, port=settings.web_port, demo=settings.demo)
    # no access log: request lines are noise here, and nothing a browser sends gets logged
    uvicorn.run(
        app,
        host=settings.web_host,
        port=settings.web_port,
        log_level="warning",
        access_log=False,
    )


async def _backup(settings: Settings) -> None:
    result = await backup.run(settings.database_url, backup.backup_dir(settings.data_dir))
    log.info("backup written", file=result.file.name, bytes=result.size, deleted=result.deleted)


COLLECTORS = {
    "ibkr-flex": jobs.IBKR_FLEX_REPORT,
    "prices": jobs.PRICE_REFRESH,
    "filings": jobs.FILINGS_CHECK,
    "news": jobs.NEWS_COLLECT,
    "wallet": jobs.WALLET_CHECK,
    "dates": jobs.DATES_LOOKUP,
    "news-links": jobs.NEWS_LINK,
    "reads": jobs.REPORT_READS,
    "us-rate": jobs.NY_FED,
    "us-prices-and-unemployment": jobs.BLS,
    "consumer-mood": jobs.UMICH,
    "euro-rate": jobs.ECB,
    "euro-inflation": jobs.EUROSTAT,
}


async def _collect(settings: Settings, job: str) -> bool:
    """Run one collector once, with the keys from Settings, and say what it delivered.
    The run is recorded like any other and shows on the System page."""
    run = await worker.run_once(settings, job)
    label = jobs.JOB_INFO[job].label
    print(f"{label}: {run.status.value}")
    print(run.error or run.result or "")
    return run.error is None


async def _check_backup(settings: Settings) -> bool:
    """Write today's backup, restore it into an empty database, compare the two and
    print the result table by table. The check is recorded as a run."""
    engine = create_engine(settings.database_url)
    sessions = create_sessionmaker(engine)
    try:
        async with sessions() as session:
            row = await runs.start(session, jobs.BACKUP_CHECK)
        handle = runs.RunHandle(row.id, row.job)
        try:
            result = await backup.check(settings.database_url, backup.backup_dir(settings.data_dir))
        except Exception as error:
            await runs.finish(sessions, handle, error=runs.describe_error(error))
            print(f"Backup check: failed\n{runs.describe_error(error)}")
            return False
        handle.result = backup.check_summary(result)
        await runs.finish(sessions, handle, error=None if result.ok else handle.result)
        print(backup.check_report(result))
        return result.ok
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="plutos", description="Private finance site, read only.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="migrate, then run queued and scheduled jobs (the worker; default)")
    sub.add_parser("web", help="serve the JSON API and the frontend")
    sub.add_parser("migrate", help="apply database migrations")
    sub.add_parser("backup", help="write one database backup into the data directory")
    sub.add_parser(
        "check-backup",
        help="write today's backup, restore it into an empty database and compare the two",
    )
    collect = sub.add_parser(
        "collect", help="run one collector once, with the keys from Settings (needs the database)"
    )
    collect.add_argument("collector", choices=list(COLLECTORS))
    health = sub.add_parser("health", help="exit 0 if the process is alive (health check)")
    health.add_argument("component", choices=["worker"])
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    settings = Settings.load()
    configure_logging(settings.log_level, json=settings.log_json)
    command = args.command or "run"
    if command == "health":  # runs every minute as a container health check: no logging
        alive = worker.is_alive()
        print(f"{args.component}: {'healthy' if alive else 'not alive'}")
        sys.exit(0 if alive else 1)
    log.info("starting", version=app_version(), command=command)

    if command in ("run", "migrate"):
        migrate.upgrade(settings.database_url)
    if command == "run":
        asyncio.run(worker.worker(settings))
    if command == "web":
        _serve_web(settings)
    if command == "backup":
        asyncio.run(_backup(settings))
    if command == "check-backup":
        sys.exit(0 if asyncio.run(_check_backup(settings)) else 1)
    if command == "collect":
        if settings.demo:
            sys.exit("Demo mode fetches nothing.")
        sys.exit(0 if asyncio.run(_collect(settings, COLLECTORS[args.collector])) else 1)
