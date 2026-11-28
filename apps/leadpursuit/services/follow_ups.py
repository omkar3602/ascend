"""Leads under Contacted whose follow-up date has come move to Follow up on
their own. Called whenever the board (or its live poll) is looked at, so it
happens while a tab is open and is caught up the next time one opens."""
from datetime import date

from sqlalchemy import and_, or_

from apps.leadpursuit.db import db
from apps.leadpursuit.models import STAGE_CONTACTED, STAGE_FOLLOW, Contact




def due(today=None):
    """Leads to follow up today, oldest date first: those in Follow up, plus
    Contacted leads whose follow-up date has come (the board moves those to
    Follow up the next time it's opened). Only reads."""
    today = today or date.today()
    return Contact.query.filter(or_(
        Contact.stage == STAGE_FOLLOW,
        and_(Contact.stage == STAGE_CONTACTED, Contact.follow_up_on.isnot(None), Contact.follow_up_on <= today),
    )).order_by(Contact.follow_up_on.is_(None), Contact.follow_up_on, Contact.id)


def advance_due(today=None):
    """Move every due Contacted lead to Follow up (unless that's off in
    Settings, #52). Returns how many moved."""
    from core import settings
    if not settings.get("leadpursuit.auto_followup"):
        return 0
    today = today or date.today()
    due = Contact.query.filter(Contact.stage == STAGE_CONTACTED, Contact.follow_up_on.isnot(None),
                               Contact.follow_up_on <= today).all()
    for contact in due:
        contact.set_stage(STAGE_FOLLOW, reason="follow-up date reached")
    if due:
        db.session.commit()
    return len(due)
