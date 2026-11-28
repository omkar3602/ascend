"""migrations/ owns the schema. Phase 2's "done when", kept through Phase 3:
`flask db upgrade` builds the schema on a fresh machine. Since Phase 3 that's
one database (DATABASE_URL) holding every app's tables and the shared core."""
import logging
import os
import subprocess
import sys
from datetime import datetime

import flask_migrate
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from app import ROOT, create_app
from apps.dreamlist.models import ApplicationActivity
from core import migrations
from core.db import db
from core.models import Application, JobPosting
from tests.dbutil import fresh_url

AUTOAPPLY_TABLES = {"push_subscriptions", "auto_apply_runs", "auto_apply_decisions"}
LEADPURSUIT_TABLES = {"search_runs", "contacts", "lead_activities", "discovery_runs", "candidates", "inbox_files"}
DREAMLIST_TABLES = {"application_activities"}
CORE_TABLES = {"companies", "job_postings", "applications", "resume_versions"}
ALL_TABLES = AUTOAPPLY_TABLES | LEADPURSUIT_TABLES | DREAMLIST_TABLES | CORE_TABLES


@pytest.fixture
def url(tmp_path):
    return fresh_url(tmp_path)


@pytest.fixture
def app(url):
    return create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url}, background=False)


def _tables(url):
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_startup_never_creates_or_changes_tables(app, url):
    with app.app_context():
        with db.engine.connect():
            pass
    assert _tables(url) == set()


def test_upgrade_builds_the_whole_schema(app, url):
    with app.app_context():
        flask_migrate.upgrade()
    assert _tables(url) == ALL_TABLES | {"alembic_version"}


def test_dreamlist_upgrade_consolidates_only_manual_statuses(app):
    statuses = {
        "saved": "to_apply",
        "tailoring": "to_apply",
        "applied": "applied",
        "assessment": "responses",
        "interviewing": "responses",
        "offer": "responses",
        "closed": "closed",
    }
    changed_at = datetime(2026, 11, 27, 12)
    with app.app_context():
        flask_migrate.upgrade(revision="0006_inbox_files")
        for status in statuses:
            posting = JobPosting(source="dreamlist", title=status)
            manual = Application(posting=posting, channel="manual", status=status, status_changed_at=changed_at)
            manual.activities.append(ApplicationActivity(kind="stage", text=status))
            automatic = Application(posting=posting, channel="auto", status=status)
            db.session.add_all([manual, automatic])
        db.session.commit()
        flask_migrate.upgrade()
        db.session.expire_all()

        for card in Application.query.all():
            original = card.posting.title
            if card.channel == "manual":
                assert card.status == statuses[original]
                assert card.status_changed_at == changed_at
                assert [activity.text for activity in card.activities] == [original]
            else:
                assert card.status == original


def test_migrations_match_the_models_exactly(app):
    """A model change without a migration fails here."""
    with app.app_context():
        flask_migrate.upgrade()
        with db.engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), db.metadata)
    assert diff == []


def test_downgrade_to_nothing_and_back(app, url):
    with app.app_context():
        flask_migrate.upgrade()
        flask_migrate.downgrade(revision="base")
        assert _tables(url) == {"alembic_version"}
        flask_migrate.upgrade()
    assert ALL_TABLES <= _tables(url)


def test_status_says_when_the_database_is_behind(app, caplog):
    caplog.set_level(logging.WARNING)
    current, head = migrations.status(app)
    assert current is None and head == "0007_dreamlist_lanes"
    assert migrations.warn_if_behind(app) is True
    assert "run ./ascend migrate" in caplog.text
    caplog.clear()
    with app.app_context():
        flask_migrate.stamp(revision="head")
    assert migrations.warn_if_behind(app) is False and caplog.text == ""


def _env(tmp_path, url):
    return {**os.environ, "DRY_RUN": "true", "DATABASE_URL": url,
            "AUTOAPPLY_INSTANCE_DIR": str(tmp_path / "autoapply"),
            "LEADPURSUIT_INSTANCE_DIR": str(tmp_path / "leadpursuit"),
            "TAILORKIT_INSTANCE_DIR": str(tmp_path / "tailorkit")}


def test_flask_db_upgrade_builds_the_schema_on_a_fresh_machine(tmp_path, url):
    env = _env(tmp_path, url)
    env.pop("AUTOAPPLY_NO_BACKGROUND", None)  # the CLI must not start threads even without it
    done = subprocess.run([sys.executable, "-m", "flask", "--app", "app", "db", "upgrade"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert ALL_TABLES <= _tables(url)
    assert "background thread started" not in done.stderr + done.stdout


def test_no_database_url_fails_loudly(monkeypatch):
    """No default: the scheduler must never start on a new, empty database."""
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(RuntimeError, match="DATABASE_URL isn't set"):
        create_app()


def test_a_plain_postgres_url_uses_psycopg(monkeypatch):
    import app as app_module

    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/ascend")
    assert app_module.database_url() == "postgresql+psycopg://localhost/ascend"
    assert app_module.engine_options("postgresql+psycopg://localhost/ascend") == {"pool_pre_ping": True}
    assert app_module.engine_options("sqlite:///x.db") == {"connect_args": {"timeout": 30}}


def test_background_threads_start_only_when_asked(monkeypatch, url):
    from apps.autoapply import web as autoapply_web

    started = []
    for name in ("start_apply_worker", "start_auto_apply_schedule"):
        monkeypatch.setattr(autoapply_web, name, lambda app, name=name: started.append(name))
    from apps.leadpursuit import web as leadpursuit_web
    from apps.tailorkit.services import jobs
    monkeypatch.setattr(leadpursuit_web.DailyJob, "start", lambda self, app: None)
    monkeypatch.setattr(jobs, "start_runners", lambda app: None)
    config = {"SQLALCHEMY_DATABASE_URI": url}
    create_app(config)
    assert started == []  # tools, tests and `flask db ...` never start a second scheduler
    create_app(config, background=True)
    assert sorted(started) == ["start_apply_worker", "start_auto_apply_schedule"]   # the 11 AM reminder became the 10 AM summary (#79)


def test_autogenerate_with_no_model_change_writes_nothing(tmp_path, url):
    import shutil
    migrations_copy = tmp_path / "migrations"
    shutil.copytree(os.path.join(ROOT, "migrations"), migrations_copy, ignore=shutil.ignore_patterns("__pycache__"))
    env = _env(tmp_path, url)
    flask = [sys.executable, "-m", "flask", "--app", "app", "db"]
    up = subprocess.run(flask + ["upgrade", "-d", str(migrations_copy)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert up.returncode == 0, up.stderr
    before = sorted(p.name for p in (migrations_copy / "versions").glob("*.py"))
    done = subprocess.run(flask + ["migrate", "-d", str(migrations_copy), "-m", "nothing"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert "No changes in schema detected" in done.stderr + done.stdout
    assert sorted(p.name for p in (migrations_copy / "versions").glob("*.py")) == before
