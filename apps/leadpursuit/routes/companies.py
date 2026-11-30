"""The company page: the people you know there (by stage, live like the
board), what's happened with them, its roles, its import history, and
merging. Since Phase 3 it also shows what the rest of the suite knows about
the company: every posting, the applications sent (AutoApply's and DreamList's)
and the resumes TailorKit tailored for it.

Companies, contacts, and openings arrive from Discover or the leads board. This
module only reads and acts on what those created.
"""

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func, or_

from apps.leadpursuit.db import db
from apps.leadpursuit.models import (
    STAGES,
    Company,
    Contact,
    JobOpening,
    LeadActivity,
)
from apps.leadpursuit.services import dedupe
from apps.leadpursuit.services import openings as opening_places
from core.models import CHANNEL_MANUAL, SENT_STATUSES, Application, JobPosting, ResumeVersion

companies_bp = Blueprint("companies", __name__, url_prefix="/companies")


def _role_choices(company):
    """Every opening for the company, de-duplicated on (title, url) so a
    role imported twice shows once."""
    seen, choices = set(), []
    openings = JobOpening.query.filter_by(company_id=company.id).all()
    # Visit the newest copy of each role first so that's the one that
    # survives de-duplication.
    openings.sort(key=lambda o: -o.created_at.timestamp())
    for opening in openings:
        key = ((opening.title or "").strip().lower(), (opening.url or "").strip().lower())
        if key in seen:
            continue
        seen.add(key)
        choices.append(opening)
    # Manual roles first (the user added them on purpose), then newest.
    choices.sort(key=lambda o: (not o.is_manual, -o.created_at.timestamp()))
    return choices


def _applications(company):
    """Applications sent to the company from either lane, newest first."""
    when = func.coalesce(Application.status_changed_at, Application.created_at)
    return (Application.query.join(JobPosting).filter(JobPosting.company_id == company.id)
            .filter(or_(Application.channel == CHANNEL_MANUAL, Application.status.in_(SENT_STATUSES)))
            .order_by(when.desc()).limit(50).all())


def _resumes(company):
    return (ResumeVersion.query.filter_by(company_id=company.id)
            .order_by(ResumeVersion.created_at.desc()).limit(30).all())


def _merge_choices(company):
    """Companies to merge into: the ones on the board, and any whose name
    starts with the same word (AutoApply's "Meta Platforms" for your "Meta").
    Not all of AutoApply's hundreds."""
    first = (company.normalized_name.split() or [""])[0]
    likely = Company.on_leads_board
    if first:
        likely = or_(likely, Company.normalized_name == first,
                     Company.normalized_name.startswith(first + " ", autoescape=True))
    return Company.query.filter(Company.id != company.id, likely).order_by(Company.name.asc()).all()


STAGE_ORDER = {key: i for i, (key, _, _) in enumerate(STAGES)}


def _people_context(company):
    """The live part of the page: people by stage, stage counts, and recent
    activity across everyone there. Due follow-ups are moved first."""
    from apps.leadpursuit.routes.leads import _form_choices
    from apps.leadpursuit.services import follow_ups

    follow_ups.advance_due()
    people = sorted(
        company.contacts,
        key=lambda c: (STAGE_ORDER.get(c.stage, 0), not c.follow_up_due,
                       -(c.last_contact_at or c.created_at).timestamp()),
    )
    counts = {}
    for c in people:
        counts[c.stage] = counts.get(c.stage, 0) + 1
    activity = (
        LeadActivity.query.join(Contact).filter(Contact.company_id == company.id)
        .order_by(LeadActivity.happened_at.desc(), LeadActivity.id.desc()).limit(15).all()
    )
    return {
        "company": company, "people": people, "activity": activity,
        "stage_counts": [(key, label, counts[key]) for key, label, _ in STAGES if counts.get(key)],
        "stages": STAGES, **_form_choices(),
    }


@companies_bp.route("/<int:company_id>")
def detail(company_id):
    from apps.leadpursuit.routes.leads import _signature

    company = db.session.get(Company, company_id) or abort(404)
    context = _people_context(company)
    roles = _role_choices(company)
    return render_template(
        "leadpursuit/companies/detail.html",
        **context,
        signature=_signature(),
        runs=company.runs,
        roles=roles,
        dreamlist_states=opening_places.states(roles[:15]),
        applications=_applications(company),
        resumes=_resumes(company),
        other_companies=_merge_choices(company),
        highlight_run=request.args.get("run", type=int),
    )


@companies_bp.route("/<int:company_id>/people")
def people_fragment(company_id):
    """The people + activity part, for the page to swap in without a reload."""
    from apps.leadpursuit.routes.leads import _signature

    company = db.session.get(Company, company_id) or abort(404)
    context = _people_context(company)
    html = render_template("leadpursuit/companies/_people.html", **context)
    return html, 200, {"X-Board-Signature": _signature(),
                       "X-Follow-Ups-Due": str(sum(1 for c in context["people"] if c.stage == "follow"))}


@companies_bp.route("/<int:company_id>/edit", methods=["POST"])
def edit(company_id):
    """Name, website and careers page."""

    company = db.session.get(Company, company_id) or abort(404)
    name = " ".join((request.form.get("name") or "").split())
    website = (request.form.get("website") or "").strip()
    careers = (request.form.get("careers_url") or "").strip()
    if not name:
        flash("Give the company a name.", "error")
        return redirect(url_for("companies.detail", company_id=company.id))
    if careers and not careers.lower().startswith(("http://", "https://")):
        careers = f"https://{careers}"
    normalized = dedupe.normalize_company_name(name)
    clash = Company.query.filter(Company.normalized_name == normalized, Company.id != company.id).first()
    if clash:
        flash(f"{clash.name} already exists - merge into it instead (under More).", "error")
        return redirect(url_for("companies.detail", company_id=company.id))
    company.name, company.normalized_name = name, normalized
    company.domain = dedupe.domain_of(website if "://" in website else f"https://{website}") if website else None
    company.careers_url = careers or None
    db.session.commit()
    flash("Saved.", "info")
    return redirect(url_for("companies.detail", company_id=company.id))


@companies_bp.route("/<int:company_id>/openings", methods=["POST"])
def add_opening(company_id):
    company = db.session.get(Company, company_id) or abort(404)
    title = (request.form.get("title") or "").strip()
    url = (request.form.get("url") or "").strip()
    description = (request.form.get("description") or "").strip()
    if not title:
        flash("A role needs at least a title.", "error")
        return redirect(url_for("companies.detail", company_id=company.id))
    if url and not url.lower().startswith(("http://", "https://")):
        flash("The posting URL should start with http:// or https://.", "error")
        return redirect(url_for("companies.detail", company_id=company.id))
    opening = JobOpening(
        company_id=company.id,
        company_name=company.name,
        source="manual",
        title=title[:500],
        url=url or None,
        description=description or None,
    )
    db.session.add(opening)
    db.session.commit()
    flash(f"Added \"{opening.title}\" as a role.", "info")
    return redirect(url_for("companies.detail", company_id=company.id, role=opening.id))


@companies_bp.route("/merge", methods=["POST"])
def merge():
    source_id = request.form.get("source_company_id", type=int)
    target_id = request.form.get("target_company_id", type=int)
    if not source_id or not target_id or source_id == target_id:
        flash("Pick a different company to merge into.", "error")
        return redirect(url_for("companies.detail", company_id=source_id or target_id or 0))
    db.session.get(Company, source_id) or abort(404)
    try:
        target = dedupe.merge_companies(source_id, target_id)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("companies.detail", company_id=source_id))
    flash(f"Merged into {target.name}.", "info")
    return redirect(url_for("companies.detail", company_id=target.id))
