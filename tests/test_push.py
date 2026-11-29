"""Phase 1b: AutoApply's web push, shared through core/push.py, and the
once-a-day jobs (core/daily.py). One subscription per device."""
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pywebpush import WebPushException

from tests.dbutil import fresh_url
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
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}, background=False)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def _lead(name, stage, follow_up_on=None, company="Acme"):
    co = Company.query.filter_by(name=company).first() or Company(name=company, normalized_name=company.lower(), on_leads_board=True)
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


def test_subscriptions_keep_their_table(app):
    assert push.PushSubscription.__table__.name == "push_subscriptions"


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


def test_a_weekday_job_skips_the_weekend_and_runs_on_monday(app, tmp_path):
    """#109. A run missed on Friday (the Mac asleep) isn't made up on Saturday; Monday's comes as usual."""
    runs = []
    job = DailyJob("inbox", hour=9, minute=55, tz=NY, state_file=str(tmp_path / "s.json"), job=lambda: runs.append(1), weekdays_only=True)
    assert job.tick(app, datetime(2026, 11, 26, 9, 55, tzinfo=NY))            # Thursday; Friday is slept through
    for day, hour in ((28, 8), (28, 9), (28, 12), (29, 12), (29, 23)):        # Saturday and Sunday
        assert not job.tick(app, datetime(2026, 11, day, hour, 58, tzinfo=NY))
    assert not job.tick(app, datetime(2026, 11, 30, 9, 54, tzinfo=NY))
    assert job.tick(app, datetime(2026, 11, 30, 9, 55, tzinfo=NY)) and len(runs) == 2


def test_a_failing_job_still_counts_as_run(app, tmp_path):
    def boom():
        raise RuntimeError("push service down")
    job = DailyJob("x", hour=9, minute=0, tz=NY, state_file=str(tmp_path / "s.json"), job=boom)
    assert job.tick(app, datetime(2026, 11, 27, 9, 5, tzinfo=NY))
    assert job.last_run() == date(2026, 11, 27)  # no retry storm for the rest of the day


def test_the_daily_jobs_start_only_in_the_service(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(leadpursuit_web.DailyJob, "start", lambda self, app: started.append(self.name))
    binds = {"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)}
    create_app(binds, apps=["leadpursuit"])
    assert started == []
    create_app(binds, background=True, apps=["leadpursuit"])
    assert started == ["daily summary", "dismissed cleanup"]   # #79: the 10 AM summary replaced the 9 AM reminder; #67


def test_the_bell_is_on_settings_and_every_page_loads_it(client):
    """Since #52 the bell is on the settings page, not Today."""
    assert 'class="as-notif-btn bell"' in client.get("/settings").get_data(as_text=True)
    assert "as-notif-btn" not in client.get("/").get_data(as_text=True)
    for path in ("/", "/autoapply/swipe", "/leadpursuit", "/tailorkit/resume/", "/dreamlist/"):
        assert '<script src="/core/static/push.js"></script>' in client.get(path).get_data(as_text=True), path
    assert client.get("/core/static/push.js").status_code == 200
    assert "as-notif-btn" not in client.get("/autoapply/swipe").get_data(as_text=True)  # the bell lives on Settings only
