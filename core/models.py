"""The suite's shared tables (Phase 3).

    companies        one row per company, whichever app met it first
    job_postings     one row per job posting, from any source
    applications     one row per posting a lane is applying to (channel auto or manual)
    resume_versions  one row per TailorKit run (the PDF and .docx stay files)

Apps import these; core never imports an app. An app that needs more about a
company (LeadPursuit's people, for example) keeps that in its own table with a
foreign key here.

All datetimes are naive UTC, like the rest of the suite.
"""
from datetime import datetime

from core import ats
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
    # On your DreamList target list (red 1): you apply here yourself, so
    # AutoApply never does (its target-company rule reads this flag).
    is_target = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false(), index=True)
    target_notes = db.Column(db.Text)
    target_since = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class JobPosting(db.Model):
    """One job posting, wherever it came from: AutoApply's sources (Simplify,
    JobRight, the Tsenta feed, ...), LeadPursuit's spreadsheet imports and
    hand-added roles, and DreamList's openings. Merges AutoApply's Job
    posting fields with LeadPursuit's JobOpening; AutoApply's job ids are kept.

    A posting is only a posting. Whether anything is applying to it is in
    applications, so a LeadPursuit role can never be picked up by the hourly
    auto-apply pass.
    """

    __tablename__ = "job_postings"
    __table_args__ = (db.UniqueConstraint("source", "external_id", name="uq_posting_source_external_id"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), index=True)
    # Where the suite found it: AutoApply's tab names (simplify, jobright,
    # tsenta, ...), "import" or "manual" for LeadPursuit's roles.
    source = db.Column(db.String(50), nullable=False, index=True)
    external_id = db.Column(db.Text)                 # the source's own id; None for LeadPursuit's roles
    title = db.Column(db.Text, nullable=False)
    company_name = db.Column(db.Text)                # as the source spelled it
    location = db.Column(db.Text)
    work_mode = db.Column(db.Text)
    posted_label = db.Column(db.Text)
    tags = db.Column(db.Text)
    url = db.Column(db.Text)
    description = db.Column(db.Text)
    raw_json = db.Column(db.Text)
    posted_at = db.Column(db.DateTime)               # exact post time when the source gives one
    years_min = db.Column(db.Integer)
    sponsorship = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)   # when the suite first saw it
    closed_at = db.Column(db.DateTime)               # DreamList: when you closed its card (filled, or not for you)

    @property
    def first_seen_at(self):
        return self.created_at

    company = db.relationship(Company, backref=db.backref("postings", lazy="dynamic"))

    @property
    def company_label(self):
        """The company's current name, or the source's spelling when no company is linked (#139)."""
        return (self.company.name if self.company else None) or self.company_name

    @property
    def board(self):
        """The ATS or job board hosting the link, or "Unknown"."""
        return ats.board_name(self.url)

    @property
    def board_label(self):
        """For lists: the ATS, "Company site" for a link the suite doesn't recognise, None without a link."""
        if not self.url:
            return None
        return "Company site" if self.board == ats.UNKNOWN else self.board

    @property
    def is_manual(self):
        return self.source == "manual"

    @property
    def is_import(self):
        return self.source == "import"


# Application.channel
CHANNEL_AUTO = "auto"       # AutoApply: Tsenta submits it
CHANNEL_MANUAL = "manual"   # DreamList: you submit it on the company's site

# Auto statuses that mean something was (or is being) sent, as opposed to a
# posting AutoApply is still triaging ("new") or passed on ("passed").
SENT_STATUSES = ("queued", "applying", "applied", "apply_failed", "needs_review")
STATUS_LABELS = {"queued": "Queued", "applying": "Applying", "applied": "Applied", "apply_failed": "Apply failed",
                 "needs_review": "Needs you", "new": "New", "passed": "Passed", "saved": "To apply"}


class Application(db.Model):
    """A posting one lane is applying to. channel "auto" rows carry
    AutoApply's state for each posting it pulled (status new, queued,
    applying, applied, ...; Tsenta's ids); "manual" rows are DreamList's
    board. One row per posting and channel."""

    __tablename__ = "applications"
    __table_args__ = (db.UniqueConstraint("posting_id", "channel", name="uq_application_posting_channel"),)

    id = db.Column(db.Integer, primary_key=True)
    posting_id = db.Column(db.Integer, db.ForeignKey("job_postings.id"), nullable=False, index=True)
    channel = db.Column(db.String(10), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, default="new", index=True)
    status_message = db.Column(db.Text)
    status_changed_at = db.Column(db.DateTime)
    # Auto channel: who queued it, "auto" (the hourly scheduler) or "manual"
    # (your Apply click or swipe right). AutoApply calls it applied_via.
    queued_by = db.Column(db.String(20), index=True)
    match_score = db.Column(db.Integer)              # Tsenta's matchScore, feed jobs only
    tsenta_job_id = db.Column(db.String(64), index=True)
    tsenta_application_id = db.Column(db.String(64), index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # Manual channel (DreamList, red 2): when you submitted it, the tailored
    # resume you sent, and who referred you (a LeadPursuit lead; LeadPursuit's
    # id and the name as it was, since an app's table is never a core foreign key).
    applied_at = db.Column(db.DateTime)
    resume_version_id = db.Column(db.Integer, db.ForeignKey("resume_versions.id", ondelete="SET NULL",
                                                                name="fk_applications_resume_version"))
    referral_contact_id = db.Column(db.Integer)
    referral_name = db.Column(db.Text)
    notes = db.Column(db.Text)

    posting = db.relationship(JobPosting, backref=db.backref("applications", lazy="dynamic"))
    resume_version = db.relationship("ResumeVersion")

    @property
    def sent(self):
        return self.channel == CHANNEL_MANUAL or self.status in SENT_STATUSES

    @property
    def status_label(self):
        return STATUS_LABELS.get(self.status) or self.status.replace("_", " ").capitalize()

    @property
    def lane(self):
        return "AutoApply" if self.channel == CHANNEL_AUTO else "DreamList"


class ResumeVersion(db.Model):
    """One TailorKit run: a resume tailored to one job. The files (resume.pdf,
    resume.docx, the JSON) stay in TailorKit's instance/outputs/<run_id>/;
    this row lets other apps find them, by company or by posting."""

    __tablename__ = "resume_versions"

    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.String(40), nullable=False, unique=True)     # TailorKit's folder name
    parent_run_id = db.Column(db.String(40))                           # the version this one revised
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), index=True)
    posting_id = db.Column(db.Integer, db.ForeignKey("job_postings.id"), index=True)   # when tailored for a known posting
    company_name = db.Column(db.Text)      # as the model read it from the job description
    role = db.Column(db.Text)
    base_label = db.Column(db.Text)        # which base resume it started from
    status = db.Column(db.String(10), nullable=False, default="queued", index=True)   # queued | running | done | failed
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    finished_at = db.Column(db.DateTime)

    company = db.relationship(Company, backref=db.backref("resume_versions", lazy="dynamic"))
    posting = db.relationship(JobPosting)


@db.event.listens_for(JobPosting, "before_insert")
def _link_company(mapper, connection, target):
    """Every posting with a company name points at that company (added if it's new)."""
    if target.company_id is None and target.company_name:
        from core import companies

        target.company_id = companies.ensure_id(connection, target.company_name)
