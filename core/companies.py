"""Matching companies by name, for every app.

"Have I seen this company before?" is answered by an exact match on the
normalised name (LeadPursuit's rule, moved here in Phase 3), so "Stripe, Inc."
and "stripe" are one row. Anything fuzzier is left to you, through the merge
box on LeadPursuit's company page.
"""
import re
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from core.db import db
from core.models import Company

LEGAL_SUFFIXES = {
    "inc", "incorporated", "llc", "corp", "corporation", "co", "company",
    "ltd", "limited", "plc", "gmbh", "sa", "ag", "srl", "pty", "lp", "llp",
    "holdings", "group", "technologies", "technology", "labs",
}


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


def _tidy(name):
    return " ".join((name or "").split())


def find(name):
    """The company with this normalised name, or None."""
    normalized = normalize_company_name(name)
    if not normalized:
        return None
    return Company.query.filter_by(normalized_name=normalized).first()


def get_or_create(name):
    """The company with this name, added (off the leads board) if it's new.
    None for a blank name. Flushes, so the returned company has an id."""
    company = find(name)
    if company is None and normalize_company_name(name):
        company = Company(name=_tidy(name), normalized_name=normalize_company_name(name))
        db.session.add(company)
        db.session.flush()
    return company


def ensure_id(connection, name):
    """get_or_create for flush-time hooks, which may only use the connection:
    the id of the company with this name, inserting it if it's new. Safe when
    two threads add the same new company at once (the second insert does
    nothing and reads the first one's row)."""
    normalized = normalize_company_name(name)
    if not normalized:
        return None
    table = Company.__table__
    query = select(table.c.id).where(table.c.normalized_name == normalized)
    found = connection.execute(query).scalar()
    if found is not None:
        return found
    insert = pg_insert if connection.dialect.name == "postgresql" else sqlite_insert
    now = datetime.utcnow()
    connection.execute(insert(table).values(
        name=_tidy(name), normalized_name=normalized, on_leads_board=False, created_at=now, updated_at=now,
    ).on_conflict_do_nothing(index_elements=["normalized_name"]))
    return connection.execute(query).scalar()


def references(company_id):
    """[(table, column)] for every row anywhere that points at this company."""
    found = []
    for table in db.metadata.sorted_tables:
        for column in table.columns:
            if any(fk.column is Company.__table__.c.id for fk in column.foreign_keys):
                if db.session.execute(select(column).where(column == company_id).limit(1)).first():
                    found.append((table.name, column.name))
    return found


def repoint(source_id, target_id):
    """Move every row that points at source_id to target_id, in every app's
    tables (found through their foreign keys, so a new table is never
    forgotten). The caller deals with rows that would collide first, then
    deletes the source and commits."""
    for table in db.metadata.sorted_tables:
        for column in table.columns:
            if any(fk.column is Company.__table__.c.id for fk in column.foreign_keys):
                db.session.execute(update(table).where(column == source_id).values({column.name: target_id}))
