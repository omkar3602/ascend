from routes.companies import companies_bp
from routes.imports import imports_bp
from routes.inbox import inbox_bp
from routes.leads import leads_bp
from routes.startups import startups_bp
from routes.settings import settings_bp


def register_blueprints(app):
    app.register_blueprint(leads_bp)
    app.register_blueprint(startups_bp)
    app.register_blueprint(companies_bp)
    app.register_blueprint(inbox_bp)
    app.register_blueprint(imports_bp)
    app.register_blueprint(settings_bp)
