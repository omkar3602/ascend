from datetime import date, datetime, timedelta

from apps.leadpursuit.db import BIND, db

# SearchRun status values (a run records how a set of people arrived).
# Kept for the existing rows; new runs are always created completed.
RUN_QUEUED = "queued"
RUN_RUNNING = "running"
RUN_COMPLETED = "completed"
RUN_COMPLETED_WITH_ERRORS = "completed_with_errors"
RUN_FAILED = "failed"
RUN_ACTIVE_STATUSES = (RUN_QUEUED, RUN_RUNNING)


# Lead stages, in board order. Set by hand - nothing moves a lead on its own.
STAGES = [
    ("reach", "To reach out", "People and companies you haven't contacted yet."),
    ("contacted", "Contacted", "You've reached out - waiting to hear back."),
    ("follow", "Follow up", "Worth one more nudge."),
    ("replied", "Replied", "They wrote back."),
    ("interviewing", "Interviewing", "Calls and interviews in progress."),
    ("closed", "Closed", "Done - an offer, a no, or it went quiet."),
]
STAGE_LABELS = {key: label for key, label, _ in STAGES}
STAGE_REACH = "reach"
STAGE_CONTACTED = "contacted"
STAGE_FOLLOW = "follow"
STAGE_REPLIED = "replied"
STAGE_CLOSED = "closed"

# How you're in touch with a lead.
VIA = [("linkedin", "LinkedIn"), ("email", "Email"), ("both", "Both")]
VIA_LABELS = dict(VIA)
# Who started the conversation.
REACHED_BY = [("you", "You reached out"), ("them", "They reached out")]

# LeadActivity.kind values.
ACT_OUTREACH = "outreach"  # you messaged them
ACT_REPLY = "reply"  # they messaged you
ACT_NOTE = "note"
ACT_STAGE = "stage"  # moved to another stage
ACTIVITY_KINDS = [(ACT_OUTREACH, "You messaged them"), (ACT_REPLY, "They messaged you"), (ACT_NOTE, "Note")]


class Company(db.Model):
    __tablename__ = "companies"
    __bind_key__ = BIND

    id = db.Column(db.Integer, primary_key=True)
    # Freshened to the most recently typed spelling on each search so the UI
    # shows what the user actually calls the company.
    name = db.Column(db.String(255), nullable=False)
    # The dedup key: lowercase, punctuation stripped, legal suffixes dropped.
    normalized_name = db.Column(db.String(255), nullable=False, unique=True, index=True)
    domain = db.Column(db.String(255), index=True)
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
    __bind_key__ = BIND

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True
    )
    # How a set of contacts arrived: "import" = rows from a spreadsheet
    # (query_text holds the file name) or "added by hand" from the board.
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

class Contact(db.Model):
    __tablename__ = "contacts"
    __bind_key__ = BIND
    # The same recruiter imported twice is the same row both times.
    # dedupe_key is "email:<address>".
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
    dedupe_key = db.Column(db.String(320), nullable=False)
    first_name = db.Column(db.String(120))
    last_name = db.Column(db.String(120))
    full_name = db.Column(db.String(255))
    title = db.Column(db.String(255))
    # Display-only convenience link. Never automated.
    linkedin_url = db.Column(db.Text)
    email = db.Column(db.String(320), index=True)
    email_source = db.Column(db.String(20))  # "import" | "manual"
    email_status = db.Column(db.String(30))  # "provided"
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # --- lead tracking (all set by hand) ---
    stage = db.Column(db.String(20), nullable=False, default=STAGE_REACH, server_default=STAGE_REACH, index=True)
    via = db.Column(db.String(10))  # linkedin | email | both; None = worked out from what's on file
    reached_out_by = db.Column(db.String(10), nullable=False, default="you", server_default="you")
    follow_up_on = db.Column(db.Date)
    last_contact_at = db.Column(db.DateTime)
    stage_changed_at = db.Column(db.DateTime)

    company = db.relationship("Company", back_populates="contacts")
    activities = db.relationship(
        "LeadActivity", back_populates="contact", cascade="all, delete-orphan",
        order_by="desc(LeadActivity.happened_at), desc(LeadActivity.id)",
    )

    @property
    def display_name(self):
        joined = " ".join(p for p in (self.first_name, self.last_name) if p)
        return self.full_name or joined or "Unknown"

    @property
    def initials(self):
        parts = [p for p in (self.first_name, self.last_name) if p]
        if not parts and self.full_name:
            parts = self.full_name.split()
        return "".join(p[0].upper() for p in parts[:2] if p[0].isalnum()) or "?"

    @property
    def via_effective(self):
        """The via field, or a guess from what's on file if it was never set."""
        if self.via:
            return self.via
        if self.email and self.linkedin_url:
            return "both"
        return "email" if self.email else ("linkedin" if self.linkedin_url else None)

    @property
    def via_label(self):
        return VIA_LABELS.get(self.via_effective, "")

    @property
    def stage_label(self):
        return STAGE_LABELS.get(self.stage, self.stage)

    @property
    def follow_up_due(self):
        """The yellow "follow-up due" tag: only while you're waiting on them."""
        return bool(self.follow_up_on and self.follow_up_on <= date.today()
                    and self.stage in (STAGE_CONTACTED, STAGE_FOLLOW))

    def set_stage(self, stage, when=None, reason=""):
        """Move to `stage`, logging it. Returns True if it changed."""
        if stage == self.stage or stage not in STAGE_LABELS:
            return False
        from apps.leadpursuit import config

        old = self.stage
        self.stage = stage
        self.stage_changed_at = when or datetime.utcnow()
        # The follow-up date only means something while you're waiting on
        # them. Leaving for any other stage drops it (and its yellow tag);
        # back to Contacted starts a fresh week, so an old date that already
        # passed doesn't send it straight back to Follow up.
        if stage not in (STAGE_CONTACTED, STAGE_FOLLOW):
            self.follow_up_on = None
        elif stage == STAGE_CONTACTED and (self.follow_up_on is None or self.follow_up_on <= date.today()):
            self.follow_up_on = local_date(self.stage_changed_at) + timedelta(days=config.FOLLOW_UP_AFTER_DAYS)
        self.activities.append(LeadActivity(
            kind=ACT_STAGE, happened_at=self.stage_changed_at,
            text=f"{STAGE_LABELS.get(old, old)} → {STAGE_LABELS[stage]}" + (f" ({reason})" if reason else ""),
        ))
        return True

    def log_contact(self, kind, when, channel=None, text=""):
        """Record a message either way and move the lead along: your outreach
        makes it Contacted (and sets a follow-up date), their message makes it
        Replied. A later stage is never moved backwards."""
        self.activities.append(LeadActivity(kind=kind, channel=channel, happened_at=when, text=text))
        order = [k for k, _, _ in STAGES]
        if kind == ACT_OUTREACH:
            if self.stage in (STAGE_REACH, STAGE_FOLLOW):
                self.set_stage(STAGE_CONTACTED, when)
        elif kind == ACT_REPLY:
            if order.index(self.stage) < order.index(STAGE_REPLIED):
                self.set_stage(STAGE_REPLIED, when)
            self.follow_up_on = None
        self.recompute_dates()

    def recompute_dates(self):
        """Last contact and the follow-up date always come from the history:
        the follow-up is a week after your most recent message to them, no
        matter what order things were logged, edited or removed in. Called
        after any change to the history."""
        from apps.leadpursuit import config

        messages = [a.happened_at for a in self.activities if a.kind in (ACT_OUTREACH, ACT_REPLY)]
        self.last_contact_at = max(messages) if messages else None
        if self.stage not in (STAGE_CONTACTED, STAGE_FOLLOW):
            return
        outreach = [a.happened_at for a in self.activities if a.kind == ACT_OUTREACH]
        if outreach:
            self.follow_up_on = local_date(max(outreach)) + timedelta(days=config.FOLLOW_UP_AFTER_DAYS)
        # It moved to Follow up on its own, but the date is now later (an
        # entry was re-dated or removed): it isn't due yet, so back it goes.
        if self.stage == STAGE_FOLLOW and self.follow_up_on and self.follow_up_on > date.today() and self._auto_followed():
            self.set_stage(STAGE_CONTACTED, reason="follow-up date moved")

    def _auto_followed(self):
        """Whether the lead's latest stage change was the automatic move to
        Follow up (not one you made yourself)."""
        stages = [a for a in self.activities if a.kind == ACT_STAGE]
        latest = max(stages, key=lambda a: (a.happened_at, a.id or 0)) if stages else None
        return bool(latest and latest.text.endswith("(follow-up date reached)"))


def local_date(utc_naive):
    """The calendar day a naive-UTC timestamp falls on where you are (the
    app's TZ), so an evening message isn't dated tomorrow."""
    from datetime import timezone

    return utc_naive.replace(tzinfo=timezone.utc).astimezone().date()


class LeadActivity(db.Model):
    """One dated line in a lead's history: a message you sent, one they
    sent, a note, or a stage change."""

    __tablename__ = "lead_activities"
    __bind_key__ = BIND

    id = db.Column(db.Integer, primary_key=True)
    contact_id = db.Column(db.Integer, db.ForeignKey("contacts.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False, default=ACT_NOTE)
    channel = db.Column(db.String(10))  # linkedin | email | None
    happened_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    text = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    contact = db.relationship("Contact", back_populates="activities")

    @property
    def channel_label(self):
        return VIA_LABELS.get(self.channel, "")


class JobOpening(db.Model):
    __tablename__ = "job_openings"
    __bind_key__ = BIND

    id = db.Column(db.Integer, primary_key=True)
    # Null for roles the user added by hand.
    search_run_id = db.Column(db.Integer, db.ForeignKey("search_runs.id"), index=True)
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True
    )
    source = db.Column(db.String(20), nullable=False, default="import")  # import | manual
    title = db.Column(db.String(500), nullable=False)
    url = db.Column(db.Text)
    location = db.Column(db.String(255))
    description_snippet = db.Column(db.Text)
    source_board = db.Column(db.String(100))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    run = db.relationship("SearchRun", back_populates="openings")
    company = db.relationship("Company")

    @property
    def is_manual(self):
        return self.source == "manual"

    @property
    def is_import(self):
        return self.source == "import"


# Discover (build plan yellow 1): each day's spreadsheet waits here for review
# before anything reaches the board.
CANDIDATE_PENDING = "pending"
CANDIDATE_KEPT = "kept"
CANDIDATE_DISMISSED = "dismissed"


class DiscoveryRun(db.Model):
    """One spreadsheet upload and the day its rows belong to (today by default)."""
    __tablename__ = "discovery_runs"
    __bind_key__ = BIND

    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False, index=True)
    filename = db.Column(db.String(255), nullable=False, default="import")
    rows_added = db.Column(db.Integer, nullable=False, default=0)       # new candidates (re-uploads add only new rows)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    candidates = db.relationship("Candidate", back_populates="run")


class Candidate(db.Model):
    """One spreadsheet row waiting in Discover: Keep puts it on the board, Dismiss doesn't."""
    __tablename__ = "candidates"
    __bind_key__ = BIND
    __table_args__ = (db.UniqueConstraint("day", "dedupe_key", name="uq_candidate_day_dedupe_key"),)

    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("discovery_runs.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, index=True)
    company = db.Column(db.String(255), nullable=False)
    opening_title = db.Column(db.String(500))
    opening_url = db.Column(db.Text)
    name = db.Column(db.String(255))
    person_title = db.Column(db.String(255))
    email = db.Column(db.String(320))
    linkedin_url = db.Column(db.Text)
    # Same row on the same day = same candidate, so re-uploading a file adds only new rows.
    dedupe_key = db.Column(db.String(1000), nullable=False)
    status = db.Column(db.String(10), nullable=False, default=CANDIDATE_PENDING, index=True)
    decided_at = db.Column(db.DateTime)
    # Set by Keep: where the row landed on the board.
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"))
    contact_id = db.Column(db.Integer, db.ForeignKey("contacts.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    run = db.relationship("DiscoveryRun", back_populates="candidates")
    contact = db.relationship("Contact")

    @property
    def reach_by(self):
        """How you could reach them, when there's no email or LinkedIn link to show."""
        if self.email or self.linkedin_url:
            return ", ".join(p for p in (self.email and "Email", self.linkedin_url and "LinkedIn") if p)
        return "Name only" if self.name else "Company only"
