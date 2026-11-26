"""The upgrades, run against a database in the old Gmail-era layout
(contacts without stage columns, thread_messages, email_messages with
gmail_* columns, draft_batches, resume_profile)."""
from datetime import datetime, timedelta

from sqlalchemy import inspect, text

from apps.leadpursuit import db_upgrade
from apps.leadpursuit.db import BIND, db
from core.db import bind_connection
from apps.leadpursuit.models import Contact, LeadActivity


def _old_layout():
    conn = bind_connection(BIND)
    conn.execute(text("DROP INDEX IF EXISTS ix_contacts_stage"))
    for col in db_upgrade.CONTACT_COLUMNS:
        conn.execute(text(f"ALTER TABLE contacts DROP COLUMN {col}"))
    conn.execute(text(
        "CREATE TABLE email_messages (id INTEGER PRIMARY KEY, contact_id INTEGER NOT NULL, search_run_id INTEGER NOT NULL, "
        "job_opening_id INTEGER, draft_batch_id INTEGER, subject VARCHAR(500) NOT NULL, body_text TEXT NOT NULL, "
        "resume_variant VARCHAR(20), resume_file_path TEXT, status VARCHAR(20) NOT NULL, sent_at DATETIME, "
        "created_at DATETIME, updated_at DATETIME, gmail_message_id VARCHAR(64), gmail_thread_id VARCHAR(64), gmail_draft_id VARCHAR(64))"
    ))
    conn.execute(text("CREATE INDEX ix_email_messages_gmail_thread_id ON email_messages (gmail_thread_id)"))
    conn.execute(text("CREATE TABLE draft_batches (id INTEGER PRIMARY KEY, company_id INTEGER, status VARCHAR(24))"))
    conn.execute(text("CREATE TABLE resume_profile (id INTEGER PRIMARY KEY, full_name VARCHAR(255))"))
    conn.execute(text("INSERT INTO draft_batches (id, company_id, status) VALUES (1, 1, 'completed')"))
    conn.execute(text("INSERT INTO resume_profile (id, full_name) VALUES (1, 'Somebody')"))
    conn.execute(text(
        "CREATE TABLE thread_messages (id INTEGER PRIMARY KEY, email_message_id INTEGER NOT NULL, gmail_message_id VARCHAR(64) NOT NULL, "
        "gmail_thread_id VARCHAR(64) NOT NULL, direction VARCHAR(10) NOT NULL, delivery_notice VARCHAR(10), from_address VARCHAR(320), "
        "to_address VARCHAR(320), subject VARCHAR(500), snippet TEXT, body_text TEXT, body_html TEXT, internal_date DATETIME, synced_at DATETIME)"
    ))
    conn.execute(text("INSERT INTO companies (id, name, normalized_name, created_at, updated_at) VALUES (1, 'Acme', 'acme', :n, :n)"), {"n": datetime.utcnow()})
    conn.execute(text("INSERT INTO search_runs (id, company_id, kind, query_text, status, started_at, contacts_found, emails_found, openings_found, drafts_created) "
                      "VALUES (1, 1, 'import', 't', 'completed', :n, 0, 0, 0, 0)"), {"n": datetime.utcnow()})
    people = [(1, "Rae Reply", "rae@acme.com", "provided"), (2, "Sid Sent", "sid@acme.com", "provided"),
              (3, "Old Owen", "owen@acme.com", "provided"), (4, "Bo Bounce", "bo@acme.com", "provided"),
              (5, "New Nia", "nia@acme.com", "provided"), (6, "Dee Gone", "dee@acme.com", "dismissed")]
    for cid, name, email, status in people:
        conn.execute(text("INSERT INTO contacts (id, company_id, first_surfaced_run_id, dedupe_key, full_name, email, email_status, created_at) "
                          "VALUES (:id, 1, 1, :k, :n, :e, :s, :now)"), {"id": cid, "k": f"email:{email}", "n": name, "e": email, "s": status, "now": datetime.utcnow()})
    now = datetime.utcnow()
    sent = {1: now - timedelta(days=3), 2: now - timedelta(days=1), 3: now - timedelta(days=20), 4: now - timedelta(days=2), 6: now - timedelta(days=9)}
    for cid, when in sent.items():
        conn.execute(text("INSERT INTO email_messages (id, contact_id, search_run_id, subject, body_text, resume_variant, status, sent_at, created_at, updated_at, gmail_thread_id) "
                          "VALUES (:id, :id, 1, :s, :b, 'library', 'sent', :w, :w, :w, 't')"), {"id": cid, "s": f"Hello {cid}", "b": f"Hi there,\nbody {cid}", "w": when})
    # An unsent draft - dropped, not kept.
    conn.execute(text("INSERT INTO email_messages (id, contact_id, search_run_id, subject, body_text, status, created_at, updated_at) "
                      "VALUES (99, 5, 1, 'Never sent', 'x', 'draft', :w, :w)"), {"w": now})
    conn.execute(text("INSERT INTO thread_messages (email_message_id, gmail_message_id, gmail_thread_id, direction, from_address, snippet, internal_date) "
                      "VALUES (1, 'g1', 't', 'inbound', 'Rae Reply <rae@acme.com>', 'Thanks I&#39;ll get back to you soon. On Mon, Nov 2, 2026 at 4:27 PM Me wrote: ...', :w)"),
                 {"w": now - timedelta(days=2)})
    conn.execute(text("INSERT INTO thread_messages (email_message_id, gmail_message_id, gmail_thread_id, direction, delivery_notice, internal_date) "
                      "VALUES (4, 'g2', 't', 'inbound', 'bounce', :w)"), {"w": now - timedelta(days=2)})
    db.session.commit()


def test_upgrade_works_out_stages_and_history_from_the_old_gmail_data(app):
    _old_layout()
    db_upgrade.upgrade()
    db.session.expire_all()
    stage = {c.full_name: c.stage for c in Contact.query}
    assert stage == {"Rae Reply": "replied", "Sid Sent": "contacted", "Old Owen": "follow", "Bo Bounce": "reach",
                     "New Nia": "reach", "Dee Gone": "closed"}
    rae = Contact.query.filter_by(full_name="Rae Reply").one()
    assert rae.via == "email" and rae.last_contact_at is not None
    reply = next(a for a in rae.activities if a.kind == "reply")
    assert reply.text == "Rae Reply: Thanks I'll get back to you soon."
    # The sent email's full text is kept in its history entry.
    assert any(a.kind == "outreach" and a.text == "Sent email: Hello 1\n\nHi there,\nbody 1" for a in rae.activities)
    assert not any("Never sent" in a.text for a in LeadActivity.query)
    sid = Contact.query.filter_by(full_name="Sid Sent").one()
    assert sid.follow_up_on is not None
    bo = Contact.query.filter_by(full_name="Bo Bounce").one()
    assert any("bounced" in a.text for a in bo.activities)
    assert Contact.query.filter_by(full_name="Dee Gone").one().email_status == "provided"

    insp = inspect(bind_connection(BIND))
    assert not {"thread_messages", "email_messages", "draft_batches", "resume_profile"} & set(insp.get_table_names())

    # Running it again changes nothing.
    count = LeadActivity.query.count()
    db_upgrade.upgrade()
    assert LeadActivity.query.count() == count


def test_upgrade_is_a_no_op_on_a_fresh_database(app):
    db_upgrade.upgrade()
    assert Contact.query.count() == 0 and LeadActivity.query.count() == 0
