"""Past-companies list, the company page (where recruiters and a role get
picked and drafted), manual roles, draft batches, and merging.

Companies, contacts, and openings all arrive via /import now - there is no
Apollo/Hunter-backed search here anymore. This module only reads and acts on
what import already created.
"""
import json
import os

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, send_file, url_for
from sqlalchemy import func

import config
from ats_boards import ats_name
from db import db
from models import (
    MSG_SENT,
    Company,
    Contact,
    DraftBatch,
    EmailMessage,
    JobOpening,
    ResumeProfile,
    SearchRun,
)
from services import dedupe, drafting

companies_bp = Blueprint("companies", __name__, url_prefix="/companies")


@companies_bp.route("")
def list_companies():
    q = (request.args.get("q") or "").strip()
    query = Company.query
    if q:
        query = query.filter(Company.name.ilike(f"%{q}%"))
    companies = query.order_by(Company.updated_at.desc()).all()

    run_counts = dict(
        db.session.query(SearchRun.company_id, func.count(SearchRun.id)).group_by(SearchRun.company_id).all()
    )
    contact_counts = dict(
        db.session.query(Contact.company_id, func.count(Contact.id)).group_by(Contact.company_id).all()
    )
    sent_counts = dict(
        db.session.query(Contact.company_id, func.count(EmailMessage.id))
        .join(EmailMessage, EmailMessage.contact_id == Contact.id)
        .filter(EmailMessage.status == MSG_SENT)
        .group_by(Contact.company_id)
        .all()
    )
    draft_counts = dict(
        db.session.query(Contact.company_id, func.count(EmailMessage.id))
        .join(EmailMessage, EmailMessage.contact_id == Contact.id)
        .filter(EmailMessage.status != MSG_SENT)
        .group_by(Contact.company_id)
        .all()
    )
    rows = [
        {
            "company": c,
            "runs": run_counts.get(c.id, 0),
            "contacts": contact_counts.get(c.id, 0),
            "sent": sent_counts.get(c.id, 0),
            "drafts": draft_counts.get(c.id, 0),
            "latest": c.latest_run,
        }
        for c in companies
    ]
    return render_template("companies/list.html", rows=rows, q=q)


def _active_batch(company):
    return next((b for b in company.batches if b.is_active), None)


def _role_choices(company):
    """Every opening for the company, de-duplicated on (title, url) so a
    role imported twice shows once."""
    seen, choices = set(), []
    openings = JobOpening.query.filter_by(company_id=company.id).all()
    # Visit the best-scored, then newest, copy of each role first so that's
    # the one that survives de-duplication.
    openings.sort(key=lambda o: (-(o.relevance_score or -1), -o.created_at.timestamp()))
    for opening in openings:
        key = ((opening.title or "").strip().lower(), (opening.url or "").strip().lower())
        if key in seen:
            continue
        seen.add(key)
        choices.append(opening)
    # Manual roles first (the user added them on purpose), then by fit.
    choices.sort(key=lambda o: (not o.is_manual, -(o.relevance_score or -1), -o.created_at.timestamp()))
    return choices


@companies_bp.route("/<int:company_id>")
def detail(company_id):
    company = db.session.get(Company, company_id) or abort(404)
    runs = company.runs
    batches = company.batches
    active = _active_batch(company)

    contacts = sorted(
        company.contacts,
        key=lambda c: (-c.first_surfaced_run_id, (c.display_name or "").lower()),
    )
    contacts_by_run = {}
    for contact in company.contacts:
        contacts_by_run.setdefault(contact.first_surfaced_run_id, []).append(contact)

    roles = _role_choices(company)
    preselected = None
    if runs and runs[0].best_opening is not None:
        best = runs[0].best_opening
        preselected = next((r.id for r in roles if r.title == best.title and r.url == best.url), None)

    others = Company.query.filter(Company.id != company.id).order_by(Company.name.asc()).all()
    return render_template(
        "companies/detail.html",
        company=company,
        runs=runs,
        batches=batches,
        active=active,
        contacts=contacts,
        contacts_by_run=contacts_by_run,
        roles=roles,
        preselected_role_id=preselected,
        other_companies=others,
        highlight_run=request.args.get("run", type=int),
        highlight_batch=request.args.get("batch", type=int),
        warn_above=config.BATCH_WARN_ABOVE,
        tones=drafting.TONES,
    )


@companies_bp.route("/<int:company_id>/status")
def job_status(company_id):
    company = db.session.get(Company, company_id) or abort(404)
    active = _active_batch(company)
    counts = {}
    if active is not None:
        counts = {
            "selected": active.contacts_selected,
            "emails": active.emails_found,
            "drafts": active.drafts_created,
        }
    return jsonify(
        {
            "active": active is not None,
            "id": active.id if active else None,
            "status": active.status if active else None,
            "counts": counts,
        }
    )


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
        search_run_id=None,
        source="manual",
        title=title[:500],
        url=url or None,
        description_snippet=description or None,
        source_board=ats_name(url) if url else "Added by you",
    )
    db.session.add(opening)
    db.session.commit()
    flash(f"Added \"{opening.title}\" as a role.", "info")
    return redirect(url_for("companies.detail", company_id=company.id, role=opening.id))


@companies_bp.route("/<int:company_id>/draft-email-preview")
def draft_email_preview(company_id):
    """What a batch would draft with the generic (non-AI-personalized)
    persuasion line - the starting point the "Use a generic persuasion
    line" checkbox lets you edit before it's used for the whole batch."""
    company = db.session.get(Company, company_id) or abort(404)
    profile = ResumeProfile.get_or_create()
    if not profile.is_filled_in:
        return jsonify({"error": "Your resume profile is empty - fill it in on the Settings page first."}), 400

    opening = None
    opening_id = request.args.get("opening_id", type=int)
    if opening_id:
        opening = db.session.get(JobOpening, opening_id)
        if opening is None or opening.company_id != company.id:
            opening = None
    opening_dict = None
    if opening is not None:
        opening_dict = {"title": opening.title, "url": opening.url, "location": opening.location, "description_snippet": opening.description_snippet}

    tone = request.args.get("tone") or "direct"
    if tone not in drafting.TONES:
        tone = "direct"

    try:
        draft = drafting.draft_role_email(
            profile.to_dict(), {"name": company.name, "domain": company.domain}, opening_dict,
            tone=tone, use_generic_persuasion=True,
        )
    except Exception as exc:  # noqa: BLE001 - the generic path has no LLM call, but stay defensive
        return jsonify({"error": str(exc)}), 400
    return jsonify({"subject": draft["subject"], "body": draft["body_template"]})


@companies_bp.route("/<int:company_id>/draft-batches", methods=["POST"])
def create_batch(company_id):
    company = db.session.get(Company, company_id) or abort(404)
    contact_ids = []
    for raw in request.form.getlist("contact_ids"):
        try:
            contact_ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    valid_ids = {
        c.id for c in Contact.query.filter(Contact.company_id == company.id, Contact.id.in_(contact_ids)).all()
    } if contact_ids else set()
    contact_ids = [cid for cid in contact_ids if cid in valid_ids]
    if not contact_ids:
        flash("Tick at least one recruiter first.", "error")
        return redirect(url_for("companies.detail", company_id=company.id))

    if _active_batch(company) is not None:
        flash("A draft batch is already running for this company - wait for it to finish.", "error")
        return redirect(url_for("companies.detail", company_id=company.id))

    opening = None
    opening_id = request.form.get("opening_id", type=int)
    if opening_id:
        opening = db.session.get(JobOpening, opening_id)
        if opening is None or opening.company_id != company.id:
            flash("That role doesn't belong to this company.", "error")
            return redirect(url_for("companies.detail", company_id=company.id))

    tone = request.form.get("tone") or "direct"
    if tone not in drafting.TONES:
        tone = "direct"
    skip_persuasion = bool(request.form.get("skip_persuasion"))

    batch = DraftBatch(
        company_id=company.id,
        search_run_id=company.latest_run.id if company.latest_run else None,
        job_opening_id=opening.id if opening else None,
        contact_ids_json=json.dumps(contact_ids),
        contacts_selected=len(contact_ids),
        skip_tailoring=bool(request.form.get("skip_tailoring")),
        resume_only=bool(request.form.get("resume_only")),
        skip_persuasion=skip_persuasion,
        force_general_outreach=bool(request.form.get("force_general_outreach")) if opening else False,
        tone=tone,
        body_override=(request.form.get("body_override") or "").strip() or None if skip_persuasion else None,
    )
    db.session.add(batch)
    db.session.commit()
    return redirect(url_for("companies.detail", company_id=company.id, batch=batch.id) + f"#batch-{batch.id}")


@companies_bp.route("/<int:company_id>/batches/<int:batch_id>/resume.pdf")
def batch_resume(company_id, batch_id):
    batch = db.session.get(DraftBatch, batch_id) or abort(404)
    if batch.company_id != company_id or not batch.resume_file_path or not os.path.exists(batch.resume_file_path):
        abort(404)
    return send_file(batch.resume_file_path, mimetype="application/pdf", download_name=os.path.basename(batch.resume_file_path))


@companies_bp.route("/merge", methods=["POST"])
def merge():
    source_id = request.form.get("source_company_id", type=int)
    target_id = request.form.get("target_company_id", type=int)
    if not source_id or not target_id or source_id == target_id:
        flash("Pick a different company to merge into.", "error")
        return redirect(url_for("companies.detail", company_id=source_id or target_id or 0))
    source = db.session.get(Company, source_id) or abort(404)
    if _active_batch(source) is not None:
        flash("Wait for the running job to finish before merging.", "error")
        return redirect(url_for("companies.detail", company_id=source_id))
    try:
        target = dedupe.merge_companies(source_id, target_id)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("companies.detail", company_id=source_id))
    flash(f"Merged into {target.name}.", "info")
    return redirect(url_for("companies.detail", company_id=target.id))
