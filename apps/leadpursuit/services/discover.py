"""Discover (build plan yellow 1): each day's spreadsheet becomes a review queue.

The leads inbox and Import a list file the rows under a day. On the Discover tab
each row is kept or dismissed: Keep puts it on the board
(services/add_to_board.py). Decisions are stored, so they
survive a reload, and re-uploading a day's file adds only rows it didn't have.
"""
import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func

from apps.leadpursuit.db import db
from apps.leadpursuit.models import (CANDIDATE_DISMISSED, CANDIDATE_KEPT, CANDIDATE_PENDING, Candidate,
                                      DiscoveryRun)
from apps.leadpursuit.services import add_to_board, dedupe, import_sheet
from apps.leadpursuit.services.import_sheet import Row

TZ = ZoneInfo(os.environ.get("TZ", "America/New_York"))


def candidate_key(row):
    """Company, opening and person, as the import already tells them apart."""
    opening = (row.url or row.title or "").strip().lower()
    person = (row.email or row.linkedin or row.name or "").strip().lower()
    return f"{dedupe.normalize_company_name(row.company)}|{opening}|{person}"


def parse_day(value, default=None):
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return default or date.today()


def _fill_blanks(candidate, row):
    """A row that's already there may come back with more on it (Duet rewrote its
    file with a LinkedIn link, #78): fill in what's blank, on the row and on the
    lead it became. Nothing already there is changed."""
    contact = candidate.contact
    for field, value in (("name", row.name), ("person_title", row.person_title), ("linkedin_url", row.linkedin)):
        if value and not getattr(candidate, field):
            setattr(candidate, field, value)
    if contact is not None and row.linkedin and not contact.linkedin_url:
        contact.linkedin_url = row.linkedin
        if contact.via == "email":
            contact.via = "both"


def add_rows(rows, day, filename):
    """File good import rows under `day`. Returns (run, added, already_there).
    A row already there adds nothing, but fills in its blanks."""
    run = DiscoveryRun(day=day, filename=(filename or "import")[:255])
    db.session.add(run)
    db.session.flush()
    existing = {c.dedupe_key: c for c in Candidate.query.filter(Candidate.day == day)}
    seen = set(existing)
    added = already = 0
    for row in rows:
        key = candidate_key(row)[:1000]
        if key in seen:
            already += 1
            if key in existing:
                _fill_blanks(existing[key], row)
            continue
        seen.add(key)
        db.session.add(Candidate(
            run_id=run.id, day=day, company=row.company[:255],
            opening_title=(row.title or None) and row.title[:500], opening_url=row.url or None,
            name=(row.name or None) and row.name[:255], person_title=(row.person_title or None) and row.person_title[:255],
            email=row.email or None, linkedin_url=row.linkedin or None, dedupe_key=key,
        ))
        added += 1
    run.rows_added = added
    return run, added, already


def start_of_today():
    """Midnight this morning, as naive UTC."""
    start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def _shown():
    """Rows to review, and the ones decided today: a decided row leaves the page at midnight
    (#121). A kept row stays in the table, so importing that day's file again doesn't list it again."""
    return db.or_(Candidate.status == CANDIDATE_PENDING, Candidate.decided_at >= start_of_today())


def candidates(day):
    return Candidate.query.filter(Candidate.day == day, _shown()).order_by(Candidate.id).all()


def days():
    """[(day, rows, still to review)], newest day first."""
    pending = func.sum(db.case((Candidate.status == CANDIDATE_PENDING, 1), else_=0))
    rows = (db.session.query(Candidate.day, func.count(Candidate.id), pending).filter(_shown())
            .group_by(Candidate.day).order_by(Candidate.day.desc()).all())
    return [(d, total, int(left or 0)) for d, total, left in rows]


def pending_count():
    return Candidate.query.filter(Candidate.status == CANDIDATE_PENDING).count()


def _row(candidate):
    return Row(line=0, company=candidate.company, url=candidate.opening_url or "", name=candidate.name or "",
               email=candidate.email or "", title=candidate.opening_title or "",
               linkedin=candidate.linkedin_url or "", person_title=candidate.person_title or "")


def keep(candidates):
    """Put rows on the board under To reach out (the company, its opening and the
    person). Rows from the same upload go in together, grouped by company and
    opening by import_sheet.group_rows."""
    todo = [c for c in candidates if c.status != CANDIDATE_KEPT]
    by_upload = {}
    for c in todo:
        by_upload.setdefault(c.run_id, []).append(c)
    for upload in by_upload.values():
        add_to_board.add_groups(import_sheet.group_rows([_row(c) for c in upload]), label=upload[0].run.filename)
    now = datetime.utcnow()
    for c in todo:
        company = dedupe.find_exact_company(c.company)
        person = {"name": c.name or "", "email": c.email or "", "linkedin": c.linkedin_url or ""}
        contact = add_to_board._find_contact(company, person) if (c.name or c.email or c.linkedin_url) else None
        c.company_id = company.id
        c.contact_id = contact.id if contact else None
        c.status = CANDIDATE_KEPT
        c.decided_at = now


def dismiss(candidate):
    if candidate.status == CANDIDATE_PENDING:
        candidate.status = CANDIDATE_DISMISSED
        candidate.decided_at = datetime.utcnow()


def delete_dismissed(before_utc):
    """#67: dismissed rows are kept only until the end of the day they were
    dismissed. Deletes every row dismissed before `before_utc` (naive UTC:
    the start of today, New York time) for good. Returns how many."""
    gone = (Candidate.query.filter(Candidate.status == CANDIDATE_DISMISSED, Candidate.decided_at < before_utc)
            .delete(synchronize_session=False))
    db.session.commit()
    return gone


def restore(candidate):
    if candidate.status == CANDIDATE_DISMISSED:
        candidate.status = CANDIDATE_PENDING
        candidate.decided_at = None
