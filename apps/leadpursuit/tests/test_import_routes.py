import io
import json

from db import db
from models import Company, Contact, JobOpening, SearchRun

CSV = """Company,Opening link,Recruiter name,Recruiter email
Stripe,https://stripe.com/jobs/1,Jane Doe,jane@stripe.com
Stripe,https://stripe.com/jobs/1,Sam Roe,sam@stripe.com
Datadog,,Priya N,priya@datadoghq.com
Nope,https://x/1,,bad
"""


def _preview(client, **form):
    return client.post("/import/preview", data=form, content_type="multipart/form-data")


def test_import_page_renders(client, app):
    assert client.get("/import").status_code == 200


def test_preview_shows_groups_and_skips(client, app):
    resp = _preview(client, csv_text=CSV)
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "2 people" in body and "Datadog" in body and "No role link" in body and "Add to leads" in body
    assert "Line 5" in body and "invalid email" in body
    assert 'name="payload"' in body and "new company" in body
    assert Company.query.count() == 0  # preview creates nothing


def test_preview_from_uploaded_csv_file(client, app):
    resp = _preview(client, sheet=(io.BytesIO(CSV.encode()), "list.csv"))
    assert resp.status_code == 200 and "list.csv" in resp.get_data(as_text=True)


def test_confirm_adds_companies_roles_and_people_as_leads(client, app):
    existing = Company(name="Datadog", normalized_name="datadog", domain="datadoghq.com")
    db.session.add(existing); db.session.commit()
    payload = json.dumps([
        {"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": ""},
        {"line": 3, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Sam Roe", "email": "sam@stripe.com", "title": ""},
        {"line": 4, "company": "datadog inc", "url": "", "name": "Priya N", "email": "priya@datadoghq.com", "title": ""},
    ])
    resp = client.post("/import/confirm", data={"filename": "list.csv", "payload": payload})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/leads")

    assert Company.query.count() == 2                      # Datadog was reused, not duplicated
    stripe = Company.query.filter_by(normalized_name="stripe").one()
    runs = SearchRun.query.filter_by(company_id=stripe.id).all()
    assert len(runs) == 1 and runs[0].kind == "import" and runs[0].status == "completed" and runs[0].query_text == "list.csv"
    opening = JobOpening.query.filter_by(company_id=stripe.id).one()
    assert opening.source == "import" and opening.title == "Opening at Stripe"
    contacts = Contact.query.filter_by(company_id=stripe.id).order_by(Contact.id).all()
    assert [(c.first_name, c.last_name, c.email, c.email_source, c.stage, c.via) for c in contacts] == [
        ("Jane", "Doe", "jane@stripe.com", "import", "reach", "email"), ("Sam", "Roe", "sam@stripe.com", "import", "reach", "email")]
    assert "Added 3 people at 2 companies" in client.get("/leads").get_data(as_text=True)

    # Importing the same people again reuses contacts and the opening.
    client.post("/import/confirm", data={"filename": "list.csv", "payload": payload})
    assert Contact.query.count() == 3 and JobOpening.query.count() == 1


def test_company_page_labels_imports(client, app):
    payload = json.dumps([{"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": "Backend Engineer"}])
    client.post("/import/confirm", data={"filename": "list.csv", "payload": payload})
    company = Company.query.one()
    page = client.get(f"/companies/{company.id}").get_data(as_text=True)
    assert "Imports (1)" in page and "list.csv" in page and "Backend Engineer" in page
