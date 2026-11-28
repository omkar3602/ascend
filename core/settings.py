"""The suite's switches (Phase 7, #52): each app's automation on or off, and
whether AutoApply applies for real. One small JSON file, instance/settings.json
at the repo root, shared by the website and the worker. Every automation reads
its switch each time it's about to run, so a change takes effect on the next
check, with no restart, and it survives restarts.

"Apply for real" replaced the DRY_RUN environment variable: it's off unless
you turn it on on the settings page, and turning it on asks first. Tests point
ASCEND_SETTINGS_FILE at a throwaway file (conftest.py), so they never read the
live switches.
"""
import json
import logging
import os
import threading

log = logging.getLogger(__name__)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_lock = threading.Lock()


class Switch:
    def __init__(self, key, app, label, help, default=True, danger=False):
        self.key, self.app, self.label, self.help = key, app, label, help
        self.default, self.danger = default, danger


# In the order the settings page shows them.
SWITCHES = [
    Switch("autoapply.schedule", "autoapply", "Hourly apply pass",
           "Every hour from 6 AM to 11 PM, AutoApply finds new jobs and applies to the ones that pass its rules."),
    Switch("autoapply.worker", "autoapply", "Apply worker",
           "Sends the jobs you apply to from Swipe mode. Off: they wait in the queue."),
    Switch("autoapply.reminder", "autoapply", "Daily reminder",
           "The 11 AM push about jobs waiting on you."),
    Switch("autoapply.live", "autoapply", "Apply for real",
           "Off: AutoApply only reports what it would apply to. On: it submits real applications through Tsenta.",
           default=False, danger=True),
    Switch("leadpursuit.reminder", "leadpursuit", "Follow-up reminder",
           "The 9 AM push about leads due a follow-up."),
    Switch("leadpursuit.auto_followup", "leadpursuit", "Move leads to Follow up on their own",
           "On a lead's follow-up date it moves from Contacted to Follow up. Off: it stays until you move it."),
    Switch("leadpursuit.inbox", "leadpursuit", "Leads inbox from Duet",
           "The 10 AM check that brings Duet's daily leads into Discover."),
    Switch("dreamlist.nudge", "dreamlist", "Nudge on Applied cards",
           "Applied cards with no reply in 14 days get a Nudge tag, and Today counts them."),
    Switch("dreamlist.inbox", "dreamlist", "Openings inbox from Duet",
           "The 10 AM check that brings Duet's daily openings in under Saved."),
]
BY_KEY = {s.key: s for s in SWITCHES}
APP_LABELS = {"autoapply": "AutoApply", "leadpursuit": "LeadPursuit", "dreamlist": "DreamList"}


def path():
    return os.environ.get("ASCEND_SETTINGS_FILE") or os.path.join(_ROOT, "instance", "settings.json")


def _read():
    try:
        with open(path()) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key):
    """A switch's value; its default when it was never set (or the file can't be read)."""
    switch = BY_KEY[key]
    value = _read().get(key, switch.default)
    return value if isinstance(value, bool) else switch.default


def all_values():
    saved = _read()
    return {s.key: saved[s.key] if isinstance(saved.get(s.key), bool) else s.default for s in SWITCHES}


def set(key, value):
    if key not in BY_KEY:
        raise KeyError(key)
    with _lock:
        data = _read()
        data[key] = bool(value)
        os.makedirs(os.path.dirname(path()), exist_ok=True)
        tmp = path() + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        os.replace(tmp, path())
    log.info("[settings] %s = %s", key, "on" if value else "off")


def off(app):
    """The switches of `app` that are off (Apply for real aside: being off is its safe state)."""
    values = all_values()
    return [s for s in SWITCHES if s.app == app and not s.danger and not values[s.key]]
