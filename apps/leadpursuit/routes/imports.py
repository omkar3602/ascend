"""Spreadsheet import: a company per row (and optionally recruiter name, email,
LinkedIn profile, role title and opening link) per row, added to the board as leads.

Two steps so nothing is created from a mis-read sheet: upload -> preview the
groups it found (and the rows it will skip) -> confirm. The preview carries
the parsed rows in a hidden field, so there's no server-side upload state.
"""
import json

from flask import Blueprint, flash, redirect, render_template, request, url_for

from apps.leadpursuit.ats_boards import ats_name
from apps.leadpursuit.db import db
from apps.leadpursuit.models import RUN_COMPLETED, Company, Contact, JobOpening, SearchRun
from apps.leadpursuit.services import dedupe, import_sheet
from apps.leadpursuit.routes.leads import _dedupe_key
from apps.leadpursuit.services.import_sheet import Row

imports_bp = Blueprint("imports", __name__, url_prefix="/import")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _find_contact(company, person):
    """The company's existing person with this email or LinkedIn link, or - for
    someone with neither - the same name."""
    query = Contact.query.filter_by(company_id=company.id)
    if person["email"]:
        found = query.filter(Contact.email == person["email"]).first()
        if found:
            return found
    if person["linkedin"]:
        found = query.filter(db.func.lower(Contact.linkedin_url) == person["linkedin"].lower()).first()
        if found:
            return found
    if not (person["email"] or person["linkedin"]):
        return query.filter(db.func.lower(Contact.full_name) == person["name"].lower()).first()
    return None


@imports_bp.route("")
def index():
    return render_template("leadpursuit/imports/import.html")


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
        flash("No usable rows - every row is missing a company, or has an invalid email or LinkedIn link.", "error")
        return render_template("leadpursuit/imports/import.html", bad_rows=parsed.bad_rows)

    known = {}
    for group in groups:
        existing = dedupe.find_exact_company(group.company)
        known[group.company] = existing.name if existing else None

    payload = json.dumps([
        {"line": r.line, "company": r.company, "url": r.url, "name": r.name, "email": r.email, "title": r.title, "linkedin": r.linkedin, "person_title": r.person_title}
        for r in parsed.good_rows
    ])
    return render_template(
        "leadpursuit/imports/preview.html",
        filename=filename,
        columns=parsed.columns,
        groups=groups,
        bad_rows=parsed.bad_rows,
        known=known,
        payload=payload,
    )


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

    created = []
    for group in groups:
        company = dedupe.find_exact_company(group.company)
        if company is None:
            company = Company(name=group.company, normalized_name=dedupe.normalize_company_name(group.company))
            db.session.add(company)
            db.session.flush()

        has_opening = bool(group.url or group.title)
        run = SearchRun(
            company_id=company.id, kind="import", query_text=filename, status=RUN_COMPLETED,
            contacts_found=len(group.contacts), openings_found=1 if has_opening else 0,
        )
        run.finished_at = run.started_at
        db.session.add(run)
        db.session.flush()

        opening = None
        if has_opening:
            if group.url:
                opening = JobOpening.query.filter_by(company_id=company.id, url=group.url).first()
            else:   # a role name with no link: one opening per company + title
                opening = JobOpening.query.filter(
                    JobOpening.company_id == company.id, JobOpening.url.is_(None),
                    db.func.lower(JobOpening.title) == group.title.lower()).first()
            if opening is None:
                opening = JobOpening(
                    search_run_id=run.id, company_id=company.id, source="import",
                    title=(group.title or f"Opening at {company.name}")[:500],
                    url=group.url or None, source_board=ats_name(group.url) if group.url else None,
                )
                db.session.add(opening)
                db.session.flush()
            elif group.title and opening.title.startswith("Opening at "):
                opening.title = group.title[:500]

        contact_ids = []
        for person in group.contacts:
            contact = _find_contact(company, person)
            if contact is None:
                first, last = import_sheet.split_name(person["name"])
                contact = Contact(
                    company_id=company.id, first_surfaced_run_id=run.id,
                    dedupe_key=_dedupe_key(person["name"], person["email"], person["linkedin"]),
                    first_name=first or None, last_name=last or None,
                    full_name=person["name"] or None, title=person.get("title") or None,
                    email=person["email"] or None, linkedin_url=person["linkedin"] or None,
                    email_source="import" if person["email"] else None,
                    email_status="provided" if person["email"] else None,
                    via=("both" if person["email"] and person["linkedin"]
                         else "email" if person["email"] else "linkedin" if person["linkedin"] else None),
                )
                db.session.add(contact)
                db.session.flush()
            else:
                if person["name"] and not contact.full_name:
                    first, last = import_sheet.split_name(person["name"])
                    contact.first_name, contact.last_name, contact.full_name = first or None, last or None, person["name"]
                if person.get("title") and not contact.title:
                    contact.title = person["title"][:255]
                if person["email"] and not contact.email:
                    contact.email, contact.email_source, contact.email_status = person["email"], "import", "provided"
                if person["linkedin"] and not contact.linkedin_url:
                    contact.linkedin_url = person["linkedin"]
            contact_ids.append(contact.id)

        created.append((company, len(contact_ids)))

    db.session.commit()
    people = sum(n for _, n in created)
    flash(f"Added {people} {'person' if people == 1 else 'people'} at {len(created)} "
          f"compan{'y' if len(created) == 1 else 'ies'} from {filename} - they're under To reach out.", "info")
    return redirect(url_for("leads.board"))
