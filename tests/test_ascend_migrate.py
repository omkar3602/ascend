"""./ascend migrate: back up both databases, keep the newest few, then run flask db.

Runs the real script against a throwaway project (ASCEND_HOME) whose python
and flask are stubs, so nothing touches launchd or the live databases."""
import os
import shutil
import sqlite3
import stat
import subprocess

import pytest

from app import ROOT

pytestmark = pytest.mark.skipif(shutil.which("sqlite3") is None, reason="sqlite3 CLI not installed")

DATABASES = {"autoapply": "jobs.db", "leadpursuit": "emailsender.db"}


@pytest.fixture
def project(tmp_path):
    (tmp_path / "app.py").write_text("")
    bin_dir = tmp_path / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    for name in ("python", "flask"):
        stub = bin_dir / name
        stub.write_text('#!/bin/sh\necho "$@" >> "$ASCEND_HOME/flask.log"\n')
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    for app, file in DATABASES.items():
        instance = tmp_path / "apps" / app / "instance"
        instance.mkdir(parents=True)
        with sqlite3.connect(instance / file) as conn:
            conn.execute("CREATE TABLE marker (app TEXT)")
            conn.execute("INSERT INTO marker VALUES (?)", (app,))
    return tmp_path


def migrate(project, *args, **env):
    return subprocess.run([os.path.join(ROOT, "ascend"), "migrate", *args], capture_output=True, text=True,
                          env={**os.environ, "ASCEND_HOME": str(project), **env}, timeout=60)


def backups(project, app):
    return sorted(p.name for p in (project / "apps" / app / "instance" / "backups").iterdir())


def test_migrate_backs_up_both_databases_then_upgrades(project):
    done = migrate(project)
    assert done.returncode == 0, done.stderr
    for app, file in DATABASES.items():
        (name,) = backups(project, app)
        assert name.startswith(file + ".")
        with sqlite3.connect(project / "apps" / app / "instance" / "backups" / name) as conn:
            assert conn.execute("SELECT app FROM marker").fetchall() == [(app,)]  # a real, readable copy
    assert (project / "flask.log").read_text().splitlines() == ["--app app db upgrade"]


def test_stamp_arguments_pass_through(project):
    assert migrate(project, "stamp", "0001_baseline").returncode == 0
    assert (project / "flask.log").read_text().splitlines() == ["--app app db stamp 0001_baseline"]


def test_only_the_newest_backups_are_kept(project):
    for app, file in DATABASES.items():
        folder = project / "apps" / app / "instance" / "backups"
        folder.mkdir()
        for day in range(1, 13):  # twelve older backups
            (folder / f"{file}.202611{day:02d}-120000").write_text("old")
    done = migrate(project, BACKUPS_KEPT="10")
    assert done.returncode == 0, done.stderr
    for app, file in DATABASES.items():
        kept = backups(project, app)
        assert len(kept) == 10
        assert f"{file}.20261101-120000" not in kept and f"{file}.20261103-120000" not in kept  # the three oldest went
        assert f"{file}.20261104-120000" in kept and f"{file}.20261112-120000" in kept
        assert max(kept) > f"{file}.20261112-120000"  # the one just taken is there
    assert "removed old backup" in done.stdout


def test_a_failed_backup_stops_before_migrating(project):
    (project / "apps" / "leadpursuit" / "instance" / "emailsender.db").write_text("not a database")
    done = migrate(project)
    assert done.returncode != 0 and "nothing was migrated" in done.stderr
    assert not (project / "flask.log").exists()
