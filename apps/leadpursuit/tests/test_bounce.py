from datetime import datetime, timedelta

import pytest

from automation import draft_worker, gmail_poller
from db import db
from models import MSG_SENT, Company, Contact, EmailMessage, SearchRun, ThreadMessage
from routes.leads import _board, stage_of
from services import bounce, gmail_client


@pytest.mark.parametrize("sender,subject,body,expected", [
    ("mailer-daemon@googlemail.com", "Delivery Status Notification (Failure)", "Address not found", bounce.BOUNCE),
    ("postmaster@outlook.com", "Undeliverable: Hello", "", bounce.BOUNCE),
    ("microsoftexchange123@acme.com", "Undeliverable: Hello", "", bounce.BOUNCE),
    ("mailer-daemon@googlemail.com", "Delivery Status Notification (Delay)", "Delivery incomplete", bounce.DELAY),
    ("jane@acme.com", "Re: Software Engineer Opening", "Happy to chat", None),
    ("jane@acme.com", "Re: undeliverable mail you mentioned", "That email delayed me", None),
])
def test_classify(sender, subject, body, expected):
    assert bounce.classify(sender, subject, body) == expected


def _sent(email="awu@ramp.com", days=1, notice=None, reply=False):
    company = Company.query.first() or Company(name="Ramp", normalized_name="ramp")
    db.session.add(company); db.session.flush()
    run = SearchRun(company_id=company.id, kind="import", query_text="t", status="completed")
    db.session.add(run); db.session.flush()
    contact = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key=f"email:{email}", first_name="Angela", full_name="Angela Wu", email=email)
    db.session.add(contact); db.session.flush()
    message = EmailMessage(contact_id=contact.id, search_run_id=run.id, subject="Hi", body_text="b", status=MSG_SENT,
                           sent_at=datetime.utcnow() - timedelta(days=days), gmail_thread_id="t")
    db.session.add(message); db.session.flush()
    if notice:
        db.session.add(ThreadMessage(email_message_id=message.id, gmail_message_id=f"n{message.id}", gmail_thread_id="t", direction="inbound", delivery_notice=notice))
    if reply:
        db.session.add(ThreadMessage(email_message_id=message.id, gmail_message_id=f"r{message.id}", gmail_thread_id="t", direction="inbound"))
    db.session.commit()
    return contact, message


def test_poller_labels_a_bounce_and_does_not_count_it_as_a_new_reply(app, monkeypatch):
    contact, message = _sent()
    monkeypatch.setattr(gmail_client, "get_thread", lambda thread_id: {"messages": [{"id": "x"}, {"id": "y"}]})
    parsed = {
        "x": dict(from_address="mailer-daemon@googlemail.com", subject="Delivery Status Notification (Failure)", body_text="Address not found"),
        "y": dict(from_address="angela@ramp.com", subject="Re: Hi", body_text="Thanks!"),
    }
    def parse(raw):
        return {"gmail_message_id": raw["id"], "gmail_thread_id": "t", "from_display": "", "to_address": "", "snippet": "",
                "body_html": "", "internal_date": None, **parsed[raw["id"]]}
    monkeypatch.setattr(gmail_client, "parse_message", parse)
    assert gmail_poller._sync_thread(app, message, "me@gmail.com") == 1  # only the person's reply
    db.session.commit()
    assert message.reply_count == 1 and message.bounced
    assert ThreadMessage.query.filter_by(gmail_message_id="x").one().delivery_notice == bounce.BOUNCE


def test_stages_for_bounce_delay_and_real_reply(app):
    bounced, _ = _sent("a@x.com", notice=bounce.BOUNCE)
    delayed, _ = _sent("b@x.com", notice=bounce.DELAY)
    replied, _ = _sent("c@x.com", notice=bounce.BOUNCE, reply=True)
    assert stage_of(bounced)[0] == "email" and bounced.is_bounced
    assert stage_of(delayed)[0] == "sent" and not delayed.is_bounced
    assert stage_of(replied)[0] == "replied" and not replied.is_bounced


def test_replies_folder_leaves_out_bounces(client, app):
    _sent(notice=bounce.BOUNCE)
    data = client.get("/inbox/live-status").get_json()
    assert data["counts"]["replies"] == 0 and data["counts"]["sent"] == 1


def test_bounced_lead_shows_under_need_email_and_can_be_replaced(client, app):
    contact, message = _sent(notice=bounce.BOUNCE)
    body = client.get("/leads").get_data(as_text=True)
    assert "Bounced" in body and "Add a different email" in body

    client.post(f"/leads/{contact.id}/replace-email", data={"email": "awu@ramp.com"})
    assert Contact.query.count() == 1  # the same address again is refused

    client.post(f"/leads/{contact.id}/replace-email", data={"name": "Angela Wu", "email": "Angela@Ramp.com"})
    columns = _board()
    assert columns["email"] == []
    assert [r["contact"].email for r in columns["reach"]] == ["angela@ramp.com"]
    assert message.contact_id == contact.id and contact.email == "awu@ramp.com"  # history stays put


def test_worker_will_not_redraft_a_bounced_address(app, monkeypatch):
    contact, _ = _sent(notice=bounce.BOUNCE)
    notes = []
    class Row: emails_found = 0
    class Ctx:
        row = Row(); app = None
        def note(self, text): notes.append(text)
    monkeypatch.setattr(draft_worker, "commit_with_retry", lambda app: None)
    assert draft_worker._step_reachable(Ctx(), [contact]) == []
    assert "bounced" in notes[0]


def test_dismiss_takes_a_bounced_lead_off_the_board_and_retyping_restores_it(client, app):
    contact, message = _sent(notice=bounce.BOUNCE)
    client.post(f"/leads/{contact.id}/dismiss")
    assert _board()["email"] == []
    assert db.session.get(EmailMessage, message.id) is not None  # mail history is kept

    company = contact.company
    client.post(f"/leads/company/{company.id}/contact", data={"email": contact.email})
    assert Contact.query.count() == 1
    assert [r["contact"].id for r in _board()["email"]] == [contact.id]


def test_dismiss_refuses_a_lead_that_did_not_bounce(client, app):
    contact, _ = _sent()
    client.post(f"/leads/{contact.id}/dismiss")
    assert db.session.get(Contact, contact.id).email_status != "dismissed"
    assert [r["contact"].id for r in _board()["sent"]] == [contact.id]
