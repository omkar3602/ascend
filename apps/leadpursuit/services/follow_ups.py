"""Leads under Contacted whose follow-up date has come move to Follow up on
their own. Called whenever the board (or its live poll) is looked at, so it
happens while a tab is open and is caught up the next time one opens."""
from datetime import date

from apps.leadpursuit.db import db
from apps.leadpursuit.models import STAGE_CONTACTED, STAGE_FOLLOW, Contact


def advance_due(today=None):
    """Move every due Contacted lead to Follow up. Returns how many moved."""
    today = today or date.today()
    due = Contact.query.filter(Contact.stage == STAGE_CONTACTED, Contact.follow_up_on.isnot(None),
                               Contact.follow_up_on <= today).all()
    for contact in due:
        contact.set_stage(STAGE_FOLLOW, reason="follow-up date reached")
    if due:
        db.session.commit()
    return len(due)
