"""Bring an existing database up to the current layout. Runs at startup,
after create_all() (which only creates missing *tables*), and is safe to run
any number of times.

The lead-tracking pivot (2026-11-20):
  - contacts gain stage / via / reached_out_by / follow_up_on /
    last_contact_at / stage_changed_at
  - each existing lead's stage is worked out once from its old email history
    (sent, replied, bounced), and that history becomes lead_activities rows
  - the Gmail-only thread_messages table and email_messages.gmail_* columns
    are dropped

Removing AI drafting (2026-11-20, later): the full text of every sent email
is folded into its "Sent email" history entry, then email_messages,
draft_batches and resume_profile are dropped - the app only tracks leads.

Backups of the database before each step are in ../_backups/.
"""
import html
import logging
import re
from datetime import date, datetime, timedelta

from sqlalchemy import inspect, text

from apps.leadpursuit import config
from apps.leadpursuit.db import BIND, db
from core.db import bind_connection

log = logging.getLogger(__name__)

CONTACT_COLUMNS = {
    "stage": "VARCHAR(20) NOT NULL DEFAULT 'reach'",
    "via": "VARCHAR(10)",
    "reached_out_by": "VARCHAR(10) NOT NULL DEFAULT 'you'",
    "follow_up_on": "DATE",
    "last_contact_at": "DATETIME",
    "stage_changed_at": "DATETIME",
}
GMAIL_COLUMNS = ("gmail_message_id", "gmail_thread_id", "gmail_draft_id")
# Where a quoted earlier message starts in a reply ("On Mon, Nov 2, 2026 at ... wrote:").
_QUOTE = re.compile(r"\s*On (Mon|Tue|Wed|Thu|Fri|Sat|Sun),? .*", re.S)


def _dt(value):
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def _reply_text(body, snippet):
    raw = html.unescape(body or snippet or "").strip()
    return _QUOTE.sub("", raw).strip() or raw[:300]


def upgrade():
    conn = bind_connection(BIND)
    insp = inspect(conn)
    tables = set(insp.get_table_names())
    if "contacts" not in tables:
        return
    have = {c["name"] for c in insp.get_columns("contacts")}
    added = [name for name in CONTACT_COLUMNS if name not in have]
    for name in added:
        conn.execute(text(f"ALTER TABLE contacts ADD COLUMN {name} {CONTACT_COLUMNS[name]}"))
    if "stage" in added:
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_contacts_stage ON contacts (stage)"))
        _backfill(conn, has_threads="thread_messages" in tables)
    if "thread_messages" in tables:
        conn.execute(text("DROP TABLE thread_messages"))
    email_cols = {c["name"] for c in insp.get_columns("email_messages")} if "email_messages" in tables else set()
    for name in GMAIL_COLUMNS:
        if name in email_cols:
            conn.execute(text(f"DROP INDEX IF EXISTS ix_email_messages_{name}"))
            conn.execute(text(f"ALTER TABLE email_messages DROP COLUMN {name}"))
    if "email_messages" in tables:
        _fold_sent_emails_into_history(conn)
    for table in ("email_messages", "draft_batches", "resume_profile"):  # children first
        if table in tables:
            conn.execute(text(f"DROP TABLE {table}"))
            log.info("db upgrade: dropped %s", table)
    db.session.commit()
    if added:
        log.info("db upgrade: added contact columns %s", ", ".join(added))


def _fold_sent_emails_into_history(conn):
    """Keep what you actually sent: each sent email's text goes into its
    lead's "Sent email: <subject>" history entry (one is added if missing).
    Unsent drafts are dropped."""
    sent = conn.execute(text(
        "SELECT contact_id, subject, body_text, sent_at FROM email_messages WHERE status = 'sent' AND sent_at IS NOT NULL"
    )).mappings().all()
    for m in sent:
        body = (m["body_text"] or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        full = f"Sent email: {m['subject']}\n\n{body}".strip()
        row = conn.execute(text(
            "SELECT id FROM lead_activities WHERE contact_id = :c AND kind = 'outreach' "
            "AND (text = :t1 OR text = :t2) ORDER BY id LIMIT 1"
        ), {"c": m["contact_id"], "t1": f"Sent email: {m['subject']}", "t2": f"Sent on LinkedIn: {m['subject']}"}).first()
        if row:
            conn.execute(text("UPDATE lead_activities SET text = :t WHERE id = :id"), {"t": full, "id": row[0]})
        else:
            conn.execute(text(
                "INSERT INTO lead_activities (contact_id, kind, channel, happened_at, text, created_at) "
                "VALUES (:c, 'outreach', 'email', :w, :t, :now)"
            ), {"c": m["contact_id"], "w": _dt(m["sent_at"]), "t": full, "now": datetime.utcnow()})


def _backfill(conn, has_threads):
    """Each lead's starting stage and history, from the emails the app sent
    and the replies Gmail pulled in."""
    contacts = conn.execute(text("SELECT id, email, linkedin_url, email_status FROM contacts")).mappings().all()
    for c in contacts:
        events = []  # (when, kind, channel, text)
        sent = conn.execute(text(
            "SELECT id, subject, sent_at FROM email_messages WHERE contact_id = :id AND status = 'sent' AND sent_at IS NOT NULL"
        ), {"id": c["id"]}).mappings().all()
        replied = bounced_last = False
        for m in sent:
            events.append((_dt(m["sent_at"]), "outreach", "email", f"Sent email: {m['subject']}"))
        if has_threads and sent:
            rows = conn.execute(text(
                "SELECT email_message_id, direction, delivery_notice, from_address, body_text, snippet, internal_date "
                "FROM thread_messages WHERE email_message_id IN (%s) AND direction = 'inbound'" % ",".join(str(m["id"]) for m in sent)
            )).mappings().all()
            for t in rows:
                when = _dt(t["internal_date"]) or datetime.utcnow()
                if t["delivery_notice"] == "bounce":
                    events.append((when, "note", "email", f"Email to {c['email']} bounced"))
                elif not t["delivery_notice"]:
                    replied = True
                    who = (t["from_address"] or "").split("<")[0].strip()
                    events.append((when, "reply", "email", (f"{who}: " if who else "") + _reply_text(t["body_text"], t["snippet"])))
            latest = max(sent, key=lambda m: _dt(m["sent_at"]))
            bounced_last = any(t["email_message_id"] == latest["id"] and t["delivery_notice"] == "bounce" for t in rows)

        last_sent = max((e[0] for e in events if e[1] == "outreach"), default=None)
        last_contact = max((e[0] for e in events if e[1] in ("outreach", "reply")), default=None)
        follow_up_on = None
        if c["email_status"] in ("replaced", "dismissed"):
            stage = "closed"
        elif replied:
            stage = "replied"
        elif bounced_last:
            stage = "reach"
        elif last_sent:
            from apps.leadpursuit.models import local_date

            follow_up_on = local_date(last_sent) + timedelta(days=config.FOLLOW_UP_AFTER_DAYS)
            stage = "follow" if follow_up_on <= date.today() else "contacted"
        else:
            stage = "reach"
        via = "both" if c["email"] and c["linkedin_url"] else ("email" if c["email"] else ("linkedin" if c["linkedin_url"] else None))
        conn.execute(text(
            "UPDATE contacts SET stage = :stage, via = :via, follow_up_on = :fu, last_contact_at = :lc, "
            "stage_changed_at = :sc, email_status = CASE WHEN email IS NOT NULL THEN 'provided' ELSE email_status END WHERE id = :id"
        ), {"stage": stage, "via": via, "fu": follow_up_on, "lc": last_contact, "sc": last_contact, "id": c["id"]})
        events.append((datetime.utcnow(), "note", None, "Moved over from the Gmail version of this app"))
        for when, kind, channel, body in events:
            conn.execute(text(
                "INSERT INTO lead_activities (contact_id, kind, channel, happened_at, text, created_at) "
                "VALUES (:cid, :kind, :channel, :when, :text, :now)"
            ), {"cid": c["id"], "kind": kind, "channel": channel, "when": when, "text": body, "now": datetime.utcnow()})
