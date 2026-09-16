"""The draft stage with every external call stubbed: tailor, render, draft, and
the posting fetch. There is no reveal step - contacts arrive with (or
without) an email already, as they would from /import."""
import json

import pytest

from automation import draft_worker
from db import db
from models import Company, Contact, DraftBatch, EmailMessage, JobOpening, ResumeProfile, SearchRun
from services.llm_schema import TailoredResumeContent


@pytest.fixture
def seeded(app):
    company = Company(name="Stripe", normalized_name="stripe", domain="stripe.com")
    db.session.add(company); db.session.commit()
    run = SearchRun(company_id=company.id, query_text="Stripe", status="completed")
    db.session.add(run); db.session.commit()
    opening = JobOpening(search_run_id=run.id, company_id=company.id, title="Backend Engineer", relevance_score=80)
    jane = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:jane@stripe.com", first_name="Jane", last_name="Doe", full_name="Jane Doe", email="jane@stripe.com", email_source="import")
    sam = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:sam@stripe.com", first_name="Sam", last_name="Roe", full_name="Sam Roe")  # no email - can't be drafted
    other = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:nope@stripe.com", first_name="Nope", email="nope@stripe.com")
    db.session.add_all([opening, jane, sam, other]); db.session.commit()
    profile = ResumeProfile.get_or_create()
    profile.full_name = "Omkar J"; profile.summary = "Builds things."; profile.skills_json = json.dumps(["Python"])
    db.session.commit()
    return company, run, opening, jane, sam, other


def _stub_services(monkeypatch, tmp_path, jane_id):
    monkeypatch.setattr(draft_worker.llm, "is_configured", lambda: True)
    monkeypatch.setattr(draft_worker.resume_tailor, "tailor_resume",
                        lambda profile, opening: TailoredResumeContent(summary="Tailored.", experience_rewrites=[], project_rewrites=[], emphasized_skills=[]))
    def fake_render(content, path):
        import os
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "wb").write(b"%PDF-fake")
        return path
    monkeypatch.setattr(draft_worker.resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(draft_worker.drafting, "draft_role_email",
                        lambda profile, company, opening: {"subject": f"{opening['title'] if opening else 'Hello'} - Omkar", "body_template": "Hi {first_name},\n\nSame body.\n\nOmkar"})
    monkeypatch.setattr(draft_worker.config, "RESUMES_DIR", str(tmp_path))


def test_batch_skips_contacts_with_no_email_and_drafts_the_rest(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([jane.id, sam.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.status == "completed_with_errors"  # Sam had no email -> noted
    assert batch.contacts_selected == 2 and batch.emails_found == 1 and batch.drafts_created == 1
    assert batch.resume_variant == "tailored" and batch.resume_file_path.endswith("tailored.pdf")
    assert "No email on file for Sam Roe" in batch.step_log
    msgs = EmailMessage.query.filter_by(draft_batch_id=batch.id).all()
    assert len(msgs) == 1
    assert msgs[0].contact_id == jane.id
    assert msgs[0].body_text.startswith("Hi Jane,")
    assert msgs[0].subject == "Backend Engineer - Omkar"
    assert msgs[0].job_opening_id == opening.id and msgs[0].resume_variant == "tailored"
    # "other" was never selected - untouched either way
    assert db.session.get(Contact, other.id).email == "nope@stripe.com"


def test_no_selected_contact_has_an_email(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([sam.id]))
    db.session.add(batch); db.session.commit()
    draft_worker._process_batch(app, batch.id)
    batch = db.session.get(DraftBatch, batch.id)
    assert batch.status == "completed_with_errors" and batch.drafts_created == 0
    assert "has an email on file" in batch.step_log


def test_general_outreach_uses_default_resume(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=None, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()
    draft_worker._process_batch(app, batch.id)
    batch = db.session.get(DraftBatch, batch.id)
    assert batch.status == "completed" and batch.resume_variant == "default"
    msg = EmailMessage.query.filter_by(draft_batch_id=batch.id).one()
    assert msg.job_opening_id is None and msg.subject == "Hello - Omkar"


def test_batch_fails_clearly_without_profile_or_key(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    batch = DraftBatch(company_id=company.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()
    monkeypatch.setattr(draft_worker.llm, "is_configured", lambda: False)
    draft_worker._process_batch(app, batch.id)
    assert db.session.get(DraftBatch, batch.id).status == "failed"
    assert "OPENROUTER_API_KEY" in db.session.get(DraftBatch, batch.id).error_message


def test_orphaned_running_batch_is_flagged(app, seeded):
    company, run, opening, jane, sam, other = seeded
    batch = DraftBatch(company_id=company.id, contact_ids_json="[1]", status="running")
    db.session.add(batch); db.session.commit()
    from automation.common import flag_orphans
    flag_orphans(app, DraftBatch, "running", "failed", "test")
    assert db.session.get(DraftBatch, batch.id).status == "failed"


def test_imported_opening_is_fetched_before_tailoring(app, seeded, monkeypatch, tmp_path):
    from services.llm_schema import OpeningDetails
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    imported = JobOpening(company_id=company.id, search_run_id=run.id, source="import", title="Opening at Stripe", url="https://stripe.com/jobs/9", source_board="Company site")
    db.session.add(imported); db.session.commit()
    seen = {}
    def fake_fetch(url):
        seen["url"] = url
        return OpeningDetails(found=True, title="Platform Engineer", company_name="Stripe", location="Remote", description="Go and Kubernetes.")
    monkeypatch.setattr(draft_worker.opening_fetch, "fetch_opening", fake_fetch)
    tailored_with = {}
    monkeypatch.setattr(draft_worker.resume_tailor, "tailor_resume",
                        lambda profile, op: tailored_with.update(op) or TailoredResumeContent(summary="T", experience_rewrites=[], project_rewrites=[], emphasized_skills=[]))
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=imported.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    assert seen["url"] == "https://stripe.com/jobs/9"
    imported = db.session.get(JobOpening, imported.id)
    assert imported.title == "Platform Engineer" and imported.description_snippet == "Go and Kubernetes." and not imported.needs_fetch
    assert tailored_with["title"] == "Platform Engineer" and tailored_with["description_snippet"] == "Go and Kubernetes."
    assert db.session.get(DraftBatch, batch.id).status == "completed"
    assert EmailMessage.query.filter_by(draft_batch_id=batch.id).one().subject == "Platform Engineer - Omkar"


def test_unreadable_posting_degrades_to_title_only(app, seeded, monkeypatch, tmp_path):
    from services.llm_schema import OpeningDetails
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    imported = JobOpening(company_id=company.id, search_run_id=run.id, source="import", title="Data Engineer", url="https://stripe.com/jobs/dead")
    db.session.add(imported); db.session.commit()
    monkeypatch.setattr(draft_worker.opening_fetch, "fetch_opening", lambda url: OpeningDetails(found=False))
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=imported.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()
    draft_worker._process_batch(app, batch.id)
    batch = db.session.get(DraftBatch, batch.id)
    assert batch.status == "completed_with_errors" and "doesn't look like a live posting" in batch.step_log
    assert batch.drafts_created == 1
