from apps.autoapply.routes.jobs import jobs_bp
from apps.autoapply.routes.history import history_bp
from apps.autoapply.routes.swipe import swipe_bp
from apps.autoapply.routes.push import push_bp
from apps.autoapply.routes.settings import settings_bp


def register_blueprints(app):
    app.register_blueprint(jobs_bp)
    app.register_blueprint(history_bp)
    app.register_blueprint(swipe_bp)
    app.register_blueprint(push_bp)
    app.register_blueprint(settings_bp)
