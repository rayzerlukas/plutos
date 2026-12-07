"""Daily database backup into the data directory (as athena does, but run by the worker).

Backups: `<data_dir>/backups/plutos-YYYY-MM-DD.dump` (pg_dump custom format; a second run
on the same day replaces that day's file). Kept: every backup of the last 7 days and the
Sunday backups of the last 35 days. Each backup is a run in the `runs` table.
Restore: `pg_restore --clean --if-exists -d <database> <file>`.
"""

import asyncio
import datetime as dt
import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.engine import make_url

KEEP_DAYS = 7
KEEP_WEEKLY_DAYS = 35
PREFIX = "plutos-"
SUFFIX = ".dump"


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class BackupResult:
    file: Path
    size: int
    deleted: int


def backup_dir(data_dir: Path) -> Path:
    return data_dir / "backups"


def libpq_env(database_url: str) -> dict[str, str]:
    """The connection as libpq variables, so the password never appears in a command line."""
    url = make_url(database_url)
    env = {
        "PGHOST": url.host or "localhost",
        "PGPORT": str(url.port or 5432),
        "PGUSER": url.username or "",
        "PGPASSWORD": url.password or "",
        "PGDATABASE": url.database or "",
    }
    return {k: v for k, v in env.items() if v}


def expired(day: dt.date, today: dt.date) -> bool:
    age = (today - day).days
    if age <= KEEP_DAYS:
        return False
    return day.isoweekday() != 7 or age > KEEP_WEEKLY_DAYS


def rotate(directory: Path, today: dt.date) -> int:
    """Delete backups that are no longer kept; returns how many."""
    deleted = 0
    for file in sorted(directory.glob(f"{PREFIX}*{SUFFIX}")):
        try:
            day = dt.date.fromisoformat(file.name[len(PREFIX) : len(PREFIX) + 10])
        except ValueError:
            continue
        if expired(day, today):
            file.unlink()
            deleted += 1
    return deleted


def fmt_size(size: int) -> str:
    if size < 1000:
        return f"{size} B"
    if size < 1_000_000:
        return f"{size / 1000:.0f} kB"
    return f"{size / 1_000_000:.1f} MB"


async def run(database_url: str, directory: Path, today: dt.date | None = None) -> BackupResult:
    today = today or dt.date.today()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{PREFIX}{today.isoformat()}{SUFFIX}"
    tmp = target.with_name(target.name + ".tmp")
    try:
        process = await asyncio.create_subprocess_exec(
            "pg_dump",
            "--format=custom",
            f"--file={tmp}",
            env=os.environ | libpq_env(database_url),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        raise BackupError("pg_dump is not installed") from None
    _, stderr = await process.communicate()
    if process.returncode != 0:
        tmp.unlink(missing_ok=True)
        detail = " ".join(stderr.decode(errors="replace").split())[:300]
        raise BackupError(f"pg_dump failed: {detail}")
    tmp.replace(target)
    return BackupResult(target, target.stat().st_size, rotate(directory, today))
