from datetime import datetime, timedelta

from db import db
from models import MSG_DRAFT, MSG_SENT, Company, Contact, DraftBatch, EmailMessage, SearchRun, ThreadMessage


def _lead(name="Jane Doe", email="jane@acme.com", company="Acme"):
    co = Company.query.filter_by(name=company).first() or Company(name=company, normalized_name=company.lower())
    db.session.add(co); db.session.flush()
    run = SearchRun(company_id=co.id, kind="import", query_text="t", status="completed")
    db.session.add(run); db.session.flush()
    c = Contact(company_id=co.id, first_surfaced_run_id=run.id, dedupe_key=name, first_name=name.split()[0], full_name=name, email=email)
    db.session.add(c); db.session.commit()
    return c


def _msg(contact, status, sent_days_ago=None, reply=False):
    m = EmailMessage(contact_id=contact.id, search_run_id=contact.first_surfaced_run_id, subject="Hi", body_text="b", status=status,
                     sent_at=datetime.utcnow() - timedelta(days=sent_days_ago) if sent_days_ago is not None else None)
    db.session.add(m); db.session.flush()
    if reply:
        db.session.add(ThreadMessage(email_message_id=m.id, gmail_message_id=f"g{m.id}", gmail_thread_id="t", direction="inbound"))
    db.session.commit()
    return m


def test_stage_of_covers_every_stage(app):
    from routes.leads import stage_of
    a, b, c, d, e = (_lead(f"P{i} Q", f"p{i}@x.com") for i in range(5))
    _msg(b, MSG_DRAFT)
    _msg(c, MSG_SENT, sent_days_ago=1)
    _msg(d, MSG_SENT, sent_days_ago=9)
    _msg(e, MSG_SENT, sent_days_ago=9, reply=True)
    assert [stage_of(x)[0] for x in (a, b, c, d, e)] == ["reach", "draft", "sent", "follow", "replied"]


def test_board_renders_each_stage_and_skips_leads_without_email(client, app):
    _lead("No Email", email=None)
    _lead("Has Email", email="h@x.com")
    body = client.get("/leads").get_data(as_text=True)
    assert "Has Email" in body and "No Email" not in body
    for label in ("Need email", "To reach out", "Draft ready", "Emailed", "Follow up", "Replied"):
        assert label in body


def test_root_redirects_to_leads(client, app):
    assert client.get("/").headers["Location"].endswith("/leads")


def test_draft_one_queues_a_default_batch(client, app):
    c = _lead()
    resp = client.post(f"/leads/{c.id}/draft")
    assert resp.status_code == 302
    batch = DraftBatch.query.one()
    assert batch.contact_ids == [c.id] and batch.status == "queued" and batch.job_opening_id is None
    assert not batch.skip_tailoring and batch.tone == "direct"
    # A second tap while that batch is running doesn't queue another.
    client.post(f"/leads/{c.id}/draft")
    assert DraftBatch.query.count() == 1


def test_company_without_an_email_contact_sits_in_need_email(app):
    from routes.leads import _board
    db.session.add(Company(name="Lumen", normalized_name="lumen", domain="lumen.dev")); db.session.commit()
    _lead("Jane Doe", "jane@acme.com", company="Acme")
    columns = _board()
    assert [r["company"].name for r in columns["email"]] == ["Lumen"]
    assert [r["contact"].email for r in columns["reach"]] == ["jane@acme.com"]


def test_add_contact_moves_a_company_to_reach_out(client, app):
    co = Company(name="Lumen", normalized_name="lumen"); db.session.add(co); db.session.commit()
    client.post(f"/leads/company/{co.id}/contact", data={"name": "Ana Ruiz", "email": "Ana@Lumen.dev "})
    c = Contact.query.one()
    assert (c.email, c.first_name, c.last_name, c.email_source) == ("ana@lumen.dev", "Ana", "Ruiz", "manual")
    # Same email again doesn't duplicate; junk is rejected.
    client.post(f"/leads/company/{co.id}/contact", data={"email": "ana@lumen.dev"})
    client.post(f"/leads/company/{co.id}/contact", data={"email": "not an email"})
    assert Contact.query.count() == 1


def test_draft_all_queues_one_batch_per_company_and_skips_busy_ones(client, app):
    a1, a2 = _lead("Ann A", "ann@acme.com", company="Acme"), _lead("Bob B", "bob@acme.com", company="Acme")
    z = _lead("Zed Z", "zed@zeta.com", company="Zeta")
    _lead("Busy B", "busy@busy.com", company="Busy")
    busy = Company.query.filter_by(name="Busy").one()
    busy_contact = Contact.query.filter_by(email="busy@busy.com").one()
    db.session.add(DraftBatch(company_id=busy.id, contact_ids_json="[999]", contacts_selected=1, status="running"))
    db.session.commit()

    client.post("/leads/draft-all")
    batches = {b.company.name: b for b in DraftBatch.query.filter_by(status="queued")}
    assert set(batches) == {"Acme", "Zeta"}
    assert sorted(batches["Acme"].contact_ids) == sorted([a1.id, a2.id]) and batches["Zeta"].contact_ids == [z.id]
    assert busy_contact.id not in sum((b.contact_ids for b in batches.values()), [])

    # Queued leads now show as drafting, and a second tap queues nothing new.
    body = client.get("/leads").get_data(as_text=True)
    assert body.count("Drafting…") == 3
    client.post("/leads/draft-all")
    assert DraftBatch.query.filter_by(status="queued").count() == 2


def test_draft_all_button_only_shows_for_two_or_more_waiting_leads(client, app):
    _lead("Ann A", "ann@acme.com")
    assert "Draft all" not in client.get("/leads").get_data(as_text=True)
    _lead("Bob B", "bob@zeta.com", company="Zeta")
    assert "Draft all 2" in client.get("/leads").get_data(as_text=True)


def test_add_by_hand_with_and_without_an_email(client, app):
    from routes.leads import _board
    client.post("/leads/add", data={"company": "Lumen Robotics", "website": "www.lumen.dev"})
    client.post("/leads/add", data={"company": "Acme", "name": "Ann Lee", "email": "Ann@Acme.com"})
    client.post("/leads/add", data={"company": "  "})                       # no name -> nothing
    client.post("/leads/add", data={"company": "Bad", "email": "nope"})     # junk email -> nothing
    assert sorted(c.name for c in Company.query) == ["Acme", "Lumen Robotics"]
    assert Company.query.filter_by(name="Lumen Robotics").one().domain == "lumen.dev"
    columns = _board()
    assert [r["company"].name for r in columns["email"]] == ["Lumen Robotics"]
    assert [r["contact"].email for r in columns["reach"]] == ["ann@acme.com"]


def test_board_cards_open_messages_in_the_drawer(client, app):
    c = _lead()
    m = _msg(c, MSG_DRAFT)
    body = client.get("/leads").get_data(as_text=True)
    assert f'data-open-pane="/inbox/{m.id}/pane"' in body and 'id="drawer"' in body and "js/pane.js" in body


def test_navbar_order_is_leads_find_inbox_settings(client, app):
    body = client.get("/leads").get_data(as_text=True)
    nav = body[body.index('<nav class="tabs">'):body.index("</nav>")]
    labels = [label for label in ("Leads", "Find", "Inbox", "Settings", "Import") if f"<span>{label}</span>" in nav]
    assert labels == ["Leads", "Find", "Inbox", "Settings"]
    assert sorted(labels, key=nav.index) == ["Leads", "Find", "Inbox", "Settings"]
