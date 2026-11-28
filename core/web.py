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
from urllib.parse import urlencode, urlsplit

from flask import Blueprint, current_app, redirect, request, send_from_directory, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.routing import RequestRedirect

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
    app.jinja_env.globals["with_back"] = with_back
    app.jinja_env.globals["keep_back"] = keep_back
    app.jinja_env.globals["back_link"] = back_link
    from core import settings
    app.jinja_env.globals["automation_off"] = settings.off
    app.after_request(_keep_back_after_a_save)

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


# --- back links between pages (Phase 7, #45) --------------------------------
# A link that crosses to another page carries where it came from as ?back=
# (with_back). The page it opens shows "← <that page's name>" (back_link),
# or its usual link when there's no back. Each app names its own pages with
# back_label(), so core never imports an app. A form saved on a page that had
# a back keeps it: core/static/back.js adds it to the form, and the redirect
# back to the same page carries it on (_keep_back_after_a_save).

def back_label(app, endpoint, label):
    """How a page is named in a "← ..." link: a string, or a function of the
    page's URL values returning one (or None for the generic "Back")."""
    app.extensions.setdefault("ascend.back_labels", {})[endpoint] = label


def _local(target):
    """Only a path on this site: never another host, a scheme or a backslash trick."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc


def here():
    """This page's path and query string."""
    return request.full_path.rstrip("?") if request.query_string else request.path


def with_back(url, back=None):
    """`url` with ?back= set to this page (or to `back`, for a page that is
    drawn somewhere else, like a lead's drawer)."""
    if not url:
        return url
    back = back or here()
    joiner = "&" if "?" in url.split("#", 1)[0] else "?"
    base, _, anchor = url.partition("#")
    return f"{base}{joiner}{urlencode({'back': back})}" + (f"#{anchor}" if anchor else "")


def current_back():
    target = request.values.get("back", "")
    return target if _local(target) else None


def keep_back(url):
    """`url` carrying this page's own back, for a page split over two
    screens (a tailored resume and its PDF viewer)."""
    back = current_back()
    return with_back(url, back) if url and back else url


def _label_for(target):
    path = urlsplit(target).path
    try:
        endpoint, values = current_app.url_map.bind("localhost").match(path, method="GET")
    except (HTTPException, RequestRedirect):
        return None
    label = current_app.extensions.get("ascend.back_labels", {}).get(endpoint)
    if callable(label):
        try:
            label = label(**values)
        except Exception:
            current_app.logger.exception("[back] naming %s failed", endpoint)
            label = None
    return label


def back_link(default_url=None, default_label=None):
    """(url, label) for this page's "←" link: where ?back= says, named by
    that page, or the page's usual link. (None, None) when there's neither."""
    target = current_back()
    if target:
        return target, _label_for(target) or "Back"
    return default_url, default_label


def _keep_back_after_a_save(response):
    """A form posted with a back, redirecting to the page it was on, keeps it."""
    if request.method != "POST" or response.status_code not in (301, 302, 303, 307, 308):
        return response
    back = request.form.get("back", "")
    location = response.headers.get("Location", "")
    if not _local(back) or not location or "back=" in location:
        return response
    came_from = urlsplit(request.referrer or "")
    goes_to = urlsplit(location)
    if came_from.path and came_from.path == goes_to.path and (not goes_to.netloc or goes_to.netloc == came_from.netloc):
        response.headers["Location"] = with_back(location, back)
    return response
