"""Run a job once a day at a set local time, in a background thread.

It checks every minute instead of sleeping until the target time: a Mac that
sleeps through the moment can leave a long sleep() hanging, so the job would
silently vanish (AutoApply learned this; see
apps/autoapply/automation/auto_apply_schedule.py). Checking each minute self-heals: the
job runs late, never not at all. The day it last ran is saved to a JSON file
before the job runs, so a restart or a failing job never makes it run twice.
A weekdays_only job (#109) skips Saturday and Sunday; one missed on Friday isn't
made up on the weekend, it runs on Monday.
"""
import json
import os
import threading
import time
from datetime import date, datetime

POLL_INTERVAL_S = 60


def is_weekday(now):
    """Monday to Friday. `now` is a local time (New York)."""
    return now.weekday() < 5


class DailyJob:
    def __init__(self, name, *, hour, minute, tz, state_file, job, weekdays_only=False):
        self.weekdays_only = weekdays_only
        self.name, self.hour, self.minute, self.tz = name, hour, minute, tz
        self.state_file, self.job = state_file, job
        self._started = False

    def last_run(self):
        try:
            with open(self.state_file) as fh:
                saved = json.load(fh).get(self.name)
            return date.fromisoformat(saved) if saved else None
        except (OSError, ValueError):
            return None

    def _save(self, day):
        try:
            with open(self.state_file) as fh:
                state = json.load(fh)
        except (OSError, ValueError):
            state = {}
        state[self.name] = day.isoformat()
        os.makedirs(os.path.dirname(self.state_file) or ".", exist_ok=True)
        tmp = self.state_file + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(state, fh)
        os.replace(tmp, self.state_file)

    def is_due(self, now):
        if self.weekdays_only and not is_weekday(now):
            return False
        return (now.hour, now.minute) >= (self.hour, self.minute) and now.date() != self.last_run()

    def tick(self, app, now=None):
        """Run the job if it's due. Returns True if it ran."""
        now = now or datetime.now(self.tz)
        if not self.is_due(now):
            return False
        self._save(now.date())  # first, so a failure can't repeat it all day
        try:
            self.job()
        except Exception:
            app.logger.exception("[%s] failed", self.name)
        return True

    def start(self, app):
        """The background thread. Safe to call more than once."""
        if self._started:
            return
        self._started = True

        def loop():
            with app.app_context():
                app.logger.info("[%s] background thread started", self.name)
                while True:
                    try:
                        self.tick(app)
                    except Exception:
                        app.logger.exception("[%s] check failed", self.name)
                    time.sleep(POLL_INTERVAL_S)

        threading.Thread(target=loop, daemon=True, name=self.name).start()

