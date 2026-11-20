import os

import pytest

from automation import draft_worker
from db import db
from models import Company, Contact, DraftBatch, JobOpening, ResumeProfile, SearchRun
from services import resume_library


@pytest.mark.parametrize("title,expected", [
    ("Software Engineer, New Grad", "Software_Engineer"),
    ("Senior Data Engineer - Platform", "Data_Engineer"),
    ("Machine Learning Engineer", "ML_Engineer"),
    ("ML Engineer II", "ML_Engineer"),
    ("Data Scientist, Growth", "Data_Scientist"),
    ("Product Designer", None),
    (None, None),
])
def test_guess_matches_titles(library, title, expected):
    entry = resume_library.guess(title)
    assert (entry.key if entry else None) == expected


def test_default_is_the_chosen_one_else_first(library):
    assert resume_library.default_entry().key == "Data_Engineer"  # alphabetical first
    ResumeProfile.get_or_create().default_resume_key = "ML_Engineer"
    db.session.commit()
    assert resume_library.default_entry().key == "ML_Engineer"
    assert resume_library.pick(resume_library.AUTO, "Product Designer").key == "ML_Engineer"


def test_valid_choice_only_accepts_known_values(library):
    assert resume_library.valid_choice("Software_Engineer") == "Software_Engineer"
    assert resume_library.valid_choice("auto") == "auto" and resume_library.valid_choice("tailor") == "tailor"
    assert resume_library.valid_choice("../secrets") is None and resume_library.valid_choice("") is None


def _batch(choice, title=None):
    profile = ResumeProfile.get_or_create()
    profile.full_name = "Omkar Jahagirdar"
    company = Company(name="Acme", normalized_name="acme")
    db.session.add(company); db.session.flush()
    run = SearchRun(company_id=company.id, kind="import", query_text="t", status="completed")
    db.session.add(run); db.session.flush()
    opening = None
    if title:
        opening = JobOpening(company_id=company.id, search_run_id=run.id, source="import", title=title, url="https://x/1", description_snippet="desc")
        db.session.add(opening); db.session.flush()
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id if opening else None,
                       contact_ids_json="[]", resume_choice=choice)
    db.session.add(batch); db.session.commit()
    return batch, company, opening, profile


class _Ctx:
    def __init__(self, app, row):
        self.app, self.row, self.notes = app, row, []

    def note(self, text):
        self.notes.append(text)


@pytest.mark.parametrize("choice,title,expected_bytes,label", [
    ("Software_Engineer", "Data Scientist", b"%PDF-Software_Engineer", "Software Engineer"),  # explicit wins over the title
    ("auto", "Senior Data Engineer", b"%PDF-Data_Engineer", "Data Engineer"),
    ("auto", None, b"%PDF-Data_Engineer", "Data Engineer"),  # general outreach -> default
    ("tailor", None, b"%PDF-Data_Engineer", "Data Engineer"),  # nothing to tailor to -> library
])
def test_worker_attaches_the_chosen_library_resume_byte_for_byte(app, library, monkeypatch, choice, title, expected_bytes, label):
    monkeypatch.setattr(draft_worker.resume_tailor, "tailor_resume", lambda *a: (_ for _ in ()).throw(AssertionError("no AI")))
    batch, company, opening, profile = _batch(choice, title)
    ctx = _Ctx(app, batch)
    draft_worker._step_resume(ctx, company, opening, profile)
    with open(batch.resume_file_path, "rb") as fh:
        assert fh.read() == expected_bytes
    assert batch.resume_variant == "library" and batch.resume_label == label
    assert os.path.basename(batch.resume_file_path) == "Omkar_Jahagirdar_Acme.pdf"


def test_worker_notes_a_resume_that_left_the_library(app, library):
    batch, company, opening, profile = _batch("Gone_Role")
    ctx = _Ctx(app, batch)
    draft_worker._step_resume(ctx, company, opening, profile)
    assert "isn't in your resume library" in ctx.notes[0]
    with open(batch.resume_file_path, "rb") as fh:
        assert fh.read() == b"%PDF-Data_Engineer"  # fell back to the default


def test_dropdowns_render_and_choices_reach_the_batch(client, app, library):
    company = Company(name="Acme", normalized_name="acme")
    db.session.add(company); db.session.flush()
    run = SearchRun(company_id=company.id, kind="import", query_text="t", status="completed")
    db.session.add(run); db.session.flush()
    db.session.add(JobOpening(company_id=company.id, search_run_id=run.id, source="import", title="Data Engineer", url="https://x/1"))
    a = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:a@acme.com", email="a@acme.com", first_name="A")
    db.session.add(a); db.session.commit()

    board = client.get("/leads").get_data(as_text=True)
    assert 'name="resume"' in board and '<option value="Data_Engineer" selected>' in board  # guessed from the posting
    assert 'value="tailor"' in board

    client.post(f"/leads/{a.id}/draft", data={"resume": "ML_Engineer"})
    assert DraftBatch.query.one().resume_choice == "ML_Engineer"

    page = client.get(f"/companies/{company.id}").get_data(as_text=True)
    assert 'id="resume-select"' in page and 'data-resume="Data_Engineer"' in page


def test_no_dropdown_without_a_library(client, app):
    company = Company(name="Acme", normalized_name="acme")
    db.session.add(company); db.session.flush()
    run = SearchRun(company_id=company.id, kind="import", query_text="t", status="completed")
    db.session.add(run); db.session.flush()
    a = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:a@acme.com", email="a@acme.com")
    db.session.add(a); db.session.commit()
    assert 'name="resume"' not in client.get("/leads").get_data(as_text=True)
    client.post(f"/leads/{a.id}/draft")
    assert DraftBatch.query.one().resume_choice is None


def test_import_preview_has_the_dropdown_and_confirm_stores_it(client, app, library):
    import json

    page = client.post("/import/preview", data={"csv_text": "Company,Recruiter email\nAcme,a@acme.com\n"},
                       content_type="multipart/form-data").get_data(as_text=True)
    assert '<option value="auto" selected>' in page and 'name="skip_tailoring"' not in page
    payload = json.dumps([{"line": 2, "company": "Acme", "url": "", "name": "A", "email": "a@acme.com", "title": ""}])
    client.post("/import/confirm", data={"filename": "x.csv", "payload": payload, "resume": "Data_Scientist"})
    assert DraftBatch.query.one().resume_choice == "Data_Scientist"


def test_no_resume_choice_attaches_nothing_and_says_so_in_the_email(app, library, monkeypatch):
    assert resume_library.valid_choice("none") == "none"
    batch, company, opening, profile = _batch("none", "Backend Engineer")
    ctx = _Ctx(app, batch)
    assert draft_worker._step_resume(ctx, company, opening, profile) is None
    assert batch.resume_file_path is None and batch.resume_variant == "none" and not ctx.notes

    seen = {}
    monkeypatch.setattr(draft_worker.drafting, "draft_role_email",
                        lambda *a, **kw: seen.update(kw) or {"subject": "Hi", "body_template": "Hi {first_name},"})
    assert draft_worker._step_draft(ctx, company, opening, profile)
    assert seen["with_resume"] is False
