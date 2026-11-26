"""AutoApply inside Ascend: its pages at / (swipe, history, jobs, push,
settings), its static files at /static, its database setup and its
background threads. The root app.py calls init_app()."""

from datetime import timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, redirect, send_from_directory, url_for

from apps.autoapply import config as cfg
from apps.autoapply import db_upgrade
from apps.autoapply.automation.auto_apply_schedule import start_auto_apply_schedule
from apps.autoapply.automation.reminders import start_daily_reminder
from apps.autoapply.automation.tasks import start_apply_worker
from apps.autoapply.db import BIND, db
from apps.autoapply.routes import register_blueprints
from apps.autoapply.scrapers import SOURCES

DEFAULT_SOURCE = next(iter(SOURCES))
DISPLAY_TZ = ZoneInfo("America/New_York")

# Templates are under templates/autoapply/. Static files stay at /static, so the
# service worker's cached URLs and the installed app's manifest keep working.
bp = Blueprint("autoapply", __name__, template_folder="templates", static_folder="static", static_url_path="/static")


@bp.route("/")
def index():
    return redirect(url_for("swipe.swipe"))


@bp.route("/sw.js")
def service_worker():
    # Served from the root, not /static/sw.js, so its default scope is
    # "/" (the whole site) instead of just "/static/" - a service
    # worker's scope defaults to its own directory, and without this it
    # never controls real pages, so navigator.serviceWorker.ready would
    # never resolve on them (push subscribe/unsubscribe depend on it).
    return send_from_directory(bp.static_folder, "sw.js", mimetype="application/javascript")


def init_app(app, background):
    """background=False builds AutoApply without starting any worker thread -
    for tests and one-off tools."""
    with app.app_context():
        db.create_all(bind_key=BIND)
        db_upgrade.upgrade(db.engines[BIND])

    app.register_blueprint(bp)
    register_blueprints(app)

    # A plist without DRY_RUN=false silently stops real applying, so say which
    # mode this process is in every time it starts.
    app.logger.info("[autoapply] DRY_RUN=%s (%s)", str(cfg.DRY_RUN).lower(),
                    "report only, nothing is applied" if cfg.DRY_RUN else "LIVE: applications are submitted")

    if background:
        start_apply_worker(app)
        start_daily_reminder(app)
        # Back on (Stage 5, 2026-11-25) with DRY_RUN on by default: it reports, it doesn't apply.
        start_auto_apply_schedule(app)

    @app.context_processor
    def inject_sources():
        return {"nav_sources": SOURCES, "default_source": DEFAULT_SOURCE}

    @app.template_filter("local_dt")
    def local_dt(value, fmt="%Y-%m-%d %H:%M"):
        # Columns are stored as naive UTC (datetime.utcnow()); attach that
        # before converting, or astimezone() would assume local time instead.
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc).astimezone(DISPLAY_TZ).strftime(fmt)

