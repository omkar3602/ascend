"""DreamList's own table: the history of each card. The cards themselves are
the suite's applications with channel "manual" (core.models.Application), on
the suite's job postings, so AutoApply's and your applications sit in one
table and can be compared side by side."""
from datetime import datetime

from core.db import db
from core.models import CHANNEL_MANUAL, Application  # noqa: F401 - re-exported for DreamList's code

# DreamList's four stages, in board order.
STAGES = (
    ("to_apply", "To apply", "Openings to tailor or apply to."),
    ("applied", "Applied", "You applied and are waiting to hear back."),
    ("responses", "Responses", "You heard back from the company."),
    ("closed", "Closed", "You’re no longer pursuing these openings."),
)
STAGE_LABELS = {key: label for key, label, _ in STAGES}
LEGACY_STAGES = {
    "saved": "to_apply",
    "tailoring": "to_apply",
    "assessment": "responses",
    "interviewing": "responses",
    "offer": "responses",
}


def canonical_stage(stage):
    return LEGACY_STAGES.get(stage, stage)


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
