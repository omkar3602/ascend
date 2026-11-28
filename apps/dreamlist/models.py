"""DreamList's own table: the history of each card. The cards themselves are
the suite's applications with channel "manual" (core.models.Application), on
the suite's job postings, so AutoApply's and your applications sit in one
table and can be compared side by side."""
from datetime import datetime

from core.db import db
from core.models import CHANNEL_MANUAL, Application  # noqa: F401 - re-exported for DreamList's code

# The board's stages, in order (build plan red 2).
STAGES = [
    ("saved", "Saved"),
    ("tailoring", "Tailoring"),
    ("applied", "Applied"),
    ("assessment", "Assessment"),
    ("interviewing", "Interviewing"),
    ("offer", "Offer"),
    ("closed", "Closed"),
]
STAGE_LABELS = dict(STAGES)
# The board's lanes (#98): (key, label, hint, the stages it holds). A card dropped
# on a lane takes the lane's first stage; its dropdown sets the exact one.
LANES = [
    ("to-apply", "To apply", "Roles you've saved and are getting a resume ready for.", ("saved", "tailoring")),
    ("applied", "Applied", "Sent - waiting to hear back.", ("applied",)),
    ("interviewing", "Interviewing", "Assessments, calls and interviews in progress.", ("assessment", "interviewing")),
    ("offer", "Offer", "They said yes.", ("offer",)),
    ("closed", "Closed", "Done - a no, or not for you.", ("closed",)),
]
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
