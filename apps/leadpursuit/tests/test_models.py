import pytest
from sqlalchemy.exc import IntegrityError

from apps.leadpursuit.db import db
from apps.leadpursuit.models import ACT_NOTE, Company, Contact, LeadActivity, SearchRun
from apps.leadpursuit.services.dedupe import merge_companies


def _company(name):
    c = Company(name=name, normalized_name=name.lower(), on_leads_board=True)
    db.session.add(c)
    db.session.commit()
    return c


def _run(company):
    r = SearchRun(company_id=company.id, query_text=company.name, status="completed")
    db.session.add(r)
    db.session.commit()
    return r


def _contact(company, run, key, **kw):
    c = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key=key, **kw)
    db.session.add(c)
    db.session.commit()
    return c


def test_same_recruiter_cannot_be_inserted_twice_for_one_company(app):
    company = _company("Stripe")
    run = _run(company)
    _contact(company, run, "email:jane@stripe.com", full_name="Jane Doe")
    db.session.add(Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key="email:jane@stripe.com"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_merge_moves_everything_and_folds_duplicate_contacts(app):
    target = _company("Stripe")
    source = _company("Stripe Payments")
    t_run, s_run = _run(target), _run(source)

    kept = _contact(target, t_run, "email:jane@stripe.com", full_name="Jane Doe")
    dup = _contact(source, s_run, "email:jane@stripe.com", full_name="Jane Doe", email="jane@stripe.com", email_source="import")
    only_source = _contact(source, s_run, "email:sam@stripe.com", full_name="Sam Roe")
    note = LeadActivity(contact_id=dup.id, kind=ACT_NOTE, text="Met at the fair")
    db.session.add(note)
    source.domain = "stripe.com"
    db.session.commit()
    source_id, dup_id = source.id, dup.id

    merged = merge_companies(source_id, target.id)

    assert merged.id == target.id
    assert db.session.get(Company, source_id) is None
    assert db.session.get(Contact, dup_id) is None
    assert kept.email == "jane@stripe.com"  # the duplicate's email was kept
    assert db.session.get(LeadActivity, note.id).contact_id == kept.id  # history moved over
    assert db.session.get(Contact, only_source.id).company_id == target.id
    assert {r.company_id for r in SearchRun.query.all()} == {target.id}
    assert merged.domain == "stripe.com"


def test_merge_refuses_self(app):
    c = _company("Stripe")
    with pytest.raises(ValueError):
        merge_companies(c.id, c.id)
