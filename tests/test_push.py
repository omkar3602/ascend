"""Phase 1b: AutoApply's web push, shared through core/push.py, with
LeadPursuit's morning follow-up reminder on top. One subscription per device."""
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pywebpush import WebPushException

from app import create_app
from apps.autoapply import config as autoapply_config
from apps.leadpursuit import web as leadpursuit_web
from apps.leadpursuit.models import Company, Contact, SearchRun
from apps.leadpursuit.services import follow_ups
from core import push
from core.daily import DailyJob
from core.db import db

NY = ZoneInfo("America/New_York")
SUB = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "p-key", "auth": "a-key"}}


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_BINDS": {
        "autoapply": f"sqlite:///{tmp_path / 'jobs.db'}",
        "leadpursuit": f"sqlite:///{tmp_path / 'emailsender.db'}",
    }}, background=False)
    with app.app_context():
        db.create_all(bind_key=["autoapply", "leadpursuit"])
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def _lead(name, stage, follow_up_on=None, company="Acme"):
    co = Company.query.filter_by(name=company).first() or Company(name=company, normalized_name=company.lower())
    db.session.add(co)
    db.session.flush()
    run = SearchRun(company_id=co.id, kind="import", query_text="t", status="completed")
    db.session.add(run)
    db.session.flush()
    db.session.add(Contact(company_id=co.id, first_surfaced_run_id=run.id, dedupe_key=name, full_name=name,
                           stage=stage, follow_up_on=follow_up_on))
    db.session.commit()


def test_the_key_is_still_autoapplys(app):
    """Every existing subscription is tied to this key; moving push must not change it."""
    assert app.config["VAPID_PRIVATE_KEY_FILE"] == os.path.join(autoapply_config.INSTANCE_DIR, "vapid_private.pem")


def test_subscribe_update_and_unsubscribe(client, app):
    assert client.get("/push/vapid-public-key").get_json()["key"]
    assert os.path.exists(app.config["VAPID_PRIVATE_KEY_FILE"])  # made on first use
    assert client.post("/push/subscribe", json=SUB).get_json() == {"ok": True}
    client.post("/push/subscribe", json={**SUB, "keys": {"p256dh": "new", "auth": "a-key"}})  # same device again
    (sub,) = push.PushSubscription.query.all()
    assert sub.p256dh == "new"
    assert client.post("/push/subscribe", json={"endpoint": "x"}).status_code == 400
    client.post("/push/unsubscribe", json={"endpoint": SUB["endpoint"]})
    assert push.PushSubscription.query.count() == 0


def test_subscriptions_stay_in_jobs_db(app):
    assert push.PushSubscription.__table__.name == "push_subscriptions"
    assert push.PushSubscription.__bind_key__ == "autoapply"


def test_send_to_all_prunes_devices_that_are_gone(app, monkeypatch):
    for n in range(3):
        db.session.add(push.PushSubscription(endpoint=f"https://push.example/{n}", p256dh="p", auth="a"))
    db.session.commit()

    class Gone:
        status_code, text = 410, "gone"

    def fake_webpush(subscription_info, **kwargs):
        if subscription_info["endpoint"].endswith("/1"):
            raise WebPushException("gone", response=Gone())
    monkeypatch.setattr(push, "webpush", fake_webpush)
    assert push.send_to_all("Title", "Body", url="/leadpursuit") == (2, 0, 1)
    assert push.PushSubscription.query.count() == 2


def test_follow_up_reminder_names_who_is_due(app, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "send_to_all", lambda title, body, url="/": sent.append((title, body, url)))
    today = date(2026, 11, 27)
    assert follow_ups.send_reminder(today) == 0 and sent == []  # no one due: no push at all
    _lead("Dee Due", "contacted", follow_up_on=today - timedelta(days=1), company="Globex")
    _lead("Fay Follow", "follow")
    _lead("Nat NotYet", "contacted", follow_up_on=today + timedelta(days=3))
    assert follow_ups.send_reminder(today) == 2
    assert sent == [("2 follow-ups due today", "Dee Due (Globex), Fay Follow (Acme)", "/leadpursuit")]


def test_the_reminder_shortens_a_long_list(app, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "send_to_all", lambda title, body, url="/": sent.append(body))
    for n in range(5):
        _lead(f"Lead {n}", "follow")
    follow_ups.send_reminder(date(2026, 11, 27))
    assert sent == ["Lead 0 (Acme), Lead 1 (Acme), Lead 2 (Acme) and 2 more"]


def test_a_daily_job_runs_once_a_day_even_across_restarts(app, tmp_path):
    runs = []
    state = str(tmp_path / "daily_jobs.json")

    def make():
        return DailyJob("test reminder", hour=9, minute=0, tz=NY, state_file=state, job=lambda: runs.append(1))
    job = make()
    assert not job.tick(app, datetime(2026, 11, 27, 8, 59, tzinfo=NY))  # too early
    assert job.tick(app, datetime(2026, 11, 27, 9, 0, tzinfo=NY))
    assert not job.tick(app, datetime(2026, 11, 27, 9, 1, tzinfo=NY))   # once a day
    assert not make().tick(app, datetime(2026, 11, 27, 18, 0, tzinfo=NY))  # a restart remembers
    assert make().tick(app, datetime(2026, 11, 28, 13, 30, tzinfo=NY))  # a Mac asleep at 9 catches up later
    assert runs == [1, 1]


def test_a_failing_job_still_counts_as_run(app, tmp_path):
    def boom():
        raise RuntimeError("push service down")
    job = DailyJob("x", hour=9, minute=0, tz=NY, state_file=str(tmp_path / "s.json"), job=boom)
    assert job.tick(app, datetime(2026, 11, 27, 9, 5, tzinfo=NY))
    assert job.last_run() == date(2026, 11, 27)  # no retry storm for the rest of the day


def test_the_reminder_starts_only_in_the_service(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(leadpursuit_web.DailyJob, "start", lambda self, app: started.append(self.name))
    binds = {"SQLALCHEMY_BINDS": {"autoapply": f"sqlite:///{tmp_path / 'a.db'}", "leadpursuit": f"sqlite:///{tmp_path / 'l.db'}"}}
    create_app(binds, apps=["leadpursuit"])
    assert started == []
    create_app(binds, background=True, apps=["leadpursuit"])
    assert started == ["follow-up reminder"]


def test_the_bell_is_on_today_and_every_page_loads_it(client):
    html = client.get("/").get_data(as_text=True)
    assert 'class="as-notif-btn bell"' in html
    for path in ("/", "/autoapply/swipe", "/leadpursuit", "/tailorkit/resume/", "/dreamlist/"):
        assert '<script src="/core/static/push.js"></script>' in client.get(path).get_data(as_text=True), path
    assert client.get("/core/static/push.js").status_code == 200
    assert "as-notif-btn" not in client.get("/autoapply/swipe").get_data(as_text=True)  # Phase 1d: the bell lives on Today only
