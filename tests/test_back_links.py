"""Phase 7 (#45), done when: the agreed back links are on their pages and go to the right place.

A link that crosses to another page carries ?back=<where it came from>; the page it opens shows
"← <that page's name>", or its usual link without one. Only paths on this site are followed."""
import re
from urllib.parse import quote

import pytest

from apps.tailorkit.services import jobs as tailor_jobs
from core.db import db
from core.models import Application
from tests.test_company_page import RUN_ID, acme, app  # noqa: F401  (fixtures)


def back_of(html):
    m = re.search(r'<a class="back-link" href="([^"]*)">← ([^<]*)</a>', html) or \
        re.search(r'<p class="back-line small">(?:\{%[^%]*%\})?<a href="([^"]*)">← ([^<]*)</a>', html)
    return (m.group(1).replace("&amp;", "&"), m.group(2).strip()) if m else None


def get(app, path, back=None):
    url = path + (("&" if "?" in path else "?") + "back=" + quote(back, safe="") if back else "")
    resp = app.test_client().get(url)
    assert resp.status_code == 200, url
    return resp.get_data(as_text=True)


@pytest.fixture
def ann(acme):
    from apps.leadpursuit.models import Contact
    return Contact.query.filter_by(full_name="Ann Lee").one()


@pytest.fixture
def card(app, acme):
    """A DreamList card for Acme, as Add an opening makes it."""
    app.test_client().post("/dreamlist/openings", data={"company": "Acme", "title": "Data Engineer", "url": "https://acme.example/jobs/9"})
    return Application.query.filter_by(channel="manual").one()


def test_the_company_page_goes_back_where_you_came_from(app, acme, ann, card):
    page = f"/leadpursuit/companies/{acme.id}"
    assert back_of(get(app, page)) == ("/leadpursuit", "Leads")                              # opened directly
    assert back_of(get(app, page, f"/leadpursuit/{ann.id}")) == (f"/leadpursuit/{ann.id}", "Ann Lee")   # from a lead
    assert back_of(get(app, page, "/dreamlist/targets")) == ("/dreamlist/targets", "Target companies")
    assert back_of(get(app, page, f"/dreamlist/cards/{card.id}")) == (f"/dreamlist/cards/{card.id}", "Acme")
    assert back_of(get(app, page, "/leadpursuit/discover?day=2026-11-26")) == ("/leadpursuit/discover?day=2026-11-26", "Discover")
    job = __import__("apps.autoapply.models", fromlist=["Job"]).Job.query.filter_by(title="Backend Engineer").one()
    assert back_of(get(app, page, f"/autoapply/jobs/simplify/{job.id}")) == (f"/autoapply/jobs/simplify/{job.id}", "Backend Engineer · Acme, Inc.")


def test_a_tailored_resume_is_named_by_its_role(app, acme, monkeypatch):
    monkeypatch.setattr(tailor_jobs, "load", lambda job_id: {"id": job_id, "role": "Backend Engineer", "company": "Acme"} if job_id == RUN_ID else None)
    page = f"/leadpursuit/companies/{acme.id}"
    assert back_of(get(app, page, f"/tailorkit/resume/jobs/{RUN_ID}")) == (f"/tailorkit/resume/jobs/{RUN_ID}", "Backend Engineer")


def test_only_paths_on_this_site_are_followed(app, acme):
    page = f"/leadpursuit/companies/{acme.id}"
    for bad in ("https://evil.example/x", "//evil.example/x", "/\\evil.example", "javascript:alert(1)"):
        assert back_of(get(app, page, bad)) == ("/leadpursuit", "Leads"), bad
    assert back_of(get(app, page, "/no/such/page")) == ("/no/such/page", "Back")             # unnamed: just "Back"


def test_pages_reached_from_the_company_page_go_back_to_it(app, acme, card):
    from apps.autoapply.models import Job
    company = f"/leadpursuit/companies/{acme.id}"
    job = Job.query.filter_by(title="Backend Engineer").one()
    assert back_of(get(app, f"/autoapply/jobs/simplify/{job.id}")) == ("/autoapply/jobs/simplify", "Back")
    assert back_of(get(app, f"/autoapply/jobs/simplify/{job.id}", company)) == (company, "Acme")
    assert back_of(get(app, f"/dreamlist/cards/{card.id}")) == ("/dreamlist/?stage=to_apply", "DreamList")
    assert back_of(get(app, f"/dreamlist/cards/{card.id}", company)) == (company, "Acme")
    # ...and the company page's own links carry it.
    html = get(app, company)
    assert f'href="/autoapply/jobs/simplify/{job.id}?back={quote(company, safe="")}"' in html
    assert f'href="/tailorkit/resume/jobs/{RUN_ID}?back={quote(company, safe="")}"' in html


def test_the_lead_page_and_reachout(app, ann):
    lead = f"/leadpursuit/{ann.id}"
    assert back_of(get(app, lead)) == (f"/leadpursuit#col-{ann.stage}", "Leads")
    assert back_of(get(app, lead, "/")) == ("/", "Today")
    assert back_of(get(app, lead, "/leadpursuit/discover?day=2026-11-26")) == ("/leadpursuit/discover?day=2026-11-26", "Discover")
    assert back_of(get(app, lead, f"/tailorkit/reachout/?lead={ann.id}")) == (f"/tailorkit/reachout/?lead={ann.id}", "Reachout")
    html = get(app, lead)
    assert f'?back={quote(lead, safe="")}' in html                     # its company link and Write reachout come back here
    reachout = get(app, f"/tailorkit/reachout/?lead={ann.id}", lead)
    assert back_of(reachout) == (lead, "Ann Lee")
    assert 'class="back-line' not in get(app, f"/tailorkit/reachout/?lead={ann.id}")   # a tab: no back of its own


def test_a_save_on_the_page_keeps_its_back(app, acme):
    company = f"/leadpursuit/companies/{acme.id}"
    resp = app.test_client().post(f"{company}/openings", data={"title": "SRE", "back": "/dreamlist/targets"},
                                  headers={"Referer": f"http://localhost{company}?back=%2Fdreamlist%2Ftargets"})
    assert resp.status_code == 302 and "back=%2Fdreamlist%2Ftargets" in resp.headers["Location"]
    resp = app.test_client().post(f"{company}/openings", data={"title": "SRE 2", "back": "https://evil.example"},
                                  headers={"Referer": f"http://localhost{company}"})
    assert "back=" not in resp.headers["Location"]
    js = app.test_client().get("/core/static/back.js").get_data(as_text=True)
    assert 'input.name = "back"' in js and '/core/static/back.js' in get(app, company)


def test_a_tailored_resume_has_a_back_link(app, acme, monkeypatch):
    """Example 4 in #45: a tailored resume opened from the company page had no way back."""
    import os, shutil
    from apps.tailorkit.services import jobs
    job = {"id": "20261128-090000-back", "created_at": "2026-11-28T09:00:00", "status": "failed", "step": "x",
           "base_label": "Software Engineer", "job_description": "jd", "instructions": "", "parent_id": None, "email": "",
           "projects": None, "company": "Acme", "role": "Backend Engineer", "candidate": "", "changes": [], "notes": [],
           "pages": None, "error": "boom"}
    os.makedirs(os.path.join(jobs.config.OUTPUTS_DIR, job["id"]), exist_ok=True)
    try:
        jobs._save(job)
        page = f"/tailorkit/resume/jobs/{job['id']}"
        company = f"/leadpursuit/companies/{acme.id}"
        assert back_of(get(app, page)) == ("/tailorkit/resume/", "Resume")
        assert back_of(get(app, page, company)) == (company, "Acme")
    finally:
        shutil.rmtree(os.path.join(jobs.config.OUTPUTS_DIR, job["id"]), ignore_errors=True)
