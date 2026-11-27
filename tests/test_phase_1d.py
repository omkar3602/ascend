"""Phase 1d: each app's URL matches its name, old paths redirect, a light/dark
toggle on Today, and no bell in AutoApply's header."""
import pytest

from app import MOVED, create_app
from core.db import db


@pytest.fixture
def client(tmp_path, monkeypatch):
    from apps.leadpursuit.services import startup_search
    monkeypatch.setattr(startup_search, "_load", lambda: [])
    app = create_app({"TESTING": True, "SQLALCHEMY_BINDS": {
        "autoapply": f"sqlite:///{tmp_path / 'jobs.db'}", "leadpursuit": f"sqlite:///{tmp_path / 'emailsender.db'}"}})
    with app.app_context():
        db.create_all(bind_key=["autoapply", "leadpursuit"])
    return app.test_client()


@pytest.mark.parametrize("path", ["/", "/autoapply/swipe", "/autoapply/jobs/jobright", "/autoapply/history",
                                  "/autoapply/history/auto", "/autoapply/history/auto/runs", "/autoapply/settings",
                                  "/leadpursuit", "/leadpursuit/discover", "/leadpursuit/import", "/leadpursuit/startups",
                                  "/dreamlist/", "/tailorkit/resume/", "/tailorkit/resume/library",
                                  "/autoapply/static/css/style.css", "/leadpursuit/static/css/style.css", "/tailorkit/static/style.css"])
def test_every_app_answers_at_its_name(client, path):
    assert client.get(path).status_code == 200, path


@pytest.mark.parametrize("old, new", [
    ("/swipe", "/autoapply/swipe"), ("/jobs/jobright", "/autoapply/jobs/jobright"),
    ("/history/auto/runs/12", "/autoapply/history/auto/runs/12"), ("/history/auto?status=needs_review", "/autoapply/history/auto?status=needs_review"),
    ("/settings", "/autoapply/settings"), ("/static/js/app.js", "/autoapply/static/js/app.js"),
    ("/leads", "/leadpursuit"), ("/leads/", "/leadpursuit/"), ("/leads/12/pane", "/leadpursuit/12/pane"),
    ("/leads/discover?day=2026-11-26", "/leadpursuit/discover?day=2026-11-26"),
    ("/dream", "/dreamlist"), ("/dream/", "/dreamlist/"),
    ("/resume", "/tailorkit/resume"), ("/resume/", "/tailorkit/resume/"), ("/resume/jobs/abc", "/tailorkit/resume/jobs/abc"),
])
def test_old_paths_redirect_permanently(client, old, new):
    resp = client.get(old)
    assert resp.status_code == 301 and resp.headers["Location"] == new


def test_a_post_to_an_old_path_stays_a_post(client):
    resp = client.post("/settings", json={"keyboard_mode": True})
    assert resp.status_code == 308 and resp.headers["Location"] == "/autoapply/settings"


def test_every_moved_prefix_is_covered():
    assert set(MOVED) == {"/swipe", "/jobs", "/history", "/settings", "/static", "/leads", "/dream", "/resume"}


def test_the_new_homes_lead_somewhere(client):
    assert client.get("/autoapply").headers["Location"].endswith("/autoapply/swipe")
    assert client.get("/tailorkit/").headers["Location"].endswith("/tailorkit/resume/")


def test_notification_links_use_the_new_paths():
    import inspect
    from apps.autoapply.automation import auto_apply_run, reminders
    from apps.leadpursuit.services import follow_ups
    assert 'url="/autoapply/swipe"' in inspect.getsource(reminders)
    assert inspect.getsource(auto_apply_run).count('f"/autoapply/history/auto/runs/{run.id}"') == 2
    assert 'url="/leadpursuit"' in inspect.getsource(follow_ups)


def test_the_theme_toggle_is_only_on_today_but_every_page_applies_it(client):
    assert 'class="as-theme-toggle bell"' in client.get("/").get_data(as_text=True)
    for path in ("/autoapply/swipe", "/leadpursuit", "/tailorkit/resume/", "/dreamlist/"):
        html = client.get(path).get_data(as_text=True)
        assert "as-theme-toggle" not in html, path
        assert 'localStorage.getItem("ascend-theme")' in html, path  # a saved choice applies before drawing
    js = client.get("/core/static/theme.js").get_data(as_text=True)
    assert 'localStorage.setItem("ascend-theme", theme)' in js


@pytest.mark.parametrize("path", ["/autoapply/swipe", "/autoapply/jobs/jobright", "/autoapply/history", "/autoapply/history/auto/runs"])
def test_autoapply_has_no_bell_and_the_gear_only_on_swipe(client, path):
    html = client.get(path).get_data(as_text=True)
    assert "notif-btn" not in html and "as-notif-btn" not in html
    assert ('id="settings-btn"' in html) == (path == "/autoapply/swipe")


def test_the_nav_uses_the_new_paths(client):
    html = client.get("/").get_data(as_text=True)
    nav = html[html.index('class="as-sidebar"'):html.index("</nav>")]
    for href in ('href="/"', 'href="/leadpursuit"', 'href="/dreamlist/"', 'href="/tailorkit/resume/"', 'href="/autoapply/swipe"'):
        assert href in nav, href


def test_the_launchers_health_check_uses_the_new_paths(client):
    """./ascend status counts only a 200 as up, so it must check paths that don't redirect."""
    import os
    import re
    from app import ROOT
    script = open(os.path.join(ROOT, "ascend")).read()
    paths = re.findall(r"^  check_http \w+ (\S+)$", script, re.M)
    assert len(paths) == 3
    for path in paths:
        assert client.get(path).status_code == 200, path
