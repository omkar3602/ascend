"""The Discover tab: each day's imported rows, kept onto the board or dismissed."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from apps.leadpursuit.db import db
from apps.leadpursuit.models import Candidate
from apps.leadpursuit.services import discover, inbox

discover_bp = Blueprint("discover", __name__, url_prefix="/discover")


def _inbox():
    """The leads inbox's last check (Phase 4b), or None while it's off."""
    return {"repo": inbox.config.LEADS_INBOX_REPO, "last": inbox.status()} if inbox.configured() else None


@discover_bp.route("")
def index():
    days = discover.days()
    if not days:
        return render_template("leadpursuit/discover/index.html", days=[], day=None, candidates=[], inbox=_inbox())
    day = discover.parse_day(request.args.get("day"), default=days[0][0])
    candidates = Candidate.query.filter(Candidate.day == day).order_by(Candidate.id).all()
    return render_template("leadpursuit/discover/index.html", days=days, day=day, candidates=candidates,
                           inbox=_inbox())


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
