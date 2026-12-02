"""The DreamList board (build plan red 2): one card per role you apply to by
hand, from To apply to Applied and on. A card is an application with channel
"manual" on a job posting (both core tables); every move is logged in
application_activities."""
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

from apps.dreamlist.models import (
    ACT_NOTE,
    ACT_STAGE,
    LEGACY_STAGES,
    NUDGE_AFTER_DAYS,
    STAGE_LABELS,
    STAGES,
    ApplicationActivity,
)
from core import companies, job_reader
from core.db import db
from core.models import CHANNEL_MANUAL, Application, JobPosting, ResumeVersion

SOURCE = "dreamlist"   # JobPosting.source for openings added here


def cards():
    return (Application.query.filter_by(channel=CHANNEL_MANUAL).join(JobPosting)
            .order_by(db.func.coalesce(Application.status_changed_at, Application.created_at).desc()).all())


def stage_of(status):
    """The stage a status is shown as: itself, what 0007 made of it, or the first."""
    status = LEGACY_STAGES.get(status, status)
    return status if status in STAGE_LABELS else STAGES[0][0]


def columns():
    """{stage key: [cards]}"""
    by_stage = {key: [] for key, _, _ in STAGES}
    for card in cards():
        by_stage[stage_of(card.status)].append(card)
    return by_stage


_TRACKING = re.compile(r"utm_.*|gh_src|gclid|fbclid|ref|refid|referrer|src|source|lever-source.*|trk|trackingid|embed|mobile|needsredirect|in_iframe|ats|icims", re.I)
_LOCALE = re.compile(r"^/[a-z]{2}-[A-Z]{2}(?=/)")


def link_key(url):
    """What makes two links the same posting (#39): no www., tracking, application form
    or trailing slash, and nothing after the "?" when the path has the job's number."""
    try:
        parts = urlsplit(job_reader.page_url((url or "").strip()))
        host = (parts.hostname or "").removeprefix("www.")
    except ValueError:
        return url
    path = parts.path.rstrip("/")
    if host.endswith(("myworkdayjobs.com", "myworkdaysite.com")):
        path = _LOCALE.sub("", path)
    query = ""
    if not re.search(r"\d{6,}|[0-9a-f]{8}-[0-9a-f]{4}-", path):
        query = urlencode(sorted((k, v) for k, v in set(parse_qsl(parts.query)) if not _TRACKING.fullmatch(k)))
    fragment = parts.fragment if "/" in parts.fragment else ""     # a site that keeps the job after the #
    return f"{host}{path}?{query}#{fragment}".lower()


def find_posting(url):
    """DreamList's posting with this link, however the link was written, or None."""
    exact = JobPosting.query.filter_by(source=SOURCE, url=url).first()
    if exact is not None:
        return exact
    key = link_key(url)
    rows = db.session.query(JobPosting.id, JobPosting.url).filter(JobPosting.source == SOURCE, JobPosting.url.isnot(None))
    found = next((i for i, u in rows if link_key(u) == key), None)
    return db.session.get(JobPosting, found) if found else None


def fill_blanks(posting, location="", description="", posted_at=None):
    """Add what a posting was missing; never overwrite. Returns what was filled."""
    filled = []
    for name, value in (("location", location), ("description", description), ("posted_at", posted_at)):
        if value and not getattr(posting, name):
            setattr(posting, name, value)
            filled.append(name)
    return filled


def edit(posting, new):
    """Make a posting say what you typed (the extension's form). Returns what changed."""
    changed = []
    if companies.normalize_company_name(new.company) and new.company != posting.company_label:
        posting.company_name, posting.company_id = new.company, companies.get_or_create(new.company).id
        changed.append("company")
    for name in ("title", "url", "location", "description"):
        value, had = getattr(new, name) or "", getattr(posting, name) or ""
        same = bool(had) and link_key(value) == link_key(had) if name == "url" else value.split() == had.split()
        if not same:      # not for spacing, or tracking in a link
            setattr(posting, name, value or None)
            changed.append(name)
    if (new.posted_at and new.posted_at.date()) != (posting.posted_at and posting.posted_at.date()):      # the form has no time of day
        posting.posted_at = new.posted_at
        changed.append("posted_at")
    return changed


def add_opening(company, title, url="", location="", description="", posted_at=None):
    """A role you'll apply to by hand: a posting and its card under To apply.
    Returns (card, created). The same link twice is the same card, with its blanks
    filled in from the second time."""
    company_row = companies.get_or_create(company)
    posting = None
    if url:
        posting = find_posting(url)
        if posting is not None:
            fill_blanks(posting, location, description, posted_at)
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


def finder(company_ids):
    """For other apps (LeadPursuit, #131): a function (company_id, title, url) -> the opening's card, or None.
    The same link is the same opening; when either has no link, the same title at that company is."""
    by_company = {}
    for card in Application.query.filter_by(channel=CHANNEL_MANUAL).join(JobPosting).filter(JobPosting.company_id.in_(list(company_ids))):
        by_company.setdefault(card.posting.company_id, []).append(card)

    def find(company_id, title, url):
        title = (title or "").strip().lower()
        for card in by_company.get(company_id, ()):
            theirs = card.posting.url
            if (link_key(url) == link_key(theirs)) if (url and theirs) else (title == (card.posting.title or "").strip().lower()):
                return card
        return None
    return find


def move(card, stage, reason=""):
    """Move a card to another stage, logging it. Returns True if it moved."""
    if stage not in STAGE_LABELS or stage == stage_of(card.status):
        return False
    now = datetime.utcnow()
    old = STAGE_LABELS[stage_of(card.status)]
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
