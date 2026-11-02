"""The leads board: every recruiter with an email, sorted into a pipeline.

Nothing here is stored. A lead's stage is worked out from its messages each
time, so the board can never disagree with the inbox.
"""
import json
from datetime import datetime, timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import config
from db import db
from models import MSG_SENT, RUN_ACTIVE_STATUSES, RUN_COMPLETED, Company, Contact, DraftBatch, JobOpening, SearchRun
from routes.companies import _active_batch
from services import dedupe, resume_library, startup_search

leads_bp = Blueprint("leads", __name__, url_prefix="/leads")

STAGES = [
    ("email", "Need email", "Startups you added, and emails that bounced - find someone to write to."),
    ("reach", "To reach out", "Have an email, nothing drafted yet."),
    ("draft", "Draft ready", "Drafted and waiting for your review."),
    ("sent", "Emailed", "Sent, still within the reply window."),
    ("follow", "Follow up", "No reply after {days} days - worth one nudge."),
    ("replied", "Replied", "They wrote back."),
]
STAGE_KEYS = [key for key, _, _ in STAGES]
# Contact.email_status once a bounced address has a replacement: the old card
# leaves the board, while its sent mail stays in the inbox as history.
EMAIL_REPLACED = "replaced"
# The same, for a bounced address you've given up on with no replacement.
EMAIL_DISMISSED = "dismissed"


def stage_of(contact, now=None):
    """Returns (stage_key, message) where message is the one the card links to."""
    now = now or datetime.utcnow()
    sent = [m for m in contact.messages if m.status == MSG_SENT and m.sent_at]
    if sent:
        replied = next((m for m in sorted(sent, key=lambda m: m.sent_at, reverse=True) if m.has_replies), None)
        if replied:
            return "replied", replied
        latest = max(sent, key=lambda m: m.sent_at)
        if latest.bounced:
            return "email", latest
        if now - latest.sent_at >= timedelta(days=config.FOLLOW_UP_AFTER_DAYS):
            return "follow", latest
        return "sent", latest
    pending = [m for m in contact.messages if m.status != MSG_SENT]
    if pending:
        return "draft", max(pending, key=lambda m: m.updated_at)
    return "reach", None


def _board():
    now = datetime.utcnow()
    columns = {key: [] for key in STAGE_KEYS}
    for contact in Contact.query.filter(Contact.email.isnot(None), Contact.email != "").all():
        if contact.email_status in (EMAIL_REPLACED, EMAIL_DISMISSED):
            continue
        stage, message = stage_of(contact, now)
        days = (now - message.sent_at).days if stage in ("sent", "follow", "replied") else None
        columns[stage].append({"contact": contact, "message": message, "days": days})
    with_email = {c.company_id for c in Contact.query.filter(Contact.email.isnot(None), Contact.email != "")}
    for company in Company.query.order_by(Company.created_at.desc()).all():
        if company.id not in with_email:
            columns["email"].append({"company": company})
    drafting = set()
    for batch in DraftBatch.query.filter(DraftBatch.status.in_(RUN_ACTIVE_STATUSES)):
        drafting.update(batch.contact_ids)
    default = resume_library.default_entry()
    for row in columns["reach"]:
        row["drafting"] = row["contact"].id in drafting
        opening = _default_opening(row["contact"].company)
        guessed = resume_library.guess(opening.title) if opening else None
        row["resume"] = (guessed or default).key if (guessed or default) else None
        row["can_tailor"] = opening is not None
    columns["reach"].sort(key=lambda r: -r["contact"].id)
    columns["draft"].sort(key=lambda r: r["message"].updated_at, reverse=True)
    for key in ("sent", "follow", "replied"):
        columns[key].sort(key=lambda r: r["message"].sent_at, reverse=True)
    return columns


@leads_bp.route("")
def board():
    columns = _board()
    stages = [(k, label, hint.format(days=config.FOLLOW_UP_AFTER_DAYS)) for k, label, hint in STAGES]
    waiting = sum(1 for row in columns["reach"] if not row["drafting"])
    return render_template("leads/board.html", stages=stages, columns=columns, reach_waiting=waiting)


def _valid_email(email):
    return "@" in email and "." in email.split("@")[-1] and " " not in email


def _add_contact(company, name, email):
    """Attach a recruiter typed in by hand. Returns the contact (an existing
    one if that email is already on file for the company)."""
    contact = Contact.query.filter_by(company_id=company.id, email=email).first()
    if contact is None:
        run = SearchRun(company_id=company.id, kind="import", query_text="added by hand", status=RUN_COMPLETED)
        run.finished_at = run.started_at
        db.session.add(run)
        db.session.flush()
        first, _, last = name.partition(" ")
        contact = Contact(
            company_id=company.id, first_surfaced_run_id=run.id, dedupe_key=f"email:{email}",
            first_name=first or None, last_name=last or None, full_name=name or None,
            email=email, email_source="manual", email_status="provided",
        )
        db.session.add(contact)
    elif contact.email_status in (EMAIL_REPLACED, EMAIL_DISMISSED):
        # Typed in again on purpose, so put it back on the board.
        contact.email_status = "provided"
    return contact


@leads_bp.route("/company/<int:company_id>/contact", methods=["POST"])
def add_contact(company_id):
    """Need email -> To reach out: attach a recruiter you found by hand."""
    company = db.session.get(Company, company_id) or abort(404)
    email = (request.form.get("email") or "").strip().lower()
    name = " ".join((request.form.get("name") or "").split())
    if not _valid_email(email):
        flash("That doesn't look like an email address.", "error")
        return redirect(url_for("leads.board"))
    _add_contact(company, name, email)
    db.session.commit()
    flash(f"Added {name or email} at {company.name}.", "info")
    return redirect(url_for("leads.board"))


@leads_bp.route("/<int:contact_id>/replace-email", methods=["POST"])
def replace_email(contact_id):
    """Bounced -> To reach out: a new address for the same person. It's a new
    contact so the bounced thread stays attached to the address that failed."""
    old = db.session.get(Contact, contact_id) or abort(404)
    email = (request.form.get("email") or "").strip().lower()
    name = " ".join((request.form.get("name") or "").split()) or (old.full_name or "")
    if not _valid_email(email):
        flash("That doesn't look like an email address.", "error")
    elif email == (old.email or "").lower():
        flash("That's the address that bounced - enter a different one.", "error")
    else:
        replacement = _add_contact(old.company, name, email)
        replacement.title = replacement.title or old.title
        old.email_status = EMAIL_REPLACED
        db.session.commit()
        flash(f"Added {email} at {old.company.name}. It's under To reach out.", "info")
    return redirect(url_for("leads.board"))


@leads_bp.route("/<int:contact_id>/dismiss", methods=["POST"])
def dismiss(contact_id):
    """Take a bounced lead off the board. Its mail stays in the inbox."""
    contact = db.session.get(Contact, contact_id) or abort(404)
    if contact.is_bounced:
        contact.email_status = EMAIL_DISMISSED
        db.session.commit()
        flash(f"Dismissed {contact.display_name} at {contact.company.name}.", "info")
    else:
        flash("Only a bounced lead can be dismissed.", "error")
    return redirect(url_for("leads.board"))


@leads_bp.route("/add", methods=["POST"])
def add_by_hand():
    """A company (and optionally its recruiter) that didn't come from Find or
    an import. No email -> it waits under Need email."""
    company_name = " ".join((request.form.get("company") or "").split())
    website = (request.form.get("website") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    name = " ".join((request.form.get("name") or "").split())
    if not company_name:
        flash("Give the company a name.", "error")
        return redirect(url_for("leads.board"))
    if email and not _valid_email(email):
        flash("That doesn't look like an email address.", "error")
        return redirect(url_for("leads.board"))
    company = dedupe.find_exact_company(company_name)
    if company is None:
        company = Company(name=company_name, normalized_name=dedupe.normalize_company_name(company_name))
        db.session.add(company)
        db.session.flush()
    if website and not company.domain:
        company.domain = startup_search.domain_of(website if "://" in website else f"https://{website}")
    if email:
        _add_contact(company, name, email)
    db.session.commit()
    where = "To reach out" if email else "Need email"
    flash(f"Added {company.name} - it's under {where}.", "info")
    return redirect(url_for("leads.board"))


def _default_opening(company):
    """The newest posting link on file, so a one-tap draft tailors to it."""
    return (
        JobOpening.query.filter(JobOpening.company_id == company.id, JobOpening.url.isnot(None), JobOpening.url != "")
        .order_by(JobOpening.id.desc())
        .first()
    )


def _resume_choice():
    """The resume dropdown's value, or "auto" if there's a library but no
    (or a bad) value, or None for no library at all."""
    choice = resume_library.valid_choice(request.form.get("resume"))
    if choice is None and resume_library.entries():
        choice = resume_library.AUTO
    return choice


def _queue(company, contacts, resume_choice=None):
    opening = _default_opening(company)
    db.session.add(
        DraftBatch(
            company_id=company.id,
            search_run_id=contacts[0].first_surfaced_run_id,
            job_opening_id=opening.id if opening else None,
            contact_ids_json=json.dumps([c.id for c in contacts]),
            contacts_selected=len(contacts),
            resume_choice=resume_choice,
        )
    )


@leads_bp.route("/<int:contact_id>/draft", methods=["POST"])
def draft_one(contact_id):
    """One tap: queue a draft with the usual defaults. If the company has a
    posting on file the email is tailored to it, otherwise it's general."""
    contact = db.session.get(Contact, contact_id) or abort(404)
    company = contact.company
    if not contact.email:
        flash("That lead has no email address.", "error")
    elif _active_batch(company) is not None:
        flash(f"Still drafting for {company.name} - give it a moment.", "error")
    else:
        _queue(company, [contact], _resume_choice())
        db.session.commit()
        flash(f"Drafting an email to {contact.display_name}. It will show under Draft ready.", "info")
    return redirect(url_for("leads.board"))


@leads_bp.route("/draft-all", methods=["POST"])
def draft_all():
    """Everyone under To reach out, one batch per company (same email text,
    first name filled in per recruiter). Companies already drafting wait."""
    by_company = {}
    for row in _board()["reach"]:
        if not row["drafting"]:
            by_company.setdefault(row["contact"].company_id, []).append(row["contact"])
    queued = skipped = 0
    choice = _resume_choice()
    for contacts in by_company.values():
        company = contacts[0].company
        if _active_batch(company) is not None:
            skipped += len(contacts)
            continue
        _queue(company, contacts, choice)
        queued += len(contacts)
    db.session.commit()
    if queued:
        note = f" ({skipped} wait for a draft already running)" if skipped else ""
        flash(f"Drafting {queued} email{'s' if queued != 1 else ''}{note}. They'll show under Draft ready.", "info")
    else:
        flash("Nothing to draft right now.", "error")
    return redirect(url_for("leads.board"))
