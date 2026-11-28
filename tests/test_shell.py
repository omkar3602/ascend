"""Phase 1b: one installable app with one way to move around. Done when Ascend
installs once from the Tailscale address, Today opens at /, and Today and all
four apps are reachable from the bottom bar (phone) and sidebar (laptop)."""
import json
import re

import pytest

from tests.dbutil import fresh_url
from app import create_app
from core.db import db

NAV = [("Today", "/"), ("LeadPursuit", "/leadpursuit"), ("DreamList", "/dreamlist/"), ("TailorKit", "/tailorkit/resume/"), ("AutoApply", "/autoapply/swipe")]

# A page of each app, the nav item it marks, its forced theme, and its own tabs (kept at the top).
PAGES = [
    ("/", "/", None, []),
    ("/autoapply/swipe", "/autoapply/swipe", None, ["Swipe mode", "History", "Auto History"]),
    ("/autoapply/history", "/autoapply/swipe", None, ["Swipe mode", "History", "Auto History"]),
    ("/autoapply/history/auto/runs", "/autoapply/swipe", None, ["Swipe mode", "History", "Auto History"]),
    ("/leadpursuit", "/leadpursuit", None, ["Leads", "Discover"]),
    ("/leadpursuit/discover", "/leadpursuit", None, ["Leads", "Discover"]),
    ("/leadpursuit/discover?import=1", "/leadpursuit", None, ["Leads", "Discover"]),
    ("/tailorkit/resume/", "/tailorkit/resume/", None, ["Resume", "Reachout"]),
    ("/tailorkit/resume/library", "/tailorkit/resume/", None, ["Resume", "Reachout"]),
    ("/dreamlist/", "/dreamlist/", None, ["Board", "Target companies", "Import openings"]),
    ("/dreamlist/targets", "/dreamlist/", None, ["Board", "Target companies", "Import openings"]),
    ("/dreamlist/import", "/dreamlist/", None, ["Board", "Target companies", "Import openings"]),
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    with app.app_context():
        db.create_all()
    return app.test_client()


def _between(html, start_marker, end_marker="</nav>"):
    start = html.index(start_marker)
    return html[start:html.index(end_marker, start)]


@pytest.mark.parametrize("path, current, theme, app_tabs", PAGES)
def test_every_page_has_the_suite_nav_with_its_app_marked(client, path, current, theme, app_tabs):
    resp = client.get(path)
    assert resp.status_code == 200, path
    html = resp.get_data(as_text=True)
    for marker in ('class="as-sidebar"', 'class="as-bottombar"'):
        nav = _between(html, marker)
        hrefs = re.findall(r'href="([^"]+)"', nav)
        assert [h for h in hrefs if h in dict(NAV).values()][-5:] == [href for _, href in NAV], (path, marker)
        assert f'href="{current}" aria-current="page"' in nav, (path, marker)
        assert nav.count('aria-current="page"') == 1, (path, marker)
    root = re.search(r"<html[^>]*>", html).group(0)
    assert (theme in root) if theme else ("as-theme" not in root), (path, root)
    # the app's own tabs stay, at the top, and nothing adds a third layer of navigation
    for tab in app_tabs:
        assert tab in html, (path, tab)
    navs = re.findall(r'<nav class="([^"]+)"', html)
    in_page = {"kanban-jump", "dl-chips"}  # pick a column of the same board (LeadPursuit, DreamList), not a way between pages
    assert [n for n in navs if n not in in_page] == ["as-sidebar"] + (["tabs"] if app_tabs else []) + ["as-bottombar"], path


@pytest.mark.parametrize("path", [p for p, *_ in PAGES])
def test_every_page_is_the_installable_ascend_app(client, path):
    html = client.get(path).get_data(as_text=True)
    assert 'rel="manifest" href="/core/static/manifest.json"' in html
    assert 'rel="apple-touch-icon" href="/core/static/icons/apple-touch-icon.png"' in html
    assert 'name="apple-mobile-web-app-title" content="Ascend"' in html
    assert 'href="/core/static/shell.css"' in html
    assert 'navigator.serviceWorker.register("/sw.js", { scope: "/" })' in html
    assert "viewport-fit=cover" in html


def test_the_manifest_is_ascend_and_its_icons_exist(client):
    manifest = json.loads(client.get("/core/static/manifest.json").get_data(as_text=True))
    assert (manifest["name"], manifest["short_name"], manifest["start_url"], manifest["scope"], manifest["display"]) == (
        "Ascend", "Ascend", "/", "/", "standalone")
    for icon in manifest["icons"]:
        resp = client.get(icon["src"])
        assert resp.status_code == 200 and resp.data[:8] == b"\x89PNG\r\n\x1a\n", icon["src"]
    assert {icon["purpose"] for icon in manifest["icons"]} == {"any", "maskable"}
    assert client.get("/core/static/icons/apple-touch-icon.png").status_code == 200


def test_one_service_worker_for_the_suite(client):
    resp = client.get("/sw.js")
    assert resp.status_code == 200 and resp.mimetype == "application/javascript"
    assert "no-cache" in resp.headers["Cache-Control"]
    js = resp.get_data(as_text=True)
    assert 'addEventListener("push"' in js and 'addEventListener("notificationclick"' in js
    # everything it caches must exist, or the worker fails to install
    for path in re.findall(r'"(/core/static/[^"]+)"', js[:js.index("];")]):
        assert client.get(path).status_code == 200, path
    assert ".css" not in js[:js.index("];")]  # stylesheets always come from the network


def test_old_autoapply_pwa_files_are_gone(client):
    # The old paths redirect to AutoApply's static folder (Phase 1d), where the files no longer exist.
    for path in ("/static/manifest.json", "/static/sw.js", "/static/icons/icon-192.png"):
        resp = client.get(path)
        assert resp.status_code == 301 and resp.headers["Location"] == "/autoapply" + path, path
        assert client.get(resp.headers["Location"]).status_code == 404, path


@pytest.mark.parametrize("path, own_css", [("/tailorkit/resume/", "/tailorkit/static/style.css"), ("/tailorkit/resume/library", "/tailorkit/static/style.css"),
                                           ("/leadpursuit", "/leadpursuit/static/css/style.css"), ("/leadpursuit/discover", "/leadpursuit/static/css/style.css"),
                                           ("/autoapply/swipe", "/autoapply/static/css/style.css"), ("/autoapply/history/auto/runs", "/autoapply/static/css/style.css")])
def test_restyled_apps_load_the_shared_base(client, path, own_css):
    """Phase 1c: an app on the tokens loads core/static/base.css before its own CSS."""
    html = client.get(path).get_data(as_text=True)
    assert html.index('href="/core/static/base.css"') < html.index(f'href="{own_css}"')


def test_the_runs_page_has_the_mockups_summary_and_no_new_controls(client):
    html = client.get("/autoapply/history/auto/runs").get_data(as_text=True)
    assert "Hourly runs" in html and "applied today" in html and "Next run" in html and "Waiting on you" in html
    assert "Why jobs were skipped" in html
    assert "Run now" not in html and "Pause" not in html  # Phase 1c restyles; it adds no controls


@pytest.mark.parametrize("path, key", [("/autoapply/swipe", "autoapply"), ("/leadpursuit", "leadpursuit"),
                                       ("/dreamlist/", "dreamlist"), ("/tailorkit/resume/", "tailorkit")])
def test_each_app_shows_its_logo_in_the_sidebar_and_before_its_name(client, path, key):
    html = client.get(path).get_data(as_text=True)
    sidebar = _between(html, 'class="as-sidebar"')
    for app in ("autoapply", "leadpursuit", "dreamlist", "tailorkit"):
        assert sidebar.count(f"as-app-logo-{app}") == 1, app
    after_sidebar = html[html.index("</nav>", html.index('class="as-sidebar"')):]
    head = after_sidebar[after_sidebar.index("as-with-logo"):]
    assert head.index(f"as-app-logo-{key}") < head.index("</svg>") < head.index({"autoapply": "AutoApply", "leadpursuit": "LeadPursuit",
                                                                                   "dreamlist": "DreamList", "tailorkit": "TailorKit"}[key])


def test_the_phone_bottom_bar_uses_the_app_logos(client):
    bar = _between(client.get("/").get_data(as_text=True), 'class="as-bottombar"')
    for app in ("autoapply", "leadpursuit", "dreamlist", "tailorkit"):
        assert bar.count(f"as-app-logo-{app}") == 1, app
    assert bar.count("<svg") == 5  # Today keeps its house icon

def test_the_bottom_bar_logos_are_one_colour(client):
    """#63: in the phone's bottom bar a logo is its glyph alone, in the item's colour like Today's icon."""
    shell = client.get("/core/static/shell.css").get_data(as_text=True)
    assert ".as-bottombar .as-app-logo { --logo-tile: transparent; --logo-glyph: currentColor;" in shell   # no tile behind
def test_pages_start_below_the_iphone_clock(client):
    """#61: with viewport-fit=cover the page runs under the status bar unless it pads by the safe area."""
    assert "viewport-fit=cover" in client.get("/").get_data(as_text=True)
    shell = client.get("/core/static/shell.css").get_data(as_text=True)
    assert ".as-page { padding-top: env(safe-area-inset-top, 0px); }" in shell
    leads = client.get("/leadpursuit/static/css/style.css").get_data(as_text=True)
    assert ".drawer-bar { padding-top: calc(12px + env(safe-area-inset-top, 0px)); }" in leads
    dream = client.get("/dreamlist/static/dreamlist.css").get_data(as_text=True)
    assert "top: calc(80px + env(safe-area-inset-top, 0px))" in dream


def test_floating_panels_close_on_an_outside_click_or_esc(client):
    """#49: DreamList's Add an opening and a company page's + Add a person close like Add a lead."""
    dream = client.get("/dreamlist/static/dreamlist.js").get_data(as_text=True)
    assert 'querySelectorAll(".dl-add[open], .dl-info[open]")' in dream and '"Escape"' in dream
    assert "dreamlist.js" in client.get("/dreamlist/").get_data(as_text=True)
    leads = client.get("/leadpursuit/static/js/leads.js").get_data(as_text=True)
    assert 'var FLOATING_PANELS = ".add-menu[open], .inline-add[open]";' in leads and '"Escape"' in leads


def test_autoapplys_tabs_stay_on_one_row(client):
    """#89: seven tabs wrapped into a lopsided two-row header on medium screens; now one row that scrolls if it must."""
    css = client.get("/autoapply/static/css/style.css").get_data(as_text=True)
    assert ".tabs { flex-wrap: nowrap; }" in css and "flex-wrap: wrap; row-gap" not in css
    js = client.get("/autoapply/static/js/app.js").get_data(as_text=True)
    assert "tab.left - row.left" in js and "active.offsetLeft" not in js   # centred within the row, not the header
