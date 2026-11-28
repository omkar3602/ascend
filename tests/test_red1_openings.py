"""DreamList's target list and openings import (build plan red 1). Done when:
a day's .xlsx puts its target-company openings under To apply, with no
duplicates on re-import, and the next auto-apply run logs those companies as
skipped."""
import io
from datetime import datetime

import pytest
from openpyxl import Workbook

from app import create_app
from apps.autoapply.automation import auto_apply_run, filters
from core import companies
from core.db import db
from core.models import Application, Company, JobPosting
from tests.dbutil import fresh_url


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
    filters.set_target_companies(())


@pytest.fixture
def client(app):
    return app.test_client()


def xlsx(rows, extra_sheet=None):
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    if extra_sheet:
        other = wb.create_sheet("older")
        for row in extra_sheet:
            other.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def upload(client, url, rows, name="file.xlsx", **kw):
    return client.post(url, data={"file": (xlsx(rows, **kw), name)}, content_type="multipart/form-data")


TARGETS = [["company", "careers_url", "notes"],
           ["Google", "https://careers.google.com", "dream"],
           ["Stripe, Inc.", "stripe.com/jobs", ""],
           ["Microsoft", "https://jobs.careers.microsoft.com", ""]]

OPENINGS = [["company", "role", "location", "link", "date posted"],
            ["Google", "Software Engineer III", "New York, NY", "https://careers.google.com/jobs/1", datetime(2026, 11, 26)],
            ["Stripe", "Software Engineer, Payments", "Seattle, WA", "https://stripe.com/jobs/2", "2026-11-25"],
            ["Google", "Senior Staff Software Engineer", "Mountain View, CA", "https://careers.google.com/jobs/3", None],
            ["Microsoft", "Software Engineer", "London, UK", "https://jobs.careers.microsoft.com/4", None],
            ["Figma", "Software Engineer", "New York, NY", "https://figma.com/5", None]]


def test_the_target_list_uploads_and_updates_without_duplicates(client):
    page = upload(client, "/dreamlist/targets", TARGETS).get_data(as_text=True)
    assert "3 added" in page
    google = companies.find("Google")
    assert google.is_target and google.careers_url == "https://careers.google.com" and google.target_notes == "dream"
    assert companies.find("Stripe").careers_url == "https://stripe.com/jobs"
    page = upload(client, "/dreamlist/targets", [TARGETS[0], ["Google", "https://careers.google.com/new", ""]]).get_data(as_text=True)
    assert "0 added · 1 updated" in page
    assert Company.query.filter_by(is_target=True).count() == 3 and companies.find("Google").careers_url.endswith("/new")


def test_targets_by_hand_and_removed(client):
    client.post("/dreamlist/targets", data={"company": "Anthropic", "careers_url": "anthropic.com/careers"})
    company = companies.find("Anthropic")
    assert company.is_target and company.careers_url == "https://anthropic.com/careers"
    assert "Greenhouse" not in client.get("/dreamlist/targets").get_data(as_text=True)
    client.post(f"/dreamlist/targets/{company.id}/remove")
    assert not companies.find("Anthropic").is_target


def test_a_days_file_puts_target_openings_under_to_apply_once(client):
    upload(client, "/dreamlist/targets", TARGETS)
    page = upload(client, "/dreamlist/import", OPENINGS, extra_sheet=[["company", "role"], ["Google", "Old role"]]).get_data(as_text=True)
    assert "2 added" in page and "3 skipped" in page
    assert "not on your target list" in page and "Staff" in page and "non-US location" in page
    cards = Application.query.filter_by(channel="manual").all()
    assert sorted(c.posting.title for c in cards) == ["Software Engineer III", "Software Engineer, Payments"]
    assert all(c.status == "to_apply" for c in cards)
    google_role = JobPosting.query.filter_by(title="Software Engineer III").one()
    assert google_role.posted_at == datetime(2026, 11, 26) and google_role.company_id == companies.find("Google").id
    assert "Old role" not in page   # only the first sheet is read
    page = upload(client, "/dreamlist/import", OPENINGS).get_data(as_text=True)   # the same file again
    assert "0 added · 2 already there" in page
    assert Application.query.filter_by(channel="manual").count() == 2 and JobPosting.query.count() == 2
    board = client.get("/dreamlist/").get_data(as_text=True)
    assert 'To apply</span><span class="kanban-count">2</span>' in board
    assert '<a class="btn btn-secondary" href="/dreamlist/import">Import openings</a>' in board
    assert "AutoApply skips every company" not in board
    targets = client.get("/dreamlist/targets").get_data(as_text=True)
    assert '<h2>3 on the list</h2>' in targets
    assert '<h1>Target companies</h1>\n    <p class="muted small">AutoApply skips every company' in targets


def test_the_next_auto_apply_pass_skips_target_companies(app, client):
    upload(client, "/dreamlist/targets", TARGETS)
    auto_apply_run.load_target_companies()   # what each pass does first
    google = filters.Candidate(source="tsenta", title="Software Engineer", company="Google LLC",
                               url="https://careers.google.com/jobs/9", locations=["New York, NY"])
    verdict = filters.evaluate(google)
    assert not verdict.passed and verdict.category == "target-company"
    assert "DreamList target list" in verdict.reason
    other = filters.Candidate(source="tsenta", title="Software Engineer", company="Initech", url="https://initech.example/1",
                              locations=["New York, NY"], posted_at=datetime.utcnow())
    assert filters.evaluate(other).category != "target-company"
    company = companies.find("Google")
    company.is_target = False
    db.session.commit()
    auto_apply_run.load_target_companies()
    assert filters.evaluate(google).category != "target-company"


def test_closing_a_card_dates_the_opening(client):
    upload(client, "/dreamlist/targets", TARGETS)
    upload(client, "/dreamlist/import", OPENINGS)
    card = Application.query.filter_by(channel="manual").first()
    client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": "closed"})
    assert db.session.get(JobPosting, card.posting_id).closed_at is not None
    client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": "to_apply"})
    assert db.session.get(JobPosting, card.posting_id).closed_at is None


def test_bad_files_say_why(client):
    assert "Upload an .xlsx" in client.post("/dreamlist/import", data={"file": (io.BytesIO(b"x"), "a.pdf")},
                                            content_type="multipart/form-data").get_data(as_text=True)
    assert "needs a column for: role" in upload(client, "/dreamlist/import", [["company"], ["Google"]]).get_data(as_text=True)
    page = client.get("/dreamlist/import").get_data(as_text=True)
    assert "Your target list is empty" in page
