"""The suite shell every page shares (Phase 1b: one installable app, one way
to move around):

- core/static/shell.css: the design tokens (docs/design/tokens.md) and the
  frame, namespaced (--as-*, .as-*) so it never clashes with an app's own CSS
- core/templates/core/macros.html: head(), sidebar(), bottombar(), scripts()
  for each app's base.html; core/shell.html for pages built on the tokens alone
- the installable app: core/static/manifest.json ("Ascend"), its icons
  (python -m core.make_icons) and the one service worker at /sw.js

Core knows nothing about the apps: the root app.py passes in the nav, and an
item whose endpoint isn't mounted is left out.
"""
from flask import Blueprint, current_app, send_from_directory, url_for

bp = Blueprint("core", __name__, template_folder="templates", static_folder="static",
               static_url_path="/core/static")


@bp.route("/sw.js")
def service_worker():
    # Served from the root, not /core/static/, so its scope is the whole site:
    # a worker only controls pages under its own path.
    response = send_from_directory(bp.static_folder, "sw.js", mimetype="application/javascript", max_age=0)
    response.headers["Cache-Control"] = "no-cache"
    return response


def init_app(app, *, nav):
    """nav: [(key, label, endpoint)] in display order."""
    app.register_blueprint(bp)

    @app.context_processor
    def suite_shell():
        views = current_app.view_functions
        return {"suite_nav": [{"key": key, "label": label, "url": url_for(endpoint)}
                              for key, label, endpoint in nav if endpoint in views]}
