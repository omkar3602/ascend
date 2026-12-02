"""DreamList's Discover (#112): each day's openings become a review queue, as in LeadPursuit.

Duet's daily file (inbox.py) and Import openings file their openings under a day.
On the Discover tab each one is kept or dismissed: Keep puts it in Applications
under To apply. An opening is listed once, whichever day it comes in again: not
while it waits here, is in Applications, was kept, or was dismissed. Kept
and dismissed ones leave the page at midnight (#121); the row stays, so the opening
can't come back.
"""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from apps.dreamlist import board
from apps.dreamlist.models import OPENING_DISMISSED, OPENING_KEPT, OPENING_PENDING, DiscoveredOpening
from core import companies
from core.db import db
from core.models import CHANNEL_MANUAL, Application, JobPosting

TZ = ZoneInfo("America/New_York")


def opening_key(company, role, link=""):
    """The link, or without one the company and role."""
    return (link or f"{companies.normalize_company_name(company)}|{role.lower()}")[:1000]


def parse_day(value, default=None):
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return default or date.today()


def application_for(company, role, link=""):
    """The card an opening already has in Applications, or None."""
    query = Application.query.filter_by(channel=CHANNEL_MANUAL).join(JobPosting).filter(JobPosting.source == board.SOURCE)
    if link:
        posting = board.find_posting(link)      # however the link is written (#39)
        return query.filter(Application.posting_id == posting.id).first() if posting else None
    row = companies.find(company)
    if row is None:
        return None
    return query.filter(JobPosting.url.is_(None), JobPosting.company_id == row.id,
                        db.func.lower(JobPosting.title) == role.lower()).first()


def listed(link):
    """The opening already in Discover with this link, however it's written (#39), or None."""
    if not link:
        return None
    exact = DiscoveredOpening.query.filter_by(dedupe_key=opening_key("", "", link)).first()
    if exact is not None:
        return exact
    key = board.link_key(link)
    rows = db.session.query(DiscoveredOpening.id, DiscoveredOpening.link).filter(DiscoveredOpening.link.isnot(None))
    found = next((i for i, other in rows if board.link_key(other) == key), None)
    return db.session.get(DiscoveredOpening, found) if found else None


def add(company, role, location, link, posted_at, day):
    """File one opening under `day`. False if it's already here or in Applications."""
    key = opening_key(company, role, link)
    if listed(link) or DiscoveredOpening.query.filter_by(dedupe_key=key).first() or application_for(company, role, link):
        return False
    db.session.add(DiscoveredOpening(day=day, company=company, role=role, location=location or None, link=link or None,
                                     posted_at=posted_at, dedupe_key=key))
    db.session.flush()   # so the same opening twice in one file is one row
    return True


def _start_of_today():
    start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def _shown():
    return db.or_(DiscoveredOpening.status == OPENING_PENDING, DiscoveredOpening.decided_at >= _start_of_today())


def days():
    """[(day, openings, still to review)], newest day first."""
    pending = db.func.sum(db.case((DiscoveredOpening.status == OPENING_PENDING, 1), else_=0))
    rows = (db.session.query(DiscoveredOpening.day, db.func.count(DiscoveredOpening.id), pending).filter(_shown())
            .group_by(DiscoveredOpening.day).order_by(DiscoveredOpening.day.desc()).all())
    return [(d, total, int(left or 0)) for d, total, left in rows]


def openings(day):
    return DiscoveredOpening.query.filter(DiscoveredOpening.day == day, _shown()).order_by(DiscoveredOpening.id).all()


def pending_count():
    return DiscoveredOpening.query.filter_by(status=OPENING_PENDING).count()


def keep(opening):
    """Into Applications under To apply (or onto the card it already has there)."""
    if opening.status == OPENING_KEPT:
        return
    card = application_for(opening.company, opening.role, opening.link)
    if card is None:
        card, _ = board.add_opening(opening.company, opening.role, opening.link or "", opening.location or "",
                                    posted_at=opening.posted_at)
        db.session.flush()
    opening.application_id = card.id
    opening.status, opening.decided_at = OPENING_KEPT, datetime.utcnow()


def dismiss(opening):
    if opening.status == OPENING_PENDING:
        opening.status, opening.decided_at = OPENING_DISMISSED, datetime.utcnow()


def restore(opening):
    if opening.status == OPENING_DISMISSED:
        opening.status, opening.decided_at = OPENING_PENDING, None
