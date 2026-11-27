"""Phase 3, done when: one company page shows its leads, openings, tailored
resumes and applications."""
import json
import os
from datetime import datetime

import pytest

from app import create_app
from apps.autoapply.models import Job
from apps.leadpursuit.models import Contact, JobOpening, SearchRun
from apps.tailorkit import config as tailorkit_config
from core import companies
from core.db import db
from core.models import Application, JobPosting, ResumeVersion
from tests.dbutil import fresh_url

RUN_ID = "20261126-101500-c0de"


@pytest.fixture
def app(tmp_path, monkeypatch):
    from apps.leadpursuit.services import startup_search
    monkeypatch.setattr(startup_search, "_load", lambda: [])
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def acme(app):
    """Acme as each app met it: a lead in LeadPursuit, a role you imported, a
    job AutoApply applied to, one it passed on, and a tailored resume."""
    company = companies.get_or_create("Acme")
    company.on_leads_board = True
    run = SearchRun(company_id=company.id, kind="import", query_text="leads.xlsx", status="completed")
    db.session.add(run)
    db.session.flush()
    db.session.add(Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:ann@acme.com",
                           full_name="Ann Lee", email="ann@acme.com"))
    db.session.add(JobOpening(company_id=company.id, company_name="Acme", source="import", title="Platform Engineer",
                              url="https://boards.greenhouse.io/acme/1"))
    db.session.add(Job(source="simplify", external_id="a1", title="Backend Engineer", company="Acme, Inc.",
                       job_url="https://jobs.lever.co/acme/2", status="applied", applied_via="auto",
                       status_changed_at=datetime(2026, 11, 25, 15)))
    db.session.add(Job(source="simplify", external_id="a2", title="Sales Lead", company="Acme",
                       job_url="https://jobs.lever.co/acme/3", status="passed"))
    db.session.add(ResumeVersion(run_id=RUN_ID, company_id=company.id, company_name="Acme", role="Backend Engineer",
                                 base_label="Software Engineer", status="done"))
    db.session.commit()
    return company


def test_one_company_page_shows_leads_openings_resumes_and_applications(app, acme):
    page = app.test_client().get(f"/leadpursuit/companies/{acme.id}").get_data(as_text=True)
    assert "Ann Lee" in page                                   # the lead
    assert "Platform Engineer" in page and "Backend Engineer" in page and "Sales Lead" in page   # every opening
    applications = page.split('id="applications"')[1].split("</section>")[0]
    assert "Backend Engineer" in applications and "Applied" in applications and "AutoApply" in applications
    assert "Sales Lead" not in applications                    # passed on: not an application
    job = Job.query.filter_by(external_id="a1").one()
    assert f'href="/autoapply/jobs/simplify/{job.id}"' in applications
    resumes = page.split('id="resumes"')[1].split("</section>")[0]
    assert f'href="/tailorkit/resume/jobs/{RUN_ID}"' in resumes and "Software Engineer resume" in resumes


def test_the_other_apps_link_to_the_company_page(app, acme):
    client = app.test_client()
    job = Job.query.filter_by(external_id="a1").one()
    assert job.company_id == acme.id                           # "Acme, Inc." matched "Acme"
    page = client.get(f"/autoapply/jobs/simplify/{job.id}").get_data(as_text=True)
    assert f'href="/leadpursuit/companies/{acme.id}"' in page

    folder = os.path.join(tailorkit_config.OUTPUTS_DIR, RUN_ID)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "job.json"), "w") as fh:
        json.dump({"id": RUN_ID, "created_at": "2026-11-26T10:15:00", "status": "failed", "step": "Failed",
                   "company": "Acme", "role": "Backend Engineer", "base_label": "Software Engineer",
                   "error": "x", "changes": [], "notes": []}, fh)
    try:
        page = client.get(f"/tailorkit/resume/jobs/{RUN_ID}").get_data(as_text=True)
        assert f'href="/leadpursuit/companies/{acme.id}"' in page
    finally:
        import shutil
        shutil.rmtree(folder)


def test_a_company_only_autoapply_knows_has_a_page_too(app):
    db.session.add(Job(source="simplify", external_id="z1", title="SRE", company="Zeta Labs", job_url="https://zeta.example/1",
                       status="applying", applied_via="manual"))
    db.session.commit()
    company = companies.find("Zeta")
    page = app.test_client().get(f"/leadpursuit/companies/{company.id}").get_data(as_text=True)
    assert "SRE" in page and "Applying" in page and "Not interested" not in page
    assert JobPosting.query.count() == 1 and Application.query.count() == 1
