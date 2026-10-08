import io
import json

from db import db
from models import Company, Contact, DraftBatch, JobOpening, SearchRun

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
    assert "2 recruiters" in body and "Datadog" in body and "general outreach" in body
    assert "Line 5" in body and "invalid email" in body
    assert 'name="payload"' in body and "new company" in body
    assert Company.query.count() == 0  # preview creates nothing


def test_preview_from_uploaded_csv_file(client, app):
    resp = _preview(client, sheet=(io.BytesIO(CSV.encode()), "list.csv"))
    assert resp.status_code == 200 and "list.csv" in resp.get_data(as_text=True)


def test_confirm_creates_everything_and_queues_batches(client, app):
    existing = Company(name="Datadog", normalized_name="datadog", domain="datadoghq.com")
    db.session.add(existing); db.session.commit()
    payload = json.dumps([
        {"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": ""},
        {"line": 3, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Sam Roe", "email": "sam@stripe.com", "title": ""},
        {"line": 4, "company": "datadog inc", "url": "", "name": "Priya N", "email": "priya@datadoghq.com", "title": ""},
    ])
    resp = client.post("/import/confirm", data={"filename": "list.csv", "payload": payload})
    assert resp.status_code == 200 and "Drafting 2 batches" in resp.get_data(as_text=True)

    assert Company.query.count() == 2                      # Datadog was reused, not duplicated
    stripe = Company.query.filter_by(normalized_name="stripe").one()
    runs = SearchRun.query.filter_by(company_id=stripe.id).all()
    assert len(runs) == 1 and runs[0].kind == "import" and runs[0].status == "completed" and runs[0].query_text == "list.csv"
    opening = JobOpening.query.filter_by(company_id=stripe.id).one()
    assert opening.source == "import" and opening.needs_fetch and opening.title == "Opening at Stripe"
    contacts = Contact.query.filter_by(company_id=stripe.id).order_by(Contact.id).all()
    assert [(c.first_name, c.last_name, c.email, c.email_source) for c in contacts] == [
        ("Jane", "Doe", "jane@stripe.com", "import"), ("Sam", "Roe", "sam@stripe.com", "import")]
    batches = DraftBatch.query.order_by(DraftBatch.id).all()
    assert len(batches) == 2 and all(b.status == "queued" for b in batches)
    assert batches[0].job_opening_id == opening.id and batches[0].contact_ids == [c.id for c in contacts]
    assert batches[1].company_id == existing.id and batches[1].job_opening_id is None

    # Importing the same people again reuses contacts and the opening.
    client.post("/import/confirm", data={"filename": "list.csv", "payload": payload})
    assert Contact.query.count() == 3 and JobOpening.query.count() == 1 and DraftBatch.query.count() == 4


def test_confirm_applies_batch_options_to_every_created_batch(client, app):
    payload = json.dumps([
        {"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": ""},
        {"line": 3, "company": "Datadog", "url": "", "name": "Priya N", "email": "priya@datadoghq.com", "title": ""},
    ])
    resp = client.post("/import/confirm", data={
        "filename": "list.csv", "payload": payload,
        "skip_tailoring": "1", "resume_only": "1", "skip_persuasion": "1",
        "force_general_outreach": "1", "tone": "casual",
    })
    assert resp.status_code == 200
    batches = DraftBatch.query.all()
    assert len(batches) == 2
    for batch in batches:
        assert batch.skip_tailoring and batch.resume_only and batch.skip_persuasion and batch.force_general_outreach
        assert batch.tone == "casual"


def test_confirm_defaults_batch_options_when_not_given(client, app):
    payload = json.dumps([
        {"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": ""},
    ])
    client.post("/import/confirm", data={"filename": "list.csv", "payload": payload})
    batch = DraftBatch.query.one()
    assert not batch.skip_tailoring and not batch.resume_only and not batch.skip_persuasion and not batch.force_general_outreach
    assert batch.tone == "direct"


def test_company_page_labels_imports(client, app):
    payload = json.dumps([{"line": 2, "company": "Stripe", "url": "https://stripe.com/jobs/1", "name": "Jane Doe", "email": "jane@stripe.com", "title": "Backend Engineer"}])
    client.post("/import/confirm", data={"filename": "list.csv", "payload": payload})
    company = Company.query.one()
    page = client.get(f"/companies/{company.id}").get_data(as_text=True)
    assert 'from "list.csv"' in page and "imported" in page and "Backend Engineer" in page
    assert "posting is read when a batch runs" in page


# --- editable email body (single-group imports only) -------------------------

def _fill_profile():
    from models import ResumeProfile

    profile = ResumeProfile.get_or_create()
    profile.full_name = "Omkar Jahagirdar"
    profile.skills_json = '["Python", "Flask"]'
    db.session.commit()
    return profile


def test_preview_page_shows_the_body_override_box_for_a_single_group(client, app):
    single = "Company,Opening link,Recruiter name,Recruiter email\nRamp,https://x/1,Zach,zach@ramp.com\n"
    resp = _preview(client, csv_text=single)
    body = resp.get_data(as_text=True)
    assert 'id="body-override-box"' in body
    assert 'data-company="Ramp"' in body


def test_preview_page_hides_the_body_override_box_for_multiple_groups(client, app):
    resp = _preview(client, csv_text=CSV)
    body = resp.get_data(as_text=True)
    assert 'id="body-override-box"' not in body
    assert "isn't available here" in body


def test_import_draft_email_preview_returns_the_generic_default(client, app):
    _fill_profile()
    resp = client.get("/import/draft-email-preview?company=Ramp&title=Software+Engineer&tone=direct")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "Ramp" in data["subject"] and "Software Engineer" in data["subject"]
    assert data["body"].startswith("Hi {first_name},")


def test_import_draft_email_preview_requires_a_company(client, app):
    _fill_profile()
    resp = client.get("/import/draft-email-preview")
    assert resp.status_code == 400


def test_import_draft_email_preview_requires_a_filled_in_profile(client, app):
    resp = client.get("/import/draft-email-preview?company=Ramp")
    assert resp.status_code == 400


def test_confirm_applies_body_override_for_a_single_group(client, app):
    payload = json.dumps([{"line": 2, "company": "Ramp", "url": "https://x/1", "name": "Zach", "email": "zach@ramp.com", "title": ""}])
    resp = client.post("/import/confirm", data={
        "filename": "list.csv", "payload": payload, "skip_persuasion": "1",
        "body_override": "Hi {first_name},\n\nHand-written.\n\nOmkar",
    })
    assert resp.status_code == 200
    batch = DraftBatch.query.one()
    assert batch.body_override == "Hi {first_name},\n\nHand-written.\n\nOmkar"


def test_confirm_ignores_body_override_for_multiple_groups(client, app):
    resp = client.post("/import/confirm", data={
        "filename": "list.csv", "payload": json.dumps([
            {"line": 2, "company": "Stripe", "url": "", "name": "Jane", "email": "jane@stripe.com", "title": ""},
            {"line": 3, "company": "Datadog", "url": "", "name": "Priya", "email": "priya@datadoghq.com", "title": ""},
        ]),
        "skip_persuasion": "1", "body_override": "Hi {first_name},\n\nMentions the wrong company.\n\nOmkar",
    })
    assert resp.status_code == 200
    batches = DraftBatch.query.all()
    assert len(batches) == 2
    assert all(b.body_override is None for b in batches)
