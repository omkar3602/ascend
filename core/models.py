"""The suite's shared tables (Phase 3).

    companies        one row per company, whichever app met it first
    job_postings     one row per job posting, from any source       (next)
    applications     one row per posting an app is applying to      (next)
    resume_versions  one row per TailorKit run                      (next)

Apps import these; core never imports an app. An app that needs more about a
company (LeadPursuit's people, for example) keeps that in its own table with a
foreign key here.

All datetimes are naive UTC, like the rest of the suite.
"""
from datetime import datetime

from core.db import db


class Company(db.Model):
    """A company, matched on its normalised name (core/companies.py), so
    "Stripe, Inc." from AutoApply and "stripe" typed into LeadPursuit are the
    same row. Came from LeadPursuit's companies table, ids unchanged."""

    __tablename__ = "companies"

    id = db.Column(db.Integer, primary_key=True)
    # The spelling shown: the most recent one typed into LeadPursuit, or the
    # first one any app saw.
    name = db.Column(db.Text, nullable=False)
    # The match key: lowercase, punctuation stripped, legal suffixes dropped.
    normalized_name = db.Column(db.Text, nullable=False, unique=True, index=True)
    domain = db.Column(db.String(255), index=True)
    careers_url = db.Column(db.Text)
    # Whether LeadPursuit's board shows it. AutoApply alone meets hundreds of
    # companies a week; only the ones you added to LeadPursuit are leads.
    on_leads_board = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
