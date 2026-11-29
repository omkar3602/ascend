"""DreamList inside Ascend (build plan red 2): the board of roles you apply to
by hand at your target companies, at /dreamlist. Everything on it was sent by
you; AutoApply's applications are in AutoApply. Its cards are the suite's
applications with channel "manual" (core/models.py); see board.py."""
from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

from apps.dreamlist import board, imports
from apps.dreamlist.models import NUDGE_AFTER_DAYS, STAGE_LABELS, STAGES
from core.db import db
from core.models import CHANNEL_MANUAL, Application
from core import settings
from core.web import app_url, ask

bp = Blueprint("dreamlist", __name__, template_folder="templates", static_folder="static",
               url_prefix="/dreamlist", static_url_path="/static")


TARGET_NOTE = "AutoApply skips every company on your target list, so everything on this board was sent by you."


def _card_or_404(card_id):
    card = db.session.get(Application, card_id)
    if card is None or card.channel != CHANNEL_MANUAL:
        abort(404)
    return card


def _wants_json():
    return request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With") == "fetch"


def _context():
    from datetime import datetime
    return {"active_app": "dreamlist", "target_note": TARGET_NOTE, "now_utc": datetime.utcnow(), "stages": STAGES, "stage_of": board.stage_of, "stage_labels": STAGE_LABELS, "nudge_days": NUDGE_AFTER_DAYS, "nudges_on": settings.get("dreamlist.nudge"),
            "nudge_due": board.nudge_due, "latest_resume": board.latest_resume, "resumes_of": board.resumes,
            "leads_at": lambda card: ask("leads_at_company", card.posting.company_id, default=None)
            if card.posting.company_id else []}


@bp.route("/")
def index():
    columns = board.columns()
    current = board.stage_of(request.args.get("stage"))
    return render_template("dreamlist/board.html", columns=columns, current=current,
                           target_count=len(imports.targets()), inbox=_inbox(), **_context())


def _inbox():
    """Duet's daily openings (Red 1b): where they come from and the last check, or None while it's off."""
    from core import github_inbox
    from apps.dreamlist import inbox
    if not github_inbox.configured():
        return None
    return {"repo": github_inbox.repo(), "at": github_inbox.check_time_label(), "last": inbox.status()}


# --- red 1: the target list and the daily openings file ----------------------

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _upload():
    file = request.files.get("file")
    if not file or not file.filename:
        raise imports.SheetError("Choose a file first.")
    data = file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise imports.SheetError("That file is over 5 MB.")
    return file.filename, data


@bp.route("/targets")
def targets():
    return render_template("dreamlist/targets.html", targets=imports.targets(), report=None, **_context())


@bp.route("/targets", methods=["POST"])
def add_targets():
    """Upload the list (company, careers_url, notes) or add one company by hand."""
    report = None
    try:
        if request.files.get("file"):
            report = imports.import_targets(*_upload())
        else:
            name = " ".join((request.form.get("company") or "").split())
            if not name:
                raise imports.SheetError("Give the company a name.")
            careers = (request.form.get("careers_url") or "").strip()
            if careers and not careers.lower().startswith(("http://", "https://")):
                careers = f"https://{careers}"
            imports.add_target(name, careers, (request.form.get("notes") or "").strip())
            flash(f"{name} is on your target list. AutoApply will skip it from its next pass.", "info")
        db.session.commit()
    except imports.SheetError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return render_template("dreamlist/targets.html", targets=imports.targets(), report=report, **_context())


@bp.route("/targets/<int:company_id>/remove", methods=["POST"])
def remove_target(company_id):
    from core.models import Company

    company = db.session.get(Company, company_id) or abort(404)
    company.is_target = False
    db.session.commit()
    flash(f"{company.name} is off your target list: AutoApply may apply there again.", "info")
    return redirect(url_for("dreamlist.targets"))


@bp.route("/import", methods=["GET", "POST"])
def import_openings():
    """A day's openings at your target companies (company, role, location, link, date posted)."""
    report = None
    if request.method == "POST":
        try:
            report = imports.import_openings(*_upload())
            db.session.commit()
        except imports.SheetError as exc:
            db.session.rollback()
            flash(str(exc), "error")
    return render_template("dreamlist/import.html", report=report, target_count=len(imports.targets()), **_context())


@bp.route("/openings", methods=["POST"])
def add_opening():
    company = " ".join((request.form.get("company") or "").split())
    title = " ".join((request.form.get("title") or "").split())
    url = (request.form.get("url") or "").strip()
    if not company or not title:
        flash("An opening needs a company and a role.", "error")
        return redirect(url_for("dreamlist.index"))
    if url and not url.lower().startswith(("http://", "https://")):
        flash("The link should start with http:// or https://.", "error")
        return redirect(url_for("dreamlist.index"))
    card, created = board.add_opening(company, title, url, (request.form.get("location") or "").strip(),
                                      (request.form.get("description") or "").strip())
    db.session.commit()
    flash(f"Saved {title} at {company}." if created else f"{title} at {company} is already on the board.", "info")
    return redirect(url_for("dreamlist.card", card_id=card.id))


@bp.route("/cards/<int:card_id>")
def card(card_id):
    card = _card_or_404(card_id)
    return render_template("dreamlist/card.html", card=card, resumes=board.resumes(card), **_context())


@bp.route("/cards/<int:card_id>/stage", methods=["POST"])
def set_stage(card_id):
    card = _card_or_404(card_id)
    stage = request.form.get("stage") or (request.get_json(silent=True) or {}).get("stage")
    if stage not in STAGE_LABELS:
        return (jsonify({"ok": False, "message": "Unknown stage."}), 400) if _wants_json() else abort(400)
    if stage == "applied":
        board.mark_applied(card)
    else:
        board.move(card, stage)
    db.session.commit()
    if _wants_json():
        return jsonify({"ok": True, "stage": board.stage_of(card.status)})
    return redirect(request.form.get("next") or url_for("dreamlist.index", stage=card.status))


@bp.route("/cards/<int:card_id>/tailor", methods=["POST"])
def tailor(card_id):
    """Tailor resume: TailorKit opens with the job filled in. The card stays under To apply (#98)
    and shows the run once there is one."""
    card = _card_or_404(card_id)
    target = app_url("tailorkit.index", posting=card.posting_id)
    if target is None:
        flash("TailorKit isn't running.", "error")
        return redirect(url_for("dreamlist.card", card_id=card.id))
    return redirect(target)


@bp.route("/cards/<int:card_id>/applied", methods=["POST"])
def applied(card_id):
    card = _card_or_404(card_id)
    board.mark_applied(card)
    db.session.commit()
    flash(f"Applied to {card.posting.title} at {card.posting.company_name}." +
          (" The tailored resume is attached." if card.resume_version_id else ""), "info")
    return redirect(request.form.get("next") or url_for("dreamlist.index", stage="applied"))


@bp.route("/cards/<int:card_id>/referral", methods=["POST"])
def referral(card_id):
    """Pick the LeadPursuit lead who referred you (or none)."""
    card = _card_or_404(card_id)
    chosen = request.form.get("contact_id", type=int)
    leads = ask("leads_at_company", card.posting.company_id, default=[]) if card.posting.company_id else []
    match = next((lead for lead in leads if lead["id"] == chosen), None)
    card.referral_contact_id = match["id"] if match else None
    card.referral_name = match["name"] if match else None
    db.session.commit()
    return redirect(url_for("dreamlist.card", card_id=card.id))


@bp.route("/cards/<int:card_id>/note", methods=["POST"])
def note(card_id):
    card = _card_or_404(card_id)
    text = (request.form.get("text") or "").strip()
    if text:
        board.add_note(card, text)
        db.session.commit()
    return redirect(url_for("dreamlist.card", card_id=card.id))


@bp.route("/cards/<int:card_id>/delete", methods=["POST"])
def delete(card_id):
    card = _card_or_404(card_id)
    title = card.posting.title
    board.delete(card)
    db.session.commit()
    flash(f"Removed {title}.", "info")
    return redirect(url_for("dreamlist.index"))


def init_app(app, background):
    app.register_blueprint(bp)
    from apps.dreamlist import clip      # the Chrome extension's side (Red 1c, #39)
    app.register_blueprint(clip.bp)
    # How its pages are named in another page's "←" link (#45).
    from core import web as core_web
    core_web.back_label(app, "dreamlist.card", lambda card_id: getattr(getattr(db.session.get(Application, card_id), "posting", None), "company_name", None))
    core_web.back_label(app, "dreamlist.targets", "Target companies")
    core_web.back_label(app, "dreamlist.index", "DreamList")

    if background:
        # Red 1b (#40): Duet's daily openings, read once a day after its 9 AM run.
        import os
        from zoneinfo import ZoneInfo
        from core import github_inbox
        from core.daily import DailyJob
        from apps.dreamlist import inbox
        if github_inbox.configured():
            hour, minute = github_inbox.check_time()
            DailyJob("openings inbox", hour=hour, minute=minute, tz=ZoneInfo(os.environ.get("TZ", "America/New_York")),
                     state_file=os.path.join(app.instance_path, "dreamlist_daily_jobs.json"), job=inbox.check).start(app)
        else:
            app.logger.info("[openings inbox] off: set LEADS_INBOX_REPO and LEADS_INBOX_TOKEN in .env to turn it on")

    @app.template_filter("ats_label")
    def ats_label(url):
        from core import ats

        label = ats.board_name(url)
        return "own careers site" if label == ats.UNKNOWN else label

    @app.template_filter("dl_datetime")
    def dl_datetime(value):
        from datetime import timezone
        from zoneinfo import ZoneInfo

        if value is None:
            return ""
        return value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/New_York")).strftime("%b %-d, %-I:%M %p")

    @app.template_filter("dl_date")
    def dl_date(value):
        from datetime import timezone
        from zoneinfo import ZoneInfo

        if value is None:
            return ""
        return value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/New_York")).strftime("%b %-d")
