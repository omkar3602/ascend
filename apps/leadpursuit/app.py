import logging
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import Flask, redirect, url_for
from flask_migrate import Migrate
from werkzeug.middleware.proxy_fix import ProxyFix

import db_upgrade
from config import Config
from db import db
from routes import register_blueprints

DISPLAY_TZ = ZoneInfo(os.environ.get("TZ", "America/New_York"))


class PrefixMiddleware:
    """Make url_for() emit links under URL_PREFIX (e.g. /mail) when the app is
    served from a sub-path behind Tailscale Serve, which strips the prefix
    before proxying. Without this, every rendered link would resolve against
    the tailnet root - i.e. whatever else is mounted there."""

    def __init__(self, wsgi_app, prefix=""):
        self.wsgi_app = wsgi_app
        self.prefix = prefix.rstrip("/")

    def __call__(self, environ, start_response):
        if self.prefix:
            path = environ.get("PATH_INFO", "")
            # Tolerate both proxy behaviours: if the prefix was *not* stripped
            # upstream, strip it here so routing still matches.
            if path.startswith(self.prefix + "/") or path == self.prefix:
                environ["PATH_INFO"] = path[len(self.prefix):] or "/"
            environ["SCRIPT_NAME"] = self.prefix
        return self.wsgi_app(environ, start_response)


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # Flask's logger otherwise inherits the root WARNING default.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    db.init_app(app)
    Migrate(app, db, render_as_batch=True)  # SQLite needs batch mode to alter columns
    with app.app_context():
        db.create_all()
        db_upgrade.upgrade()

    url_prefix = os.environ.get("URL_PREFIX", "").rstrip("/")
    board_at_mount = url_prefix == "/leads"
    register_blueprints(app, board_at_mount=board_at_mount)

    # Trust X-Forwarded-Proto/Host from Tailscale Serve so _external URLs
    # come out as https://<node>.ts.net.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.wsgi_app = PrefixMiddleware(app.wsgi_app, prefix=url_prefix)

    if not board_at_mount:
        @app.route("/")
        def index():
            return redirect(url_for("leads.board"))

    @app.template_filter("local_dt")
    def local_dt(value, fmt="%b %-d, %Y %-I:%M %p"):
        # Columns are stored as naive UTC; attach that before converting.
        if value is None:
            return ""
        return value.replace(tzinfo=timezone.utc).astimezone(DISPLAY_TZ).strftime(fmt)

    @app.template_filter("local_date")
    def local_date(value):
        return local_dt(value, "%b %-d, %Y")

    @app.template_filter("local_iso_date")
    def local_iso_date(value):
        return local_dt(value, "%Y-%m-%d")

    @app.template_filter("timeago")
    def timeago(value):
        if value is None:
            return ""
        delta = datetime.utcnow() - value
        seconds = int(delta.total_seconds())
        if seconds < 60:
            return "just now"
        if seconds < 3600:
            return f"{seconds // 60}m ago"
        if seconds < 86400:
            return f"{seconds // 3600}h ago"
        if seconds < 86400 * 7:
            return f"{seconds // 86400}d ago"
        return local_dt(value, "%b %-d")

    return app


app = create_app()

if __name__ == "__main__":
    # Debug is off by default: behind `tailscale serve` the Werkzeug debugger
    # would be reachable from other devices, and it can execute code.
    debug = os.environ.get("EMAIL_SENDER_DEBUG", "").lower() == "true"
    port = int(os.environ.get("PORT", "8001"))
    # threaded=True so a slow request (a draft preview, a big import) never
    # blocks the rest of the app.
    app.run(debug=debug, use_reloader=False, port=port, threaded=True)
