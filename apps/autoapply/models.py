from datetime import datetime

from sqlalchemy import and_
from sqlalchemy.orm import column_property

from apps.autoapply.db import db
from apps.autoapply.job_boards import job_board_name
from core import companies
from core.models import CHANNEL_AUTO, Application, JobPosting

ACTIVE_STATUSES = ("new", "queued", "applying", "apply_failed")
DECIDED_STATUSES = ("passed", "applied")

STATUS_LABELS = {
    "new": "New",
    "queued": "Queued",
    "applying": "Applying…",
    "apply_failed": "Apply Failed",
    "needs_review": "Needs you",
    "passed": "Passed",
    "applied": "Applied",
}


# Phase 3: a Job is a shared posting (core.JobPosting, job_postings) plus
# AutoApply's application row for it (core.Application with channel "auto").
# The class maps both tables as one, so AutoApply's code reads and writes
# job.title and job.status as before; creating a Job adds both rows, and a
# query on Job only ever sees postings AutoApply pulled, never LeadPursuit's
# or DreamList's. Ids are the posting ids, the same numbers as before.
_postings = JobPosting.__table__
_applications = Application.__table__


class Job(db.Model):
    __table__ = _postings.join(_applications, and_(_applications.c.posting_id == _postings.c.id,
                                                   _applications.c.channel == CHANNEL_AUTO))
    __mapper_args__ = {"primary_key": [_postings.c.id]}

    id = column_property(_postings.c.id, _applications.c.posting_id)
    application_id = column_property(_applications.c.id)
    created_at = column_property(_postings.c.created_at)
    application_created_at = column_property(_applications.c.created_at)
    company = column_property(_postings.c.company_name)   # the name as the source spelled it
    job_url = column_property(_postings.c.url)
    # Set when a job is queued, "auto" (automation/auto_apply_run.py)
    # or "manual" (routes/jobs.py's apply_job - a swipe-right/Apply click).
    # None for a job that's never been queued at all. Exists so the
    # auto-apply history page (routes/history.py) can show only what the
    # scheduler actually submitted, not every manual apply too.
    applied_via = column_property(_applications.c.queued_by)

    # Everything else maps by column name: source, external_id, title,
    # location, work_mode, posted_label, tags, description, raw_json,
    # posted_at, years_min, sponsorship and company_id from the posting;
    # channel, status, status_message, status_changed_at, match_score,
    # tsenta_job_id and tsenta_application_id from the application.

    def tag_list(self):
        return [t.strip() for t in (self.tags or "").split(",") if t.strip()]

    @property
    def job_board(self):
        return job_board_name(self.job_url)

    @property
    def status_label(self):
        return STATUS_LABELS.get(self.status) or self.status.replace("_", " ").title()

    def to_dict(self):
        return {
            "id": self.id,
            "source": self.source,
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "work_mode": self.work_mode,
            "posted_label": self.posted_label,
            "tags": self.tag_list(),
            "job_url": self.job_url,
            "job_board": self.job_board,
            "status": self.status,
            "status_message": self.status_message,
        }


@db.event.listens_for(Job, "init")
def _auto_channel(target, args, kwargs):
    kwargs.setdefault("channel", CHANNEL_AUTO)
    kwargs.setdefault("status", "new")


@db.event.listens_for(Job, "before_insert")
def _link_company(mapper, connection, target):
    """Point each new job at its company (added if it's new), by normalised name."""
    if target.company_id is None and target.company:
        target.company_id = companies.ensure_id(connection, target.company)


@db.event.listens_for(Job, "before_update")
def _relink_company(mapper, connection, target):
    if db.inspect(target).attrs.company.history.has_changes():
        target.company_id = companies.ensure_id(connection, target.company) if target.company else None


# Push subscriptions moved to core/push.py (same table).


class AutoApplyRun(db.Model):
    """One pass of the scheduler (or a manual pass): what it found and did."""

    __tablename__ = "auto_apply_runs"

    id = db.Column(db.Integer, primary_key=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    finished_at = db.Column(db.DateTime)
    trigger = db.Column(db.String(20), default="schedule")   # schedule | manual
    dry_run = db.Column(db.Boolean, default=True, nullable=False)
    # running | done | needs_login | no_balance | error
    status = db.Column(db.String(20), default="running", nullable=False)
    found = db.Column(db.Integer, default=0)
    passed = db.Column(db.Integer, default=0)
    applied = db.Column(db.Integer, default=0)       # live: accepted by Tsenta; dry run: always 0
    would_apply = db.Column(db.Integer, default=0)   # dry run only
    failed = db.Column(db.Integer, default=0)
    needs_you = db.Column(db.Integer, default=0)
    skipped_json = db.Column(db.Text, default="{}")  # {category: count}
    median_age_min = db.Column(db.Integer)           # median minutes since posting, of the jobs chosen to apply to
    balance_before = db.Column(db.Integer)
    balance_after = db.Column(db.Integer)
    message = db.Column(db.Text)

    decisions = db.relationship("AutoApplyDecision", backref="run", lazy="dynamic", cascade="all, delete-orphan")

    @property
    def capped(self):
        """Jobs that passed every rule but were left out only because the run, daily or balance cap was full."""
        return self.decisions.filter_by(action="capped").count()

    @property
    def skipped(self):
        import json
        try:
            return json.loads(self.skipped_json or "{}")
        except ValueError:
            return {}


class AutoApplyDecision(db.Model):
    """One candidate in one run: Pass or Skip, why, and what happened to it."""

    __tablename__ = "auto_apply_decisions"

    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("auto_apply_runs.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    source = db.Column(db.String(30))
    # Free text from the sources: unbounded, as SQLite always allowed (Postgres enforces lengths).
    title = db.Column(db.Text)
    company = db.Column(db.Text)
    location = db.Column(db.Text)
    url = db.Column(db.Text)
    match_score = db.Column(db.Integer)
    posted_at = db.Column(db.DateTime)               # naive UTC, when the source gave an exact time
    age_minutes = db.Column(db.Integer)              # time since posting when this pass looked at it
    job_id = db.Column(db.Integer)                   # our Job row, when there is one
    tsenta_job_id = db.Column(db.String(64))
    verdict = db.Column(db.String(8), nullable=False)        # pass | skip
    category = db.Column(db.String(30))
    reason = db.Column(db.Text)
    # would_apply | capped | applied | pending | needs_you | failed | rejected | already_applied | none
    action = db.Column(db.String(20), default="none", nullable=False)
    message = db.Column(db.Text)
    resume_variant = db.Column(db.String(10))        # data | backend | ml; None = the default resume (#177)


class SeenOpening(db.Model):
    """Every opening a run has looked at, by normalized URL (#154). Its first sighting stands in
    for a posting time when the source gives none that can be verified (JobRight's "Reposted ..."),
    but only if that first sighting came right after the previous run that saw the same source
    (`fresh`); after a gap (overnight, a weekend, a failed source) its age is unknown."""

    __tablename__ = "seen_openings"
    __table_args__ = (db.Index("ix_seen_openings_source_last_seen", "source", "last_seen_at"),)

    id = db.Column(db.Integer, primary_key=True)
    url_key = db.Column(db.Text, nullable=False, unique=True)   # filters.normalize_url
    source = db.Column(db.String(30), nullable=False)
    company = db.Column(db.Text)
    title = db.Column(db.Text)
    first_seen_at = db.Column(db.DateTime, nullable=False)      # naive UTC
    last_seen_at = db.Column(db.DateTime, nullable=False)       # naive UTC
    fresh = db.Column(db.Boolean, nullable=False, default=False)
