import datetime as dt
import stat
from pathlib import Path

import pytest

from plutos import backup, jobs, runs
from plutos.config import Settings

TODAY = dt.date(2026, 12, 7)  # a Monday
URL = "postgresql+asyncpg://plutos:made-up-password@db.test:5433/plutos"


def test_connection_goes_into_libpq_variables():
    assert backup.libpq_env(URL) == {
        "PGHOST": "db.test",
        "PGPORT": "5433",
        "PGUSER": "plutos",
        "PGPASSWORD": "made-up-password",
        "PGDATABASE": "plutos",
    }


def test_rotation_keeps_a_week_of_days_and_five_weeks_of_sundays(tmp_path):
    kept = ["2026-12-07", "2026-11-30", "2026-11-29", "2026-11-08", "2026-11-02"]
    gone = ["2026-11-28", "2026-11-01", "2026-10-25"]
    kept.remove("2026-11-02")  # 35 days back is a Monday: gone
    gone.append("2026-11-02")
    for day in kept + gone:
        (tmp_path / f"plutos-{day}.dump").write_bytes(b"x")
    (tmp_path / "plutos-notadate.dump").write_bytes(b"x")
    (tmp_path / "other.txt").write_bytes(b"x")

    assert backup.rotate(tmp_path, TODAY) == len(gone)
    left = sorted(p.name for p in tmp_path.glob("plutos-2*.dump"))
    assert left == sorted(f"plutos-{day}.dump" for day in kept)
    assert (tmp_path / "plutos-notadate.dump").exists() and (tmp_path / "other.txt").exists()


def test_sizes_are_readable():
    assert [backup.fmt_size(n) for n in (512, 48_200, 3_100_000)] == ["512 B", "48 kB", "3.1 MB"]


def fake_pg_dump(directory: Path, script: str) -> None:
    tool = directory / "pg_dump"
    tool.write_text("#!/bin/sh\n" + script)
    tool.chmod(tool.stat().st_mode | stat.S_IEXEC)


async def test_a_backup_writes_todays_file_and_rotates(tmp_path, monkeypatch):
    bin_dir, target = tmp_path / "bin", tmp_path / "backups"
    bin_dir.mkdir()
    # stands in for pg_dump: writes the connection it was given into the --file target
    fake_pg_dump(bin_dir, 'for a in "$@"; do case "$a" in --file=*) f="${a#--file=}";; esac; done\n'
                 'printf "%s@%s/%s" "$PGUSER" "$PGHOST" "$PGDATABASE" > "$f"\n')  # fmt: skip
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    target.mkdir()
    (target / "plutos-2026-10-01.dump").write_bytes(b"old")

    result = await backup.run(URL, target, today=TODAY)

    assert result.file == target / "plutos-2026-12-07.dump"
    assert result.file.read_text() == "plutos@db.test/plutos"
    assert (result.size, result.deleted) == (21, 1)
    assert [p.name for p in target.iterdir()] == ["plutos-2026-12-07.dump"]


async def test_a_failed_backup_leaves_no_file_and_says_why(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_pg_dump(bin_dir, 'echo "connection refused" >&2\nexit 1\n')
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    with pytest.raises(backup.BackupError, match="pg_dump failed: connection refused"):
        await backup.run(URL, tmp_path / "backups", today=TODAY)
    assert list((tmp_path / "backups").iterdir()) == []


async def test_without_pg_dump_the_backup_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(backup.BackupError, match="pg_dump is not installed"):
        await backup.run(URL, tmp_path / "backups", today=TODAY)


async def test_the_backup_job_reports_file_and_size(tmp_path, monkeypatch, sessions):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_pg_dump(bin_dir, 'for a in "$@"; do case "$a" in --file=*) f="${a#--file=}";; esac; done\n'
                 'printf "12345" > "$f"\n')  # fmt: skip
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    ctx = jobs.JobContext(
        settings=Settings(data_dir=tmp_path, database_url=URL),
        sessions=sessions,
        secrets=None,  # type: ignore[arg-type]
        claude=None,  # type: ignore[arg-type]
    )
    handle = runs.RunHandle(1, jobs.BACKUP)
    await jobs.backup_job(ctx, handle)
    assert handle.result == f"plutos-{dt.date.today()}.dump · 5 B"
    assert (tmp_path / "backups" / f"plutos-{dt.date.today()}.dump").exists()


# --- checking a backup by restoring it ---
# The restore itself needs the Postgres tools and runs in Docker (tests/e2e); here are
# the parts that decide whether what came back is the same.


def test_a_restored_copy_is_the_same_only_if_every_table_came_back_as_it_was():
    original = {"prices": (3, "aaa"), "runs": (2, "bbb"), "settings": (0, ""), "trades": (1, "c")}
    restored = {"prices": (3, "aaa"), "runs": (2, "xxx"), "settings": (0, ""), "extra": (0, "")}
    checks = backup.compare(original, restored)
    assert [(c.table, c.rows, c.restored, c.same) for c in checks] == [
        ("extra", None, 0, False),  # only in the copy
        ("prices", 3, 3, True),
        ("runs", 2, 2, False),  # as many rows, but not the same ones
        ("settings", 0, 0, True),
        ("trades", 1, None, False),  # did not come back
    ]
    file = Path("backups/plutos-2026-12-07.dump")
    differs = backup.CheckResult(file, 48_200, checks)
    assert not differs.ok
    assert backup.check_summary(differs) == (
        "plutos-2026-12-07.dump restored into an empty database: differs in extra, runs, trades"
    )
    same = backup.CheckResult(file, 48_200, backup.compare(original, dict(original)))
    assert same.ok and same.rows == 6
    assert backup.check_summary(same) == (
        "plutos-2026-12-07.dump restored into an empty database: all 4 tables the same, 6 rows"
    )
    assert backup.check_report(same).splitlines() == [
        "Backup plutos-2026-12-07.dump (48 kB) restored and compared:",
        "  prices          3 rows        3 restored  same",
        "  runs            2 rows        2 restored  same",
        "  settings        0 rows        0 restored  same",
        "  trades          1 rows        1 restored  same",
        "plutos-2026-12-07.dump restored into an empty database: all 4 tables the same, 6 rows",
    ]
    assert not backup.CheckResult(file, 0, []).ok  # nothing compared is not a pass


async def test_a_tables_fingerprint_follows_its_rows_and_not_their_order(sessions):
    from decimal import Decimal

    from sqlalchemy import delete, update

    from plutos.db.models import Base, Price

    def price(day: int, close: str) -> Price:
        return Price(
            symbol="NVDA.US",
            day=dt.date(2026, 12, day),
            close=Decimal(close),
            adjusted_close=Decimal(close),
        )

    async def prints() -> backup.Fingerprints:
        async with sessions() as session:
            return await backup.fingerprints(await session.connection())

    empty = await prints()
    assert set(Base.metadata.tables) <= set(empty)  # every table of the models is looked at
    assert empty["prices"] == (0, "")

    async with sessions() as session:
        session.add_all([price(1, "100"), price(2, "101"), price(3, "102")])
        await session.commit()
    filled = await prints()
    assert filled["prices"][0] == 3 and filled["prices"][1] != ""
    assert {t: p for t, p in filled.items() if t != "prices"} == {
        t: p for t, p in empty.items() if t != "prices"
    }

    async with sessions() as session:  # the same rows, stored in another order
        await session.execute(delete(Price))
        session.add_all([price(3, "102"), price(1, "100"), price(2, "101")])
        await session.commit()
    assert (await prints())["prices"] == filled["prices"]

    async with sessions() as session:  # one value changed: as many rows, another print
        await session.execute(
            update(Price).where(Price.day == dt.date(2026, 12, 2)).values(close=Decimal("101.01"))
        )
        await session.commit()
    changed = (await prints())["prices"]
    assert changed[0] == 3 and changed[1] != filled["prices"][1]


async def test_without_the_postgres_tools_the_check_fails_clearly(
    database_url, migrated_db, tmp_path, monkeypatch
):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(backup.BackupError, match="pg_dump is not installed"):
        await backup.check(database_url, tmp_path / "backups", today=TODAY)
    assert list((tmp_path / "backups").iterdir()) == []


def test_the_check_is_a_command_and_its_run_has_a_name():
    from plutos.app import build_parser

    assert build_parser().parse_args(["check-backup"]).command == "check-backup"
    assert jobs.JOB_INFO[jobs.BACKUP_CHECK].label == "Backup check"
