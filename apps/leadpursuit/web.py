"""LeadPursuit inside Ascend: its pages under /leadpursuit, its static files at
/leadpursuit/static. Its tables are created and changed only by migrations/
(Flask-Migrate). The root app.py calls init_app()."""
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, redirect, url_for

from apps.leadpursuit import config
from apps.leadpursuit.services import discover, follow_ups, inbox
from apps.leadpursuit.routes import PREFIX, register_blueprints
from core import web as core_web
from core import github_inbox
from core.daily import DailyJob

DISPLAY_TZ = ZoneInfo(os.environ.get("TZ", "America/New_York"))

# Templates are under templates/leadpursuit/.
bp = Blueprint("leadpursuit", __name__, template_folder="templates", static_folder="static",
               url_prefix=PREFIX, static_url_path="/static")


@bp.route("/")
def board_with_slash():
    # The board is /leadpursuit; keep /leadpursuit/ working too.
    return redirect(url_for("leads.board"))


def _delete_dismissed(app):
    start_of_today = datetime.now(DISPLAY_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    gone = discover.delete_dismissed(start_of_today.astimezone(timezone.utc).replace(tzinfo=None))
    app.logger.info("[dismissed cleanup] deleted %d dismissed %s", gone, "lead" if gone == 1 else "leads")


def init_app(app, background):
    # The schema is managed by migrations/ (flask db upgrade), not at startup.
    # What LeadPursuit offers the other apps (DreamList's referral picker).
    core_web.provide(app, "leads_at_company", leads_at_company)
    # And TailorKit's Reachout tab (red 3): who a lead is, and logging what you sent them.
    core_web.provide(app, "lead", lead_details)
    core_web.provide(app, "log_outreach", log_outreach)
    app.register_blueprint(bp)
    register_blueprints(app)
    # How its pages are named in another page's "←" link (#45).
    from apps.leadpursuit.db import db
    from apps.leadpursuit.models import Company, Contact
    core_web.back_label(app, "leads.lead", lambda contact_id: getattr(db.session.get(Contact, contact_id), "display_name", None))
    core_web.back_label(app, "companies.detail", lambda company_id: getattr(db.session.get(Company, company_id), "name", None))
    core_web.back_label(app, "leads.board", "Leads")
    core_web.back_label(app, "discover.index", "Discover")

    if background:
        state_file = os.path.join(config.INSTANCE_DIR, "daily_jobs.json")
        # The morning follow-up reminder, through the suite's push (core/push.py).
        DailyJob("follow-up reminder", hour=follow_ups.REMINDER_HOUR, minute=follow_ups.REMINDER_MINUTE,
                 tz=DISPLAY_TZ, state_file=state_file, job=follow_ups.send_reminder).start(app)
        # #67: after 11:59 PM, the day's dismissed leads are deleted for good.
        # Runs at midnight (or on waking, if the Mac slept through it) and only
        # takes rows dismissed before today began, so a late run spares today's.
        DailyJob("dismissed cleanup", hour=0, minute=0, tz=DISPLAY_TZ, state_file=state_file,
                 job=lambda: _delete_dismissed(app)).start(app)
        # Phase 4b: Claude Duet's daily file from the leads inbox repo, into Discover.
        # Once a day after Duet's 9 AM run (#41); a Mac asleep at that time
        # checks on waking, and every imported file is recorded, so none twice.
        if inbox.configured():
            hour, minute = github_inbox.check_time()
            DailyJob("leads inbox", hour=hour, minute=minute,
                     tz=DISPLAY_TZ, state_file=state_file, job=inbox.check).start(app)
        else:
            app.logger.info("[leads inbox] off: set LEADS_INBOX_REPO and LEADS_INBOX_TOKEN in .env to turn it on")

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


def leads_at_company(company_id):
    """The people you know at a company, for other apps: [{id, name, title, stage, url}]."""
    from apps.leadpursuit.models import Contact

    return [{"id": c.id, "name": c.display_name, "title": c.title, "stage": c.stage_label,
             "url": url_for("leads.lead", contact_id=c.id)}
            for c in Contact.query.filter_by(company_id=company_id).order_by(Contact.created_at)]


def lead_details(contact_id):
    """One lead, for other apps, or None: {id, name, title, company, company_id, url}."""
    from apps.leadpursuit.models import Contact
    from core.db import db

    c = db.session.get(Contact, contact_id) if contact_id else None
    if c is None:
        return None
    return {"id": c.id, "name": c.display_name, "title": c.title, "company": c.company.name, "company_id": c.company_id,
            "url": url_for("leads.lead", contact_id=c.id)}


def log_outreach(contact_id, channel, text):
    """Record a message you sent (from TailorKit's Reachout tab) as "You
    messaged them": the lead moves to Contacted with a follow-up date, as when
    you log it on the board. Returns the lead's name, or None if there's no such lead."""
    from datetime import datetime

    from apps.leadpursuit.models import ACT_OUTREACH, Contact
    from core.db import db

    c = db.session.get(Contact, contact_id) if contact_id else None
    if c is None:
        return None
    c.log_contact(ACT_OUTREACH, datetime.utcnow(), channel=channel if channel in ("linkedin", "email") else None, text=text)
    db.session.commit()
    return c.display_name
