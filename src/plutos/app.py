import argparse
import asyncio
import sys

from plutos import backup, worker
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="plutos", description="Private finance site, read only.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="migrate, then run queued and scheduled jobs (the worker; default)")
    sub.add_parser("web", help="serve the JSON API and the frontend")
    sub.add_parser("migrate", help="apply database migrations")
    sub.add_parser("backup", help="write one database backup into the data directory")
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
