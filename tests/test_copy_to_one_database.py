"""Phase 3: tools/copy_to_one_database.py copies both SQLite files into the one
database. The sources are built from the Phase 2 schemas (tests/fixtures/,
dumped from the live files' schema, no data)."""
import json
import os
import pathlib
import sqlite3
from datetime import datetime

import flask_migrate
import pytest
from sqlalchemy import select

from app import create_app
from apps.autoapply.models import AutoApplyDecision, AutoApplyRun, Job
from apps.leadpursuit.models import Candidate, Contact, LeadActivity, SearchRun
from apps.tailorkit import config as tailorkit_config
from core.db import db
from core.models import Application, Company, JobPosting, ResumeVersion
from core.push import PushSubscription
from tests.dbutil import fresh_url
from tools import copy_to_one_database as tool

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _sqlite(path, schema, statements):
    with sqlite3.connect(path) as conn:
        conn.executescript((FIXTURES / schema).read_text())
        for sql, args in statements:
            conn.execute(sql, args)
    return path


@pytest.fixture
def sources(tmp_path):
    jobs = _sqlite(tmp_path / "jobs.db", "phase2_jobs.sql", [
        ("INSERT INTO jobs (id, source, external_id, title, company, location, job_url, status, created_at, status_changed_at, "
         "applied_via, tsenta_application_id, match_score) VALUES (7, 'simplify', 's7', 'Backend Engineer', 'Stripe, Inc.', "
         "'New York, NY', 'https://boards.greenhouse.io/stripe/7', 'applied', '2026-09-01 12:00:00.000001', "
         "'2026-09-02 13:00:00', 'auto', 'app-7', 88)", ()),
        ("INSERT INTO jobs (id, source, external_id, title, company, location, job_url, status, created_at) VALUES "
         "(9, 'jobright', 'j9', 'Data Engineer', 'Initech LLC', ?, 'https://initech.example/9', 'new', '2026-08-15 08:00:00')",
         ("Austin, TX; " * 120,)),   # longer than the old VARCHAR(255): Postgres must still take it
        ("INSERT INTO jobs (id, source, external_id, title, company, job_url, status, created_at) VALUES "
         "(10, 'tsenta', 't10', 'SRE', NULL, 'https://x.example/10', 'passed', '2026-08-16 08:00:00')", ()),
        ("INSERT INTO auto_apply_runs (id, started_at, trigger, dry_run, status, found) VALUES "
         "(3, '2026-11-26 11:00:00', 'schedule', 0, 'done', 5)", ()),
        ("INSERT INTO auto_apply_decisions (id, run_id, created_at, title, company, job_id, verdict, action) VALUES "
         "(40, 3, '2026-11-26 11:00:01', 'Backend Engineer', 'Stripe, Inc.', 7, 'pass', 'applied')", ()),
        ("INSERT INTO push_subscriptions (id, endpoint, p256dh, auth, created_at) VALUES "
         "(2, 'https://push.example/1', 'p', 'a', '2026-11-20 10:00:00')", ()),
    ])
    leads = _sqlite(tmp_path / "emailsender.db", "phase2_emailsender.sql", [
        ("INSERT INTO companies (id, name, normalized_name, created_at, updated_at) VALUES "
         "(5, 'Stripe', 'stripe', '2026-11-20 09:00:00', '2026-11-20 09:00:00')", ()),
        ("INSERT INTO search_runs (id, company_id, kind, query_text, status, started_at, contacts_found, emails_found, "
         "openings_found, drafts_created) VALUES (11, 5, 'import', 'leads.xlsx', 'completed', '2026-11-20 09:00:00', 1, 1, 1, 0)", ()),
        ("INSERT INTO contacts (id, company_id, first_surfaced_run_id, dedupe_key, full_name, email, created_at, stage, "
         "reached_out_by, follow_up_on) VALUES (21, 5, 11, 'email:ann@stripe.com', 'Ann Lee', 'ann@stripe.com', "
         "'2026-11-20 09:00:00', 'contacted', 'you', '2026-11-27')", ()),
        ("INSERT INTO lead_activities (id, contact_id, kind, happened_at, text, created_at) VALUES "
         "(31, 21, 'outreach', '2026-11-20 10:00:00', 'hi', '2026-11-20 10:00:00')", ()),
        ("INSERT INTO job_openings (id, search_run_id, company_id, source, title, url, description_snippet, source_board, created_at) "
         "VALUES (51, 11, 5, 'import', 'Platform Engineer', 'https://jobs.lever.co/stripe/1', 'Go', 'Lever', '2026-11-20 09:00:00')", ()),
        ("INSERT INTO discovery_runs (id, day, filename, rows_added, created_at) VALUES (61, '2026-11-26', 'leads.xlsx', 1, "
         "'2026-11-26 09:00:00')", ()),
        ("INSERT INTO candidates (id, run_id, day, company, dedupe_key, status, company_id, contact_id, created_at) VALUES "
         "(71, 61, '2026-11-26', 'Stripe', 'stripe||ann', 'kept', 5, 21, '2026-11-26 09:00:00')", ()),
    ])
    outputs = tmp_path / "outputs"
    (outputs / "20261116-150904-765c").mkdir(parents=True)
    (outputs / "20261116-150904-765c" / "job.json").write_text(json.dumps({
        "id": "20261116-150904-765c", "created_at": "2026-11-16T15:09:04", "status": "done", "company": "Stripe",
        "role": "New Grad Software Engineer", "base_label": "Software Engineer", "parent_id": None}))
    (outputs / "not-a-run").mkdir()
    return jobs, leads, outputs


@pytest.fixture
def target(tmp_path):
    url = fresh_url(tmp_path, "one.db")
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url})
    with app.app_context():
        flask_migrate.upgrade()
        yield app
        db.session.remove()


def _copy(sources):
    jobs, leads, outputs = sources
    with db.engine.begin() as conn:
        return tool.copy(conn, jobs, leads, str(outputs))


def test_every_row_arrives(target, sources):
    report = _copy(sources)
    assert all(source == copied for _, source, copied in report["counts"])
    assert Job.query.count() == 3 and JobPosting.query.count() == 4 and Application.query.count() == 3
    assert (SearchRun.query.count(), Contact.query.count(), LeadActivity.query.count(), Candidate.query.count()) == (1, 1, 1, 1)
    assert AutoApplyRun.query.one().dry_run is False and AutoApplyDecision.query.one().job_id == 7
    assert PushSubscription.query.one().endpoint == "https://push.example/1"


def test_autoapply_jobs_keep_their_ids_and_state(target, sources):
    _copy(sources)
    job = db.session.get(Job, 7)
    assert job.title == "Backend Engineer" and job.status == "applied" and job.applied_via == "auto"
    assert job.tsenta_application_id == "app-7" and job.match_score == 88 and job.job_url.endswith("/stripe/7")
    assert job.created_at == datetime(2026, 9, 1, 12, 0, 0, 1) and job.status_changed_at == datetime(2026, 9, 2, 13)
    assert len(db.session.get(Job, 9).location) > 255
    assert db.session.get(Job, 10).company_id is None


def test_company_names_match_leadpursuits_by_normalised_name(target, sources):
    report = _copy(sources)
    stripe = db.session.get(Company, 5)
    assert stripe.on_leads_board and db.session.get(Job, 7).company_id == 5   # "Stripe, Inc." is LeadPursuit's Stripe
    initech = Company.query.filter_by(normalized_name="initech").one()
    assert not initech.on_leads_board and initech.created_at == datetime(2026, 8, 15, 8)   # first seen, not today
    assert report["matched"] == ["stripe"] and report["created"] == ["initech"]


def test_leadpursuit_roles_and_resumes_join_the_company(target, sources):
    _copy(sources)
    role = JobPosting.query.filter_by(source="import").one()
    assert role.company_id == 5 and role.company_name == "Stripe" and role.description == "Go" and role.board_label == "Lever"
    assert role.applications.count() == 0   # never reaches AutoApply
    version = ResumeVersion.query.one()
    assert version.company_id == 5 and version.role == "New Grad Software Engineer" and version.status == "done"
    candidate = Candidate.query.one()
    assert candidate.company_id == 5 and candidate.contact_id == 21


def test_new_rows_after_the_copy_get_fresh_ids(target, sources):
    _copy(sources)
    highest = max(p.id for p in JobPosting.query.all())
    db.session.add(Job(source="simplify", external_id="new", title="New", company="Brand New Co", job_url="https://n.example"))
    db.session.commit()
    assert Job.query.filter_by(external_id="new").one().id == highest + 1
    assert Company.query.filter_by(normalized_name="brand new").one().id > 5


def test_a_count_mismatch_keeps_nothing(target, sources, monkeypatch):
    real = tool._read
    monkeypatch.setattr(tool, "_read", lambda path, table: real(path, table) * (2 if table == "contacts" else 1))
    with pytest.raises(Exception):
        _copy(sources)
    assert Company.query.count() == 0


def test_main_runs_once_into_an_empty_schema(target, sources, monkeypatch, capsys):
    jobs, leads, outputs = sources
    monkeypatch.setenv("DATABASE_URL", target.config["SQLALCHEMY_DATABASE_URI"])
    monkeypatch.setattr(tailorkit_config, "OUTPUTS_DIR", str(outputs))
    args = ["--autoapply", str(jobs), "--leadpursuit", str(leads)]
    assert tool.main(args + ["--dry-run"]) == 0 and "rolled back" in capsys.readouterr().out
    assert db.session.execute(select(Company.id)).first() is None
    assert tool.main(args) == 0
    assert "Done" in capsys.readouterr().out and Company.query.count() == 2
    assert tool.main(args) == 1 and "runs once" in capsys.readouterr().err


def test_main_needs_the_schema_first(tmp_path, sources, monkeypatch, capsys):
    jobs, leads, _ = sources
    monkeypatch.setenv("DATABASE_URL", fresh_url(tmp_path, "empty.db"))
    assert tool.main(["--autoapply", str(jobs), "--leadpursuit", str(leads)]) == 1
    assert "flask db upgrade" in capsys.readouterr().err
    assert os.path.exists(jobs)
