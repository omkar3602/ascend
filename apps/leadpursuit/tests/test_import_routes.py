import io
import json
from datetime import date

from apps.leadpursuit.db import db
from apps.leadpursuit.models import Candidate, Company, Contact, JobOpening, SearchRun

CSV = """Company,Opening link,Recruiter name,Recruiter email
Stripe,https://stripe.com/jobs/1,Jane Doe,jane@stripe.com
Stripe,https://stripe.com/jobs/1,Sam Roe,sam@stripe.com
Datadog,,Priya N,priya@datadoghq.com
Nope,https://x/1,,bad
"""


def _preview(client, **form):
    return client.post("/leadpursuit/import/preview", data=form, content_type="multipart/form-data")


def _import_and_keep(client, data, day="2026-11-26"):
    """Import rows (they wait in Discover under `day`), then Keep every new one, as on the Discover tab."""
    resp = client.post("/leadpursuit/import/confirm", data={**data, "day": day})
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/leadpursuit/discover?day={day}")
    ids = [str(c.id) for c in Candidate.query.filter_by(day=date.fromisoformat(day), status="pending")]
    if ids:
        assert client.post("/leadpursuit/discover/decide", data={"day": day, "action": "keep-selected", "ids": ids}).status_code == 302
    return resp


def test_import_page_renders(client, app):
    assert client.get("/leadpursuit/import").status_code == 200


def test_preview_shows_groups_and_skips(client, app):
    resp = _preview(client, csv_text=CSV)
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "2 people" in body and "Datadog" in body and "No role link" in body and "Add to Discover" in body
    assert 'type="date" name="day"' in body
    assert "Line 5" in body and "invalid email" in body
    assert 'name="payload"' in body and "new company" in body
    assert Company.query.count() == 0  # preview creates nothing


def test_preview_from_uploaded_csv_file(client, app):
    resp = _preview(client, sheet=(io.BytesIO(CSV.encode()), "list.csv"))
    assert resp.status_code == 200 and "list.csv" in resp.get_data(as_text=True)


def test_confirm_adds_companies_roles_and_people_as_leads(client, app):
    existing = Company(name="Datadog", normalized_name="datadog", domain="datadoghq.com", on_leads_board=True)
    db.session.add(existing); db.session.commit()
    payload = json.dumps([
        {"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": ""},
        {"line": 3, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Sam Roe", "email": "sam@stripe.com", "title": ""},
        {"line": 4, "company": "datadog inc", "url": "", "name": "Priya N", "email": "priya@datadoghq.com", "title": ""},
    ])
    _import_and_keep(client, {"filename": "list.csv", "payload": payload})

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
    _import_and_keep(client, {"filename": "list.csv", "payload": payload}, day="2026-11-27")
    assert Contact.query.count() == 3 and JobOpening.query.count() == 1


def test_company_page_labels_imports(client, app):
    payload = json.dumps([{"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": "Backend Engineer"}])
    _import_and_keep(client, {"filename": "list.csv", "payload": payload})
    company = Company.query.one()
    page = client.get(f"/leadpursuit/companies/{company.id}").get_data(as_text=True)
    assert "Imports (1)" in page and "list.csv" in page and "Backend Engineer" in page


def test_confirm_without_email_adds_linkedin_name_only_and_company_only_rows(client, app):
    def row(line, company, **kw):
        return {"line": line, "company": company, "url": "", "name": "", "email": "", "title": "", "linkedin": "", **kw}
    payload = json.dumps([
        row(2, "Acme", name="Jane Doe", linkedin="https://www.linkedin.com/in/jane"),
        row(3, "Acme", name="Sam Roe"),
        row(4, "Beta", url="https://beta.com/jobs/1"),
    ])
    for day in ("2026-11-26", "2026-11-27"):  # the second import must not duplicate anyone
        _import_and_keep(client, {"filename": "x.csv", "payload": payload}, day=day)
    acme = Company.query.filter_by(normalized_name="acme").one()
    people = Contact.query.filter_by(company_id=acme.id).order_by(Contact.id).all()
    assert [(c.full_name, c.email, c.linkedin_url, c.via_effective, c.stage) for c in people] == [
        ("Jane Doe", None, "https://www.linkedin.com/in/jane", "linkedin", "reach"), ("Sam Roe", None, None, None, "reach")]
    beta = Company.query.filter_by(normalized_name="beta").one()
    assert Contact.query.filter_by(company_id=beta.id).count() == 0
    assert JobOpening.query.filter_by(company_id=beta.id).count() == 1
    assert client.get("/leadpursuit").status_code == 200


def test_confirm_adds_email_to_existing_linkedin_contact(client, app):
    base = {"line": 2, "company": "Acme", "url": "", "name": "Jane", "title": ""}
    _import_and_keep(client, {"filename": "a", "payload": json.dumps([{**base, "email": "", "linkedin": "https://www.linkedin.com/in/jane"}])})
    _import_and_keep(client, {"filename": "b", "payload": json.dumps([{**base, "email": "jane@acme.com", "linkedin": "https://www.linkedin.com/in/jane"}])}, day="2026-11-27")
    c = Contact.query.one()
    assert c.email == "jane@acme.com" and c.linkedin_url.endswith("/in/jane")


def test_preview_shows_email_less_rows(client, app):
    body = _preview(client, csv_text="Company,Name,LinkedIn\nAcme,Jane,linkedin.com/in/jane\nBeta,,\n").get_data(as_text=True)
    assert "Acme" in body and "Beta" in body and "company only" in body and "Skipped rows" not in body


def test_import_keeps_search_link_queries_and_role_names_without_links(client, app):
    from apps.leadpursuit.services import linkedin
    q = "https://www.linkedin.com/search/results/people/?keywords=Scott%20Purcell%20Bedrock"
    assert linkedin.tidy(q + "#x") == q
    assert linkedin.tidy("http://www.linkedin.com/in/jane/?utm_source=share") == "https://www.linkedin.com/in/jane"
    assert linkedin.tidy("example.com/in/x") is None and linkedin.tidy("") == ""
    sheet = f"Company,Posting,Contact,Role,Email,LinkedIn\nBedrock,Data Scientist,Scott Purcell,Head of TA,,{q}\nClark,AI Engineer,None found,,,\n"
    body = _preview(client, csv_text=sheet).get_data(as_text=True)
    assert "Role: Data Scientist" in body and "Head of TA" in body
    payload = json.loads(__import__("re").search(r"name=\"payload\" value='(.*?)'>", body, __import__("re").S).group(1).replace("&#34;", '"'))
    _import_and_keep(client, {"filename": "x.xlsx", "payload": json.dumps(payload)})
    _import_and_keep(client, {"filename": "x.xlsx", "payload": json.dumps(payload)}, day="2026-11-27")   # twice: no duplicates
    assert [(o.title, o.url) for o in JobOpening.query.order_by(JobOpening.id)] == [("Data Scientist", None), ("AI Engineer", None)]
    c = Contact.query.one()
    assert (c.full_name, c.title, c.linkedin_url) == ("Scott Purcell", "Head of TA", q)
    page = client.get(f"/leadpursuit/companies/{Company.query.filter_by(normalized_name='bedrock').one().id}").get_data(as_text=True)
    assert "Data Scientist" in page
