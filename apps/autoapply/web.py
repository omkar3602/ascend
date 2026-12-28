"""AutoApply inside Ascend: its pages under /autoapply (/autoapply/swipe, /jobs, /history
and Swipe mode's own /settings), its static files at /autoapply/static and its background
threads, which only the worker starts. Its tables are created and changed only by
migrations/ (Flask-Migrate). The root app.py calls init_app()."""

from datetime import timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, redirect, url_for

from apps.autoapply import config as cfg
from apps.autoapply.automation.auto_apply_schedule import start_auto_apply_schedule
from apps.autoapply.automation.tasks import start_apply_worker
from apps.autoapply.routes import register_blueprints
from apps.autoapply.scrapers import SOURCES
from core import web as core_web

DEFAULT_SOURCE = next(iter(SOURCES))
DISPLAY_TZ = ZoneInfo("America/New_York")

# Templates are under templates/autoapply/; static files are at /autoapply/static. The
# installed app's manifest, icons and service worker are core's (core/web.py).
bp = Blueprint("autoapply", __name__, template_folder="templates", static_folder="static",
               static_url_path="/autoapply/static")


@bp.route("/autoapply")
@bp.route("/autoapply/")
def home():
    return redirect(url_for("swipe.swipe"))


def init_app(app, background):
    """background=False builds AutoApply without starting any worker thread -
    for tests and one-off tools."""
    # The schema is managed by migrations/ (flask db upgrade), not at startup.
    app.register_blueprint(bp)
    register_blueprints(app)
    # What AutoApply offers the other apps: its role rules, so DreamList's import
    # lists only roles you'd actually apply to (build plan red 1).
    core_web.provide(app, "role_skip_reason", role_skip_reason)
    # How its job page is named in another page's "←" link (#45).
    def _job_name(source, job_id):
        from apps.autoapply.models import Job
        job = Job.query.filter_by(source=source, id=job_id).first()
        return (f"{job.title} · {job.company}" if job.company else job.title) if job else None
    core_web.back_label(app, "jobs.detail", _job_name)

    if background:
        # Say which mode the switch is in when the worker, which runs the hourly pass,
        # starts ("Apply for real" in Settings, #52; it can change later without a
        # restart). Not in the website, a migrate or a tool: they never run a pass.
        app.logger.info("[autoapply] Apply for real is %s (%s)", "off" if cfg.dry_run() else "ON",
                        "report only, nothing is applied" if cfg.dry_run() else "LIVE: applications are submitted")
        start_apply_worker(app)
        # Back on (Stage 5, 2026-11-25); it applies for real only with "Apply for real" on in Settings (#52).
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



def role_skip_reason(title, location="", description=None):
    """Why AutoApply's title, location (US or Canada) and experience rules would pass on a
    role, or None if it fits. For other apps; nothing here applies anywhere."""
    from apps.autoapply.automation import filters

    cand = filters.Candidate(source="dreamlist", title=title or "", locations=[location] if location else [],
                             description=description)
    for rule in (filters.rule_title, filters.rule_location, filters.rule_experience):
        reason = rule(cand)
        if reason:
            return reason
    return None
