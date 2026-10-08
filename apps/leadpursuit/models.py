import json
from datetime import datetime

from db import db

# SearchRun.status values. The status column *is* the work queue: the search
# worker claims the oldest "queued" row and flips it to "running" before doing
# any work, so a crash mid-run leaves a visibly stuck row rather than a
# silently re-runnable one.
RUN_QUEUED = "queued"
RUN_RUNNING = "running"
RUN_COMPLETED = "completed"
RUN_COMPLETED_WITH_ERRORS = "completed_with_errors"
RUN_FAILED = "failed"
RUN_ACTIVE_STATUSES = (RUN_QUEUED, RUN_RUNNING)

# EmailMessage.status values.
MSG_DRAFT = "draft"
MSG_SENDING = "sending"
MSG_SENT = "sent"
MSG_FAILED = "failed"


class Company(db.Model):
    __tablename__ = "companies"

    id = db.Column(db.Integer, primary_key=True)
    # Freshened to the most recently typed spelling on each search so the UI
    # shows what the user actually calls the company.
    name = db.Column(db.String(255), nullable=False)
    # The dedup key: lowercase, punctuation stripped, legal suffixes dropped.
    normalized_name = db.Column(db.String(255), nullable=False, unique=True, index=True)
    domain = db.Column(db.String(255), index=True)
    apollo_organization_id = db.Column(db.String(64), index=True)
    careers_url = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    runs = db.relationship(
        "SearchRun", back_populates="company", order_by="desc(SearchRun.started_at)"
    )
    contacts = db.relationship("Contact", back_populates="company")

    @property
    def latest_run(self):
        return self.runs[0] if self.runs else None


class SearchRun(db.Model):
    __tablename__ = "search_runs"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True
    )
    # "search" = Apollo/discovery run; "import" = rows from a spreadsheet the
    # user supplied (query_text holds the file name). Imports are created
    # already completed - the work happens in their draft batches.
    kind = db.Column(db.String(16), nullable=False, default="search")
    query_text = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(24), nullable=False, default=RUN_QUEUED, index=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    finished_at = db.Column(db.DateTime)
    contacts_found = db.Column(db.Integer, default=0, nullable=False)
    emails_found = db.Column(db.Integer, default=0, nullable=False)
    openings_found = db.Column(db.Integer, default=0, nullable=False)
    drafts_created = db.Column(db.Integer, default=0, nullable=False)
    # Fatal error only - the reason a run went to "failed".
    error_message = db.Column(db.Text)
    # Newline-joined notes about steps that degraded rather than aborted
    # ("Hunter lookup failed for Jane Doe: 429"). Non-empty => the run ends
    # as completed_with_errors so it's visibly imperfect on the company page.
    step_log = db.Column(db.Text)

    company = db.relationship("Company", back_populates="runs")
    openings = db.relationship("JobOpening", back_populates="run")
    messages = db.relationship("EmailMessage", back_populates="run")

    @property
    def is_active(self):
        return self.status in RUN_ACTIVE_STATUSES

    @property
    def is_import(self):
        return self.kind == "import"

    @property
    def step_log_lines(self):
        return [line for line in (self.step_log or "").splitlines() if line.strip()]

    def append_step_log(self, line):
        self.step_log = f"{self.step_log}\n{line}" if self.step_log else line

    @property
    def best_opening(self):
        for opening in self.openings:
            if opening.is_best_match:
                return opening
        return None


class Contact(db.Model):
    __tablename__ = "contacts"
    # A recruiter who turns up in two searches of the same company is the
    # same row both times. dedupe_key is Apollo's stable person id when we
    # have it, else a normalized "name:first|last" fallback.
    __table_args__ = (
        db.UniqueConstraint("company_id", "dedupe_key", name="uq_contact_company_dedupe_key"),
    )

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True
    )
    first_surfaced_run_id = db.Column(
        db.Integer, db.ForeignKey("search_runs.id"), nullable=False
    )
    apollo_person_id = db.Column(db.String(64), index=True)
    dedupe_key = db.Column(db.String(320), nullable=False)
    first_name = db.Column(db.String(120))
    # Full last name is only known after enrichment; Apollo's search response
    # obfuscates it ("D***"). Keep both so the list is readable before reveal.
    last_name = db.Column(db.String(120))
    last_name_obfuscated = db.Column(db.String(120))
    full_name = db.Column(db.String(255))
    title = db.Column(db.String(255))
    # Apollo search says whether it has an email on file, without revealing
    # it - lets the user prefer contacts that are actually reachable.
    apollo_has_email = db.Column(db.Boolean)
    # Display-only convenience link from Apollo's data. Never automated.
    linkedin_url = db.Column(db.Text)
    email = db.Column(db.String(320), index=True)
    email_source = db.Column(db.String(20))  # "apollo" | "hunter" | None
    email_status = db.Column(db.String(30))  # provider's verification label, passthrough
    email_confidence = db.Column(db.Integer)  # Hunter's 0-100 score, when it applies
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    company = db.relationship("Company", back_populates="contacts")
    messages = db.relationship("EmailMessage", back_populates="contact")

    @property
    def display_name(self):
        last = self.last_name or self.last_name_obfuscated
        joined = " ".join(p for p in (self.first_name, last) if p)
        return self.full_name or joined or "Unknown"

    @property
    def initials(self):
        parts = [p for p in (self.first_name, self.last_name or self.last_name_obfuscated) if p]
        if not parts and self.full_name:
            parts = self.full_name.split()
        return "".join(p[0].upper() for p in parts[:2] if p[0].isalnum()) or "?"

    @property
    def last_sent_message(self):
        sent = [m for m in self.messages if m.status == MSG_SENT and m.sent_at]
        return max(sent, key=lambda m: m.sent_at) if sent else None

    @property
    def pending_draft_count(self):
        return sum(1 for m in self.messages if m.status in (MSG_DRAFT, MSG_FAILED))


class JobOpening(db.Model):
    __tablename__ = "job_openings"

    id = db.Column(db.Integer, primary_key=True)
    # Null for roles the user added by hand.
    search_run_id = db.Column(db.Integer, db.ForeignKey("search_runs.id"), index=True)
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True
    )
    source = db.Column(db.String(20), nullable=False, default="discovered")  # discovered | manual
    title = db.Column(db.String(500), nullable=False)
    url = db.Column(db.Text)
    location = db.Column(db.String(255))
    description_snippet = db.Column(db.Text)
    source_board = db.Column(db.String(100))
    # 0-100 fit against the profile, from discovery. Null for manual roles.
    relevance_score = db.Column(db.Integer)
    # Highest-scoring opening of its run; preselected in the role picker.
    is_best_match = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    run = db.relationship("SearchRun", back_populates="openings")
    company = db.relationship("Company")

    @property
    def is_manual(self):
        return self.source == "manual"

    @property
    def is_import(self):
        return self.source == "import"

    @property
    def needs_fetch(self):
        """Imported from a spreadsheet as just a link; the posting itself
        hasn't been read yet, so there's nothing to tailor against."""
        return self.is_import and bool(self.url) and not self.description_snippet


class EmailMessage(db.Model):
    __tablename__ = "email_messages"

    id = db.Column(db.Integer, primary_key=True)
    contact_id = db.Column(
        db.Integer, db.ForeignKey("contacts.id"), nullable=False, index=True
    )
    search_run_id = db.Column(
        db.Integer, db.ForeignKey("search_runs.id"), nullable=False, index=True
    )
    # Null means general outreach with the default resume (no opening found).
    job_opening_id = db.Column(db.Integer, db.ForeignKey("job_openings.id"))
    # The draft batch this copy came from (null only for rows made before v2).
    draft_batch_id = db.Column(db.Integer, db.ForeignKey("draft_batches.id"), index=True)
    subject = db.Column(db.String(500), nullable=False)
    body_text = db.Column(db.Text, nullable=False)
    resume_variant = db.Column(db.String(20), nullable=False, default="default")
    resume_file_path = db.Column(db.Text)
    # The exact structured content that was rendered, so a draft can be
    # audited or re-rendered later even after the profile changes.
    resume_snapshot_json = db.Column(db.Text)
    status = db.Column(db.String(20), nullable=False, default=MSG_DRAFT, index=True)
    status_message = db.Column(db.Text)
    gmail_message_id = db.Column(db.String(64), index=True)
    gmail_thread_id = db.Column(db.String(64), index=True)
    # Set while this is a Gmail draft; cleared once sent (the draft object
    # stops existing on Gmail's side at that point - gmail_message_id/
    # gmail_thread_id carry on as the sent record).
    gmail_draft_id = db.Column(db.String(64), index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    sent_at = db.Column(db.DateTime)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    contact = db.relationship("Contact", back_populates="messages")
    run = db.relationship("SearchRun", back_populates="messages")
    opening = db.relationship("JobOpening")
    batch = db.relationship("DraftBatch", back_populates="messages")
    thread_messages = db.relationship(
        "ThreadMessage",
        back_populates="email_message",
        order_by="ThreadMessage.internal_date",
    )

    @property
    def company(self):
        return self.contact.company if self.contact else None

    @property
    def reply_count(self):
        return sum(1 for m in self.thread_messages if m.direction == "inbound")

    @property
    def has_replies(self):
        return self.reply_count > 0

    @property
    def is_editable(self):
        return self.status in (MSG_DRAFT, MSG_FAILED)

    @property
    def resume_snapshot(self):
        if not self.resume_snapshot_json:
            return None
        try:
            return json.loads(self.resume_snapshot_json)
        except ValueError:
            return None


class DraftBatch(db.Model):
    """One "Draft emails" click: a set of chosen contacts and one chosen role.

    Like SearchRun, the status column is the queue for the draft worker. The
    batch owns the single role-specific email (subject + body_template with a
    `{first_name}` placeholder) and the single rendered resume; each
    EmailMessage it creates is a per-recipient copy of those.
    """

    __tablename__ = "draft_batches"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True
    )
    # The search run whose page the batch was launched from, for context.
    search_run_id = db.Column(db.Integer, db.ForeignKey("search_runs.id"))
    # Null = general outreach with the default resume.
    job_opening_id = db.Column(db.Integer, db.ForeignKey("job_openings.id"))
    status = db.Column(db.String(24), nullable=False, default=RUN_QUEUED, index=True)
    contact_ids_json = db.Column(db.Text, nullable=False)
    subject = db.Column(db.String(500))
    body_template = db.Column(db.Text)
    resume_variant = db.Column(db.String(20), nullable=False, default="default")
    resume_file_path = db.Column(db.Text)
    resume_snapshot_json = db.Column(db.Text)
    contacts_selected = db.Column(db.Integer, default=0, nullable=False)
    emails_found = db.Column(db.Integer, default=0, nullable=False)
    drafts_created = db.Column(db.Integer, default=0, nullable=False)
    error_message = db.Column(db.Text)
    step_log = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)

    # --- per-batch customization (all default to today's behavior) --------
    # Skip resume_tailor entirely and attach the base profile resume as-is,
    # even when there's an opening to tailor toward.
    skip_tailoring = db.Column(db.Boolean, nullable=False, default=False)
    # Render (and one-page-fit) the resume, but stop before drafting any
    # email - useful when you just want a tailored PDF, not outreach yet.
    resume_only = db.Column(db.Boolean, nullable=False, default=False)
    # Skip the persuasion-line LLM call and use a fixed line built straight
    # from the profile (a real bullet from the most recent role) instead of
    # one tailored to the specific opening.
    skip_persuasion = db.Column(db.Boolean, nullable=False, default=False)
    # One of services.drafting.TONES' keys.
    tone = db.Column(db.String(20), nullable=False, default="direct")
    # Draft as general outreach even though job_opening_id is set - keeps
    # the link on the record without tailoring or fetching toward it.
    force_general_outreach = db.Column(db.Boolean, nullable=False, default=False)
    # Hand-edited replacement for the whole email body (still containing the
    # {first_name} placeholder, filled in per recipient same as always).
    # Only takes effect when skip_persuasion is set - it's offered there
    # because that's the one option that already tells you up front what a
    # non-AI-personalized body would look like, so editing it is editing a
    # real preview rather than guessing at the auto-drafted text.
    body_override = db.Column(db.Text)

    company = db.relationship("Company", backref=db.backref("batches", order_by="desc(DraftBatch.created_at)"))
    opening = db.relationship("JobOpening")
    messages = db.relationship("EmailMessage", back_populates="batch")

    @property
    def contact_ids(self):
        try:
            return [int(x) for x in json.loads(self.contact_ids_json or "[]")]
        except (ValueError, TypeError):
            return []

    @property
    def is_active(self):
        return self.status in RUN_ACTIVE_STATUSES

    @property
    def step_log_lines(self):
        return [line for line in (self.step_log or "").splitlines() if line.strip()]

    def append_step_log(self, line):
        self.step_log = f"{self.step_log}\n{line}" if self.step_log else line

    @property
    def role_label(self):
        if self.force_general_outreach:
            return "General outreach (opening on file, ignored)" if self.opening else "General outreach"
        return self.opening.title if self.opening else "General outreach"


class ThreadMessage(db.Model):
    """One Gmail message inside a thread the app started - both our own sent
    copy (direction=outbound) and any replies (direction=inbound). Uniqueness
    on gmail_message_id is what makes the poller's insert-if-new safe."""

    __tablename__ = "thread_messages"
    __table_args__ = (
        db.UniqueConstraint("gmail_message_id", name="uq_thread_messages_gmail_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    email_message_id = db.Column(
        db.Integer, db.ForeignKey("email_messages.id"), nullable=False, index=True
    )
    gmail_message_id = db.Column(db.String(64), nullable=False)
    gmail_thread_id = db.Column(db.String(64), nullable=False, index=True)
    direction = db.Column(db.String(10), nullable=False)  # "outbound" | "inbound"
    from_address = db.Column(db.String(320))
    to_address = db.Column(db.String(320))
    subject = db.Column(db.String(500))
    snippet = db.Column(db.Text)
    body_text = db.Column(db.Text)
    body_html = db.Column(db.Text)
    internal_date = db.Column(db.DateTime)
    synced_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    email_message = db.relationship("EmailMessage", back_populates="thread_messages")


class ResumeProfile(db.Model):
    """Singleton (id=1). The user's structured resume - what drafting and
    tailoring read, and what the resume PDF is rendered from."""

    __tablename__ = "resume_profile"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(255))
    email = db.Column(db.String(320))
    phone = db.Column(db.String(50))
    location = db.Column(db.String(255))
    linkedin_url = db.Column(db.Text)
    website_url = db.Column(db.Text)
    headline = db.Column(db.String(255))
    summary = db.Column(db.Text)
    # Each a JSON array; see to_dict() for the shape.
    experience_json = db.Column(db.Text)
    skills_json = db.Column(db.Text)
    education_json = db.Column(db.Text)
    projects_json = db.Column(db.Text)
    # Free-text notes the drafter should know (target roles, graduation
    # timeline, work authorization...) that don't belong on the resume itself.
    outreach_notes = db.Column(db.Text)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    @staticmethod
    def _load(raw, default):
        if not raw:
            return default
        try:
            return json.loads(raw)
        except ValueError:
            return default

    @property
    def experience(self):
        return self._load(self.experience_json, [])

    @property
    def skills(self):
        return self._load(self.skills_json, [])

    @property
    def education(self):
        return self._load(self.education_json, [])

    @property
    def projects(self):
        return self._load(self.projects_json, [])

    @property
    def is_filled_in(self):
        return bool(self.full_name and (self.experience or self.summary or self.skills))

    def to_dict(self):
        return {
            "full_name": self.full_name or "",
            "email": self.email or "",
            "phone": self.phone or "",
            "location": self.location or "",
            "linkedin_url": self.linkedin_url or "",
            "website_url": self.website_url or "",
            "headline": self.headline or "",
            "summary": self.summary or "",
            "experience": self.experience,
            "skills": self.skills,
            "education": self.education,
            "projects": self.projects,
            "outreach_notes": self.outreach_notes or "",
        }

    @classmethod
    def get_or_create(cls):
        profile = db.session.get(cls, 1)
        if profile is None:
            profile = cls(id=1)
            db.session.add(profile)
            db.session.commit()
        return profile


class MergeLog(db.Model):
    """Audit trail for manual company merges, since the absorbed row is gone."""

    __tablename__ = "merge_log"

    id = db.Column(db.Integer, primary_key=True)
    absorbed_company_id_snapshot = db.Column(db.Integer, nullable=False)
    absorbed_name_snapshot = db.Column(db.String(255), nullable=False)
    target_company_id = db.Column(
        db.Integer, db.ForeignKey("companies.id"), nullable=False
    )
    merged_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
