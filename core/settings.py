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
    """label: the switch's name. short: one line, always shown. help: the details behind
    the switch's "i": what it runs and when, what "off" does and doesn't stop, and where its
    effect shows (#87). when_off: a few words for the "Off in Settings" lines."""
    def __init__(self, key, app, label, short, help, when_off, default=True, danger=False):
        self.key, self.app, self.label, self.short, self.help = key, app, label, short, help
        self.when_off, self.default, self.danger = when_off, default, danger


# In the order the settings page shows them.
SWITCHES = [
    Switch("today.summary", "today", "10 AM daily summary",
           "Weekdays at 10 AM: one push with what's waiting across the apps.",
           "At 10 AM, Monday to Friday, after Duet's leads and openings come in at 9:55, one push sums up what's waiting: follow-ups "
           "due, new leads and openings to review, roles to apply to, nudges due, applications needing your answers and jobs "
           "to swipe. Apps with nothing waiting are left out, and on a day with nothing at all there's no push. "
           "Tapping it opens Today. Off: no push; turned back on after 10 AM, it comes the next weekday morning.",
           "no 10 AM summary"),
    Switch("autoapply.schedule", "autoapply", "Hourly apply run",
           "Weekdays, hourly, 6 AM to 9 PM: finds new jobs and runs them through the rules.",
           "Monday to Friday, every hour from 6 AM to 9 PM, AutoApply checks Tsenta's feed, Simplify and JobRight for jobs posted "
           "in the last 3 hours and runs them through its rules. A company that sent you a rejection email in the last 14 days is "
           "skipped. Whether it then applies is the Apply for real "
           "switch below; while that's off, it doesn't scrape Simplify and JobRight. Each run is listed in Auto History, with a push. Off: no runs and no run pushes. "
           "Turned back on within the hour, that hour still runs.",
           "no hourly runs"),
    Switch("autoapply.daily_report", "autoapply", "Daily report",
           "Saves a PDF of each day's runs at 9:45 PM, ready by 10.",
           "At 9:45 PM, after the day's last run at 9, AutoApply saves a PDF of the day's hourly runs: the companies applied to, the ones "
           "skipped and why, with a pie chart, and the companies skipped for a rejection email in the last 14 days. "
           "Each job counts once a day. The reports are under Auto History, Daily reports, where today's so far can be "
           "opened at any time. Off: no report is saved; a finished day can still be made there by hand while its runs' "
           "details are kept (14 days).",
           "no daily report is saved"),
    Switch("autoapply.worker", "autoapply", "Send the jobs you pick",
           "Sends what you swipe right on. Always real applications.",
           "Sends the jobs you swipe right on in Swipe mode, or Apply to in a source tab, to Tsenta, one at a time, "
           "oldest first. These are always real applications, whatever Apply for real says. Off: they wait in the "
           "queue, and go out when this is back on.",
           "jobs you pick wait in the queue"),
    Switch("autoapply.live", "autoapply", "Hourly run applies for real",
           "On: the hourly run submits. Swipe mode is sent either way.",
           "Off (dry run): the hourly run only reports what it would apply to; nothing is submitted, and Simplify and "
           "JobRight aren't scraped, so Swipe mode gets their new jobs only when you tap Sync Jobs. On: it "
           "submits real applications through Tsenta to the jobs that pass its rules, up to 75 a day. This switch "
           "doesn't cover the jobs you pick in Swipe mode: those are always sent (see the switch above).",
           "the hourly run doesn't apply", default=False, danger=True),
    Switch("leadpursuit.auto_followup", "leadpursuit", "Move due leads to Follow up",
           "Contacted leads move to Follow up on their follow-up date.",
           "On a lead's follow-up date, a lead under Contacted moves to Follow up, with a line in its history. "
           "It happens while the Leads board or a company page is open. Off: due leads stay under Contacted "
           "until you move them; their follow-up dates still show.",
           "due leads stay under Contacted"),
    Switch("leadpursuit.inbox", "leadpursuit", "Duet's leads at 9:55 AM",
           "Brings Duet's daily leads into Discover.",
           "At 9:55 AM, Monday to Friday, the leads Duet saved that morning come into Discover, and the 10 AM summary counts "
           "them. Nothing goes on the board until you Keep it. Off: the 9:55 check is skipped; Discover's Import "
           "a list still works. Turned back on after 9:55, the next check is the next weekday morning, and it catches up "
           "on any days missed.",
           "Duet's leads aren't imported"),
    Switch("dreamlist.nudge", "dreamlist", "Nudge on Applied cards",
           "Tags Applied cards with no change in 14 days.",
           "An Applied card with no change in 14 days gets a Nudge tag, and Today counts the nudges due. "
           "Off: no tags and no count; the cards themselves don't change.",
           "no nudges on Applied cards"),
    Switch("dreamlist.inbox", "dreamlist", "Duet's openings at 9:55 AM",
           "Brings Duet's daily openings into Discover.",
           "At 9:55 AM, Monday to Friday, the openings Duet found at your target companies come into DreamList's Discover (target companies "
           "only, no duplicates), and the 10 AM summary counts them. Nothing goes in Applications until you Keep it. Off: the 9:55 check is skipped; Discover's Import "
           "openings still works. Turned back on after 9:55, the next check is the next weekday morning, and it catches "
           "up on any days missed.",
           "Duet's openings aren't imported"),
]
BY_KEY = {s.key: s for s in SWITCHES}


class Text:
    """A line of text on the settings page (#75). Kept in the settings file, which git ignores,
    so personal details stay out of the repo."""
    def __init__(self, key, app, label, short, placeholder=""):
        self.key, self.app, self.label, self.short, self.placeholder = key, app, label, short, placeholder


TEXTS = [
    Text("autoapply.profile_data", "autoapply", "Data Engineer resume",
         "Tsenta resume profile id for data jobs (#177). Empty: they go with your default resume.", "Tsenta profile id"),
    Text("autoapply.profile_backend", "autoapply", "Software Engineer resume",
         "Tsenta resume profile id for software and backend jobs. Empty: the default resume.", "Tsenta profile id"),
    Text("autoapply.profile_ml", "autoapply", "ML/AI resume",
         "Tsenta resume profile id for ML and AI jobs. Empty: the default resume.", "Tsenta profile id"),
    Text("tailorkit.my_name", "tailorkit", "Your name in reachouts",
         "Signs the LinkedIn notes and emails. Empty: your first name from the base resume.", "First name"),
    Text("tailorkit.booking_link", "tailorkit", "Booking link",
         "Where people pick a time, in the quick chat email. Empty: the draft marks it as missing.", "calendly.com/you"),
]
TEXT_BY_KEY = {t.key: t for t in TEXTS}
TEXT_LIMIT = 200
APP_LABELS = {"today": "Today", "autoapply": "AutoApply", "leadpursuit": "LeadPursuit", "dreamlist": "DreamList", "tailorkit": "TailorKit"}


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
    _save(key, bool(value))
    log.info("[settings] %s = %s", key, "on" if value else "off")


def get_text(key):
    """A text setting; "" when it was never set."""
    value = _read().get(TEXT_BY_KEY[key].key)
    return value if isinstance(value, str) else ""


def set_text(key, value):
    if key not in TEXT_BY_KEY:
        raise KeyError(key)
    _save(key, " ".join(value.split())[:TEXT_LIMIT])


def _save(key, value):
    with _lock:
        data = _read()
        data[key] = value
        os.makedirs(os.path.dirname(path()), exist_ok=True)
        tmp = path() + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        os.replace(tmp, path())


def off(app):
    """The switches of `app` that are off (Apply for real aside: being off is its safe state)."""
    values = all_values()
    return [s for s in SWITCHES if s.app == app and not s.danger and not values[s.key]]
