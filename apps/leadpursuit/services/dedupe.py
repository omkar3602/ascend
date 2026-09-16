"""Company-name normalization, near-duplicate detection, and merging.

Two different questions live here:

  * "Have I searched this company before?" - answered by an exact match on
    the normalized name (no prompt; the new run just joins that company).
  * "Is this *probably* a company I searched under a slightly different
    spelling?" - answered by a fuzzy ratio over all known companies, which
    the UI turns into a confirm-merge screen rather than deciding itself.
"""
import difflib
import re
from datetime import datetime

from db import db
from models import Company, Contact, DraftBatch, EmailMessage, JobOpening, MergeLog, SearchRun

LEGAL_SUFFIXES = {
    "inc", "incorporated", "llc", "corp", "corporation", "co", "company",
    "ltd", "limited", "plc", "gmbh", "sa", "ag", "srl", "pty", "lp", "llp",
    "holdings", "group", "technologies", "technology", "labs",
}

# Above this the UI asks "did you mean X?"; an exact 1.0 match never asks.
SIMILARITY_THRESHOLD = 0.84


def normalize_company_name(name):
    text = (name or "").strip().lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^\w\s]", " ", text)
    tokens = [t for t in text.split() if t]
    # Drop trailing legal suffixes only ("Labs Inc" -> "labs" would be wrong
    # if "labs" is the whole name, so never strip the last remaining token).
    while len(tokens) > 1 and tokens[-1] in LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def similarity(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def find_exact_company(name):
    normalized = normalize_company_name(name)
    if not normalized:
        return None
    return Company.query.filter_by(normalized_name=normalized).first()


def find_similar_companies(name, threshold=SIMILARITY_THRESHOLD):
    """Returns [(company, ratio)] for near-but-not-exact matches, best first.
    A linear scan is fine - this is a personal tool with hundreds of rows at
    most, and it keeps the dependency list free of a fuzzy-matching library."""
    normalized = normalize_company_name(name)
    if not normalized:
        return []
    scored = []
    for company in Company.query.all():
        if company.normalized_name == normalized:
            continue
        ratio = similarity(normalized, company.normalized_name)
        # Also catch "stripe" vs "stripe payments" style containment, which
        # SequenceMatcher under-scores when lengths differ a lot.
        if normalized in company.normalized_name or company.normalized_name in normalized:
            ratio = max(ratio, 0.9)
        if ratio >= threshold:
            scored.append((company, ratio))
    scored.sort(key=lambda pair: -pair[1])
    return scored


def contact_dedupe_key(apollo_person_id, first_name, last_name):
    if apollo_person_id:
        return f"apollo:{apollo_person_id}"
    first = re.sub(r"\s+", " ", (first_name or "").strip().lower())
    last = re.sub(r"\s+", " ", (last_name or "").strip().lower())
    return f"name:{first}|{last}"


def merge_companies(source_id, target_id):
    """Fold `source` into `target` in one transaction and delete `source`.

    Everything is done with bulk UPDATE/DELETE statements rather than by
    mutating ORM objects and calling session.delete(source): the latter makes
    SQLAlchemy's unit of work try to NULL the FK of any child still attached
    to the source relationship, which fails the NOT NULL constraint. Bulk
    statements move the children first, then delete a now-childless parent.

    Contact rows can collide on (company_id, dedupe_key) if the same recruiter
    was found independently under both records; the earlier-surfaced contact
    wins and the duplicate's messages are re-pointed onto it before it goes.
    """
    if source_id == target_id:
        raise ValueError("cannot merge a company into itself")
    source = db.session.get(Company, source_id)
    target = db.session.get(Company, target_id)
    if source is None or target is None:
        raise ValueError("both companies must exist")
    source_name = source.name

    try:
        SearchRun.query.filter_by(company_id=source_id).update(
            {"company_id": target_id}, synchronize_session=False
        )
        JobOpening.query.filter_by(company_id=source_id).update(
            {"company_id": target_id}, synchronize_session=False
        )
        DraftBatch.query.filter_by(company_id=source_id).update(
            {"company_id": target_id}, synchronize_session=False
        )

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
                    email_confidence=drop.email_confidence,
                )
            if not keep.linkedin_url and drop.linkedin_url:
                updates["linkedin_url"] = drop.linkedin_url
            if updates:
                Contact.query.filter_by(id=keep.id).update(updates, synchronize_session=False)
            # Re-point the duplicate's messages before the duplicate is deleted
            # (FK is enforced).
            EmailMessage.query.filter_by(contact_id=drop.id).update(
                {"contact_id": keep.id}, synchronize_session=False
            )
            Contact.query.filter_by(id=drop.id).delete(synchronize_session=False)
            target_by_key[contact.dedupe_key] = keep

        backfill = {}
        for field in ("domain", "apollo_organization_id", "careers_url"):
            if not getattr(target, field) and getattr(source, field):
                backfill[field] = getattr(source, field)
        if backfill:
            Company.query.filter_by(id=target_id).update(backfill, synchronize_session=False)

        db.session.add(
            MergeLog(
                absorbed_company_id_snapshot=source_id,
                absorbed_name_snapshot=source_name,
                target_company_id=target_id,
                merged_at=datetime.utcnow(),
            )
        )
        Company.query.filter_by(id=source_id).delete(synchronize_session=False)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return db.session.get(Company, target_id)
