from routes.companies import companies_bp
from routes.imports import imports_bp
from routes.leads import leads_bp
from routes.startups import startups_bp


def register_blueprints(app, *, board_at_mount=False):
    app.register_blueprint(leads_bp, url_prefix="/" if board_at_mount else leads_bp.url_prefix)
    app.register_blueprint(startups_bp)
    app.register_blueprint(companies_bp)
    app.register_blueprint(imports_bp)
