"""Ascend: one Flask app for the whole suite, on one port.

    AutoApply    /          apps/autoapply     jobs.db         (bind "autoapply")
    LeadPursuit  /leads     apps/leadpursuit   emailsender.db  (bind "leadpursuit")
    TailorKit    /resume    apps/tailorkit     files in apps/tailorkit/instance/
    DreamList    /dream     apps/dreamlist     (not built yet)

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
from apps.leadpursuit import config as leadpursuit_config  # noqa: E402
from apps.leadpursuit import web as leadpursuit  # noqa: E402
from apps.tailorkit import web as tailorkit  # noqa: E402
from core.db import db  # noqa: E402

APPS = {
    "autoapply": autoapply,
    "leadpursuit": leadpursuit,
    "tailorkit": tailorkit,
}
DATABASES = {
    "autoapply": autoapply_config.DATABASE_URI,
    "leadpursuit": leadpursuit_config.DATABASE_URI,
}


def create_app(config_overrides=None, background=None, apps=tuple(APPS)):
    """apps picks which apps to mount (all of them by default).

    background=False (or AUTOAPPLY_NO_BACKGROUND=1) starts no worker thread.
    config_overrides is applied last; tests use it to point SQLALCHEMY_BINDS
    at temporary files.
    """
    if background is None:
        background = os.environ.get("AUTOAPPLY_NO_BACKGROUND") != "1"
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
        Migrate(app, db, render_as_batch=True)  # SQLite needs batch mode to alter columns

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
    create_app().run(debug=debug, use_reloader=False, port=port, threaded=True)
