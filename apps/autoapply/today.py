"""What AutoApply shows on Today, the suite home. Read-only: nothing here writes."""
from datetime import datetime, timedelta, timezone

from flask import url_for

from apps.autoapply import config as cfg
from apps.autoapply.automation.auto_apply_run import DAILY_CAP, applications_today
from apps.autoapply.automation.auto_apply_schedule import SCHEDULE_DAYS, SCHEDULE_HOURS, SCHEDULE_TZ
from apps.autoapply.models import AutoApplyRun, Job

SCHEDULE_TEXT = "weekdays, hourly, 6 AM to 11 PM"


def next_run_utc(now_utc=None):
    """The next scheduled slot (the top of an hour in SCHEDULE_HOURS, New York
    time) after now, as naive UTC like every other timestamp here."""
    now = (now_utc or datetime.utcnow()).replace(tzinfo=timezone.utc).astimezone(SCHEDULE_TZ)
    slot = now.replace(minute=0, second=0, microsecond=0)
    for _ in range(24 * 8):
        slot = (slot + timedelta(hours=1)).astimezone(SCHEDULE_TZ)
        slot = slot.replace(minute=0, second=0, microsecond=0)
        if slot.weekday() in SCHEDULE_DAYS and slot.hour in SCHEDULE_HOURS:
            return slot.astimezone(timezone.utc).replace(tzinfo=None)
    return None


def summary(now_utc=None):
    now_utc = now_utc or datetime.utcnow()
    last = AutoApplyRun.query.order_by(AutoApplyRun.started_at.desc()).first()
    needs_you = Job.query.filter(Job.applied_via == "auto", Job.status == "needs_review").count()
    from apps.autoapply.automation import user_settings
    swipe = Job.query.filter(Job.status == "new")
    sources = user_settings.load()["swipe_sources"]
    if sources is not None:
        swipe = swipe.filter(Job.source.in_(sources))
    return {
        "applied_today": applications_today(now_utc),
        "daily_cap": DAILY_CAP,
        "dry_run": cfg.dry_run(),
        "schedule": SCHEDULE_TEXT,
        "last_run_at": last.started_at if last else None,
        "next_run_at": next_run_utc(now_utc),
        "needs_you": needs_you,
        "to_swipe": swipe.count(),   # waiting in Swipe mode (the 10 AM summary, #79)
        "url": url_for("swipe.swipe"),
        "runs_url": url_for("history.auto_runs") if last else url_for("swipe.swipe"),
        "needs_you_url": url_for("history.auto_history", status="needs_review"),
    }
