from flask import redirect, url_for

from apps.leadpursuit.routes.clip import clip_bp
from apps.leadpursuit.routes.companies import companies_bp
from apps.leadpursuit.routes.discover import discover_bp
from apps.leadpursuit.routes.leads import leads_bp

# LeadPursuit lives under /leadpursuit (Phase 1d): the board is /leadpursuit, a
# lead is /leadpursuit/<id>, and the rest are /leadpursuit/companies,
# /leadpursuit/discover. The old /leads paths redirect (app.py).
# /leadpursuit/startups, the Find tab's YC directory, was removed in Phase 7
# (#42); its address goes to the board. /leadpursuit/import, the old import
# page, was folded into Discover in Phase 7 (#36); it opens Discover's
# Import a list panel.
PREFIX = "/leadpursuit"


def register_blueprints(app):
    app.register_blueprint(leads_bp, url_prefix=PREFIX)
    for bp in (companies_bp, discover_bp, clip_bp):          # clip: the LinkedIn extension's side (#167)
        app.register_blueprint(bp, url_prefix=PREFIX + bp.url_prefix)
    app.add_url_rule(PREFIX + "/startups", "leads.find_removed", lambda: redirect(url_for("leads.board")))
    app.add_url_rule(PREFIX + "/import", "leads.import_moved", lambda: redirect(url_for("discover.index", **{"import": 1})))
