import re
from datetime import date, timedelta

from apps.leadpursuit.db import db
from apps.leadpursuit.models import ACT_OUTREACH, Company, Contact, JobOpening, LeadActivity, SearchRun


def _seed():
    company = Company(name="Stripe", normalized_name="stripe", domain="stripe.com", on_leads_board=True)
    db.session.add(company)
    db.session.commit()
    run = SearchRun(company_id=company.id, kind="import", query_text="recruiters.csv", status="completed",
                    contacts_found=2, openings_found=1)
    db.session.add(run)
    db.session.commit()
    opening = JobOpening(company_id=company.id, source="import", title="Backend Engineer",
                         url="https://boards.greenhouse.io/stripe/1")
    contact = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:jane@stripe.com", first_name="Jane",
                      last_name="Doe", full_name="Jane Doe", title="Recruiter", email="jane@stripe.com", email_source="import",
                      linkedin_url="https://linkedin.com/in/jane")
    db.session.add_all([opening, contact])
    db.session.commit()
    return company, run, contact


def test_pages_render(client, app):
    company, run, contact = _seed()
    for url in ["/leadpursuit/", f"/leadpursuit/{contact.id}", f"/leadpursuit/{contact.id}/pane", "/leadpursuit", "/leadpursuit/live", "/leadpursuit/board-fragment",
                "/leadpursuit/import", f"/leadpursuit/companies/{company.id}", f"/leadpursuit/companies/{company.id}/people"]:
        assert client.get(url, follow_redirects=True).status_code == 200, url
    assert client.get("/leadpursuit/companies").status_code == 404


def test_ai_drafting_settings_and_resumes_are_gone(client, app):
    company, _, contact = _seed()
    for url in ("/leadpursuit/settings", "/leadpursuit/drafts", "/leadpursuit/inbox", f"/leadpursuit/drafts/1/pane", f"/leadpursuit/companies/{company.id}/status",
                f"/leadpursuit/companies/{company.id}/draft-email-preview", "/leadpursuit/import/draft-email-preview"):
        assert client.get(url).status_code == 404, url
    for url in (f"/leadpursuit/{contact.id}/draft", f"/leadpursuit/companies/{company.id}/draft-batches", "/leadpursuit/draft-all"):
        assert client.post(url).status_code == 404, url
    for url in ("/leadpursuit", f"/leadpursuit/companies/{company.id}", f"/leadpursuit/{contact.id}"):
        page = client.get(url).get_data(as_text=True)
        # Since Phase 3 the company page lists TailorKit's tailored resumes for the
        # company (read from the shared resume_versions table); LeadPursuit itself
        # still keeps no resume of its own.
        page = re.sub(r'<section class="company-section" id="resumes">.*?</section>', "", page, flags=re.S)
        page = re.sub(r'<a class="as-nav-link as-nav-settings"[^>]*>.*?</a>', "", page, flags=re.S)   # the suite's Settings, in the sidebar (#52)
        for gone in ("AI-draft", "Settings", "Draft ready", "resume", "OpenRouter"):
            assert gone not in page, (url, gone)


def test_everything_is_served_under_leadpursuit_without_a_prefix_middleware(app, client):
    # One app serves LeadPursuit at /leadpursuit, so links and static files come out
    # under it with no URL_PREFIX, and /leadpursuit/ still reaches the board.
    page = client.get("/leadpursuit")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'href="/leadpursuit"' in html
    assert 'href="/leadpursuit/static/css/style.css"' in html
    assert client.get("/leadpursuit/static/css/style.css").status_code == 200
    slash = client.get("/leadpursuit/")
    assert slash.status_code == 302 and slash.headers["Location"].endswith("/leadpursuit")


def test_manual_role_is_added_to_the_company(client, app):
    company, run, contact = _seed()
    resp = client.post(f"/leadpursuit/companies/{company.id}/openings", data={"title": "Platform Engineer", "url": "https://jobs.lever.co/stripe/9", "description": "Go services"})
    assert resp.status_code == 302
    manual = JobOpening.query.filter_by(source="manual").one()
    assert manual.board_label == "Lever" and manual.description == "Go services" and manual.company_id == company.id
    page = client.get(f"/leadpursuit/companies/{company.id}").get_data(as_text=True)
    assert "Platform Engineer" in page and "added by you" in page
    # a bad URL is rejected, a missing title is rejected
    client.post(f"/leadpursuit/companies/{company.id}/openings", data={"title": "X", "url": "not a url"})
    client.post(f"/leadpursuit/companies/{company.id}/openings", data={"title": "", "url": ""})
    assert JobOpening.query.filter_by(source="manual").count() == 1


def test_company_page_lists_people_by_stage_with_activity(client, app):
    company, run, contact = _seed()
    li = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="linkedin:x", full_name="Li Only",
                 linkedin_url="https://linkedin.com/in/lionly", stage="replied")
    db.session.add(li)
    contact.stage = "contacted"
    contact.follow_up_on = date.today() + timedelta(days=3)
    contact.activities.append(LeadActivity(kind=ACT_OUTREACH, channel="linkedin", text="Sent a connection note"))
    db.session.commit()
    page = client.get(f"/leadpursuit/companies/{company.id}").get_data(as_text=True)
    # Stage order: Contacted before Replied; chips count each stage.
    assert page.index("Jane Doe") < page.index("Li Only")
    assert "Contacted <b>1</b>" in page and "Replied <b>1</b>" in page
    assert f'data-open-pane="/leadpursuit/{contact.id}/pane"' in page
    assert "Sent a connection note" in page and "Recent activity" in page
    frag = client.get(f"/leadpursuit/companies/{company.id}/people")
    html = frag.get_data(as_text=True)
    assert frag.status_code == 200 and "Li Only" in html and "<html" not in html and frag.headers["X-Board-Signature"]


def test_company_details_can_be_edited_but_not_into_a_duplicate(client, app):
    company, _, _ = _seed()
    db.session.add(Company(name="Globex", normalized_name="globex", on_leads_board=True)); db.session.commit()
    client.post(f"/leadpursuit/companies/{company.id}/edit", data={"name": "Stripe Inc", "website": "https://www.stripe.com/jobs", "careers_url": "stripe.com/jobs"})
    company = db.session.get(Company, company.id)
    assert (company.name, company.domain, company.careers_url) == ("Stripe Inc", "stripe.com", "https://stripe.com/jobs")
    client.post(f"/leadpursuit/companies/{company.id}/edit", data={"name": "Globex"})
    assert db.session.get(Company, company.id).name == "Stripe Inc"


def test_empty_company_page_offers_to_remove_it(client, app):
    co = Company(name="Lone", normalized_name="lone", on_leads_board=True); db.session.add(co); db.session.commit()
    page = client.get(f"/leadpursuit/companies/{co.id}").get_data(as_text=True)
    assert "No one here yet" in page and "Not interested" in page


def test_the_find_tab_is_gone(client, app):
    """Phase 7 (#42): the Find tab was only a YC directory. It's off the tabs and the Add menu,
    and its old address (and the pre-1d /leads/startups) lands on the board instead of a 404."""
    board = client.get("/leadpursuit").get_data(as_text=True)
    assert ">Find<" not in board and "Find startups" not in board and "/leadpursuit/startups" not in board
    assert "Add one person" in board and "Import a list" not in board   # #36: importing lives on Discover
    resp = client.get("/leadpursuit/startups")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/leadpursuit")
    assert client.get("/leadpursuit/startups", follow_redirects=True).status_code == 200
    assert client.post("/leadpursuit/startups/add", data={"slug": "lumen"}).status_code == 404
