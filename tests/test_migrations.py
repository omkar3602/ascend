"""Phase 2: migrations/ owns both schemas. Done when `flask db upgrade` builds
both schemas on a fresh machine."""
import logging
import os
import subprocess
import sys

import flask_migrate
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from app import ROOT, create_app
from core import migrations
from core.db import db

AUTOAPPLY_TABLES = {"jobs", "push_subscriptions", "auto_apply_runs", "auto_apply_decisions"}
LEADPURSUIT_TABLES = {"companies", "search_runs", "contacts", "lead_activities", "job_openings",
                      "discovery_runs", "candidates"}


@pytest.fixture
def paths(tmp_path):
    return {"autoapply": tmp_path / "jobs.db", "leadpursuit": tmp_path / "emailsender.db"}


@pytest.fixture
def app(paths):
    return create_app({"TESTING": True, "SQLALCHEMY_BINDS": {k: f"sqlite:///{v}" for k, v in paths.items()}},
                      background=False)


def _tables(path):
    return set(inspect(create_engine(f"sqlite:///{path}")).get_table_names())


def test_startup_never_creates_or_changes_tables(app, paths):
    with app.app_context():
        for bind in paths:
            with db.engines[bind].connect():
                pass
    assert _tables(paths["autoapply"]) == set() and _tables(paths["leadpursuit"]) == set()


def test_upgrade_builds_each_schema_in_its_own_file(app, paths):
    with app.app_context():
        flask_migrate.upgrade()
    assert _tables(paths["autoapply"]) == AUTOAPPLY_TABLES | {"alembic_version"}
    assert _tables(paths["leadpursuit"]) == LEADPURSUIT_TABLES | {"alembic_version"}


@pytest.mark.parametrize("bind", ["autoapply", "leadpursuit"])
def test_migrations_match_the_models_exactly(app, bind):
    """A model change without a migration fails here."""
    with app.app_context():
        flask_migrate.upgrade()
        with db.engines[bind].connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), db.metadatas[bind])
    assert diff == []


def test_downgrade_to_nothing_and_back(app, paths):
    with app.app_context():
        flask_migrate.upgrade()
        flask_migrate.downgrade(revision="base")
        assert _tables(paths["autoapply"]) == {"alembic_version"}
        assert _tables(paths["leadpursuit"]) == {"alembic_version"}
        flask_migrate.upgrade()
    assert LEADPURSUIT_TABLES <= _tables(paths["leadpursuit"])


def test_status_says_when_a_database_is_behind(app, caplog):
    caplog.set_level(logging.WARNING)
    head = migrations.status(app)["autoapply"][1]
    assert migrations.status(app) == {"autoapply": (None, head), "leadpursuit": (None, head)}
    assert migrations.warn_if_behind(app) == ["autoapply", "leadpursuit"]
    assert "run ./ascend migrate" in caplog.text
    caplog.clear()
    with app.app_context():
        flask_migrate.stamp(revision="head")
    assert migrations.warn_if_behind(app) == [] and caplog.text == ""


def test_upgrading_a_database_with_data_keeps_the_data(app, paths):
    """What the live databases go through: at 0001_baseline with real rows, then upgraded to head."""
    with app.app_context():
        flask_migrate.upgrade(revision="0001_baseline")
        with db.engines["leadpursuit"].begin() as conn:
            conn.exec_driver_sql("INSERT INTO companies (name, normalized_name, created_at, updated_at) "
                                 "VALUES ('Acme', 'acme', '2026-11-26', '2026-11-26')")
        flask_migrate.upgrade()
        with db.engines["leadpursuit"].connect() as conn:
            assert conn.exec_driver_sql("SELECT name FROM companies").fetchall() == [("Acme",)]
    assert {"discovery_runs", "candidates"} <= _tables(paths["leadpursuit"])


def test_flask_db_upgrade_builds_both_schemas_on_a_fresh_machine(tmp_path):
    env = {**os.environ, "DRY_RUN": "true",
           "AUTOAPPLY_INSTANCE_DIR": str(tmp_path / "autoapply"),
           "LEADPURSUIT_INSTANCE_DIR": str(tmp_path / "leadpursuit"),
           "TAILORKIT_INSTANCE_DIR": str(tmp_path / "tailorkit")}
    env.pop("AUTOAPPLY_NO_BACKGROUND", None)  # the CLI must not start threads even without it
    done = subprocess.run([sys.executable, "-m", "flask", "--app", "app", "db", "upgrade"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert AUTOAPPLY_TABLES <= _tables(tmp_path / "autoapply" / "jobs.db")
    assert LEADPURSUIT_TABLES <= _tables(tmp_path / "leadpursuit" / "emailsender.db")
    assert "background thread started" not in done.stderr + done.stdout


def test_background_threads_start_only_when_asked(monkeypatch, paths):
    from apps.autoapply import web as autoapply_web

    started = []
    for name in ("start_apply_worker", "start_daily_reminder", "start_auto_apply_schedule"):
        monkeypatch.setattr(autoapply_web, name, lambda app, name=name: started.append(name))
    binds = {"SQLALCHEMY_BINDS": {k: f"sqlite:///{v}" for k, v in paths.items()}}
    create_app(binds)
    assert started == []  # tools, tests and `flask db ...` never start a second scheduler
    create_app(binds, background=True)
    assert sorted(started) == ["start_apply_worker", "start_auto_apply_schedule", "start_daily_reminder"]


def test_autogenerate_with_no_model_change_writes_nothing(tmp_path):
    """Alembic asks once per database whether a revision is empty; an unchanged
    first database once made it drop the second database's changes."""
    import shutil
    migrations_copy = tmp_path / "migrations"
    shutil.copytree(os.path.join(ROOT, "migrations"), migrations_copy, ignore=shutil.ignore_patterns("__pycache__"))
    env = {**os.environ, "DRY_RUN": "true",
           "AUTOAPPLY_INSTANCE_DIR": str(tmp_path / "autoapply"),
           "LEADPURSUIT_INSTANCE_DIR": str(tmp_path / "leadpursuit"),
           "TAILORKIT_INSTANCE_DIR": str(tmp_path / "tailorkit")}
    flask = [sys.executable, "-m", "flask", "--app", "app", "db"]
    up = subprocess.run(flask + ["upgrade", "-d", str(migrations_copy)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert up.returncode == 0, up.stderr
    before = sorted(p.name for p in (migrations_copy / "versions").glob("*.py"))
    done = subprocess.run(flask + ["migrate", "-d", str(migrations_copy), "-m", "nothing"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert "No changes in schema detected" in done.stderr + done.stdout
    assert sorted(p.name for p in (migrations_copy / "versions").glob("*.py")) == before
