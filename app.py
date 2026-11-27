"""Ascend: one Flask app for the whole suite, on one port.

    Today        /          today/             the suite home; reads every app, writes nothing
    AutoApply    /autoapply    apps/autoapply    jobs.db         (bind "autoapply")
    LeadPursuit  /leadpursuit  apps/leadpursuit  emailsender.db  (bind "leadpursuit")
    TailorKit    /tailorkit    apps/tailorkit    files in apps/tailorkit/instance/
    DreamList    /dreamlist    apps/dreamlist    a placeholder page until Phase 5

`python app.py` runs it (the launchd service started by ./ascend does this).
Tests and tools call create_app(apps=[...], background=False) to build only
the app they need, with no worker threads.
"""
import logging
import os

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT, ".env"))  # before any app reads os.environ

from flask import Flask  # noqa: E402
from flask_migrate import Migrate  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

from apps.autoapply import config as autoapply_config  # noqa: E402
from apps.autoapply import web as autoapply  # noqa: E402
from apps.dreamlist import web as dreamlist  # noqa: E402
from apps.leadpursuit import config as leadpursuit_config  # noqa: E402
from apps.leadpursuit import web as leadpursuit  # noqa: E402
from apps.tailorkit import web as tailorkit  # noqa: E402
import today  # noqa: E402
from core import migrations  # noqa: E402
from core import push  # noqa: E402
from core import web as core_web  # noqa: E402
from core.db import db  # noqa: E402

APPS = {
    "autoapply": autoapply,
    "leadpursuit": leadpursuit,
    "tailorkit": tailorkit,
    "dreamlist": dreamlist,
}
# The suite nav, in this order on the phone's bottom bar and the laptop's
# sidebar. An item whose app isn't mounted is left out.
NAV = [
    ("today", "Today", "today.index"),
    ("leadpursuit", "LeadPursuit", "leads.board"),
    ("dreamlist", "DreamList", "dreamlist.index"),
    ("tailorkit", "TailorKit", "tailorkit.index"),
    ("autoapply", "AutoApply", "swipe.swipe"),
]
# Phase 1d: each app's URL matches its name. The old paths answer with a
# permanent redirect, so bookmarks, the installed app and links in past
# notifications keep working.
MOVED = {
    "/swipe": "/autoapply/swipe",
    "/jobs": "/autoapply/jobs",
    "/history": "/autoapply/history",
    "/settings": "/autoapply/settings",
    "/static": "/autoapply/static",
    "/leads": "/leadpursuit",
    "/dream": "/dreamlist",
    "/resume": "/tailorkit/resume",
}
DATABASES = {
    "autoapply": autoapply_config.DATABASE_URI,
    "leadpursuit": leadpursuit_config.DATABASE_URI,
}


def create_app(config_overrides=None, background=False, apps=tuple(APPS)):
    """apps picks which apps to mount (all of them by default).

    background=True starts AutoApply's worker threads (apply worker, daily
    reminder, hourly scheduler). Only the service entry point at the bottom
    of this file does that, so tools, tests and `flask db ...` commands never
    start a second scheduler next to the running service.
    config_overrides is applied last; tests use it to point SQLALCHEMY_BINDS
    at temporary files.
    """
    unknown = set(apps) - set(APPS)
    if unknown:
        raise ValueError(f"unknown apps: {sorted(unknown)}")

    # No app-level static folder: each app serves its own (/static,
    # /leads/static, /resume/static).
    app = Flask(__name__, static_folder=None)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-secret"),
        SQLALCHEMY_BINDS={name: uri for name, uri in DATABASES.items() if name in apps},
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        # SQLite allows a single writer at a time, and AutoApply's sync workers
        # hold a write transaction around slow browser work. Wait that out
        # instead of giving up after sqlite3's 5s default. Pairs with the WAL
        # pragma in core/db.py.
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"timeout": 30}},
    )
    app.config.update(config_overrides or {})

    # Without this, app.logger.info(...) is silently dropped: Flask's logger
    # inherits the root logger's WARNING default.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if app.config["SQLALCHEMY_BINDS"]:  # TailorKit alone has no database
        db.init_app(app)
        # SQLite needs batch mode to alter columns. Tables are created and changed
        # only by migrations/ (./ascend migrate), never at startup.
        Migrate(app, db, render_as_batch=True, directory=os.path.join(ROOT, "migrations"))

    app.extensions["ascend_apps"] = tuple(apps)
    core_web.init_app(app, nav=NAV)  # the shell, the installable app and /sw.js
    core_web.add_redirects(app, MOVED)
    # Push for every app. The key stays AutoApply's existing one: every subscription is tied to it.
    app.config.setdefault("VAPID_PRIVATE_KEY_FILE", os.path.join(autoapply_config.INSTANCE_DIR, "vapid_private.pem"))
    push.init_app(app)
    today.init_app(app)  # the suite home at /
    for name in apps:
        APPS[name].init_app(app, background=background)

    # Trust X-Forwarded-Proto/Host from Tailscale Serve so _external URLs
    # come out as https://<node>.ts.net.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    return app


if __name__ == "__main__":
    # Debug is off by default: behind `tailscale serve` the Werkzeug debugger
    # would be reachable from other devices, and it can execute code. Set
    # ASCEND_DEBUG=true for the in-browser debugger while working locally.
    debug = os.environ.get("ASCEND_DEBUG", "").lower() == "true"
    port = int(os.environ.get("PORT", "8000"))
    # threaded=True so a slow request (a big import, a PDF build) never blocks
    # the rest of the suite.
    # The service: the only place background threads start (AUTOAPPLY_NO_BACKGROUND=1 turns them off).
    background = os.environ.get("AUTOAPPLY_NO_BACKGROUND") != "1"
    app = create_app(background=background)
    migrations.warn_if_behind(app)  # says so loudly; never migrates by itself
    app.run(debug=debug, use_reloader=False, port=port, threaded=True)
