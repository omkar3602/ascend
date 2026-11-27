"""DreamList inside Ascend (build plan red 2): the board of roles you apply to
by hand at your target companies, at /dreamlist. Everything on it was sent by
you; AutoApply's applications are in AutoApply. Its cards are the suite's
applications with channel "manual" (core/models.py); see board.py."""
from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

from apps.dreamlist import board
from apps.dreamlist.models import NUDGE_AFTER_DAYS, STAGE_LABELS, STAGES
from core.db import db
from core.models import CHANNEL_MANUAL, Application
from core.web import app_url, ask

bp = Blueprint("dreamlist", __name__, template_folder="templates", static_folder="static",
               url_prefix="/dreamlist", static_url_path="/static")


def _card_or_404(card_id):
    card = db.session.get(Application, card_id)
    if card is None or card.channel != CHANNEL_MANUAL:
        abort(404)
    return card


def _wants_json():
    return request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With") == "fetch"


def _context():
    from datetime import datetime
    return {"active_app": "dreamlist", "now_utc": datetime.utcnow(), "stages": STAGES, "stage_labels": STAGE_LABELS, "nudge_days": NUDGE_AFTER_DAYS,
            "nudge_due": board.nudge_due, "latest_resume": board.latest_resume,
            "leads_at": lambda card: ask("leads_at_company", card.posting.company_id, default=None)
            if card.posting.company_id else []}


@bp.route("/")
def index():
    columns = board.columns()
    current = request.args.get("stage") if request.args.get("stage") in STAGE_LABELS else "saved"
    return render_template("dreamlist/board.html", columns=columns, current=current, **_context())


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
        return jsonify({"ok": True, "stage": card.status})
    return redirect(request.form.get("next") or url_for("dreamlist.index", stage=card.status))


@bp.route("/cards/<int:card_id>/tailor", methods=["POST"])
def tailor(card_id):
    """Tailor resume: the card moves to Tailoring and TailorKit opens with the job filled in."""
    card = _card_or_404(card_id)
    target = app_url("tailorkit.index", posting=card.posting_id)
    if target is None:
        flash("TailorKit isn't running.", "error")
        return redirect(url_for("dreamlist.card", card_id=card.id))
    if card.status == "saved":
        board.move(card, "tailoring")
        db.session.commit()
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

    @app.template_filter("dl_date")
    def dl_date(value):
        from datetime import timezone
        from zoneinfo import ZoneInfo

        if value is None:
            return ""
        return value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/New_York")).strftime("%b %-d")
