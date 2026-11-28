"""Ascend: one Flask app for the whole suite, on one port.

    Today        /             today/            the suite home; reads every app, writes nothing
    AutoApply    /autoapply    apps/autoapply
    LeadPursuit  /leadpursuit  apps/leadpursuit
    TailorKit    /tailorkit    apps/tailorkit    plus its PDFs and .docx files in apps/tailorkit/instance/
    DreamList    /dreamlist    apps/dreamlist    a placeholder page until Phase 5

Since Phase 3 every app shares one database, named by DATABASE_URL in .env
(Postgres for the service, for example postgresql+psycopg://localhost/ascend).
The shared tables (companies, job postings, applications, resume versions) are
in core/models.py.

`python app.py` runs the website (launchd agent com.ascend.server). Since
Phase 4 the background work (AutoApply's apply worker, reminder and hourly
scheduler, LeadPursuit's morning reminder, TailorKit's tailoring runs) runs in
a second process, `python worker.py` (com.ascend.worker), so restarting the
website never interrupts an apply pass or a tailoring run. Both are started
by ./ascend. Tests and tools call create_app(apps=[...]) to build only the
app they need, with no background work.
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
# notifications keep working. (/settings was AutoApply's until Phase 7, #52:
# it's the suite's settings page now; AutoApply's own stays at /autoapply/settings.)
MOVED = {
    "/swipe": "/autoapply/swipe",
    "/jobs": "/autoapply/jobs",
    "/history": "/autoapply/history",
    "/static": "/autoapply/static",
    "/leads": "/leadpursuit",
    "/dream": "/dreamlist",
    "/resume": "/tailorkit/resume",
}


def database_url():
    """The suite's one database, from DATABASE_URL. There is no default: an
    unset URL fails loudly instead of starting the hourly scheduler against a
    new, empty database (it would no longer know what it already applied to)."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url.startswith("postgresql://") or url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]  # the psycopg 3 driver
    return url


def engine_options(url):
    if url.startswith("sqlite"):
        # SQLite allows a single writer at a time, and AutoApply's sync workers
        # hold a write transaction around slow browser work. Wait that out
        # instead of giving up after sqlite3's 5s default. Pairs with the WAL
        # pragma in core/db.py.
        return {"connect_args": {"timeout": 30}}
    # Postgres: drop pooled connections that died while the Mac slept.
    return {"pool_pre_ping": True}


def create_app(config_overrides=None, background=False, apps=tuple(APPS)):
    """apps picks which apps to mount (all of them by default).

    background=True starts every app's background work (AutoApply's apply
    worker, reminder and hourly scheduler; LeadPursuit's morning reminder;
    TailorKit's tailoring queue). Only worker.py does that, so the website,
    tools, tests and `flask db ...` commands never start a second scheduler
    next to the running worker.
    config_overrides is applied last; tests use it to point
    SQLALCHEMY_DATABASE_URI at a temporary database.
    """
    unknown = set(apps) - set(APPS)
    if unknown:
        raise ValueError(f"unknown apps: {sorted(unknown)}")

    # No app-level static folder: each app serves its own (/autoapply/static,
    # /leadpursuit/static, /tailorkit/static).
    app = Flask(__name__, static_folder=None)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-secret"),
        SQLALCHEMY_DATABASE_URI=database_url(),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    app.config.update(config_overrides or {})
    url = app.config["SQLALCHEMY_DATABASE_URI"]
    if not url:
        raise RuntimeError("DATABASE_URL isn't set. Add it to .env, for example "
                           "DATABASE_URL=postgresql+psycopg://localhost/ascend (docs/runbooks/phase-3-postgres.md)")
    app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", engine_options(url))

    # Without this, app.logger.info(...) is silently dropped: Flask's logger
    # inherits the root logger's WARNING default.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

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
    today.init_app(app, background=background)  # the suite home at /, and the 10 AM summary (#79)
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
    # the rest of the suite. No background work here: that's worker.py's.
    app = create_app(background=False)
    migrations.warn_if_behind(app)  # says so loudly; never migrates by itself
    app.run(debug=debug, use_reloader=False, port=port, threaded=True)
