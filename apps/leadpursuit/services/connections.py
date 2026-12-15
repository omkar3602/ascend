"""LinkedIn connection requests, as the LeadPursuit extension reports them (#167).

    record(profile_url, name, headline, company, add_new, when) -> Result

A lead whose LinkedIn profile is the one the request went to gets a "LinkedIn connection
request sent" line in its history, which moves To reach out (or Follow up) to Contacted, the
same as logging a message (Contact.log_contact); a later stage is never moved back. With
add_new, someone who isn't a lead becomes one, under Contacted. The note sent with a request
is never here: the extension doesn't read it.

A person is the /in/<id> part of their profile link, however the link is written. A lead saved
with a LinkedIn people-search link instead (#169) is matched by name: when exactly one such lead
has the name and its company doesn't clearly differ, the request is logged on it and its link is
replaced by the real profile link, so the next match is exact. Two or more, or a different company,
come back as "possible". A lead with no LinkedIn link on file is never matched by name: one with
the same name comes back as "possible". A "possible" changes nothing and adds no one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import unquote, urlsplit

from apps.leadpursuit.models import ACT_OUTREACH, STAGE_LABELS, STAGE_REACH, STAGES, Contact
from core.companies import normalize_company_name
from core.db import db

TEXT = "LinkedIn connection request sent"
SAME_REQUEST_WITHIN = timedelta(days=7)          # a second report of the same request is not a second request
UNKNOWN_COMPANY = "Company not shown on LinkedIn"
_PROFILE = re.compile(r"^/in/([^/?#]+)", re.I)
_AT = re.compile(r"\s(?:at|@)\s+(.+)$", re.I)
_HEADLINE_STOP = re.compile(r"\s*[|•·,;(]\s*")


@dataclass
class Result:
    status: str                                   # logged | added | already | possible | ignored | invalid
    message: str
    contact: Optional[Contact] = None


def profile_id(url):
    """"jane-doe-1a2b" for any link to that LinkedIn profile, or "" when it isn't one."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return ""
    m = _PROFILE.match(parts.path)
    return unquote(m.group(1)).strip().lower() if m else ""


def profile_url(pid):
    return f"https://www.linkedin.com/in/{pid}"


def company_from_headline(headline):
    """"Software Engineer at Stripe | ex-Meta" -> "Stripe"; "" when the headline names no employer."""
    m = _AT.search(" " + (headline or "").strip())
    return _HEADLINE_STOP.split(m.group(1).strip(), 1)[0].strip() if m else ""


def _stage_order(contact):
    order = [k for k, _, _ in STAGES]
    return order.index(contact.stage) if contact.stage in order else 0


def find(pid):
    """The lead with this LinkedIn profile: one still To reach out first, else the most recently active."""
    rows = [c for c in Contact.query.filter(Contact.linkedin_url.isnot(None)).all() if profile_id(c.linkedin_url) == pid]
    rows.sort(key=lambda c: (c.stage != STAGE_REACH, -(c.last_contact_at or c.created_at).timestamp()))
    return rows[0] if rows else None


def _name_key(name):
    return " ".join((name or "").lower().split())


def _named_without_link(name):
    key = _name_key(name)
    if not key:
        return None
    return next((c for c in Contact.query.filter(Contact.linkedin_url.is_(None)).all()
                 if _name_key(c.full_name) == key), None)


def is_people_search(url):
    """True for a LinkedIn people-search link (linkedin.com/search/results/people/?keywords=...)."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return (host == "linkedin.com" or host.endswith(".linkedin.com")) and parts.path.lower().startswith("/search/results/people")


def _named_with_search_link(name):
    """Leads with this name whose LinkedIn link is a people search, most promising first."""
    key = _name_key(name)
    if not key:
        return []
    rows = [c for c in Contact.query.filter(Contact.linkedin_url.isnot(None)).all()
            if is_people_search(c.linkedin_url) and _name_key(c.full_name) == key]
    rows.sort(key=lambda c: (c.stage != STAGE_REACH, -(c.last_contact_at or c.created_at).timestamp()))
    return rows


def _other_company(contact, employer):
    """True when LinkedIn shows an employer and it clearly isn't the lead's company."""
    seen, ours = normalize_company_name(employer or ""), normalize_company_name(contact.company.name if contact.company else "")
    return bool(seen and ours and seen not in ours and ours not in seen)


def _already(contact, when):
    return any(a.kind == ACT_OUTREACH and a.text == TEXT and abs(when - a.happened_at) < SAME_REQUEST_WITHIN
               for a in contact.activities)


def _log(contact, when):
    before = contact.stage
    contact.log_contact(ACT_OUTREACH, when, "linkedin", TEXT)
    if contact.via_effective not in ("linkedin", "both"):
        contact.via = "both" if contact.via_effective else "linkedin"
    return before


def record(profile_link, name="", headline="", company="", add_new=False, when=None):
    """One connection request you sent. Commits."""
    from apps.leadpursuit.routes import leads as lead_routes      # the board's own add-a-person, so a new lead is like one added by hand
    from apps.leadpursuit.services import follow_ups

    when = when or datetime.utcnow()
    pid = profile_id(profile_link)
    if not pid:
        return Result("invalid", "That isn't a LinkedIn profile, so nothing was logged.")
    name = " ".join(str(name or "").split())[:200]
    headline = " ".join(str(headline or "").split())[:300]
    company = " ".join(str(company or "").split())[:200]

    contact = find(pid)
    if contact is not None:
        if _already(contact, when):
            return Result("already", f"Already logged for {contact.display_name}.", contact)
        before = _log(contact, when)
        db.session.commit()
        follow_ups.advance_due()
        moved = f", moved to {STAGE_LABELS[contact.stage]}" if contact.stage != before else ""
        return Result("logged", f"Logged for {contact.display_name}{moved}.", contact)

    searched = _named_with_search_link(name)
    employer = company or company_from_headline(headline)
    if len(searched) == 1 and not _other_company(searched[0], employer):
        contact = searched[0]
        contact.linkedin_url = profile_url(pid)                     # the search link becomes the real profile
        if _already(contact, when):
            db.session.commit()
            return Result("already", f"Already logged for {contact.display_name}; saved their LinkedIn profile.", contact)
        before = _log(contact, when)
        db.session.commit()
        follow_ups.advance_due()
        moved = f", moved to {STAGE_LABELS[contact.stage]}" if contact.stage != before else ""
        return Result("logged", f"Logged for {contact.display_name}{moved}; saved their LinkedIn profile.", contact)
    if searched:
        twin = searched[0]
        why = (f"{len(searched)} leads named {twin.display_name} have only a LinkedIn search link" if len(searched) > 1 else
               f"{twin.display_name} at {twin.company.name} has only a LinkedIn search link, and LinkedIn shows {employer}")
        return Result("possible", f"Not logged: {why}. Put the profile link on the right lead to log it next time.", twin)

    twin = _named_without_link(name)
    if twin is not None:
        return Result("possible", f"Not logged: {twin.display_name} at {twin.company.name} may be this person, with no LinkedIn "
                      "link on file. Add the link to that lead to log it next time.", twin)
    if not add_new:
        return Result("ignored", f"{name or 'This person'} isn't a lead, and Add new leads is off.")

    employer = employer or UNKNOWN_COMPANY
    board_company = lead_routes._company_named(employer)
    fields = {"name": name or pid, "title": headline, "email": "", "linkedin_url": profile_url(pid)}
    contact, _ = lead_routes._add_person(board_company, fields, source="manual")
    contact.via = "linkedin"
    contact.reached_out_by = "you"
    _log(contact, when)
    db.session.commit()
    return Result("added", f"Added {contact.display_name} ({board_company.name}) under {STAGE_LABELS[contact.stage]}.", contact)
