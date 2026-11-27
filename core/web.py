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
from flask import Blueprint, current_app, redirect, request, send_from_directory, url_for

bp = Blueprint("core", __name__, template_folder="templates", static_folder="static",
               static_url_path="/core/static")


@bp.route("/sw.js")
def service_worker():
    # Served from the root, not /core/static/, so its scope is the whole site:
    # a worker only controls pages under its own path.
    response = send_from_directory(bp.static_folder, "sw.js", mimetype="application/javascript", max_age=0)
    response.headers["Cache-Control"] = "no-cache"
    return response


def add_redirects(app, moved):
    """Permanent redirects from old URL prefixes to new ones: moved = {"/leads":
    "/leadpursuit", ...}. The rest of the path and the query string are kept.
    GET/HEAD get a 301; anything else a 308, so a POST stays a POST."""
    for old, new in moved.items():
        def go(rest="", _old=old, _new=new):
            target = _new + request.path[len(_old):]  # keeps the rest of the path, trailing slash included
            if request.query_string:
                target += "?" + request.query_string.decode()
            return redirect(target, 301 if request.method in ("GET", "HEAD") else 308)
        endpoint = "moved" + old.replace("/", "_")
        methods = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]
        app.add_url_rule(old, endpoint, go, methods=methods, strict_slashes=False)
        app.add_url_rule(old + "/<path:rest>", endpoint, go, methods=methods)


def init_app(app, *, nav):
    """nav: [(key, label, endpoint)] in display order."""
    app.register_blueprint(bp)

    app.jinja_env.globals["app_url"] = app_url

    @app.context_processor
    def suite_shell():
        views = current_app.view_functions
        return {"suite_nav": [{"key": key, "label": label, "url": url_for(endpoint)}
                              for key, label, endpoint in nav if endpoint in views]}


def app_url(endpoint, **values):
    """A link into another app's page, or None when that app isn't mounted
    (tests and tools build the suite with only some apps). Apps link to each
    other by URL like this, never by importing each other."""
    if endpoint not in current_app.view_functions:
        return None
    return url_for(endpoint, **values)


# --- what one app offers the others (Phase 5) -------------------------------
# An app may not import another app, so an app that has something the others
# need registers a plain function here at init_app, and the others ask for it
# by name. If the app that provides it isn't mounted, the answer is the default.

def provide(app, name, fn):
    app.extensions.setdefault("ascend.provided", {})[name] = fn


def ask(name, *args, default=None):
    fn = current_app.extensions.get("ascend.provided", {}).get(name)
    return fn(*args) if fn is not None else default
