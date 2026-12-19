"""migrations/ owns the schema. Phase 2's "done when", kept through Phase 3:
`flask db upgrade` builds the schema on a fresh machine. Since Phase 3 that's
one database (DATABASE_URL) holding every app's tables and the shared core."""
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
from tests.dbutil import fresh_url

AUTOAPPLY_TABLES = {"push_subscriptions", "auto_apply_runs", "auto_apply_decisions", "seen_openings"}
LEADPURSUIT_TABLES = {"search_runs", "contacts", "lead_activities", "discovery_runs", "candidates", "inbox_files"}
DREAMLIST_TABLES = {"application_activities", "discovered_openings"}
TODAY_TABLES = {"today_notes", "today_todos"}
CORE_TABLES = {"companies", "job_postings", "applications", "resume_versions"}
ALL_TABLES = AUTOAPPLY_TABLES | LEADPURSUIT_TABLES | DREAMLIST_TABLES | TODAY_TABLES | CORE_TABLES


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
    assert current is None and head == "0013_decision_resume_variant"
    assert migrations.warn_if_behind(app) is True
    assert "run ./ascend migrate" in caplog.text
    caplog.clear()
    with app.app_context():
        flask_migrate.stamp(revision="head")
    assert migrations.warn_if_behind(app) is False and caplog.text == ""


def _env(tmp_path, url):
    return {**os.environ, "DATABASE_URL": url,
            "AUTOAPPLY_INSTANCE_DIR": str(tmp_path / "autoapply"),
            "LEADPURSUIT_INSTANCE_DIR": str(tmp_path / "leadpursuit"),
            "TAILORKIT_INSTANCE_DIR": str(tmp_path / "tailorkit")}


def test_flask_db_upgrade_builds_the_schema_on_a_fresh_machine(tmp_path, url):
    env = _env(tmp_path, url)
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


def test_0007_folds_dreamlists_seven_stages_into_five(app):
    """#98: only manual cards move, and only their status: dates, history and AutoApply's rows stay as they were."""
    import sqlalchemy as sa
    from core.db import db
    with app.app_context():
        flask_migrate.upgrade(revision="0006_inbox_files")
        run = lambda sql: db.session.execute(sa.text(sql))
        rows = [("manual", "saved"), ("manual", "tailoring"), ("manual", "applied"), ("manual", "assessment"), ("manual", "interviewing"),
                ("manual", "offer"), ("manual", "closed"), ("auto", "tailoring")]
        for i, (channel, status) in enumerate(rows, 1):
            db.session.execute(sa.text("INSERT INTO job_postings (id, source, title, created_at) VALUES (:i, 'dreamlist', 'SWE', '2026-11-27 10:00:00')"), {"i": i})
            db.session.execute(sa.text("INSERT INTO applications (id, posting_id, channel, status, status_changed_at, created_at) "
                                       "VALUES (:i, :i, :c, :s, '2026-11-27 11:00:00', '2026-11-27 10:00:00')"), {"i": i, "c": channel, "s": status})
        db.session.execute(sa.text("INSERT INTO application_activities (application_id, kind, happened_at, text, created_at) "
                                   "VALUES (2, 'stage', '2026-11-27 11:00:00', 'Saved → Tailoring', '2026-11-27 11:00:00')"))
        db.session.commit()
        before = run("SELECT id, status_changed_at, created_at FROM applications ORDER BY id").fetchall()
        db.session.commit()
        flask_migrate.upgrade()
        assert [r[0] for r in run("SELECT status FROM applications ORDER BY id")] == [
            "saved", "saved", "applied", "interviewing", "interviewing", "offer", "closed", "tailoring"]   # the auto row is untouched
        assert run("SELECT id, status_changed_at, created_at FROM applications ORDER BY id").fetchall() == before
        assert run("SELECT text FROM application_activities").scalar() == "Saved → Tailoring"
        db.session.commit()
        flask_migrate.downgrade(revision="0006_inbox_files")   # nothing to undo, and it doesn't fail
        flask_migrate.upgrade()


def test_0008_drops_two_unused_columns_and_keeps_every_run(app):
    """#82: drafts_created and step_log go; the runs, and the people who point at them, stay."""
    import sqlalchemy as sa
    from core.db import db
    with app.app_context():
        flask_migrate.upgrade(revision="0007_dreamlist_stages")
        run = lambda sql: db.session.execute(sa.text(sql))
        columns = lambda: {c["name"] for c in inspect(db.engine).get_columns("search_runs")}
        run("INSERT INTO companies (id, name, normalized_name, on_leads_board, is_target, created_at, updated_at) VALUES (1, 'Acme', 'acme', TRUE, FALSE, '2026-11-27 10:00:00', '2026-11-27 10:00:00')")
        run("INSERT INTO search_runs (id, company_id, kind, query_text, status, started_at, contacts_found, emails_found, openings_found, drafts_created) "
            "VALUES (7, 1, 'import', 'leads.xlsx', 'completed', '2026-11-27 10:00:00', 1, 1, 0, 0)")
        run("INSERT INTO contacts (id, company_id, first_surfaced_run_id, dedupe_key, full_name, created_at, stage, reached_out_by) "
            "VALUES (3, 1, 7, 'name:jane', 'Jane', '2026-11-27 10:00:00', 'reach', 'you')")
        db.session.commit()
        flask_migrate.upgrade()
        assert not {"drafts_created", "step_log"} & columns()
        assert run("SELECT r.query_text, c.full_name FROM search_runs r JOIN contacts c ON c.first_surfaced_run_id = r.id").fetchall() == [("leads.xlsx", "Jane")]
        db.session.commit()
        flask_migrate.downgrade(revision="0007_dreamlist_stages")
        assert {"drafts_created", "step_log"} <= columns()
        assert run("SELECT drafts_created, step_log FROM search_runs").fetchall() == [(0, None)]
        db.session.commit()
        flask_migrate.upgrade()


def test_0012_keeps_the_todos_in_the_order_they_showed(app):
    """#160: the new position column is filled oldest first, so nothing moves on upgrade."""
    import sqlalchemy as sa
    from today import day_start_utc, notes
    with app.app_context():
        flask_migrate.upgrade(revision="0011_seen_openings")
        run = lambda sql: db.session.execute(sa.text(sql))
        # No explicit ids: on Postgres those don't move the id sequence, so the todo added below would collide.
        for i, text in ((1, "first"), (2, "second"), (3, "third")):
            run(f"INSERT INTO today_todos (text, created_at) VALUES ('{text}', '2026-12-07 1{i}:00:00')")
        db.session.commit()
        flask_migrate.upgrade()
        assert run("SELECT id, position FROM today_todos ORDER BY id").fetchall() == [(1, 1), (2, 2), (3, 3)]
        assert [t.text for t in notes.todos(day_start_utc())] == ["first", "second", "third"]
        notes.add_todo("fourth")
        assert [t.text for t in notes.todos(day_start_utc())][-1] == "fourth"
        db.session.commit()
        flask_migrate.downgrade(revision="0011_seen_openings")
        assert "position" not in {c["name"] for c in inspect(db.engine).get_columns("today_todos")}
        db.session.commit()
        flask_migrate.upgrade()
        db.session.remove()
