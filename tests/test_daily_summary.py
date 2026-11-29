"""Phase 7 (#79): one push at 10 AM with what's waiting across LeadPursuit, DreamList and AutoApply,
in place of AutoApply's 11 AM and LeadPursuit's 9 AM reminders. Draft B, agreed with Omkar."""
from datetime import date, datetime, timedelta

import pytest

import today
from app import create_app
from core import push, settings
from core.db import db
from tests.dbutil import fresh_url


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("ASCEND_SETTINGS_FILE", str(tmp_path / "settings.json"))


def cards(lp=None, dl=None, aa=None):
    return {"leadpursuit": lp or {}, "dreamlist": dl or {}, "autoapply": aa or {}}


def test_draft_b_one_sentence_leaving_out_what_is_not_waiting():
    title, body = today.daily_summary(cards({"follow_ups_due": 3, "to_review": 14}, {"to_apply": 5, "nudges": 0},
                                            {"to_swipe": 24, "needs_you": 0}))
    assert title == "Good morning: today in Ascend"
    assert body == "3 follow-ups, 14 new leads, 5 roles to apply to and 24 jobs to swipe. Open Ascend to see today's to-dos."
    _, body = today.daily_summary(cards({"follow_ups_due": 1}, {"nudges": 1}, {"needs_you": 2}))
    assert body == "1 follow-up, 1 nudge due and 2 applications needing your answers. Open Ascend to see today's to-dos."
    _, body = today.daily_summary(cards(aa={"to_swipe": 1}))
    assert body == "1 job to swipe. Open Ascend to see today's to-dos."
    assert today.daily_summary(cards()) is None                                       # nothing waiting: no push
    assert today.daily_summary({"leadpursuit": {"error": True}}) is None              # an app that failed to load


def test_it_pushes_once_opening_today_and_not_when_off(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "send_to_all", lambda title, body, url="/": sent.append((title, body, url)))
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        monkeypatch.setattr(today, "_gather", lambda: cards({"to_review": 2}))
        assert today.send_daily_summary()[1].startswith("2 new leads.")
        assert sent == [("Good morning: today in Ascend", "2 new leads. Open Ascend to see today's to-dos.", "/")]
        settings.set("today.summary", False)
        assert today.send_daily_summary() is None and len(sent) == 1
        monkeypatch.setattr(today, "_gather", lambda: cards())
        settings.set("today.summary", True)
        assert today.send_daily_summary() is None and len(sent) == 1                  # nothing waiting


def test_it_runs_at_10_in_the_worker_and_the_old_reminders_are_gone(tmp_path, monkeypatch):
    import importlib.util
    from apps.autoapply import web as autoapply_web
    from apps.leadpursuit.services import follow_ups
    from core.daily import DailyJob
    started = []
    for name in ("start_apply_worker", "start_auto_apply_schedule"):
        monkeypatch.setattr(autoapply_web, name, lambda app, name=name: None)
    monkeypatch.setattr("apps.tailorkit.services.jobs.start_runners", lambda app: None)
    monkeypatch.setattr(DailyJob, "start", lambda self, app: started.append((self.name, self.hour, self.minute)))
    create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    assert started == []                                                              # never the website
    create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path, "b.db")}, background=True)
    assert ("daily summary", 10, 0) in started and not any(n == "follow-up reminder" for n, _, _ in started)
    assert importlib.util.find_spec("apps.autoapply.automation.reminders") is None
    assert not hasattr(follow_ups, "send_reminder") and not hasattr(autoapply_web, "start_daily_reminder")
    assert "autoapply.reminder" not in settings.BY_KEY and "leadpursuit.reminder" not in settings.BY_KEY


def test_swipe_mode_count_is_on_autoapplys_today_card(tmp_path):
    from apps.autoapply.models import Job
    from apps.autoapply import today as autoapply_today
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        for i, status in enumerate(("new", "new", "passed")):
            db.session.add(Job(source="simplify", external_id=f"x{i}", title="SWE", company="Acme",
                               job_url=f"https://x.example/{i}", status=status))
        db.session.commit()
        with app.test_request_context("/"):
            assert autoapply_today.summary()["to_swipe"] == 2


def test_the_worker_can_count_with_no_web_request(tmp_path, monkeypatch):
    """The 10 AM job runs in the worker, with an app context but no request: the real counts must still work."""
    from apps.autoapply.models import Job
    sent = []
    monkeypatch.setattr(push, "send_to_all", lambda title, body, url="/": sent.append(body))
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        db.session.add(Job(source="simplify", external_id="y1", title="SWE", company="Acme", job_url="https://y.example/1", status="new"))
        db.session.commit()
        assert today.send_daily_summary() is not None
    assert sent == ["1 job to swipe. Open Ascend to see today's to-dos."]



@pytest.mark.parametrize("day, reads", [(27, True), (28, False), (29, False), (30, True)])   # Friday to Monday
def test_on_a_weekend_the_summary_doesnt_read_duets_files(tmp_path, monkeypatch, day, reads):
    """#109: it still sums up what's waiting."""
    from datetime import datetime
    from apps.dreamlist import inbox as openings_inbox
    from apps.leadpursuit.services import inbox as leads_inbox
    done = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, day, 10, 0, tzinfo=tz)
    monkeypatch.setattr(today, "datetime", Clock)
    monkeypatch.setattr(leads_inbox, "check", lambda: done.append("leads"))
    monkeypatch.setattr(openings_inbox, "check", lambda: done.append("openings"))
    monkeypatch.setattr(today, "_gather", lambda: done.append("count") or cards())
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        today.send_daily_summary()
    assert done == (["leads", "openings"] if reads else []) + ["count"]


def test_the_summary_reads_duets_files_first(tmp_path, monkeypatch):
    """If the Mac slept through 9:55 and 10:00, both jobs run on waking: the summary must still count Duet's files."""
    from apps.dreamlist import inbox as openings_inbox
    from apps.leadpursuit.services import inbox as leads_inbox
    order = []
    monkeypatch.setattr(leads_inbox, "check", lambda: order.append("leads"))
    monkeypatch.setattr(openings_inbox, "check", lambda: order.append("openings"))
    monkeypatch.setattr(today, "_gather", lambda: order.append("count") or cards())
    monkeypatch.setattr("core.daily.is_weekday", lambda now: True)      # whatever day the tests run
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        today.send_daily_summary()
    assert order == ["leads", "openings", "count"]
