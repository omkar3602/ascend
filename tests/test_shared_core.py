"""Phase 3: the shared core tables (core/models.py) and how the apps use them."""
import pytest

from app import create_app
from apps.autoapply.models import Job
from apps.leadpursuit.models import Contact, JobOpening, SearchRun
from apps.leadpursuit.services import dedupe
from core import companies
from core.db import db
from core.models import Application, Company, JobPosting
from tests.dbutil import fresh_url


@pytest.fixture
def app(tmp_path, monkeypatch):
    from apps.leadpursuit.services import startup_search
    monkeypatch.setattr(startup_search, "_load", lambda: [])
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


def _job(n=1, company="Stripe, Inc.", **kw):
    job = Job(source="simplify", external_id=f"s{n}", title=f"Engineer {n}", company=company,
              job_url=f"https://boards.greenhouse.io/x/{n}", **kw)
    db.session.add(job)
    db.session.commit()
    return job


def test_a_job_is_a_shared_posting_plus_autoapplys_application(app):
    job = _job()
    posting = db.session.get(JobPosting, job.id)
    (application,) = Application.query.all()
    assert posting.title == "Engineer 1" and posting.url == "https://boards.greenhouse.io/x/1"
    assert application.posting_id == job.id and application.channel == "auto" and application.status == "new"
    assert job.application_id == application.id and job.job_board == "Greenhouse" == posting.board


def test_jobs_link_to_one_company_by_normalised_name(app):
    a, b = _job(1, "Stripe, Inc."), _job(2, "stripe")
    assert a.company_id == b.company_id
    company = db.session.get(Company, a.company_id)
    assert company.name == "Stripe, Inc." and company.normalized_name == "stripe"
    assert not company.on_leads_board   # AutoApply's companies aren't leads


def test_a_new_company_name_on_an_existing_job_relinks_it(app):
    job = _job(1, "Acme")
    job.company = "Globex"
    db.session.commit()
    assert db.session.get(Company, job.company_id).name == "Globex"


def test_leadpursuit_roles_never_reach_autoapply(app):
    """The lanes stay apart: a role LeadPursuit adds is a posting with no
    application, so no AutoApply query (the swipe queue, the hourly pass) sees it."""
    company = companies.get_or_create("Lumen")
    db.session.add(JobOpening(company_id=company.id, company_name="Lumen", source="import", title="Data Scientist",
                              url="https://lumen.example/1"))
    db.session.commit()
    job = _job()
    assert JobPosting.query.count() == 2
    assert [j.id for j in Job.query.all()] == [job.id]
    assert Job.query.filter_by(status="new").count() == 1


def test_deleting_a_job_removes_both_rows(app):
    job = _job()
    db.session.delete(job)
    db.session.commit()
    assert JobPosting.query.count() == 0 and Application.query.count() == 0


def test_merging_companies_moves_every_apps_rows(app):
    job = _job(1, "Meta Platforms")
    lead_co = companies.get_or_create("Meta")
    lead_co.on_leads_board = True
    run = SearchRun(company_id=lead_co.id, kind="import", query_text="x.xlsx", status="completed")
    db.session.add(run)
    db.session.flush()
    db.session.add(Contact(company_id=lead_co.id, first_surfaced_run_id=run.id, dedupe_key="email:a@meta.com",
                           full_name="Ann", email="a@meta.com"))
    db.session.commit()
    source_id = lead_co.id
    target = dedupe.merge_companies(source_id, job.company_id)
    assert target.on_leads_board and Contact.query.one().company_id == target.id
    assert SearchRun.query.one().company_id == target.id
    assert db.session.get(Company, source_id) is None and Company.query.count() == 1


def test_removing_a_card_keeps_a_company_another_app_knows(app):
    client = app.test_client()
    job = _job(1, "Acme")
    company = db.session.get(Company, job.company_id)
    company.on_leads_board = True
    db.session.add(JobOpening(company_id=company.id, company_name="Acme", source="manual", title="Role"))
    db.session.commit()
    assert client.post(f"/leadpursuit/company/{company.id}/remove").status_code == 302
    company = db.session.get(Company, job.company_id)
    assert company is not None and not company.on_leads_board
    assert [p.source for p in JobPosting.query.all()] == ["simplify"]   # only LeadPursuit's own role went

    lone = companies.get_or_create("Lone")
    lone.on_leads_board = True
    db.session.commit()
    client.post(f"/leadpursuit/company/{lone.id}/remove")
    assert companies.find("Lone") is None


def test_ensure_id_adds_a_company_once(app):
    with db.engine.begin() as conn:
        first = companies.ensure_id(conn, "Initech LLC")
        assert companies.ensure_id(conn, "initech") == first
        assert companies.ensure_id(conn, "  ") is None
    assert Company.query.count() == 1
