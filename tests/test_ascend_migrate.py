"""./ascend migrate: back up the database (core/backup.py), then run flask db.

The script runs against a throwaway project (ASCEND_HOME) whose python and
flask are stubs, so nothing touches launchd or the live database; the real
backup is tested on its own below."""
import os
import shutil
import sqlite3
import stat
import subprocess

import pytest

from app import ROOT
from core import backup


@pytest.fixture
def project(tmp_path):
    (tmp_path / "app.py").write_text("")
    bin_dir = tmp_path / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    for name in ("python", "flask"):
        stub = bin_dir / name
        # The python stub stands in for `python -m core.backup`; FAIL_BACKUP makes it fail.
        fail = 'if [ -n "$FAIL_BACKUP" ]; then exit 1; fi\n' if name == "python" else ""
        stub.write_text(f'#!/bin/sh\n{fail}echo "{name} $@" >> "$ASCEND_HOME/calls.log"\n')
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return tmp_path


def migrate(project, *args, **env):
    return subprocess.run([os.path.join(ROOT, "ascend"), "migrate", *args], capture_output=True, text=True,
                          env={**os.environ, "ASCEND_HOME": str(project), **env}, timeout=60)


def calls(project):
    return (project / "calls.log").read_text().splitlines()


def test_migrate_backs_up_then_upgrades(project):
    done = migrate(project)
    assert done.returncode == 0, done.stderr
    assert calls(project) == ["python -m core.backup", "flask --app app db upgrade"]


def test_stamp_arguments_pass_through(project):
    assert migrate(project, "stamp", "0003_one_database").returncode == 0
    assert calls(project)[-1] == "flask --app app db stamp 0003_one_database"


def test_a_failed_backup_stops_before_migrating(project):
    done = migrate(project, FAIL_BACKUP="1")
    assert done.returncode != 0 and "nothing was migrated" in done.stderr
    assert not (project / "calls.log").exists()


def _sqlite(path, marker):
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE marker (v TEXT)")
        conn.execute("INSERT INTO marker VALUES (?)", (marker,))


def test_a_sqlite_database_is_copied_online(tmp_path):
    _sqlite(tmp_path / "ascend.db", "live")
    path = backup.backup(f"sqlite:///{tmp_path / 'ascend.db'}", tmp_path / "backups", stamp="20261126-120000")
    assert os.path.basename(path) == "ascend.db.20261126-120000"
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT v FROM marker").fetchall() == [("live",)]   # a real, readable copy


def test_only_the_newest_backups_are_kept(tmp_path):
    _sqlite(tmp_path / "ascend.db", "live")
    folder = tmp_path / "backups"
    folder.mkdir()
    for day in range(1, 13):   # twelve older backups
        (folder / f"ascend.db.202611{day:02d}-120000").write_text("old")
    (folder / "other.db.20261101-120000").write_text("not ours")
    backup.backup(f"sqlite:///{tmp_path / 'ascend.db'}", folder, keep=10, stamp="20261126-120000")
    kept = sorted(p.name for p in folder.iterdir() if p.name.startswith("ascend.db."))
    assert len(kept) == 10 and kept[-1] == "ascend.db.20261126-120000"
    assert "ascend.db.20261103-120000" not in kept and "ascend.db.20261104-120000" in kept
    assert (folder / "other.db.20261101-120000").exists()


def test_a_missing_database_url_backs_up_nothing(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(backup, "load_dotenv", lambda path: None)
    assert backup.main() == 1 and "nothing was backed up" in capsys.readouterr().err


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL", "").startswith("postgresql"), reason="needs Postgres")
def test_postgres_is_dumped_with_pg_dump(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text

    from tests.dbutil import fresh_url

    url = fresh_url(tmp_path)
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE marker (v TEXT)"))
        conn.execute(text("INSERT INTO marker VALUES ('live')"))
    engine.dispose()
    try:
        path = backup.backup(url, tmp_path / "backups", stamp="20261126-120000")
    except RuntimeError as exc:
        if "pg_dump not found" in str(exc):
            pytest.skip(str(exc))
        raise
    assert path.endswith(".20261126-120000.dump") and os.path.getsize(path) > 0
    restore = shutil.which("pg_restore") or os.path.join(os.path.dirname(backup._pg_dump()), "pg_restore")
    listing = subprocess.run([restore, "--list", path], capture_output=True, text=True)
    assert "marker" in listing.stdout
