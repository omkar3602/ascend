import os

from db import db
from models import Company, Contact, DraftBatch, EmailMessage, JobOpening, SearchRun


def _seed():
    company = Company(name="Stripe", normalized_name="stripe", domain="stripe.com")
    db.session.add(company)
    db.session.commit()
    run = SearchRun(
        company_id=company.id, kind="import", query_text="recruiters.csv", status="completed",
        contacts_found=2, openings_found=1,
        step_log="No email on file for Sam Roe - not drafted",
    )
    db.session.add(run)
    db.session.commit()
    opening = JobOpening(search_run_id=run.id, company_id=company.id, source="import", title="Backend Engineer", url="https://boards.greenhouse.io/stripe/1", source_board="Greenhouse")
    contact = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:jane@stripe.com", first_name="Jane", last_name="Doe", full_name="Jane Doe", title="Recruiter", email="jane@stripe.com", email_source="import", linkedin_url="https://linkedin.com/in/jane")
    db.session.add_all([opening, contact])
    db.session.commit()
    msg = EmailMessage(contact_id=contact.id, search_run_id=run.id, job_opening_id=opening.id, subject="Backend Engineer at Stripe", body_text="Hi Jane,\n\nShort note.", resume_variant="tailored")
    db.session.add(msg)
    db.session.commit()
    return company, run, contact, msg


def test_pages_render(client, app):
    company, run, contact, msg = _seed()
    opening = JobOpening.query.one()
    for url in ["/", "/inbox", "/inbox?folder=sent", "/inbox?folder=all", f"/inbox/{msg.id}", f"/inbox/{msg.id}/pane",
                "/inbox/live-status", "/inbox/list",
                "/leads", "/startups", "/import", f"/companies/{company.id}", f"/companies/{company.id}/status",
                "/settings"]:
        resp = client.get(url, follow_redirects=True)
        assert resp.status_code == 200, url
    page = client.get(f"/companies/{company.id}").get_data(as_text=True)
    assert "No email on file for Sam Roe" in page and "Jane Doe" in page
    assert 'name="contact_ids"' in page and 'name="opening_id"' in page
    assert client.get("/companies").status_code == 404  # the old History page is gone
    # the newest opening with a link is preselected in the role picker
    assert f'value="{opening.id}" checked' in page
    inbox = client.get(f"/inbox/{msg.id}").get_data(as_text=True)
    assert "Backend Engineer at Stripe" in inbox and "tailored.pdf" not in inbox  # no file on disk yet


def test_edit_and_discard_draft(client, app):
    _, _, _, msg = _seed()
    resp = client.post(f"/inbox/{msg.id}/edit", data={"subject": "New subject", "body_text": "New body"}, headers={"X-Requested-With": "fetch"})
    assert resp.status_code == 200 and resp.get_json()["ok"]
    assert db.session.get(EmailMessage, msg.id).subject == "New subject"
    resp = client.post(f"/inbox/{msg.id}/send", headers={"X-Requested-With": "fetch"})
    assert resp.status_code == 400  # Gmail not connected in tests
    assert "Gmail" in resp.get_json()["message"]
    resp = client.post(f"/inbox/{msg.id}/discard", headers={"X-Requested-With": "fetch"})
    assert resp.get_json()["ok"]
    assert db.session.get(EmailMessage, msg.id) is None


def test_prefix_middleware_serves_both_stripped_and_unstripped_paths(app, client):
    from app import PrefixMiddleware

    original = app.wsgi_app
    app.wsgi_app = PrefixMiddleware(original, prefix="/mail")
    try:
        stripped = client.get("/inbox")
        unstripped = client.get("/mail/inbox")
        assert stripped.status_code == 200 and unstripped.status_code == 200
        html = stripped.get_data(as_text=True)
        assert 'href="/mail/leads"' in html
        assert 'href="/mail/static/css/style.css"' in html
    finally:
        app.wsgi_app = original


def test_manual_role_is_created_and_pickable(client, app):
    company, run, contact, msg = _seed()
    resp = client.post(f"/companies/{company.id}/openings", data={"title": "Platform Engineer", "url": "https://jobs.lever.co/stripe/9", "description": "Go services"})
    assert resp.status_code == 302
    manual = JobOpening.query.filter_by(source="manual").one()
    assert manual.search_run_id is None and manual.source_board == "Lever"
    page = client.get(f"/companies/{company.id}").get_data(as_text=True)
    assert "Platform Engineer" in page and "added by you" in page
    # a bad URL is rejected, a missing title is rejected
    client.post(f"/companies/{company.id}/openings", data={"title": "X", "url": "not a url"})
    client.post(f"/companies/{company.id}/openings", data={"title": "", "url": ""})
    assert JobOpening.query.filter_by(source="manual").count() == 1


def test_draft_batch_form_queues_a_batch(client, app):
    company, run, contact, msg = _seed()
    opening = JobOpening.query.one()
    other = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:sam@stripe.com", first_name="Sam", email="sam@stripe.com")
    stranger = Company(name="Other", normalized_name="other")
    db.session.add_all([other, stranger]); db.session.commit()
    foreign = Contact(company_id=stranger.id, first_surfaced_run_id=run.id, dedupe_key="email:zed@x.com", first_name="Zed", email="zed@x.com")
    db.session.add(foreign); db.session.commit()

    resp = client.post(f"/companies/{company.id}/draft-batches", data={"contact_ids": [str(contact.id), str(other.id), str(foreign.id)], "opening_id": str(opening.id)})
    assert resp.status_code == 302 and "#batch-" in resp.headers["Location"]
    batch = DraftBatch.query.one()
    assert batch.status == "queued" and batch.job_opening_id == opening.id
    assert batch.contact_ids == [contact.id, other.id]  # the foreign contact was dropped
    assert batch.contacts_selected == 2
    page = client.get(f"/companies/{company.id}").get_data(as_text=True)
    assert "Drafting emails for Backend Engineer" in page
    status = client.get(f"/companies/{company.id}/status").get_json()
    assert status["active"] and status["counts"]["selected"] == 2


def test_draft_batch_requires_a_recruiter(client, app):
    company, run, contact, msg = _seed()
    client.post(f"/companies/{company.id}/draft-batches", data={"opening_id": ""})
    assert DraftBatch.query.count() == 0


def test_draft_batch_form_reads_the_customization_options(client, app):
    company, run, contact, msg = _seed()
    opening = JobOpening.query.one()
    resp = client.post(f"/companies/{company.id}/draft-batches", data={
        "contact_ids": [str(contact.id)], "opening_id": str(opening.id),
        "skip_tailoring": "1", "resume_only": "1", "skip_persuasion": "1",
        "force_general_outreach": "1", "tone": "formal",
    })
    assert resp.status_code == 302
    batch = DraftBatch.query.one()
    assert batch.skip_tailoring and batch.resume_only and batch.skip_persuasion and batch.force_general_outreach
    assert batch.tone == "formal"


def test_draft_batch_form_defaults_and_rejects_a_bad_tone(client, app):
    company, run, contact, msg = _seed()
    opening = JobOpening.query.one()
    resp = client.post(f"/companies/{company.id}/draft-batches", data={
        "contact_ids": [str(contact.id)], "opening_id": str(opening.id), "tone": "sarcastic",
    })
    assert resp.status_code == 302
    batch = DraftBatch.query.one()
    assert batch.tone == "direct"  # unknown value falls back rather than getting stored as-is
    assert not batch.skip_tailoring and not batch.resume_only and not batch.skip_persuasion and not batch.force_general_outreach


def test_draft_batch_form_ignores_body_override_without_skip_persuasion(client, app):
    company, run, contact, msg = _seed()
    opening = JobOpening.query.one()

    # Without skip_persuasion, an override in the form is ignored - it's
    # only ever offered/used alongside that checkbox.
    resp = client.post(f"/companies/{company.id}/draft-batches", data={
        "contact_ids": [str(contact.id)], "opening_id": str(opening.id),
        "body_override": "Hi {first_name},\n\nCustom text.\n\nOmkar",
    })
    assert resp.status_code == 302
    assert DraftBatch.query.one().body_override is None


def test_draft_batch_form_stores_body_override_with_skip_persuasion(client, app):
    company, run, contact, msg = _seed()
    opening = JobOpening.query.one()

    resp = client.post(f"/companies/{company.id}/draft-batches", data={
        "contact_ids": [str(contact.id)], "opening_id": str(opening.id), "skip_persuasion": "1",
        "body_override": "Hi {first_name},\n\nCustom text.\n\nOmkar",
    })
    assert resp.status_code == 302
    assert DraftBatch.query.one().body_override == "Hi {first_name},\n\nCustom text.\n\nOmkar"


def _fill_profile():
    from db import db
    from models import ResumeProfile

    profile = ResumeProfile.get_or_create()
    profile.full_name = "Omkar Jahagirdar"
    profile.skills_json = '["Python", "Flask"]'
    db.session.commit()
    return profile


def test_draft_email_preview_returns_the_generic_default_email(client, app):
    company, run, contact, msg = _seed()
    opening = JobOpening.query.one()
    _fill_profile()

    resp = client.get(f"/companies/{company.id}/draft-email-preview?opening_id={opening.id}&tone=direct")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "Backend Engineer" in data["subject"]
    assert data["body"].startswith("Hi {first_name},")


def test_draft_email_preview_requires_a_filled_in_profile(client, app):
    company, run, contact, msg = _seed()
    resp = client.get(f"/companies/{company.id}/draft-email-preview")
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_draft_email_preview_ignores_a_foreign_opening_id(client, app):
    company, run, contact, msg = _seed()
    _fill_profile()
    other = Company(name="Other", normalized_name="other")
    db.session.add(other); db.session.commit()
    foreign_opening = JobOpening(company_id=other.id, title="Elsewhere")
    db.session.add(foreign_opening); db.session.commit()

    resp = client.get(f"/companies/{company.id}/draft-email-preview?opening_id={foreign_opening.id}")
    assert resp.status_code == 200
    assert "Elsewhere" not in resp.get_json()["subject"]


def test_inbox_can_filter_by_batch(client, app):
    company, run, contact, msg = _seed()
    batch = DraftBatch(company_id=company.id, contact_ids_json="[1]", status="completed", drafts_created=1)
    db.session.add(batch); db.session.commit()
    msg.draft_batch_id = batch.id; db.session.commit()
    assert "Backend Engineer at Stripe" in client.get(f"/inbox?folder=all&batch={batch.id}").get_data(as_text=True)
    assert "Backend Engineer at Stripe" not in client.get(f"/inbox?folder=all&batch={batch.id + 1}").get_data(as_text=True)


def test_live_status_reports_a_changing_signature_and_folder_counts(client, app):
    _, _, _, msg = _seed()
    first = client.get("/inbox/live-status?folder=drafts").get_json()
    assert first["counts"]["drafts"] == 1
    msg.subject = "Updated"
    db.session.commit()
    second = client.get("/inbox/live-status?folder=drafts").get_json()
    assert second["signature"] != first["signature"]


def test_list_fragment_marks_the_selected_row_active(client, app):
    _, _, _, msg = _seed()
    html = client.get(f"/inbox/list?folder=drafts&selected={msg.id}").get_data(as_text=True)
    assert f'data-message-id="{msg.id}"' in html and "active" in html
    plain = client.get("/inbox/list?folder=drafts").get_data(as_text=True)
    assert "active" not in plain


def test_edit_send_discard_sync_a_gmail_draft_when_one_exists(client, app, monkeypatch):
    from services import gmail_client

    _, _, _, msg = _seed()
    msg.gmail_draft_id = "gdraft-1"
    db.session.commit()
    monkeypatch.setattr(gmail_client, "is_connected", lambda: True)

    updated = []
    monkeypatch.setattr(gmail_client, "update_draft", lambda draft_id, **kw: (updated.append((draft_id, kw)) or ("gmsg-2", "gthread-2")))
    client.post(f"/inbox/{msg.id}/edit", data={"subject": "New subject", "body_text": "New body"}, headers={"X-Requested-With": "fetch"})
    assert updated and updated[0][0] == "gdraft-1"
    refreshed = db.session.get(EmailMessage, msg.id)
    assert refreshed.gmail_message_id == "gmsg-2" and refreshed.gmail_thread_id == "gthread-2"

    sent = []
    monkeypatch.setattr(gmail_client, "send_draft", lambda draft_id: (sent.append(draft_id) or ("gmsg-3", "gthread-3")))
    resp = client.post(f"/inbox/{msg.id}/send", headers={"X-Requested-With": "fetch"})
    assert resp.get_json()["ok"] and sent == ["gdraft-1"]
    sent_msg = db.session.get(EmailMessage, msg.id)
    assert sent_msg.status == "sent" and sent_msg.gmail_draft_id is None  # consumed by sending


def test_discard_deletes_the_gmail_draft(client, app, monkeypatch):
    from services import gmail_client

    _, _, _, msg = _seed()
    msg.gmail_draft_id = "gdraft-9"
    db.session.commit()
    monkeypatch.setattr(gmail_client, "is_connected", lambda: True)
    deleted = []
    monkeypatch.setattr(gmail_client, "delete_draft", lambda draft_id: deleted.append(draft_id))
    resp = client.post(f"/inbox/{msg.id}/discard", headers={"X-Requested-With": "fetch"})
    assert resp.get_json()["ok"] and deleted == ["gdraft-9"]
    assert db.session.get(EmailMessage, msg.id) is None


def test_send_falls_back_to_plain_send_if_the_gmail_draft_is_gone(client, app, monkeypatch):
    from services import gmail_client

    _, _, _, msg = _seed()
    msg.gmail_draft_id = "gdraft-stale"
    db.session.commit()
    monkeypatch.setattr(gmail_client, "is_connected", lambda: True)
    def boom(*a, **kw):
        raise RuntimeError("404 draft not found")
    monkeypatch.setattr(gmail_client, "update_draft", boom)
    monkeypatch.setattr(gmail_client, "send_email", lambda **kw: ("gmsg-fallback", "gthread-fallback"))
    resp = client.post(f"/inbox/{msg.id}/send", headers={"X-Requested-With": "fetch"})
    assert resp.get_json()["ok"]
    sent_msg = db.session.get(EmailMessage, msg.id)
    assert sent_msg.gmail_message_id == "gmsg-fallback" and sent_msg.status == "sent"


def test_reply_answers_the_latest_reply_in_the_same_thread(client, app, monkeypatch):
    from datetime import datetime

    from models import ThreadMessage
    from services import gmail_client

    _, _, _, msg = _seed()
    msg.status, msg.sent_at, msg.gmail_thread_id = "sent", datetime.utcnow(), "t1"
    db.session.add(ThreadMessage(email_message_id=msg.id, gmail_message_id="g1", gmail_thread_id="t1", direction="inbound",
                                 from_address="Sam Lee <sam@stripe.com>", subject="Re: Backend Engineer at Stripe", body_text="Let's talk."))
    db.session.commit()
    assert "Send reply" in client.get(f"/inbox/{msg.id}/pane").get_data(as_text=True)

    monkeypatch.setattr(gmail_client, "is_connected", lambda: True)
    monkeypatch.setattr(gmail_client, "get_profile_email", lambda: "me@example.com")
    monkeypatch.setattr(gmail_client, "get_thread", lambda thread_id: {"messages": []})
    calls = []
    monkeypatch.setattr(gmail_client, "send_reply", lambda thread_id, **kw: calls.append((thread_id, kw)) or ("g2", "t1"))

    headers = {"X-Requested-With": "fetch"}
    assert client.post(f"/inbox/{msg.id}/reply", data={"body_text": " "}, headers=headers).status_code == 400
    resp = client.post(f"/inbox/{msg.id}/reply", data={"body_text": "Tuesday works."}, headers=headers)
    assert resp.get_json()["ok"]
    thread_id, kw = calls[0]
    assert thread_id == "t1" and kw["to_email"] == "sam@stripe.com" and kw["to_name"] == "Sam Lee"
    assert kw["body_text"] == "Tuesday works." and kw["subject"] == "Re: Backend Engineer at Stripe"


def test_reply_needs_a_reply_to_answer(client, app):
    _, _, _, msg = _seed()
    resp = client.post(f"/inbox/{msg.id}/reply", data={"body_text": "Hi"}, headers={"X-Requested-With": "fetch"})
    assert resp.status_code == 409
    assert "Send reply" not in client.get(f"/inbox/{msg.id}/pane").get_data(as_text=True)
