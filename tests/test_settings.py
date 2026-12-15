"""Phase 7 (#52), done when: Today links to the settings page; each automation has its own switch;
a switch turned off stops that automation on its next check, with no restart; the choice survives a
restart; and each app's page says when its automation is off. "Apply for real" replaced DRY_RUN."""
from datetime import date, datetime, timedelta

import pytest

from app import create_app
from core import settings
from core.db import db
from tests.dbutil import fresh_url

KEYS = ["today.summary", "autoapply.schedule", "autoapply.daily_report", "autoapply.worker", "autoapply.live",
        "leadpursuit.auto_followup", "leadpursuit.inbox", "dreamlist.nudge", "dreamlist.inbox"]


@pytest.fixture(autouse=True)
def own_file(tmp_path, monkeypatch):
    monkeypatch.setenv("ASCEND_SETTINGS_FILE", str(tmp_path / "settings.json"))


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def flip(client, key, on, **extra):
    return client.post(f"/settings/{key}", json={"on": on, **extra})


def test_one_page_with_a_switch_per_automation_reached_by_a_gear_everywhere(client):
    page = client.get("/settings").get_data(as_text=True)
    assert [k for k in KEYS if f'data-key="{k}"' in page] == KEYS and [s.key for s in settings.SWITCHES] == KEYS
    assert "AutoApply" in page and "LeadPursuit" in page and "DreamList" in page
    assert 'class="as-theme-toggle bell"' in page and 'class="as-notif-btn bell"' in page   # moved here from Today
    assert 'class="as-settings-link' in client.get("/").get_data(as_text=True)               # the gear: Today only
    for path in ("/", "/settings", "/autoapply/swipe", "/leadpursuit", "/leadpursuit/discover", "/tailorkit/resume/", "/dreamlist/", "/dreamlist/targets"):
        html = client.get(path).get_data(as_text=True)
        sidebar = html[html.index('class="as-sidebar"'):html.index("</nav>", html.index('class="as-sidebar"'))]
        assert 'class="as-nav-link as-nav-settings" href="/settings' in sidebar, path         # the sidebar: every page
        if path not in ("/", "/settings"):
            assert "as-settings-link" not in html, path                                    # no gear in the app navbars
    settings_page = client.get("/settings").get_data(as_text=True)
    assert 'as-nav-settings" href="/settings" aria-current="page"' in settings_page
    swipe = client.get("/autoapply/swipe").get_data(as_text=True)
    assert 'title="Keyboard mode &amp; swipe sources"><svg' in swipe and "⚙" not in swipe   # sliders, still on Swipe mode


def test_switches_save_survive_a_restart_and_reject_nonsense(app, client, tmp_path):
    assert settings.all_values() == {k: k != "autoapply.live" for k in KEYS}         # all on, Apply for real off
    assert flip(client, "leadpursuit.inbox", False).get_json() == {"key": "leadpursuit.inbox", "on": False}
    again = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path, "b.db")}, background=False)
    assert settings.get("leadpursuit.inbox") is False                                # a new process reads the file
    assert 'id="sw-leadpursuit.inbox" data-key="leadpursuit.inbox"' in again.test_client().get("/settings").get_data(as_text=True)
    assert flip(client, "nope", True).status_code == 404
    assert client.post("/settings/dreamlist.nudge", json={"on": "yes"}).status_code == 400


def test_text_settings_save_and_leave_the_switches_alone(client):
    assert settings.get_text("tailorkit.my_name") == "" and "Your name in reachouts" in client.get("/settings").get_data(as_text=True)
    flip(client, "dreamlist.nudge", False)
    assert client.post("/settings/tailorkit.my_name", json={"value": "  Jo \n <b>"}).get_json()["value"] == "Jo <b>"
    assert 'value="Jo &lt;b&gt;"' in client.get("/settings").get_data(as_text=True)
    assert settings.get("dreamlist.nudge") is False and settings.get("autoapply.live") is False
    assert client.post("/settings/tailorkit.my_name", json={"on": True}).status_code == 400
    client.post("/settings/tailorkit.my_name", json={"value": ""})
    assert settings.get_text("tailorkit.my_name") == ""


def test_apply_for_real_is_off_and_asks_first(client):
    from apps.autoapply import config as cfg
    assert cfg.dry_run() is True and "Dry run: report only" in client.get("/settings").get_data(as_text=True)
    assert flip(client, "autoapply.live", True).status_code == 409 and cfg.dry_run() is True    # not without confirming
    assert flip(client, "autoapply.live", True, confirm=True).get_json()["on"] is True and cfg.dry_run() is False
    assert flip(client, "autoapply.live", False).get_json()["on"] is False and cfg.dry_run() is True   # off needs no asking
    page = client.get("/settings").get_data(as_text=True)
    assert "AutoApply will submit real applications through Tsenta" in page and "Dry run: report only" in page


def test_each_switch_stops_its_automation_on_the_next_check(app, monkeypatch):
    from apps.autoapply.automation import auto_apply_schedule
    from apps.dreamlist import board, inbox as openings
    from apps.leadpursuit.services import follow_ups, inbox as leads
    from core import push
    pushes = []
    monkeypatch.setattr(push, "send_to_all", lambda *a, **k: pushes.append(a) or (1, 0, 0))
    monkeypatch.setenv("LEADS_INBOX_REPO", "omkar/ascend-inbox")
    monkeypatch.setenv("LEADS_INBOX_TOKEN", "token")
    for key in KEYS[:-2] + KEYS[-2:]:
        if key != "autoapply.live":
            settings.set(key, False)

    ran = []
    monkeypatch.setattr(auto_apply_schedule, "_run_once", lambda app: ran.append(1))
    assert auto_apply_schedule.tick(app, datetime(2026, 11, 28, 14, 5, tzinfo=auto_apply_schedule.SCHEDULE_TZ)) is None and ran == []
    import today
    monkeypatch.setattr(today, "_gather", lambda: (_ for _ in ()).throw(AssertionError("counted while off")))
    assert today.send_daily_summary() is None and pushes == []
    assert follow_ups.advance_due() == 0
    monkeypatch.setattr(leads, "list_files", lambda: (_ for _ in ()).throw(AssertionError("GitHub read while off")))
    assert leads.check() == []
    monkeypatch.setattr(openings.github_inbox, "list_files", lambda *a, **k: (_ for _ in ()).throw(AssertionError("GitHub read while off")))
    assert openings.check() == []

    class Card:
        status = "applied"
        status_changed_at = applied_at = datetime.utcnow() - timedelta(days=30)
    assert board.nudge_due(Card()) is False
    settings.set("dreamlist.nudge", True)                                        # back on: no restart needed
    assert board.nudge_due(Card()) is True


def test_the_apply_worker_loop_checks_its_switch():
    """It runs in an endless background thread, so check the loop reads its switch each time round."""
    import inspect
    from apps.autoapply.automation import tasks
    worker = inspect.getsource(tasks.start_apply_worker)
    assert 'settings.get("autoapply.worker")' in worker and worker.index('settings.get("autoapply.worker")') < worker.index("_drain_once(app)")


def test_each_app_says_when_its_automation_is_off(client):
    assert "as-off-banner" not in client.get("/").get_data(as_text=True)
    settings.set("autoapply.schedule", False)
    settings.set("leadpursuit.auto_followup", False)
    settings.set("dreamlist.nudge", False)
    swipe = client.get("/autoapply/swipe").get_data(as_text=True)
    assert "Off in <a" in swipe and "<strong>Hourly apply run</strong> (no hourly runs)" in swipe
    assert "<strong>Move due leads to Follow up</strong> (due leads stay under Contacted)" in client.get("/leadpursuit").get_data(as_text=True)
    assert "<strong>Nudge on Applied cards</strong> (no nudges on Applied cards)" in client.get("/dreamlist/").get_data(as_text=True)
    today = client.get("/").get_data(as_text=True)
    assert "AutoApply: no hourly runs" in today and "LeadPursuit: due leads stay under Contacted" in today
    assert "as-off-banner" not in client.get("/tailorkit/resume/").get_data(as_text=True)   # TailorKit has no automation



def test_every_switch_says_what_off_does_and_apply_for_real_names_its_limits(client):
    """#87: each description says what it runs and what "off" does; Apply for real says Swipe mode isn't covered."""
    for s in settings.SWITCHES:
        assert "Off" in s.help and s.when_off, s.key
    live = settings.BY_KEY["autoapply.live"]
    assert "hourly run" in live.label.lower() and "Swipe mode" in live.help and "always sent" in live.help
    assert "always real applications" in settings.BY_KEY["autoapply.worker"].help
    page = client.get("/settings").get_data(as_text=True)
    assert "Dry run: report only" in page and "Swipe mode's own options" in page


def test_settings_goes_back_to_the_page_it_was_opened_from(client):
    """#87: "← Back" returns to where Settings was opened from: the Today gear, the sidebar, an off line."""
    import re
    from urllib.parse import quote
    def back(html):
        return re.search(r'<p class="eyebrow"><a href="([^"]*)">← Back</a>', html).group(1).replace("&amp;", "&")
    assert back(client.get("/settings").get_data(as_text=True)) == "/"                       # a bookmark: Today
    for page in ("/", "/leadpursuit/discover", "/dreamlist/targets", "/autoapply/history"):
        html = client.get(page).get_data(as_text=True)
        link = re.search(r'class="as-nav-link as-nav-settings" href="([^"]*)"', html).group(1).replace("&amp;", "&")
        assert link == "/settings?back=" + quote(page, safe=""), page                       # the sidebar carries it
        assert back(client.get(link).get_data(as_text=True)) == page
    today = client.get("/").get_data(as_text=True)
    assert 'class="as-settings-link bell" href="/settings?back=%2F"' in today                # the Today gear
    settings_page = client.get("/settings?back=%2Fleadpursuit").get_data(as_text=True)
    assert 'as-nav-settings" href="/settings" aria-current="page"' in settings_page        # not back to itself
    assert back(client.get("/settings?back=https%3A%2F%2Fevil.example").get_data(as_text=True)) == "/"


def test_one_short_line_each_and_the_details_behind_an_i(client):
    """#87: a one-line summary always shows; the full text sits behind each switch's "i", closed until tapped."""
    page = client.get("/settings").get_data(as_text=True)
    for s in settings.SWITCHES:
        from markupsafe import escape
        assert len(s.short) <= 80 and str(escape(s.short)) in page, s.key
        assert f'aria-controls="more-{s.key}"' in page and f'<p class="setting-more" id="more-{s.key}" hidden>' in page, s.key
    assert "Swipe mode is sent either way." in page      # Apply for real's caveat is in its short line
