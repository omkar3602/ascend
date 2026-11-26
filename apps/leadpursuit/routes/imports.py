"""Spreadsheet import: a company per row (and optionally recruiter name, email,
LinkedIn profile, role title and opening link). The first sheet of an .xlsx is read.

Two steps so nothing is filed from a mis-read sheet: upload -> preview the
groups it found (and the rows it will skip) -> confirm, which files the rows in
Discover under a day (today by default). Discover's Keep puts them on the board
(services/add_to_board.py). The preview carries the parsed rows in a hidden
field, so there's no server-side upload state.
"""
import json

from flask import Blueprint, flash, redirect, render_template, request, url_for

from datetime import date

from apps.leadpursuit.db import db
from apps.leadpursuit.services import dedupe, discover, import_sheet
from apps.leadpursuit.services.import_sheet import Row

imports_bp = Blueprint("imports", __name__, url_prefix="/import")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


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
        today=date.today().isoformat(),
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

    day = discover.parse_day(request.form.get("day"))
    run, added, already = discover.add_rows(rows, day, filename)
    db.session.commit()
    parts = [f"{added} new {'row' if added == 1 else 'rows'}"] + ([f"{already} already there"] if already else [])
    flash(f"{' · '.join(parts)} in Discover for {day:%a, %b %-d} from {filename}. Keep puts a lead on the board.", "info")
    return redirect(url_for("discover.index", day=day.isoformat()))
