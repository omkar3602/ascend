from apps.leadpursuit.routes.companies import companies_bp
from apps.leadpursuit.routes.discover import discover_bp
from apps.leadpursuit.routes.imports import imports_bp
from apps.leadpursuit.routes.leads import leads_bp
from apps.leadpursuit.routes.startups import startups_bp

# LeadPursuit lives under /leadpursuit (Phase 1d): the board is /leadpursuit, a
# lead is /leadpursuit/<id>, and the rest are /leadpursuit/startups,
# /leadpursuit/companies, /leadpursuit/import and /leadpursuit/discover. The old
# /leads paths redirect (app.py).
PREFIX = "/leadpursuit"


def register_blueprints(app):
    app.register_blueprint(leads_bp, url_prefix=PREFIX)
    for bp in (startups_bp, companies_bp, imports_bp, discover_bp):
        app.register_blueprint(bp, url_prefix=PREFIX + bp.url_prefix)
