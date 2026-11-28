"""The Discover tab: each day's imported rows, kept onto the board or dismissed.

Every batch of leads lands here: the leads inbox (Phase 4b) and Import a list,
a panel on this page (Phase 7, #36). An import goes straight in under the day
picked, with no preview page; Keep or Dismiss is the review. A sheet that can't
be read, or has no usable rows, is reported before anything is filed.
"""
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from apps.leadpursuit.db import db
from apps.leadpursuit.models import Candidate
from apps.leadpursuit.services import discover, import_sheet, inbox

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
SKIPPED_SHOWN = 5

discover_bp = Blueprint("discover", __name__, url_prefix="/discover")


def _inbox():
    """The leads inbox's last check (Phase 4b), or None while it's off."""
    if not inbox.configured():
        return None
    cfg = inbox.config
    at = f"{cfg.LEADS_INBOX_HOUR % 12 or 12}{f':{cfg.LEADS_INBOX_MINUTE:02d}' if cfg.LEADS_INBOX_MINUTE else ''} {'AM' if cfg.LEADS_INBOX_HOUR < 12 else 'PM'}"
    return {"repo": cfg.LEADS_INBOX_REPO, "last": inbox.status(), "at": at}


@discover_bp.route("")
def index():
    days = discover.days()
    page = {"inbox": _inbox(), "open_import": bool(request.args.get("import")) or not days,
            "today": date.today().isoformat()}
    if not days:
        return render_template("leadpursuit/discover/index.html", days=[], day=None, candidates=[], **page)
    day = discover.parse_day(request.args.get("day"), default=days[0][0])
    candidates = Candidate.query.filter(Candidate.day == day).order_by(Candidate.id).all()
    return render_template("leadpursuit/discover/index.html", days=days, day=day, candidates=candidates, **page)


def _skipped(bad_rows):
    shown = "; ".join(f"line {r.line}: {', '.join(r.problems)}" for r in bad_rows[:SKIPPED_SHOWN])
    more = f" (and {len(bad_rows) - SKIPPED_SHOWN} more)" if len(bad_rows) > SKIPPED_SHOWN else ""
    return f"Skipped {len(bad_rows)} {'row' if len(bad_rows) == 1 else 'rows'} - {shown}{more}."


@discover_bp.route("/import", methods=["POST"])
def import_list():
    """Import a list: a spreadsheet or pasted CSV rows, filed under a day."""
    retry = url_for("discover.index", **{"import": 1})
    upload = request.files.get("sheet")
    pasted = (request.form.get("csv_text") or "").strip()
    if upload and upload.filename:
        data = upload.read()
        if len(data) > MAX_UPLOAD_BYTES:
            flash("That file is over 5 MB - export just the recruiter sheet.", "error")
            return redirect(retry)
        filename, parsed = upload.filename, import_sheet.parse_upload(upload.filename, data)
    elif pasted:
        filename, parsed = "pasted rows", import_sheet.parse_csv_text(pasted)
    else:
        flash("Choose a .xlsx/.csv file or paste rows first.", "error")
        return redirect(retry)

    if parsed.errors:
        for err in parsed.errors:
            flash(err, "error")
        return redirect(retry)
    if not import_sheet.group_rows(parsed.good_rows):
        flash("No usable rows - every row is missing a company, or has an invalid email or LinkedIn link.", "error")
        if parsed.bad_rows:
            flash(_skipped(parsed.bad_rows), "error")
        return redirect(retry)

    day = discover.parse_day(request.form.get("day"))
    filename = filename[:255]
    _, added, already = discover.add_rows(parsed.good_rows, day, filename)
    db.session.commit()
    parts = [f"{added} new {'row' if added == 1 else 'rows'}"] + ([f"{already} already there"] if already else [])
    flash(f"{' · '.join(parts)} for {day:%a, %b %-d} from {filename}. Keep puts a lead on the board.", "info")
    if parsed.bad_rows:
        flash(_skipped(parsed.bad_rows), "error")
    return redirect(url_for("discover.index", day=day.isoformat()))


@discover_bp.route("/decide", methods=["POST"])
def decide():
    """action is keep:<id>, dismiss:<id> or restore:<id> for one row, or
    keep-selected / dismiss-selected for the ticked rows (ids)."""
    day = discover.parse_day(request.form.get("day"))
    action = request.form.get("action") or ""
    verb, _, one = action.partition(":")
    if verb not in ("keep", "dismiss", "restore", "keep-selected", "dismiss-selected"):
        abort(400)
    ids = [one] if one else request.form.getlist("ids")
    candidates = Candidate.query.filter(Candidate.id.in_([int(i) for i in ids if i.isdigit()])).all()
    if not candidates:
        flash("Tick at least one row first." if verb.endswith("-selected") else "That row is gone.", "error")
        return redirect(url_for("discover.index", day=day.isoformat()))
    if verb.startswith("keep"):
        discover.keep(candidates)
    else:
        handler = discover.restore if verb == "restore" else discover.dismiss
        for candidate in candidates:
            handler(candidate)
    db.session.commit()
    if verb.startswith("keep"):
        n = len(candidates)
        flash(f"Kept {n} {'lead' if n == 1 else 'leads'}: {'it is' if n == 1 else 'they are'} on the board under To reach out.", "info")
    return redirect(url_for("discover.index", day=candidates[0].day.isoformat()))
