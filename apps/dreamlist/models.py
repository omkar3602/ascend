"""DreamList's own table: the history of each card. The cards themselves are
the suite's applications with channel "manual" (core.models.Application), on
the suite's job postings, so AutoApply's and your applications sit in one
table and can be compared side by side."""
from datetime import datetime

from core.db import db
from core.models import CHANNEL_MANUAL, Application  # noqa: F401 - re-exported for DreamList's code

# The board's stages, in order (build plan red 2).
STAGES = [   # (key, label, hint): the board's columns and the only stages (#98; seven before)
    ("saved", "To apply", "Roles you've saved and haven't applied to yet."),
    ("applied", "Applied", "You've applied - waiting to hear back."),
    ("interviewing", "Interviewing", "Assessments, calls and interviews in progress."),
    ("offer", "Offer", "They said yes."),
    ("closed", "Closed", "Done - a no, or not for you."),
]
STAGE_LABELS = {key: label for key, label, _ in STAGES}
# The two stages migration 0007 folds away. Read as the stage they became, so the
# board is right on a database that hasn't been migrated yet.
LEGACY_STAGES = {"tailoring": "saved", "assessment": "interviewing"}
NUDGE_AFTER_DAYS = 14          # an Applied card that hasn't moved in this long gets a nudge tag

# ApplicationActivity.kind
ACT_STAGE = "stage"
ACT_NOTE = "note"


class ApplicationActivity(db.Model):
    """One dated line in a card's history: a stage move or a note (shaped like LeadPursuit's lead_activities)."""

    __tablename__ = "application_activities"

    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(db.Integer, db.ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False, default=ACT_NOTE)
    happened_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    text = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    application = db.relationship(Application, backref=db.backref(
        "activities", cascade="all, delete-orphan", passive_deletes=True,
        order_by="desc(ApplicationActivity.happened_at), desc(ApplicationActivity.id)"))


# DiscoveredOpening.status
OPENING_PENDING = "pending"
OPENING_KEPT = "kept"
OPENING_DISMISSED = "dismissed"


class DiscoveredOpening(db.Model):
    """One opening in Discover (#112): Keep puts it in Applications, Dismiss doesn't.
    Dismissed rows are hidden from the next day on, and kept so the opening isn't listed again."""

    __tablename__ = "discovered_openings"
    __table_args__ = (db.UniqueConstraint("dedupe_key", name="uq_discovered_opening_dedupe_key"),)

    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False, index=True)
    company = db.Column(db.Text, nullable=False)
    role = db.Column(db.Text, nullable=False)
    location = db.Column(db.Text)
    link = db.Column(db.Text)
    posted_at = db.Column(db.DateTime)
    dedupe_key = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(10), nullable=False, default=OPENING_PENDING, index=True)
    decided_at = db.Column(db.DateTime)
    # Set by Keep; empty again if the card is removed from Applications.
    application_id = db.Column(db.Integer, db.ForeignKey("applications.id", ondelete="SET NULL"), index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    application = db.relationship(Application)
