"""Phase 4: background work runs in the worker process (worker.py), not the
website. Done when: restarting the website doesn't interrupt an apply pass or
a tailoring run."""
import json
import os
import shutil
import threading
from datetime import datetime

import pytest

import worker
from app import create_app
from apps.autoapply import web as autoapply_web
from apps.autoapply.automation import tasks
from apps.autoapply.models import Job
from apps.leadpursuit import web as leadpursuit_web
from apps.tailorkit.services import jobs
from core.db import db
from core.models import ResumeVersion
from tests.dbutil import fresh_url


@pytest.fixture
def url(tmp_path):
    return fresh_url(tmp_path)


@pytest.fixture
def app(url):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url})
    with app.app_context():
        db.create_all()
    return app


@pytest.fixture(autouse=True)
def leave_no_runs_behind():
    """TailorKit's outputs folder is shared by the test session; remove the runs made here."""
    os.makedirs(jobs.config.OUTPUTS_DIR, exist_ok=True)
    before = set(os.listdir(jobs.config.OUTPUTS_DIR))
    yield
    for name in set(os.listdir(jobs.config.OUTPUTS_DIR)) - before:
        shutil.rmtree(os.path.join(jobs.config.OUTPUTS_DIR, name), ignore_errors=True)


@pytest.fixture
def no_threads(monkeypatch):
    """Record which background starters run, without starting anything."""
    started = []
    for name in ("start_apply_worker", "start_daily_reminder", "start_auto_apply_schedule"):
        monkeypatch.setattr(autoapply_web, name, lambda app, name=name: started.append(name))
    monkeypatch.setattr(leadpursuit_web.DailyJob, "start", lambda self, app: started.append(self.name))
    monkeypatch.setattr(jobs, "start_runners", lambda app: started.append("tailoring runners"))
    monkeypatch.setattr(leadpursuit_web.config, "LEADS_INBOX_TOKEN", "")   # off unless a test turns it on
    monkeypatch.delenv("LEADS_INBOX_TOKEN", raising=False)                 # DreamList's openings inbox too (#40)
    return started


def _run_folder(run_id, status):
    os.makedirs(os.path.join(jobs.config.OUTPUTS_DIR, run_id), exist_ok=True)
    job = {"id": run_id, "created_at": "2026-11-27T01:00:00", "status": status, "step": "x", "base_label": "Software Engineer",
           "job_description": "jd", "instructions": "", "parent_id": None, "email": "", "projects": None,
           "company": "", "role": "", "candidate": "", "changes": [], "notes": [], "pages": None, "error": None}
    jobs._save(job)
    jobs.record(job)
    return job


def test_the_website_starts_no_background_work_and_the_worker_starts_all_of_it(url, no_threads):
    create_app({"SQLALCHEMY_DATABASE_URI": url})
    assert no_threads == []
    create_app({"SQLALCHEMY_DATABASE_URI": url}, background=True)
    assert sorted(no_threads) == ["dismissed cleanup", "follow-up reminder", "start_apply_worker", "start_auto_apply_schedule",
                                  "start_daily_reminder", "tailoring runners"]


def test_the_worker_checks_the_leads_inbox_once_its_set_up(url, no_threads, monkeypatch):
    """Phase 4b (daily since #41): the inbox check runs in the worker, never the website, and only with a repo and token."""
    monkeypatch.setattr(leadpursuit_web.config, "LEADS_INBOX_REPO", "omkar/ascend-inbox")
    monkeypatch.setattr(leadpursuit_web.config, "LEADS_INBOX_TOKEN", "token")
    create_app({"SQLALCHEMY_DATABASE_URI": url})
    assert no_threads == []
    create_app({"SQLALCHEMY_DATABASE_URI": url}, background=True)
    assert "leads inbox" in no_threads


def test_the_website_only_queues_a_tailoring_run(app, monkeypatch):
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    with app.app_context():
        run_id = jobs.create("A job description " * 10, "")
        assert ResumeVersion.query.filter_by(run_id=run_id).one().status == "queued"
    assert started == []   # nothing runs in the website


def test_restarting_the_website_leaves_runs_and_applies_alone(app, url, no_threads):
    with app.app_context():
        _run_folder("20261127-010000-aaaa", "running")
        _run_folder("20261127-010000-bbbb", "queued")
        db.session.add(Job(source="simplify", external_id="a", title="SWE", company="Acme", job_url="https://a.example",
                           status="applying", applied_via="auto", status_changed_at=datetime.utcnow()))
        db.session.commit()
    create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url})   # the website restarts
    with app.app_context():
        assert jobs.load("20261127-010000-aaaa")["status"] == "running"
        assert jobs.load("20261127-010000-bbbb")["status"] == "queued"
        assert Job.query.one().status == "applying"


def test_a_run_carries_on_while_the_website_restarts(app, url, monkeypatch):
    """The worker's run is in its own process: building a new website app in
    the middle of it changes nothing, and the run finishes."""
    halfway, finish = threading.Event(), threading.Event()

    def slow_work(job):
        jobs._update(job, step="Tailoring to the job description", company="Globex", role="SRE")
        halfway.set()
        assert finish.wait(10)
        jobs._update(job, status=jobs.DONE, step="Done")

    monkeypatch.setattr(jobs, "_work", slow_work)
    with app.app_context():
        run_id = jobs.create("A job description " * 10, "")
    done = []
    runner = threading.Thread(target=lambda: app.app_context().push() or done.append(jobs.run_next()))
    runner.start()
    assert halfway.wait(10)
    create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url})   # the website restarts mid-run
    finish.set()
    runner.join(10)
    assert done == [run_id] and jobs.load(run_id)["status"] == "done"
    with app.app_context():
        assert ResumeVersion.query.filter_by(run_id=run_id).one().status == "done"


def test_a_worker_restart_requeues_runs_and_flags_applies(app):
    """Only the worker's own restart touches them: a run starts over (safe to
    repeat), an apply in flight is flagged for a look, never resent."""
    with app.app_context():
        _run_folder("20261127-020000-cccc", "running")
        db.session.add(Job(source="simplify", external_id="b", title="SWE", company="Acme", job_url="https://b.example",
                           status="applying", applied_via="auto", status_changed_at=datetime.utcnow()))
        db.session.commit()
        jobs.requeue_interrupted()
        tasks._flag_orphaned_applying(app)
        assert jobs.load("20261127-020000-cccc")["status"] == "queued"
        assert ResumeVersion.query.filter_by(run_id="20261127-020000-cccc").one().status == "queued"
        assert Job.query.one().status == "apply_failed"


def test_two_runners_never_take_the_same_run(app):
    with app.app_context():
        _run_folder("20261127-030000-dddd", "queued")
        assert jobs._claim() == "20261127-030000-dddd"
        assert jobs._claim() is None


def test_worker_main_builds_the_app_with_background_work(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "create_app", lambda **kw: calls.append(kw) or object())
    monkeypatch.setattr(worker.migrations, "warn_if_behind", lambda app: False)

    class Stopped:
        def wait(self, timeout=None):
            return True

    monkeypatch.setattr(worker.threading, "Event", Stopped)
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    assert worker.main() == 0 and calls == [{"background": True}]
