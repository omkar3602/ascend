"""The DreamList board (build plan red 2): one card per role you apply to by
hand, from Saved to Applied and on. A card is an application with channel
"manual" on a job posting (both core tables); every move is logged in
application_activities."""
from datetime import datetime, timedelta

from apps.dreamlist.models import (
    ACT_NOTE,
    ACT_STAGE,
    NUDGE_AFTER_DAYS,
    STAGE_LABELS,
    ApplicationActivity,
)
from core import companies
from core.db import db
from core.models import CHANNEL_MANUAL, Application, JobPosting, ResumeVersion

SOURCE = "dreamlist"   # JobPosting.source for openings added here


def cards():
    return (Application.query.filter_by(channel=CHANNEL_MANUAL).join(JobPosting)
            .order_by(db.func.coalesce(Application.status_changed_at, Application.created_at).desc()).all())


# Lanes group the workflow for display. The exact stages still drive card actions and history.
LANES = (
    ("To apply", ("saved", "tailoring"), "Openings to tailor or apply to."),
    ("Applied", ("applied",), "You applied and are waiting to hear back."),
    ("Responses", ("assessment", "interviewing", "offer"), "Assessments, interviews, and offers."),
    ("Closed", ("closed",), "You’re no longer pursuing these openings."),
)
LANE_BY_STAGE = {stage: stages[0] for _, stages, _ in LANES for stage in stages}


def columns():
    by_lane = {stages[0]: [] for _, stages, _ in LANES}
    for card in cards():
        by_lane[LANE_BY_STAGE.get(card.status, "saved")].append(card)
    return [(label, stages, hint, by_lane[stages[0]]) for label, stages, hint in LANES]


def add_opening(company, title, url="", location="", description="", posted_at=None):
    """A role you'll apply to by hand: a posting and its card under Saved.
    Returns (card, created). The same link twice is the same card."""
    company_row = companies.get_or_create(company)
    posting = None
    if url:
        posting = JobPosting.query.filter_by(source=SOURCE, url=url).first()
    if posting is None:
        posting = JobPosting(source=SOURCE, company_id=company_row.id, company_name=company.strip(), title=title,
                             url=url or None, location=location or None, description=description or None,
                             posted_at=posted_at)
        db.session.add(posting)
        db.session.flush()
    card = Application.query.filter_by(posting_id=posting.id, channel=CHANNEL_MANUAL).first()
    if card is not None:
        return card, False
    now = datetime.utcnow()
    card = Application(posting_id=posting.id, channel=CHANNEL_MANUAL, status="saved", status_changed_at=now)
    db.session.add(card)
    card.activities.append(ApplicationActivity(kind=ACT_STAGE, happened_at=now, text="Saved"))
    return card, True


def move(card, stage, reason=""):
    """Move a card to another stage, logging it. Returns True if it moved."""
    if stage == card.status or stage not in STAGE_LABELS:
        return False
    now = datetime.utcnow()
    old = STAGE_LABELS.get(card.status, card.status)
    card.status, card.status_changed_at = stage, now
    if stage == "applied" and card.applied_at is None:
        card.applied_at = now
    # The opening is closed while its card is (filled, rejected, or not for you).
    card.posting.closed_at = now if stage == "closed" else None
    card.activities.append(ApplicationActivity(
        kind=ACT_STAGE, happened_at=now, text=f"{old} → {STAGE_LABELS[stage]}" + (f" ({reason})" if reason else "")))
    return True


def resumes(card):
    """TailorKit runs for this card's posting, newest first."""
    return (ResumeVersion.query.filter_by(posting_id=card.posting_id)
            .order_by(ResumeVersion.created_at.desc()).all())


def latest_resume(card):
    return next((r for r in resumes(card) if r.status == "done"), None)


def mark_applied(card):
    """"I applied": Applied, dated now, with the newest finished tailored resume attached."""
    resume = latest_resume(card)
    if resume is not None:
        card.resume_version_id = resume.id
    return move(card, "applied", reason="tailored resume attached" if resume is not None else "")


def add_note(card, text):
    card.activities.append(ApplicationActivity(kind=ACT_NOTE, text=text))


def nudge_due(card, now=None):
    """An Applied card that hasn't moved in NUDGE_AFTER_DAYS (never, with nudges off in Settings, #52)."""
    from core import settings
    if not settings.get("dreamlist.nudge"):
        return False
    since = card.status_changed_at or card.applied_at or card.created_at
    return card.status == "applied" and since <= (now or datetime.utcnow()) - timedelta(days=NUDGE_AFTER_DAYS)


def delete(card):
    """Remove a card and its history; its posting too, if DreamList made it and nothing else uses it."""
    posting = card.posting
    db.session.delete(card)
    db.session.flush()
    if posting.source == SOURCE and posting.applications.count() == 0 \
            and not ResumeVersion.query.filter_by(posting_id=posting.id).count():
        db.session.delete(posting)
