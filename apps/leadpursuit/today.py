"""What LeadPursuit shows on Today, the suite home. Read-only: unlike the
board, it doesn't move due leads to Follow up; it only counts them."""
from datetime import date, datetime, timedelta

from flask import url_for
from sqlalchemy import and_, or_

from apps.leadpursuit.models import ACT_REPLY, STAGE_CONTACTED, STAGE_FOLLOW, Contact, LeadActivity
from apps.leadpursuit.services import discover

UP_NEXT_LIMIT = 5


def _due_filter(today):
    """Leads in Follow up, plus Contacted leads whose follow-up date has come
    (the board moves those to Follow up the next time it's opened)."""
    return or_(
        Contact.stage == STAGE_FOLLOW,
        and_(Contact.stage == STAGE_CONTACTED, Contact.follow_up_on.isnot(None), Contact.follow_up_on <= today),
    )


def summary(today=None, now_utc=None):
    today = today or date.today()
    now_utc = now_utc or datetime.utcnow()
    due = Contact.query.filter(_due_filter(today))
    due_rows = due.order_by(Contact.follow_up_on.is_(None), Contact.follow_up_on, Contact.id).limit(UP_NEXT_LIMIT).all()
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
