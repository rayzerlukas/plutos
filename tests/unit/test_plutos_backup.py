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
