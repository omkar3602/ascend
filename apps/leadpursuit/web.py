"""LeadPursuit inside Ascend: its pages under /leads, its static files at
/leads/static. Its tables are created and changed only by migrations/
(Flask-Migrate). The root app.py calls init_app()."""
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, redirect, url_for

from apps.leadpursuit import config
from apps.leadpursuit.db import BIND, db
from apps.leadpursuit.services import follow_ups
from apps.leadpursuit.routes import PREFIX, register_blueprints
from core.daily import DailyJob
from core.db import enforce_foreign_keys

DISPLAY_TZ = ZoneInfo(os.environ.get("TZ", "America/New_York"))

# Templates are under templates/leadpursuit/.
bp = Blueprint("leadpursuit", __name__, template_folder="templates", static_folder="static",
               url_prefix=PREFIX, static_url_path="/static")


@bp.route("/")
def board_with_slash():
    # The board is /leads; keep /leads/ (an old bookmark, or Tailscale's own
    # redirect) working too.
    return redirect(url_for("leads.board"))


def init_app(app, background):
    # The schema is managed by migrations/ (flask db upgrade), not at startup.
    with app.app_context():
        enforce_foreign_keys(db.engines[BIND])

    app.register_blueprint(bp)
    register_blueprints(app)

    if background:
        # The morning follow-up reminder, through the suite's push (core/push.py).
        DailyJob("follow-up reminder", hour=follow_ups.REMINDER_HOUR, minute=follow_ups.REMINDER_MINUTE,
                 tz=DISPLAY_TZ, state_file=os.path.join(config.INSTANCE_DIR, "daily_jobs.json"),
                 job=follow_ups.send_reminder).start(app)

    # Named leads_local_dt because AutoApply's local_dt (a different format) is
    # registered on the same app.
    @app.template_filter("leads_local_dt")
    def local_dt(value, fmt="%b %-d, %Y %-I:%M %p"):
        # Columns are stored as naive UTC; attach that before converting.
        if value is None:
            return ""
        return value.replace(tzinfo=timezone.utc).astimezone(DISPLAY_TZ).strftime(fmt)

    @app.template_filter("local_date")
    def local_date(value):
        return local_dt(value, "%b %-d, %Y")

    @app.template_filter("local_iso_date")
    def local_iso_date(value):
        return local_dt(value, "%Y-%m-%d")

    @app.template_filter("timeago")
    def timeago(value):
        if value is None:
            return ""
        delta = datetime.utcnow() - value
        seconds = int(delta.total_seconds())
        if seconds < 60:
            return "just now"
        if seconds < 3600:
            return f"{seconds // 60}m ago"
        if seconds < 86400:
            return f"{seconds // 3600}h ago"
        if seconds < 86400 * 7:
            return f"{seconds // 86400}d ago"
        return local_dt(value, "%b %-d")
