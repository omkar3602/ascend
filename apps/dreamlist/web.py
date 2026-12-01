"""DreamList inside Ascend (build plan red 2): Applications, the board of roles you apply to
by hand at your target companies, and Discover (#112), at /dreamlist. Everything on the board was sent by
you; AutoApply's applications are in AutoApply. Its cards are the suite's
applications with channel "manual" (core/models.py); see board.py."""
from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

from apps.dreamlist import board, discover, imports
from apps.dreamlist.models import NUDGE_AFTER_DAYS, STAGE_LABELS, STAGES
from core.db import db
from core.models import CHANNEL_MANUAL, Application
from core import settings
from core.web import app_url, ask

bp = Blueprint("dreamlist", __name__, template_folder="templates", static_folder="static",
               url_prefix="/dreamlist", static_url_path="/static")


TARGET_NOTE = "AutoApply skips every company on your target list, so everything in Applications was sent by you."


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


def _as_link(card):
    return card and {"url": url_for("dreamlist.card", card_id=card.id), "stage": STAGE_LABELS[board.stage_of(card.status)]}


def find_cards(company_ids):
    """For other apps: a function (company_id, title, url) -> {url, stage} of that opening's card, or None."""
    find = board.finder(company_ids)
    return lambda *opening: _as_link(find(*opening))


def add_from_another_app(company, title, url="", location="", description="", posted_at=None):
    """For other apps: put an opening under To apply, unless it's already a card. Doesn't touch the target
    list. Returns ({url, stage}, created); the caller commits."""
    card = board.finder([company.id])(company.id, title, url)
    created = card is None
    if created:
        card, created = board.add_opening(company.name, title, url or "", location or "", description or "", posted_at)
        db.session.flush()
    return _as_link(card), created


@bp.route("/")
def index():
    columns = board.columns()
    current = board.stage_of(request.args.get("stage"))
    return render_template("dreamlist/board.html", columns=columns, current=current,
                           target_count=len(imports.targets()), **_context())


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


# --- Discover (#112): openings wait here for Keep or Dismiss, as in LeadPursuit ---

SKIPPED_SHOWN = 5


@bp.route("/discover")
def discover_page():
    from datetime import date
    days = discover.days()
    day = discover.parse_day(request.args.get("day"), default=days[0][0]) if days else None
    return render_template("dreamlist/discover.html", days=days, day=day, openings=discover.openings(day) if days else [],
                           inbox=_inbox(), open_import=bool(request.args.get("import")) or not days,
                           today=date.today().isoformat(), target_count=len(imports.targets()), **_context())


@bp.route("/import")
def old_import():   # where Import openings was before #112
    return redirect(url_for("dreamlist.discover_page", **{"import": 1}))


def _skipped(skipped):
    shown = "; ".join(f"{label}: {why}" for label, why in skipped[:SKIPPED_SHOWN])
    more = f" (and {len(skipped) - SKIPPED_SHOWN} more)" if len(skipped) > SKIPPED_SHOWN else ""
    return f"Skipped {len(skipped)} {'row' if len(skipped) == 1 else 'rows'} - {shown}{more}."


@bp.route("/discover/import", methods=["POST"])
def import_openings():
    """A day's openings at your target companies (company, role, location, link, date posted): a file or pasted rows."""
    retry = redirect(url_for("dreamlist.discover_page", **{"import": 1}))
    day = discover.parse_day(request.form.get("day"))
    pasted = (request.form.get("csv_text") or "").strip()
    try:
        if pasted and not (request.files.get("file") and request.files["file"].filename):
            filename, data = "pasted.csv", pasted.encode()
        else:
            filename, data = _upload()
        report = imports.import_openings(filename, data, day)
        db.session.commit()
    except imports.SheetError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return retry
    if not (report.added or report.already):
        flash("No usable openings in that sheet.", "error")
    else:
        parts = [f"{len(report.added)} new {'opening' if len(report.added) == 1 else 'openings'}"]
        parts += [f"{len(report.already)} already there"] if report.already else []
        flash(f"{' · '.join(parts)} for {day:%a, %b %-d} from {'pasted rows' if filename == 'pasted.csv' else filename}. "
              "Keep puts an opening in Applications.", "info")
    if report.skipped:
        flash(_skipped(report.skipped), "error")
    return redirect(url_for("dreamlist.discover_page", day=day.isoformat())) if report.added else retry


@bp.route("/discover/decide", methods=["POST"])
def decide():
    """action is keep:<id>, dismiss:<id> or restore:<id> for one opening, or
    keep-selected / dismiss-selected for the ticked ones (ids)."""
    from apps.dreamlist.models import DiscoveredOpening
    verb, _, one = (request.form.get("action") or "").partition(":")
    handlers = {"keep": discover.keep, "dismiss": discover.dismiss, "restore": discover.restore,
                "keep-selected": discover.keep, "dismiss-selected": discover.dismiss}
    if verb not in handlers:
        abort(400)
    ids = [int(i) for i in ([one] if one else request.form.getlist("ids")) if i.isdigit()]
    chosen = DiscoveredOpening.query.filter(DiscoveredOpening.id.in_(ids)).order_by(DiscoveredOpening.id).all()
    if not chosen:
        flash("Tick at least one opening first." if verb.endswith("-selected") else "That opening is gone.", "error")
        return redirect(url_for("dreamlist.discover_page", day=discover.parse_day(request.form.get("day")).isoformat()))
    for opening in chosen:
        handlers[verb](opening)
    db.session.commit()
    if verb.startswith("keep"):
        n = len(chosen)
        flash(f"Kept {n} {'opening' if n == 1 else 'openings'}: {'it is' if n == 1 else 'they are'} in Applications under To apply.", "info")
    return redirect(url_for("dreamlist.discover_page", day=chosen[0].day.isoformat()))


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
    flash(f"Saved {title} at {company}." if created else f"{title} at {company} is already in Applications.", "info")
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
    flash(f"Applied to {card.posting.title} at {card.posting.company_label}." +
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
    # What DreamList offers the other apps (LeadPursuit's openings, #131).
    core_web.provide(app, "dreamlist_cards", find_cards)
    core_web.provide(app, "add_to_dreamlist", add_from_another_app)
    core_web.back_label(app, "dreamlist.card", lambda card_id: getattr(getattr(db.session.get(Application, card_id), "posting", None), "company_label", None))
    core_web.back_label(app, "dreamlist.targets", "Target companies")
    core_web.back_label(app, "dreamlist.discover_page", "Discover")
    core_web.back_label(app, "dreamlist.index", "DreamList")

    if background:
        # Red 1b (#40): Duet's daily openings, read once each weekday after its 9 AM run.
        import os
        from zoneinfo import ZoneInfo
        from core import github_inbox
        from core.daily import DailyJob
        from apps.dreamlist import inbox
        if github_inbox.configured():
            hour, minute = github_inbox.check_time()
            DailyJob("openings inbox", hour=hour, minute=minute, tz=ZoneInfo(os.environ.get("TZ", "America/New_York")),
                     state_file=os.path.join(app.instance_path, "dreamlist_daily_jobs.json"), job=inbox.check, weekdays_only=True).start(app)   # #109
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
