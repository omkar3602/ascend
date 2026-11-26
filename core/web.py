"""The suite shell every page can share: design tokens (core/static/ascend.css,
from docs/design/tokens.md), the Ascend logo, and one layout
(core/templates/core/shell.html) with a left sidebar on laptops and a bottom
tab bar on phones.

Core knows nothing about the apps: the root app.py passes in the nav items
and the PWA files as endpoint names, and items whose endpoint isn't mounted
are left out.
"""
from flask import Blueprint, current_app, url_for

bp = Blueprint("core", __name__, template_folder="templates", static_folder="static",
               static_url_path="/core/static")


def _url(endpoint, **values):
    return url_for(endpoint, **values) if endpoint in current_app.view_functions else None


def init_app(app, *, nav, pwa=None):
    """nav: [(key, label, endpoint)] in display order.
    pwa: {"manifest": (endpoint, filename), "icon": (endpoint, filename), "service_worker": endpoint}."""
    app.register_blueprint(bp)
    pwa = pwa or {}

    @app.context_processor
    def suite_shell():
        items = [{"key": key, "label": label, "url": _url(endpoint)} for key, label, endpoint in nav]
        manifest, icon = pwa.get("manifest"), pwa.get("icon")
        return {
            "suite_nav": [item for item in items if item["url"]],
            "suite_manifest_url": _url(manifest[0], filename=manifest[1]) if manifest else None,
            "suite_icon_url": _url(icon[0], filename=icon[1]) if icon else None,
            "suite_sw_url": _url(pwa["service_worker"]) if pwa.get("service_worker") else None,
        }
