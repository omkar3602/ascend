import io
from datetime import date

from apps.leadpursuit.db import db
from apps.leadpursuit.models import Candidate, Company, Contact, DiscoveryRun, JobOpening, SearchRun

CSV = """Company,Opening link,Recruiter name,Recruiter email
Stripe,https://stripe.com/jobs/1,Jane Doe,jane@stripe.com
Stripe,https://stripe.com/jobs/1,Sam Roe,sam@stripe.com
Datadog,,Priya N,priya@datadoghq.com
Nope,https://x/1,,bad
"""


def _import(client, text=None, filename="list.csv", day=None):
    """Discover's Import a list: a .csv upload (or pasted rows when filename is None)."""
    data = {"csv_text": text} if filename is None else {"sheet": (io.BytesIO(text.encode()), filename)}
    if day:
        data["day"] = day
    return client.post("/leadpursuit/discover/import", data=data, content_type="multipart/form-data")


def _csv(rows):
    head = "Company,Opening title,Opening link,Recruiter name,Recruiter email,Recruiter LinkedIn\n"
    return head + "".join(",".join(r.get(k, "") for k in ("company", "title", "url", "name", "email", "linkedin")) + "\n" for r in rows)


def _import_and_keep(client, text, filename="list.csv", day="2026-11-26"):
    """Import rows (they wait in Discover under `day`), then Keep every new one, as on the Discover tab."""
    resp = _import(client, text, filename, day)
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/leadpursuit/discover?day={day}")
    ids = [str(c.id) for c in Candidate.query.filter_by(day=date.fromisoformat(day), status="pending")]
    if ids:
        assert client.post("/leadpursuit/discover/decide", data={"day": day, "action": "keep-selected", "ids": ids}).status_code == 302
    return resp


def test_the_old_import_page_opens_the_panel_on_discover(client, app):
    """Phase 7 (#36): importing lives on Discover; the old page's address opens its panel."""
    resp = client.get("/leadpursuit/import")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/leadpursuit/discover?import=1")
    page = client.get("/leadpursuit/discover?import=1").get_data(as_text=True)
    assert 'class="dv-import" id="import" open' in page and "Import a list" in page and 'type="date" name="day"' in page
    for gone in ("/leadpursuit/import/preview", "/leadpursuit/import/confirm"):
        assert client.post(gone).status_code in (404, 405), gone


def test_importing_files_good_rows_and_reports_the_skipped(client, app):
    resp = _import(client, CSV, filename=None, day="2026-11-26")   # pasted rows
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/leadpursuit/discover?day=2026-11-26")
    assert sorted(c.company for c in Candidate.query) == ["Datadog", "Stripe", "Stripe"]
    assert Company.query.count() == 0   # nothing on the board until Keep
    page = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "3 new rows for Thu, Nov 26 from pasted rows" in page
    assert "Skipped 1 row - line 5: invalid email" in page


def test_importing_an_uploaded_csv_names_the_file(client, app):
    _import(client, CSV, filename="list.csv", day="2026-11-26")
    assert DiscoveryRun.query.one().filename == "list.csv"


def test_nothing_usable_files_nothing_and_reopens_the_panel(client, app):
    resp = _import(client, "Company,Recruiter email\n,jane@x.com\nNope,bad\n", filename=None)
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/leadpursuit/discover?import=1")
    page = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "No usable rows" in page and "Skipped 2 rows" in page
    assert Candidate.query.count() == 0
    resp = client.post("/leadpursuit/discover/import", data={}, content_type="multipart/form-data")
    assert "Choose a .xlsx/.csv file or paste rows first." in client.get(resp.headers["Location"]).get_data(as_text=True)
    resp = _import(client, "Name,Email\nJane,jane@x.com\n", filename=None)   # no Company column
    assert "No column for" in client.get(resp.headers["Location"]).get_data(as_text=True)


def test_confirm_adds_companies_roles_and_people_as_leads(client, app):
    existing = Company(name="Datadog", normalized_name="datadog", domain="datadoghq.com", on_leads_board=True)
    db.session.add(existing); db.session.commit()
    rows = _csv([
        {"company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com"},
        {"company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Sam Roe", "email": "sam@stripe.com"},
        {"company": "datadog inc", "name": "Priya N", "email": "priya@datadoghq.com"},
    ])
    _import_and_keep(client, rows)

    assert Company.query.count() == 2                      # Datadog was reused, not duplicated
    stripe = Company.query.filter_by(normalized_name="stripe").one()
    runs = SearchRun.query.filter_by(company_id=stripe.id).all()
    assert len(runs) == 1 and runs[0].kind == "import" and runs[0].status == "completed" and runs[0].query_text == "list.csv"
    opening = JobOpening.query.filter_by(company_id=stripe.id).one()
    assert opening.source == "import" and opening.title == "Opening at Stripe"
    contacts = Contact.query.filter_by(company_id=stripe.id).order_by(Contact.id).all()
    assert [(c.first_name, c.last_name, c.email, c.email_source, c.stage, c.via) for c in contacts] == [
        ("Jane", "Doe", "jane@stripe.com", "import", "reach", "email"), ("Sam", "Roe", "sam@stripe.com", "import", "reach", "email")]
    assert "Kept 3 leads" in client.get("/leadpursuit").get_data(as_text=True)

    # Importing the same people again (the next day) reuses contacts and the opening.
    _import_and_keep(client, rows, day="2026-11-27")
    assert Contact.query.count() == 3 and JobOpening.query.count() == 1


def test_company_page_labels_imports(client, app):
    _import_and_keep(client, _csv([{"company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": "Backend Engineer"}]))
    company = Company.query.one()
    page = client.get(f"/leadpursuit/companies/{company.id}").get_data(as_text=True)
    assert "Imports (1)" in page and "list.csv" in page and "Backend Engineer" in page


def test_confirm_without_email_adds_linkedin_name_only_and_company_only_rows(client, app):
    rows = _csv([
        {"company": "Acme", "name": "Jane Doe", "linkedin": "https://www.linkedin.com/in/jane"},
        {"company": "Acme", "name": "Sam Roe"},
        {"company": "Beta", "url": "https://beta.com/jobs/1"},
    ])
    for day in ("2026-11-26", "2026-11-27"):  # the second import must not duplicate anyone
        _import_and_keep(client, rows, filename="x.csv", day=day)
    acme = Company.query.filter_by(normalized_name="acme").one()
    people = Contact.query.filter_by(company_id=acme.id).order_by(Contact.id).all()
    assert [(c.full_name, c.email, c.linkedin_url, c.via_effective, c.stage) for c in people] == [
        ("Jane Doe", None, "https://www.linkedin.com/in/jane", "linkedin", "reach"), ("Sam Roe", None, None, None, "reach")]
    beta = Company.query.filter_by(normalized_name="beta").one()
    assert Contact.query.filter_by(company_id=beta.id).count() == 0
    assert JobOpening.query.filter_by(company_id=beta.id).count() == 1
    assert client.get("/leadpursuit").status_code == 200


def test_confirm_adds_email_to_existing_linkedin_contact(client, app):
    base = {"company": "Acme", "name": "Jane", "linkedin": "https://www.linkedin.com/in/jane"}
    _import_and_keep(client, _csv([base]), filename="a.csv")
    _import_and_keep(client, _csv([{**base, "email": "jane@acme.com"}]), filename="b.csv", day="2026-11-27")
    c = Contact.query.one()
    assert c.email == "jane@acme.com" and c.linkedin_url.endswith("/in/jane")


def test_email_less_rows_are_imported(client, app):
    resp = _import(client, "Company,Name,LinkedIn\nAcme,Jane,linkedin.com/in/jane\nBeta,,\n", filename=None)
    assert sorted(c.company for c in Candidate.query) == ["Acme", "Beta"]
    assert "Skipped" not in client.get(resp.headers["Location"]).get_data(as_text=True)


def test_import_keeps_search_link_queries_and_role_names_without_links(client, app):
    from apps.leadpursuit.services import linkedin
    q = "https://www.linkedin.com/search/results/people/?keywords=Scott%20Purcell%20Bedrock"
    assert linkedin.tidy(q + "#x") == q
    assert linkedin.tidy("http://www.linkedin.com/in/jane/?utm_source=share") == "https://www.linkedin.com/in/jane"
    assert linkedin.tidy("example.com/in/x") is None and linkedin.tidy("") == ""
    sheet = f"Company,Posting,Contact,Role,Email,LinkedIn\nBedrock,Data Scientist,Scott Purcell,Head of TA,,{q}\nClark,AI Engineer,None found,,,\n"
    _import_and_keep(client, sheet, filename="x.csv")
    _import_and_keep(client, sheet, filename="x.csv", day="2026-11-27")   # twice: no duplicates
    assert [(o.title, o.url) for o in JobOpening.query.order_by(JobOpening.id)] == [("Data Scientist", None), ("AI Engineer", None)]
    c = Contact.query.one()
    assert (c.full_name, c.title, c.linkedin_url) == ("Scott Purcell", "Head of TA", q)
    page = client.get(f"/leadpursuit/companies/{Company.query.filter_by(normalized_name='bedrock').one().id}").get_data(as_text=True)
    assert "Data Scientist" in page
