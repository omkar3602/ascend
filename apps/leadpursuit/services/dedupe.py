"""Company matching and merging for LeadPursuit.

Matching is the suite's (core/companies.py): an exact match on the normalised
name, so "Stripe, Inc." and "stripe" land on the same row. Anything fuzzier is
left to you, via the merge box on the company page.
"""
from urllib.parse import urlparse

from apps.leadpursuit.db import db
from apps.leadpursuit.models import Candidate, Company, Contact, LeadActivity
from core import companies
from core.companies import normalize_company_name  # noqa: F401 - the suite's one normaliser


def find_exact_company(name):
    return companies.find(name)


def merge_companies(source_id, target_id):
    """Fold `source` into `target` in one transaction and delete `source`.

    Everything is done with bulk UPDATE/DELETE statements rather than by
    mutating ORM objects and calling session.delete(source): the latter makes
    SQLAlchemy's unit of work try to NULL the FK of any child still attached
    to the source relationship, which fails the NOT NULL constraint. Bulk
    statements move the children first, then delete a now-childless parent.

    Contact rows can collide on (company_id, dedupe_key) if the same recruiter
    was found independently under both records; the earlier-surfaced contact
    wins and the duplicate's history and Discover rows are re-pointed onto it before it goes.
    """
    if source_id == target_id:
        raise ValueError("cannot merge a company into itself")
    source = db.session.get(Company, source_id)
    target = db.session.get(Company, target_id)
    if source is None or target is None:
        raise ValueError("both companies must exist")

    try:
        target_by_key = {
            c.dedupe_key: c for c in Contact.query.filter_by(company_id=target_id).all()
        }
        for contact in Contact.query.filter_by(company_id=source_id).all():
            clash = target_by_key.get(contact.dedupe_key)
            if clash is None:
                Contact.query.filter_by(id=contact.id).update(
                    {"company_id": target_id}, synchronize_session=False
                )
                target_by_key[contact.dedupe_key] = contact
                continue

            keep, drop = (clash, contact) if clash.created_at <= contact.created_at else (contact, clash)
            updates = {}
            if keep is contact:
                updates["company_id"] = target_id
            if not keep.email and drop.email:
                updates.update(
                    email=drop.email,
                    email_source=drop.email_source,
                    email_status=drop.email_status,
                )
            if not keep.linkedin_url and drop.linkedin_url:
                updates["linkedin_url"] = drop.linkedin_url
            if updates:
                Contact.query.filter_by(id=keep.id).update(updates, synchronize_session=False)
            # Re-point the duplicate's history and Discover rows before the
            # duplicate is deleted (FK is enforced).
            for child in (LeadActivity, Candidate):
                child.query.filter_by(contact_id=drop.id).update(
                    {"contact_id": keep.id}, synchronize_session=False
                )
            Contact.query.filter_by(id=drop.id).delete(synchronize_session=False)
            target_by_key[contact.dedupe_key] = keep

        # Everything else that points at the source, in any app (runs,
        # openings, Discover rows, applications, tailored resumes).
        companies.repoint(source_id, target_id)

        backfill = {}
        for field in ("domain", "careers_url"):
            if not getattr(target, field) and getattr(source, field):
                backfill[field] = getattr(source, field)
        if source.on_leads_board and not target.on_leads_board:
            backfill["on_leads_board"] = True
        if backfill:
            Company.query.filter_by(id=target_id).update(backfill, synchronize_session=False)

        Company.query.filter_by(id=source_id).delete(synchronize_session=False)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return db.session.get(Company, target_id)


def domain_of(website):
    """A company's domain from its website: "https://www.acme.io/jobs" -> "acme.io"."""
    host = (urlparse(website or "").netloc or "").lower()
    return host[4:] if host.startswith("www.") else host or None
