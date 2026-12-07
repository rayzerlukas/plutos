"""Daily database backup into the data directory (as athena does, but run by the worker).

Backups: `<data_dir>/backups/plutos-YYYY-MM-DD.dump` (pg_dump custom format; a second run
on the same day replaces that day's file). Kept: every backup of the last 7 days and the
Sunday backups of the last 35 days. Each backup is a run in the `runs` table.
Restore: `pg_restore --clean --if-exists -d <database> <file>`.

`check` proves that a backup can be played back (`python -m plutos check-backup`): it
writes today's backup the way the daily job does, restores that file into an empty
database next to the real one, compares the two table by table (the number of rows and
a fingerprint of every row) and removes the empty database again. The backup is taken
from one frozen view of the database (a snapshot), and the fingerprints of the original
are taken from the same view, so the comparison is exact while the worker keeps writing.
"""

import asyncio
import datetime as dt
import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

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


async def _tool(name: str, *args: str, env: dict[str, str]) -> None:
    """Run one of the Postgres tools; raises with what it printed if it fails."""
    try:
        process = await asyncio.create_subprocess_exec(
            name,
            *args,
            env=os.environ | env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        raise BackupError(f"{name} is not installed") from None
    _, stderr = await process.communicate()
    if process.returncode != 0:
        detail = " ".join(stderr.decode(errors="replace").split())[:300]
        raise BackupError(f"{name} failed: {detail}")


async def run(
    database_url: str,
    directory: Path,
    today: dt.date | None = None,
    *,
    snapshot: str | None = None,
) -> BackupResult:
    """Write today's backup. `snapshot` pins it to a view of the database another
    connection holds open (`check`)."""
    today = today or dt.date.today()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{PREFIX}{today.isoformat()}{SUFFIX}"
    tmp = target.with_name(target.name + ".tmp")
    pinned = [f"--snapshot={snapshot}"] if snapshot else []
    try:
        await _tool(
            "pg_dump", "--format=custom", f"--file={tmp}", *pinned, env=libpq_env(database_url)
        )
    except BackupError:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(target)
    return BackupResult(target, target.stat().st_size, rotate(directory, today))


# --- checking a backup by restoring it ---

SCRATCH = "plutos_restore_check"
"""The empty database a backup is restored into, on the same server; it exists only
while a check runs."""

Fingerprints = dict[str, tuple[int, str]]
"""Per table: the number of rows and a fingerprint of all of them."""


@dataclass(frozen=True)
class TableCheck:
    table: str
    rows: int | None
    """Rows in the database; None if the table is only in the restored copy."""
    restored: int | None
    """Rows in the restored copy; None if the table is missing there."""
    same: bool
    """Every row came back as it was."""


@dataclass(frozen=True)
class CheckResult:
    file: Path
    size: int
    tables: list[TableCheck]

    @property
    def ok(self) -> bool:
        return bool(self.tables) and all(table.same for table in self.tables)

    @property
    def rows(self) -> int:
        return sum(table.rows or 0 for table in self.tables)


async def fingerprints(conn: AsyncConnection) -> Fingerprints:
    """Every table of the database with its row count and a fingerprint of its rows.
    The fingerprint does not depend on the order the rows are stored in."""
    await conn.execute(text("SET LOCAL TIME ZONE 'UTC'"))  # times are written the same way
    tables = await conn.scalars(
        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    )
    out: Fingerprints = {}
    for table in tables.all():
        name = '"' + table.replace('"', '""') + '"'
        row = (
            await conn.execute(
                text(
                    "SELECT count(*), "
                    "coalesce(md5(string_agg(md5(t::text), '' ORDER BY md5(t::text))), '') "
                    f"FROM {name} AS t"
                )
            )
        ).one()
        out[table] = (int(row[0]), str(row[1]))
    return out


def compare(original: Fingerprints, restored: Fingerprints) -> list[TableCheck]:
    """Table by table: what the database holds against what came back."""
    out: list[TableCheck] = []
    for table in sorted(set(original) | set(restored)):
        have, back = original.get(table), restored.get(table)
        out.append(
            TableCheck(
                table=table,
                rows=have[0] if have else None,
                restored=back[0] if back else None,
                same=have is not None and have == back,
            )
        )
    return out


async def check(database_url: str, directory: Path, today: dt.date | None = None) -> CheckResult:
    """Write today's backup, restore it into an empty database and compare the two."""
    url = make_url(database_url)
    env = libpq_env(database_url)
    maintenance = env | {"PGDATABASE": "postgres"}
    drop = f'DROP DATABASE IF EXISTS "{SCRATCH}"'
    source = create_async_engine(url)
    copy = create_async_engine(url.set(database=SCRATCH))
    try:
        async with source.connect() as conn:
            await conn.execution_options(isolation_level="REPEATABLE READ")
            snapshot = await conn.scalar(text("SELECT pg_export_snapshot()"))
            written = await run(database_url, directory, today, snapshot=str(snapshot))
            original = await fingerprints(conn)
        await _tool(
            "psql", "--quiet", "-v", "ON_ERROR_STOP=1", "-c", drop,
            "-c", f'CREATE DATABASE "{SCRATCH}"', env=maintenance,
        )  # fmt: skip
        try:
            await _tool(
                "pg_restore", "--exit-on-error", "--no-owner", f"--dbname={SCRATCH}",
                str(written.file), env=env,
            )  # fmt: skip
            async with copy.connect() as conn:
                restored = await fingerprints(conn)
        finally:
            await copy.dispose()
            await _tool("psql", "--quiet", "-v", "ON_ERROR_STOP=1", "-c", drop, env=maintenance)
    finally:
        await source.dispose()
    return CheckResult(written.file, written.size, compare(original, restored))


def check_summary(result: CheckResult) -> str:
    """The run's line on the System page."""
    count = len(result.tables)
    if result.ok:
        return (
            f"{result.file.name} restored into an empty database: "
            f"all {count} tables the same, {result.rows} rows"
        )
    differ = [table.table for table in result.tables if not table.same]
    return f"{result.file.name} restored into an empty database: differs in " + ", ".join(differ)


def check_report(result: CheckResult) -> str:
    """Table by table, for the command line."""
    width = max((len(table.table) for table in result.tables), default=0)
    lines = [f"Backup {result.file.name} ({fmt_size(result.size)}) restored and compared:"]
    for table in result.tables:
        rows = "missing" if table.rows is None else f"{table.rows} rows"
        back = "missing" if table.restored is None else f"{table.restored} restored"
        lines.append(
            f"  {table.table:<{width}}  {rows:>12}  {back:>16}  "
            f"{'same' if table.same else 'DIFFERENT'}"
        )
    lines.append(check_summary(result))
    return "\n".join(lines)
