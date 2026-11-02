"""Spreadsheet import: you supply company + opening link + recruiter name +
email; the app fetches the posting, tailors, drafts.

Two steps so nothing is created from a mis-read sheet: upload -> preview the
groups it found (and the rows it will skip) -> confirm. The preview carries
the parsed rows in a hidden field, so there's no server-side upload state.
"""
import json

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for

from ats_boards import ats_name
from db import db
from models import RUN_COMPLETED, Company, Contact, DraftBatch, JobOpening, ResumeProfile, SearchRun
from services import dedupe, drafting, import_sheet, resume_library
from services.import_sheet import Row

imports_bp = Blueprint("imports", __name__, url_prefix="/import")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@imports_bp.route("")
def index():
    return render_template("imports/import.html")


@imports_bp.route("/preview", methods=["POST"])
def preview():
    upload = request.files.get("sheet")
    pasted = (request.form.get("csv_text") or "").strip()
    if upload and upload.filename:
        data = upload.read()
        if len(data) > MAX_UPLOAD_BYTES:
            flash("That file is over 5 MB - export just the recruiter sheet.", "error")
            return redirect(url_for("imports.index"))
        filename = upload.filename
        parsed = import_sheet.parse_upload(filename, data)
    elif pasted:
        filename = "pasted rows"
        parsed = import_sheet.parse_csv_text(pasted)
    else:
        flash("Choose a .xlsx/.csv file or paste rows first.", "error")
        return redirect(url_for("imports.index"))

    if parsed.errors:
        for err in parsed.errors:
            flash(err, "error")
        return redirect(url_for("imports.index"))

    groups = import_sheet.group_rows(parsed.rows)
    if not groups:
        flash("No usable rows - every row is missing a company or a valid email.", "error")
        return render_template("imports/import.html", bad_rows=parsed.bad_rows)

    known = {}
    for group in groups:
        existing = dedupe.find_exact_company(group.company)
        known[group.company] = existing.name if existing else None

    payload = json.dumps([
        {"line": r.line, "company": r.company, "url": r.url, "name": r.name, "email": r.email, "title": r.title}
        for r in parsed.good_rows
    ])
    return render_template(
        "imports/preview.html",
        filename=filename,
        columns=parsed.columns,
        groups=groups,
        bad_rows=parsed.bad_rows,
        known=known,
        payload=payload,
        tones=drafting.TONES,
    )


@imports_bp.route("/draft-email-preview")
def draft_email_preview():
    """Same idea as companies.draft_email_preview, but for a group that
    hasn't been saved as a real Company/JobOpening yet - the preview page
    only offers this when there's exactly one group, so "company" and
    "title" unambiguously mean that one row's values."""
    profile = ResumeProfile.get_or_create()
    if not profile.is_filled_in:
        return jsonify({"error": "Your resume profile is empty - fill it in on the Settings page first."}), 400

    company_name = (request.args.get("company") or "").strip()
    if not company_name:
        return jsonify({"error": "No company to preview."}), 400
    title = (request.args.get("title") or "").strip()
    opening_dict = {"title": title} if title else None

    tone = request.args.get("tone") or "direct"
    if tone not in drafting.TONES:
        tone = "direct"

    try:
        draft = drafting.draft_role_email(
            profile.to_dict(), {"name": company_name, "domain": None}, opening_dict,
            tone=tone, use_generic_persuasion=True,
        )
    except Exception as exc:  # noqa: BLE001 - the generic path has no LLM call, but stay defensive
        return jsonify({"error": str(exc)}), 400
    return jsonify({"subject": draft["subject"], "body": draft["body_template"]})


@imports_bp.route("/confirm", methods=["POST"])
def confirm():
    filename = (request.form.get("filename") or "import")[:255]
    try:
        rows = [Row(**r) for r in json.loads(request.form.get("payload") or "[]")]
    except (ValueError, TypeError):
        flash("The preview data was malformed - upload the sheet again.", "error")
        return redirect(url_for("imports.index"))
    groups = import_sheet.group_rows(rows)
    if not groups:
        flash("Nothing to import.", "error")
        return redirect(url_for("imports.index"))

    tone = request.form.get("tone") or "direct"
    if tone not in drafting.TONES:
        tone = "direct"
    skip_persuasion = bool(request.form.get("skip_persuasion"))
    # A hand-edited body only makes sense when every batch this import
    # creates is about the same company/role - with more than one group,
    # applying one group's edited text to every other group's email would
    # mean literally mentioning the wrong company. The preview page only
    # shows the box for a single-group import, but guard it here too in
    # case of a stale form.
    body_override = None
    if skip_persuasion and len(groups) == 1:
        body_override = (request.form.get("body_override") or "").strip() or None
    batch_options = dict(
        skip_tailoring=bool(request.form.get("skip_tailoring")),
        resume_choice=resume_library.valid_choice(request.form.get("resume")),
        resume_only=bool(request.form.get("resume_only")),
        skip_persuasion=skip_persuasion,
        force_general_outreach=bool(request.form.get("force_general_outreach")),
        tone=tone,
        body_override=body_override,
    )

    created = []
    for group in groups:
        company = dedupe.find_exact_company(group.company)
        if company is None:
            company = Company(name=group.company, normalized_name=dedupe.normalize_company_name(group.company))
            db.session.add(company)
            db.session.flush()

        run = SearchRun(
            company_id=company.id, kind="import", query_text=filename, status=RUN_COMPLETED,
            contacts_found=len(group.contacts), openings_found=1 if group.url else 0,
        )
        run.finished_at = run.started_at
        db.session.add(run)
        db.session.flush()

        opening = None
        if group.url:
            opening = JobOpening.query.filter_by(company_id=company.id, url=group.url).first()
            if opening is None:
                opening = JobOpening(
                    search_run_id=run.id, company_id=company.id, source="import",
                    title=(group.title or f"Opening at {company.name}")[:500],
                    url=group.url, source_board=ats_name(group.url),
                )
                db.session.add(opening)
                db.session.flush()
            elif group.title and opening.title.startswith("Opening at "):
                opening.title = group.title[:500]

        contact_ids = []
        for person in group.contacts:
            contact = Contact.query.filter_by(company_id=company.id, email=person["email"]).first()
            if contact is None:
                first, last = import_sheet.split_name(person["name"])
                contact = Contact(
                    company_id=company.id, first_surfaced_run_id=run.id,
                    dedupe_key=f"email:{person['email']}",
                    first_name=first or None, last_name=last or None,
                    full_name=person["name"] or None,
                    email=person["email"], email_source="import", email_status="provided",
                )
                db.session.add(contact)
                db.session.flush()
            elif person["name"] and not contact.full_name:
                first, last = import_sheet.split_name(person["name"])
                contact.first_name, contact.last_name, contact.full_name = first or None, last or None, person["name"]
            contact_ids.append(contact.id)

        batch = DraftBatch(
            company_id=company.id, search_run_id=run.id,
            job_opening_id=opening.id if opening else None,
            contact_ids_json=json.dumps(contact_ids), contacts_selected=len(contact_ids),
            **batch_options,
        )
        db.session.add(batch)
        db.session.flush()
        created.append({"company": company, "opening": opening, "batch": batch, "contacts": len(contact_ids)})

    db.session.commit()
    return render_template("imports/result.html", created=created, filename=filename)
