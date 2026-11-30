"""The leads board: everyone you're talking to, by stage.

Every lead is a person at a company (a Contact). Stage, via and the activity
log are kept up to date by hand - nothing here reads your mail. The follow-up
date comes from the history, and a due lead moves to Follow up on its own. A company with nobody on file yet waits under "To reach out" as a
company card until you add a person.
"""
import hashlib
import re
from datetime import date, datetime, time

from flask import Blueprint, abort, flash, get_template_attribute, jsonify, redirect, render_template, request, url_for

from apps.leadpursuit.db import db
from apps.leadpursuit.models import (
    ACT_NOTE,
    ACT_REPLY,
    ACT_STAGE,
    ACTIVITY_KINDS,
    REACHED_BY,
    RUN_COMPLETED,
    STAGE_FOLLOW,
    STAGE_LABELS,
    STAGE_REACH,
    STAGES,
    VIA,
    VIA_LABELS,
    Company,
    Contact,
    LEAD_SOURCES,
    JobOpening,
    LeadActivity,
    SearchRun,
    local_date,
)
from apps.leadpursuit.services import dedupe, follow_ups
from apps.leadpursuit.services import openings as opening_places
from apps.leadpursuit.services import linkedin as linkedin_links
from core import companies
from core.models import CHANNEL_MANUAL, Application, ResumeVersion

leads_bp = Blueprint("leads", __name__, url_prefix="/leads")

STAGE_KEYS = [key for key, _, _ in STAGES]


def _wants_json():
    return request.headers.get("X-Requested-With") == "fetch"


def _done(message, ok=True, contact=None, status=200):
    """Answer a form post: JSON for the drawer's fetch, else flash + redirect
    to wherever the form came from."""
    if _wants_json():
        return jsonify({"ok": ok, "message": message}), (status if not ok else 200)
    flash(message, "info" if ok else "error")
    nxt = request.form.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    if contact is not None and request.form.get("from") == "lead":
        return redirect(url_for("leads.lead", contact_id=contact.id))
    return redirect(url_for("leads.board"))


# --- parsing helpers -------------------------------------------------------

def _clean(value):
    return " ".join((value or "").split())


def _valid_email(email):
    return "@" in email and "." in email.split("@")[-1] and " " not in email


def _linkedin(raw):
    """A LinkedIn URL, tidied (https; no tracking query string on a profile, but
    a search link keeps its query), or "" if blank. Raises ValueError if it isn't
    a LinkedIn link."""
    url = linkedin_links.tidy(raw)
    if url is None:
        raise ValueError("That doesn't look like a LinkedIn link.")
    return url


def _parse_date(raw):
    try:
        return date.fromisoformat((raw or "").strip())
    except ValueError:
        return None


def _when(raw):
    """A logged activity's time: now for today (or blank), else midday of the
    date you picked - local midday stays the same calendar day in UTC."""
    day = _parse_date(raw)
    if day is None or day >= date.today():
        return datetime.utcnow()
    return datetime.combine(day, time(12))


def _choice(value, choices, default=None):
    return value if value in {k for k, _ in choices} else default


def _person_fields(form):
    """Name/title/email/LinkedIn from a form. Returns (fields, error)."""
    email = (form.get("email") or "").strip().lower()
    if email and not _valid_email(email):
        return None, "That doesn't look like an email address."
    try:
        linkedin = _linkedin(form.get("linkedin_url"))
    except ValueError as exc:
        return None, str(exc)
    return {"name": _clean(form.get("name")), "title": _clean(form.get("title")), "email": email, "linkedin_url": linkedin}, None


def _dedupe_key(name, email, linkedin_url):
    if email:
        return f"email:{email}"
    if linkedin_url:
        return f"linkedin:{linkedin_url.lower()}"
    return f"name:{name.lower()}"


def _find_person(company, email, linkedin_url):
    query = Contact.query.filter_by(company_id=company.id)
    if email:
        found = query.filter(Contact.email == email).first()
        if found:
            return found
    if linkedin_url:
        return query.filter(db.func.lower(Contact.linkedin_url) == linkedin_url.lower()).first()
    return None


def _add_person(company, fields, source="manual"):
    """Attach a person to a company. Returns (contact, created). An existing
    contact with the same email or LinkedIn is reused (and filled in)."""
    contact = _find_person(company, fields["email"], fields["linkedin_url"])
    if contact is not None:
        for attr in ("email", "linkedin_url", "title"):
            if fields.get(attr) and not getattr(contact, attr):
                setattr(contact, attr, fields[attr])
        if fields["name"] and not contact.full_name:
            _set_name(contact, fields["name"])
        return contact, False
    run = SearchRun(company_id=company.id, kind="import", query_text="added by hand", status=RUN_COMPLETED)
    run.finished_at = run.started_at
    db.session.add(run)
    db.session.flush()
    contact = Contact(
        company_id=company.id, first_surfaced_run_id=run.id,
        dedupe_key=_dedupe_key(fields["name"], fields["email"], fields["linkedin_url"]),
        title=fields["title"] or None, email=fields["email"] or None,
        linkedin_url=fields["linkedin_url"] or None,
        email_source=source if fields["email"] else None,
        email_status="provided" if fields["email"] else None,
    )
    _set_name(contact, fields["name"])
    db.session.add(contact)
    db.session.flush()
    return contact, True


def _set_name(contact, name):
    first, _, last = name.partition(" ")
    contact.full_name = name or None
    contact.first_name = first or None
    contact.last_name = last or None


def _company_named(name, website=""):
    company = companies.get_or_create(name)
    company.on_leads_board = True
    if website and not company.domain:
        company.domain = dedupe.domain_of(website if "://" in website else f"https://{website}")
    return company


# --- the board -------------------------------------------------------------

def _board():
    columns = {key: [] for key in STAGE_KEYS}
    for contact in Contact.query.all():
        row = {"contact": contact}
        columns.get(contact.stage, columns[STAGE_REACH]).append(row)
    for rows in columns.values():
        # Follow-ups that are due first, then the most recently active.
        rows.sort(key=lambda r: (not r["contact"].follow_up_due,
                                 -(r["contact"].last_contact_at or r["contact"].created_at).timestamp()))
    with_people = {cid for (cid,) in db.session.query(Contact.company_id).distinct()}
    cards = [{"company": c} for c in Company.query.filter(Company.on_leads_board).order_by(Company.created_at.desc())
             if c.id not in with_people]
    columns[STAGE_REACH] = columns[STAGE_REACH] + cards
    return columns


def _board_context():
    """Everything the board's columns render from. Due follow-ups are moved
    to Follow up first, so the board never shows a stale Contacted card."""
    follow_ups.advance_due()
    columns = _board()
    reach_leads = sum(1 for row in columns[STAGE_REACH] if not row.get("company"))
    on_board = {row["company"].id if row.get("company") else row["contact"].company_id for rows in columns.values() for row in rows}
    openings = opening_places.for_board(on_board)
    shown = [o for group in openings.values() for o in group[:1]]      # a card shows the newest
    return {"stages": STAGES, "columns": columns, "openings_at": openings, "dreamlist_states": opening_places.states(shown), "follow_ups_due": len(columns[STAGE_FOLLOW]),
            "reach_leads": reach_leads, **_form_choices()}


def _signature():
    """A short fingerprint of everything the board shows. The page polls it
    and only re-renders the columns when it changes. Includes today's date
    so due tags update at midnight."""
    parts = [date.today().isoformat()]
    for row in db.session.query(Contact.id, Contact.stage, Contact.follow_up_on, Contact.last_contact_at, Contact.full_name,
                                Contact.title, Contact.email, Contact.linkedin_url, Contact.via, Contact.reached_out_by,
                                Contact.company_id).order_by(Contact.id):
        parts.append(repr(tuple(row)))
    parts.append(repr(db.session.query(db.func.count(Company.id), db.func.max(Company.id))
                      .filter(Company.on_leads_board).one()))
    # The openings on the cards, and where DreamList has them (#131).
    parts.append(repr(db.session.query(db.func.count(JobOpening.id), db.func.max(JobOpening.id))
                      .filter(JobOpening.source.in_(LEAD_SOURCES)).one()))
    for row in db.session.query(Application.id, Application.status).filter_by(channel=CHANNEL_MANUAL).order_by(Application.id):
        parts.append(repr(tuple(row)))
    parts.append(repr(db.session.query(db.func.count(LeadActivity.id), db.func.max(LeadActivity.id)).one()))
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


@leads_bp.route("")
def board():
    context = _board_context()
    return render_template("leadpursuit/leads/board.html", signature=_signature(), **context)


@leads_bp.route("/live")
def live():
    """Polled by the open board: moves due follow-ups, then says whether
    anything on the board changed."""
    moved = follow_ups.advance_due()
    due = Contact.query.filter_by(stage=STAGE_FOLLOW).count()
    return jsonify({"signature": _signature(), "moved": moved, "follow_ups_due": due})


@leads_bp.route("/board-fragment")
def board_fragment():
    """Just the columns, for the live board to swap in without a reload."""
    context = _board_context()
    resp = render_template("leadpursuit/leads/_board_live.html", **context)
    return resp, 200, {"X-Board-Signature": _signature(), "X-Follow-Ups-Due": str(context["follow_ups_due"])}


def _form_choices():
    return {"via_choices": VIA, "via_labels": VIA_LABELS, "reached_choices": REACHED_BY,
            "stage_labels": STAGE_LABELS, "activity_kinds": ACTIVITY_KINDS, "today": date.today().isoformat()}


# --- one lead --------------------------------------------------------------

def _lead_or_404(contact_id):
    return db.session.get(Contact, contact_id) or abort(404)


def _openings(contact):
    """The company's roles (de-duplicated, newest first) for the lead's page."""
    from apps.leadpursuit.routes.companies import _role_choices
    return _role_choices(contact.company)


def _lead_context(contact):
    openings = _openings(contact)
    return {"c": contact, "openings": openings, "dreamlist_states": opening_places.states(openings[:15]), **_form_choices()}


@leads_bp.route("/<int:contact_id>")
def lead(contact_id):
    """The lead on its own page."""
    return render_template("leadpursuit/leads/lead.html", **_lead_context(_lead_or_404(contact_id)))


@leads_bp.route("/<int:contact_id>/pane")
def pane(contact_id):
    return render_template("leadpursuit/leads/_lead_pane.html", in_drawer=True, **_lead_context(_lead_or_404(contact_id)))


@leads_bp.route("/openings/<int:opening_id>/dreamlist", methods=["POST"])
def to_dreamlist(opening_id):
    """Add an opening to DreamList, under To apply (#131). The lead isn't filled in as its referral."""
    opening = db.session.get(JobOpening, opening_id) or abort(404)
    if opening.company is None:
        abort(404)
    if opening_places.states([opening]).get(opening.id, {}).get("sent"):
        return _done(f"AutoApply already sent {opening.title}.", ok=False, status=409)
    added = opening_places.add(opening)
    if added is None:
        return _done("DreamList isn't available.", ok=False, status=404)
    card, created = added
    db.session.commit()
    message = f"Added {opening.title} to DreamList, under To apply." if created else f"{opening.title} is already in DreamList."
    if _wants_json():
        here = request.form.get("next") or url_for("leads.board")
        macro = get_template_attribute("leadpursuit/_dreamlist.html", "dreamlist")
        return jsonify({"ok": True, "message": message, "html": macro(opening, {"card": card}, here)})
    return _done(message)


@leads_bp.route("/add", methods=["POST"])
def add():
    """A lead typed in by hand: company plus (optionally) a person. With
    no person it waits as a company card under To reach out."""
    company_name = _clean(request.form.get("company"))
    if not company_name:
        return _done("Give the company a name.", ok=False, status=400)
    fields, error = _person_fields(request.form)
    if error:
        return _done(error, ok=False, status=400)
    company = _company_named(company_name, (request.form.get("website") or "").strip())
    if not (fields["name"] or fields["email"] or fields["linkedin_url"]):
        db.session.commit()
        return _done(f"Added {company.name} - add a person from its card when you find one.")
    contact, created = _add_person(company, fields)
    if created:
        contact.via = _choice(request.form.get("via"), VIA) or contact.via_effective
        contact.reached_out_by = _choice(request.form.get("reached_out_by"), REACHED_BY, "you")
        stage = request.form.get("stage")
        if contact.reached_out_by == "them":
            # They wrote first: that's a message in, so it starts as Replied
            # unless you picked a stage.
            channel = contact.via_effective if contact.via_effective != "both" else None
            contact.activities.append(LeadActivity(kind=ACT_REPLY, channel=channel, text="They reached out first"))
            contact.last_contact_at = datetime.utcnow()
            if stage not in STAGE_LABELS or stage == STAGE_REACH:
                stage = "replied"
        if stage in STAGE_LABELS and stage != STAGE_REACH:
            contact.set_stage(stage)
    note = (request.form.get("note") or "").strip()
    if note:
        contact.activities.append(LeadActivity(kind=ACT_NOTE, text=note))
    db.session.commit()
    who = contact.display_name if contact.display_name != "Unknown" else (contact.email or "them")
    msg = f"Added {who} at {company.name}." if created else f"{who} at {company.name} was already on the board - updated."
    return _done(msg, contact=contact)


@leads_bp.route("/company/<int:company_id>/person", methods=["POST"])
def add_person(company_id):
    """A company card -> a lead: add the person you found."""
    company = db.session.get(Company, company_id) or abort(404)
    fields, error = _person_fields(request.form)
    if error:
        return _done(error, ok=False, status=400)
    if not (fields["name"] or fields["email"] or fields["linkedin_url"]):
        return _done("Add a name, email, or LinkedIn link.", ok=False, status=400)
    contact, _ = _add_person(company, fields)
    contact.via = contact.via or contact.via_effective
    db.session.commit()
    return _done(f"Added {contact.display_name} at {company.name}.", contact=contact)


@leads_bp.route("/company/<int:company_id>/remove", methods=["POST"])
def remove_company(company_id):
    """Drop a company card that never got a person (not interested)."""
    company = db.session.get(Company, company_id) or abort(404)
    if company.contacts:
        return _done("That company has people on the board - remove them first.", ok=False, status=409)
    name = company.name
    _take_off_board(company)
    db.session.commit()
    return _done(f"Removed {name}.")


def _take_off_board(company):
    """Remove a company with no one left: LeadPursuit's own roles for it (never one another
    app applies to or tailored a resume for) and its imports, then the company itself, unless
    the suite still needs it (an application, a Discover row, your target list)."""
    JobOpening.query.filter(JobOpening.company_id == company.id, JobOpening.source.in_(LEAD_SOURCES),
                            ~JobOpening.applications.any(),
                            ~db.exists().where(ResumeVersion.posting_id == JobOpening.id)).delete(synchronize_session=False)
    SearchRun.query.filter_by(company_id=company.id).delete(synchronize_session=False)
    if company.is_target or companies.references(company.id):
        company.on_leads_board = False
    else:
        db.session.expire(company)   # its people and imports are gone
        db.session.delete(company)


def _delete_leads(contacts):
    """Delete leads and their history, and any company that leaves with no one (#117).
    Returns how many companies went."""
    affected = {c.company_id: c.company for c in contacts}
    for contact in contacts:
        db.session.delete(contact)
    db.session.flush()
    empty = [company for company_id, company in affected.items()
             if not Contact.query.filter_by(company_id=company_id).count()]
    for company in empty:
        _take_off_board(company)
    db.session.commit()
    return len(empty)


@leads_bp.route("/<int:contact_id>/edit", methods=["POST"])
def edit(contact_id):
    contact = _lead_or_404(contact_id)
    fields, error = _person_fields(request.form)
    if error:
        return _done(error, ok=False, contact=contact, status=400)
    if not (fields["name"] or fields["email"] or fields["linkedin_url"]):
        return _done("A lead needs a name, email, or LinkedIn link.", ok=False, contact=contact, status=400)
    _set_name(contact, fields["name"])
    contact.title = fields["title"] or None
    if fields["email"] != (contact.email or ""):
        contact.email = fields["email"] or None
        contact.email_source = "manual" if fields["email"] else None
        contact.email_status = "provided" if fields["email"] else None
    contact.linkedin_url = fields["linkedin_url"] or None
    contact.via = _choice(request.form.get("via"), VIA) or contact.via_effective
    contact.reached_out_by = _choice(request.form.get("reached_out_by"), REACHED_BY, contact.reached_out_by)
    contact.follow_up_on = _parse_date(request.form.get("follow_up_on"))
    db.session.commit()
    return _done("Saved.", contact=contact)


@leads_bp.route("/<int:contact_id>/stage", methods=["POST"])
def set_stage(contact_id):
    contact = _lead_or_404(contact_id)
    stage = request.form.get("stage")
    if stage not in STAGE_LABELS:
        return _done("Pick a stage.", ok=False, contact=contact, status=400)
    if contact.set_stage(stage):
        db.session.commit()
    return _done(f"{contact.display_name} → {STAGE_LABELS[stage]}.", contact=contact)


@leads_bp.route("/<int:contact_id>/log", methods=["POST"])
def log(contact_id):
    """Add a line to the history: a message either way, or a note."""
    contact = _lead_or_404(contact_id)
    kind = _choice(request.form.get("kind"), ACTIVITY_KINDS)
    text = (request.form.get("text") or "").strip()
    if kind is None:
        return _done("Pick what happened.", ok=False, contact=contact, status=400)
    if kind == ACT_NOTE and not text:
        return _done("Write the note first.", ok=False, contact=contact, status=400)
    channel = _choice(request.form.get("channel"), [("linkedin", ""), ("email", "")])
    when = _when(request.form.get("date"))
    if kind == ACT_NOTE:
        contact.activities.append(LeadActivity(kind=ACT_NOTE, channel=channel, happened_at=when, text=text))
    else:
        contact.log_contact(kind, when, channel, text)
        if channel and contact.via_effective not in (channel, "both"):
            contact.via = "both" if contact.via_effective else channel
    db.session.commit()
    follow_ups.advance_due()  # a message logged a week+ back is already due
    return _done("Logged.", contact=contact)


@leads_bp.route("/activity/<int:activity_id>/delete", methods=["POST"])
def delete_activity(activity_id):
    activity = db.session.get(LeadActivity, activity_id) or abort(404)
    contact = activity.contact
    contact.activities.remove(activity)  # delete-orphan removes the row
    contact.recompute_dates()
    db.session.commit()
    follow_ups.advance_due()
    return _done("Removed that entry.", contact=contact)


@leads_bp.route("/activity/<int:activity_id>/edit", methods=["POST"])
def edit_activity(activity_id):
    """Change a history entry's date (and its text, unless it's a stage
    change). The follow-up date is recalculated from the new history."""
    activity = db.session.get(LeadActivity, activity_id) or abort(404)
    contact = activity.contact
    day = _parse_date(request.form.get("date"))
    if day is None:
        return _done("Pick a date.", ok=False, contact=contact, status=400)
    if day > date.today():
        return _done("That date hasn't happened yet.", ok=False, contact=contact, status=400)
    if day != local_date(activity.happened_at):
        activity.happened_at = _when(day.isoformat())
    if activity.kind != ACT_STAGE:
        text = (request.form.get("text") or "").strip()
        if activity.kind == ACT_NOTE and not text:
            return _done("A note needs some text.", ok=False, contact=contact, status=400)
        activity.text = text
    contact.recompute_dates()
    db.session.commit()
    follow_ups.advance_due()
    return _done("Updated that entry.", contact=contact)


@leads_bp.route("/clear-reach", methods=["POST"])
def clear_reach():
    """Delete every lead still in To reach out (nobody contacted yet), and the companies that
    leaves with no one - for clearing out a bad import."""
    contacts = Contact.query.filter_by(stage=STAGE_REACH).all()
    _delete_leads(contacts)
    flash(f"Removed {len(contacts)} lead{'s' if len(contacts) != 1 else ''} from To reach out.", "info")
    return redirect(url_for("leads.board"))


@leads_bp.route("/<int:contact_id>/delete", methods=["POST"])
def delete(contact_id):
    """Remove a lead and its history, and their company too if no one else is there."""
    contact = _lead_or_404(contact_id)
    name, company = contact.display_name, contact.company.name
    text = f"Removed {name} and {company}." if _delete_leads([contact]) else f"Removed {name} at {company}."
    if _wants_json():
        return jsonify({"ok": True, "message": text, "gone": True})
    flash(text, "info")
    return redirect(url_for("leads.board"))
