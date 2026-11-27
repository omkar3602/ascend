from apps.autoapply.routes.jobs import jobs_bp
from apps.autoapply.routes.history import history_bp
from apps.autoapply.routes.swipe import swipe_bp
from apps.autoapply.routes.settings import settings_bp


# AutoApply lives under /autoapply (Phase 1d): /autoapply/swipe, /autoapply/jobs/...,
# /autoapply/history/..., /autoapply/settings. The old paths redirect (app.py).
PREFIX = "/autoapply"


def register_blueprints(app):
    for bp in (jobs_bp, history_bp, swipe_bp, settings_bp):
        app.register_blueprint(bp, url_prefix=PREFIX + bp.url_prefix)
