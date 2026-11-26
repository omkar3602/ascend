from apps.leadpursuit.routes.companies import companies_bp
from apps.leadpursuit.routes.discover import discover_bp
from apps.leadpursuit.routes.imports import imports_bp
from apps.leadpursuit.routes.leads import leads_bp
from apps.leadpursuit.routes.startups import startups_bp

# LeadPursuit lives under /leads, as it did behind Tailscale Serve: the board is
# /leads, a lead is /leads/<id>, and the rest are /leads/startups,
# /leads/companies, /leads/import and /leads/discover.
PREFIX = "/leads"


def register_blueprints(app):
    app.register_blueprint(leads_bp, url_prefix=PREFIX)
    for bp in (startups_bp, companies_bp, imports_bp, discover_bp):
        app.register_blueprint(bp, url_prefix=PREFIX + bp.url_prefix)
