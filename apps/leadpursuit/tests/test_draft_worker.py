"""The draft stage with every external call stubbed: tailor, render, draft, and
the posting fetch. There is no reveal step - contacts arrive with (or
without) an email already, as they would from /import."""
import json
import os

import pytest

from automation import draft_worker
from db import db
from models import Company, Contact, DraftBatch, EmailMessage, JobOpening, ResumeProfile, SearchRun
from services.llm_schema import TailoredResumeContent


def _write_minimal_pdf(path):
    """A real, one-page, pypdf-readable PDF - not just PDF-shaped bytes.
    fit_to_one_page() calls the real page_count() on whatever this fixture
    stands in as the default resume file, so it has to actually parse."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(path, "wb") as fh:
        writer.write(fh)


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
        return path, 1
    monkeypatch.setattr(draft_worker.resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(draft_worker.drafting, "draft_role_email",
                        lambda profile, company, opening, **kw: {"subject": f"{opening['title'] if opening else 'Hello'} - Omkar", "body_template": "Hi {first_name},\n\nSame body.\n\nOmkar"})
    monkeypatch.setattr(draft_worker.config, "RESUMES_DIR", str(tmp_path))
    monkeypatch.setattr(draft_worker.gmail_client, "is_connected", lambda: False)
    default_resume = tmp_path / "default_resume.pdf"
    _write_minimal_pdf(str(default_resume))
    monkeypatch.setattr(draft_worker.config, "DEFAULT_RESUME_PATH", str(default_resume))


def test_batch_skips_contacts_with_no_email_and_drafts_the_rest(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([jane.id, sam.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.status == "completed_with_errors"  # Sam had no email -> noted
    assert batch.contacts_selected == 2 and batch.emails_found == 1 and batch.drafts_created == 1
    # on-disk name doubles as the "save" download name: <full name>_<company>.pdf
    assert batch.resume_variant == "tailored" and batch.resume_file_path.endswith("Omkar_J_Stripe.pdf")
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


def test_batch_pushes_a_matching_gmail_draft_when_connected(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    monkeypatch.setattr(draft_worker.gmail_client, "is_connected", lambda: True)
    calls = []

    def fake_create_draft(**kw):
        calls.append(kw)
        return "draft-1", "gmsg-1", "gthread-1"

    monkeypatch.setattr(draft_worker.gmail_client, "create_draft", fake_create_draft)
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    assert len(calls) == 1
    assert calls[0]["to_email"] == "jane@stripe.com"
    # the emailed attachment name never carries the company - only the on-disk/download name does
    assert calls[0]["attachment_filename"] == "Omkar_J.pdf"
    msg = EmailMessage.query.filter_by(draft_batch_id=batch.id).one()
    assert msg.gmail_draft_id == "draft-1" and msg.gmail_message_id == "gmsg-1" and msg.gmail_thread_id == "gthread-1"
    assert db.session.get(DraftBatch, batch.id).status == "completed"


def test_gmail_draft_failure_does_not_fail_the_batch(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    monkeypatch.setattr(draft_worker.gmail_client, "is_connected", lambda: True)
    def raise_it(**kw):
        raise RuntimeError("403 insufficient scope")
    monkeypatch.setattr(draft_worker.gmail_client, "create_draft", raise_it)
    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.status == "completed_with_errors"
    assert "Couldn't save a Gmail draft for Jane Doe" in batch.step_log
    msg = EmailMessage.query.filter_by(draft_batch_id=batch.id).one()
    assert msg.gmail_draft_id is None  # the in-app draft is still complete and usable


def test_overlong_resume_is_rephrased_and_rerendered_instead_of_shrunk(app, seeded, monkeypatch, tmp_path):
    """The old behaviour shrank the print scale until it fit. Now a long
    resume should get shortened by the model and re-rendered at full size -
    confirmed here by asserting render is called more than once and that
    the content passed the second time differs from the first."""
    from services.llm_schema import ShortenedResumeContent

    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)

    render_calls = []

    def fake_render(content, path):
        import os
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "wb").write(b"%PDF-fake")
        render_calls.append(dict(content))
        # 2 pages the first time, 1 page after the shorten pass fixes it
        return path, (2 if len(render_calls) == 1 else 1)

    monkeypatch.setattr(draft_worker.resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(
        draft_worker.resume_tailor, "shorten_resume",
        lambda profile, opening: ShortenedResumeContent(summary="Shorter.", experience_rewrites=[], project_rewrites=[], drop_project_indices=[]),
    )

    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    assert len(render_calls) == 2
    assert render_calls[0]["summary"] != render_calls[1]["summary"]
    assert render_calls[1]["summary"] == "Shorter."
    batch = db.session.get(DraftBatch, batch.id)
    # any step-log note (even a benign "it needed a pass" one) marks a batch
    # completed_with_errors so it's visibly imperfect on the company page -
    # same as the old scale-shrink note did.
    assert batch.status == "completed_with_errors"
    assert "rephrased" in batch.step_log
    assert batch.drafts_created == 1


def test_gives_up_after_max_shorten_attempts_and_falls_back_to_the_default_resume(app, seeded, monkeypatch, tmp_path):
    """Hard check: a tailored resume still over one page after every rewrite
    attempt is rejected outright, not sent as-is - the exact default resume
    file goes out instead (see resume_render.fit_to_one_page)."""
    from services.llm_schema import ShortenedResumeContent

    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)  # writes a real config.DEFAULT_RESUME_PATH

    render_calls = []

    def fake_render(content, path, scale=1.0):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _write_minimal_pdf(path)
        render_calls.append(1)
        return path, 2  # never satisfied

    monkeypatch.setattr(draft_worker.resume_render, "render_resume_pdf", fake_render)
    monkeypatch.setattr(
        draft_worker.resume_tailor, "shorten_resume",
        lambda profile, opening: ShortenedResumeContent(summary="Still long.", experience_rewrites=[], project_rewrites=[], drop_project_indices=[]),
    )

    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    # one initial render + resume_render.MAX_SHORTEN_ATTEMPTS retries, then reject and fall back
    from services import resume_render
    assert len(render_calls) == 1 + resume_render.MAX_SHORTEN_ATTEMPTS
    batch = db.session.get(DraftBatch, batch.id)
    assert batch.resume_file_path is not None
    assert batch.resume_variant == "default"  # relabeled - the tailored attempt was rejected
    assert "rejected" in batch.step_log and "default resume was attached instead" in batch.step_log
    with open(batch.resume_file_path, "rb") as fh, open(draft_worker.config.DEFAULT_RESUME_PATH, "rb") as expected:
        assert fh.read() == expected.read()


def test_shorten_failure_falls_back_to_the_default_resume_too(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)

    def fake_render(content, path, scale=1.0):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _write_minimal_pdf(path)
        return path, 2

    monkeypatch.setattr(draft_worker.resume_render, "render_resume_pdf", fake_render)

    def raise_it(profile, opening):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(draft_worker.resume_tailor, "shorten_resume", raise_it)

    batch = DraftBatch(company_id=company.id, search_run_id=run.id, job_opening_id=opening.id, contact_ids_json=json.dumps([jane.id]))
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.resume_file_path is not None
    assert batch.resume_variant == "default"
    assert "Resume shortening failed" in batch.step_log
    assert "default resume was attached instead" in batch.step_log


# --- per-batch customization -------------------------------------------------

def test_skip_tailoring_uses_the_default_resume_even_with_an_opening(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    called = []
    monkeypatch.setattr(draft_worker.resume_tailor, "tailor_resume", lambda *a, **kw: called.append(1))

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), skip_tailoring=True,
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    assert not called  # tailor_resume was never invoked
    batch = db.session.get(DraftBatch, batch.id)
    assert batch.resume_variant == "default"
    assert "Skipping resume tailoring" in batch.step_log
    assert batch.status == "completed_with_errors"  # the skip note itself is a step-log line


def test_skip_tailoring_attaches_the_exact_uploaded_default_resume_file(app, seeded, monkeypatch, tmp_path):
    """Regression test: skip_tailoring used to still render from
    ResumeProfile and run the one-page-fit loop (which calls shorten_resume,
    an AI rewrite) regardless - directly contradicting "use my default
    resume as-is". The fix: when nothing tailored the resume, attach the
    exact PDF the user uploaded in Settings, byte for byte, no render call,
    no shortening, no matter how many pages it is."""
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)  # writes a real config.DEFAULT_RESUME_PATH

    def boom(*a, **kw):
        raise AssertionError("neither render nor shorten should be called when the default file is on disk")

    monkeypatch.setattr(draft_worker.resume_render, "render_resume_pdf", boom)
    monkeypatch.setattr(draft_worker.resume_tailor, "shorten_resume", boom)

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), skip_tailoring=True,
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.resume_file_path is not None
    with open(batch.resume_file_path, "rb") as fh, open(draft_worker.config.DEFAULT_RESUME_PATH, "rb") as expected:
        assert fh.read() == expected.read()  # byte-identical copy, not a re-render


def test_skip_tailoring_falls_back_to_rendering_when_no_default_file_is_uploaded(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    os.remove(draft_worker.config.DEFAULT_RESUME_PATH)  # simulate nothing uploaded yet

    def fake_render(content, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "wb").write(b"%PDF-fake")
        return path, 2  # "overflows" one page

    monkeypatch.setattr(draft_worker.resume_render, "render_resume_pdf", fake_render)

    def boom(*a, **kw):
        raise AssertionError("shorten_resume should never be called when skip_tailoring is set")

    monkeypatch.setattr(draft_worker.resume_tailor, "shorten_resume", boom)

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), skip_tailoring=True,
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.resume_file_path is not None
    assert "No default resume file on record" in batch.step_log
    assert "2 pages" in batch.step_log
    assert "attached as-is" in batch.step_log


def test_resume_only_renders_a_resume_but_drafts_no_email(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    drafted = []
    monkeypatch.setattr(draft_worker.drafting, "draft_role_email", lambda *a, **kw: drafted.append(1))

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), resume_only=True,
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    assert not drafted  # draft_role_email was never invoked
    batch = db.session.get(DraftBatch, batch.id)
    assert batch.resume_file_path is not None
    assert batch.drafts_created == 0
    assert EmailMessage.query.filter_by(draft_batch_id=batch.id).count() == 0
    assert "Resume-only batch" in batch.step_log


def test_skip_persuasion_drafts_without_calling_the_persuasion_llm(app, seeded, monkeypatch, tmp_path):
    from services import drafting as drafting_module

    real_draft_role_email = drafting_module.draft_role_email  # grab it before _stub_services replaces it
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    # _stub_services stubs draft_role_email itself; put the real one back so
    # skip_persuasion's actual effect (no LLM call) gets exercised.
    monkeypatch.setattr(draft_worker.drafting, "draft_role_email", real_draft_role_email)

    def boom(*a, **kw):
        raise AssertionError("the persuasion LLM call should have been skipped")

    # draft_worker.llm and drafting.llm are the same services.llm module, so
    # this patches the call drafting._persuasion_line() would have made.
    monkeypatch.setattr(draft_worker.llm, "complete_json", boom)

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), skip_persuasion=True,
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.drafts_created == 1
    msg = EmailMessage.query.filter_by(draft_batch_id=batch.id).one()
    # the seeded profile has skills=["Python"] and no experience, so the
    # generic-persuasion fallback lands on the skills sentence - proof the
    # real drafting function ran rather than the stub's canned body.
    assert "My experience with Python could translate well to this role." in msg.body_text


def test_force_general_outreach_ignores_the_linked_opening(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)
    tailor_called = []
    monkeypatch.setattr(draft_worker.resume_tailor, "tailor_resume", lambda *a, **kw: tailor_called.append(1))
    seen_opening = {}
    monkeypatch.setattr(draft_worker.drafting, "draft_role_email",
                        lambda profile, company, opening, **kw: seen_opening.update(opening=opening) or {"subject": "Hello - Omkar", "body_template": "Hi {first_name},\n\nBody\n\nOmkar"})

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), force_general_outreach=True,
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    assert not tailor_called  # no tailoring toward the ignored opening
    assert seen_opening["opening"] is None  # drafted as general outreach
    batch = db.session.get(DraftBatch, batch.id)
    assert batch.job_opening_id == opening.id  # the link itself is still on the record
    assert "ignoring the linked opening" in batch.step_log
    assert batch.role_label == "General outreach (opening on file, ignored)"


def test_body_override_replaces_the_auto_drafted_body_when_skip_persuasion_is_set(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), skip_persuasion=True,
        body_override="Hi {first_name},\n\nHand-written note.\n\nOmkar",
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.body_template == "Hi {first_name},\n\nHand-written note.\n\nOmkar"
    assert "Using your edited email body" in batch.step_log
    msg = EmailMessage.query.filter_by(draft_batch_id=batch.id).one()
    assert msg.body_text == "Hi Jane,\n\nHand-written note.\n\nOmkar"  # {first_name} still filled per recipient
    # the subject still comes from the normal drafting logic - only the body is overridden
    assert batch.subject == "Backend Engineer - Omkar"


def test_body_override_is_ignored_without_skip_persuasion(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), skip_persuasion=False,
        body_override="Hi {first_name},\n\nShould not be used.\n\nOmkar",
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.body_template == "Hi {first_name},\n\nSame body.\n\nOmkar"  # the stub's normal output
    assert "Using your edited email body" not in (batch.step_log or "")


def test_blank_body_override_falls_back_to_the_auto_drafted_body(app, seeded, monkeypatch, tmp_path):
    company, run, opening, jane, sam, other = seeded
    _stub_services(monkeypatch, tmp_path, jane.id)

    batch = DraftBatch(
        company_id=company.id, search_run_id=run.id, job_opening_id=opening.id,
        contact_ids_json=json.dumps([jane.id]), skip_persuasion=True, body_override="   ",
    )
    db.session.add(batch); db.session.commit()

    draft_worker._process_batch(app, batch.id)

    batch = db.session.get(DraftBatch, batch.id)
    assert batch.body_template == "Hi {first_name},\n\nSame body.\n\nOmkar"
