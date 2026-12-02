"""What LeadPursuit shows on Today, the suite home. Read-only: unlike the
board, it doesn't move due leads to Follow up; it only counts them."""
from datetime import date, datetime, timedelta

from flask import url_for

from apps.leadpursuit.models import ACT_REPLY, Contact, LeadActivity
from apps.leadpursuit.services import discover, follow_ups

UP_NEXT_LIMIT = 5


def summary(today=None, now_utc=None):
    today = today or date.today()
    now_utc = now_utc or datetime.utcnow()
    due = follow_ups.due(today)
    due_rows = due.limit(UP_NEXT_LIMIT).all()
    return {
        "to_review": discover.pending_count(),   # rows waiting in Discover, every day
        "discover_url": url_for("discover.index"),
        "follow_ups_due": due.count(),
        "replies_7d": LeadActivity.query.filter(LeadActivity.kind == ACT_REPLY,
                                                LeadActivity.happened_at >= now_utc - timedelta(days=7)).count(),
        "follow_ups": [
            {"name": c.display_name, "company": c.company.name if c.company else "",
             "url": url_for("leads.lead", contact_id=c.id)}
            for c in due_rows
        ],
        "url": url_for("leads.board"),
    }


def done_today(since_utc):
    """For Today so far (#142): leads you messaged since midnight, one per lead however many messages.
    A move to Contacted counts too (#146): dragging a lead there means you reached out, even with no message logged."""
    from core.db import db
    from apps.leadpursuit.models import ACT_OUTREACH, ACT_STAGE, STAGE_CONTACTED, STAGE_LABELS
    to_contacted = f"% → {STAGE_LABELS[STAGE_CONTACTED]}"   # set_stage's text, "<from> → Contacted", maybe with " (reason)"
    moved = db.and_(LeadActivity.kind == ACT_STAGE,
                    db.or_(LeadActivity.text.like(to_contacted), LeadActivity.text.like(to_contacted + " (%")))
    count = (db.session.query(db.func.count(db.distinct(LeadActivity.contact_id)))
             .filter(db.or_(LeadActivity.kind == ACT_OUTREACH, moved), LeadActivity.happened_at >= since_utc).scalar())
    return {"count": count or 0, "url": url_for("leads.board")}
