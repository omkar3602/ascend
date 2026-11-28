"""Today, the suite home at /: one card per app and what's waiting on you.

Today reads from several apps, so it lives in the root, not in apps/ (an app
may never import another app). Each app provides its part through
apps/<app>/today.py summary(), which only reads; Today never writes.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, render_template

from apps.autoapply import today as autoapply_today
from apps.dreamlist import today as dreamlist_today
from apps.leadpursuit import today as leadpursuit_today
from apps.tailorkit import today as tailorkit_today

log = logging.getLogger(__name__)
TZ = ZoneInfo("America/New_York")

SUMMARIES = {
    "leadpursuit": leadpursuit_today.summary,
    "dreamlist": dreamlist_today.summary,
    "tailorkit": tailorkit_today.summary,
    "autoapply": autoapply_today.summary,
}

bp = Blueprint("today", __name__, template_folder="templates")


def _gather():
    mounted = current_app.extensions.get("ascend_apps", ())
    cards = {}
    for name, summary in SUMMARIES.items():
        if name not in mounted:
            continue
        try:
            cards[name] = summary()
        except Exception:  # one app's trouble shouldn't take down the home page
            log.exception("[today] %s summary failed", name)
            cards[name] = {"error": True}
    return cards


def up_next(cards):
    """Rows for the Up next table: (what, who or where, app key, app label, url)."""
    rows = []
    leads = cards.get("leadpursuit") or {}
    if leads.get("to_review"):
        n = leads["to_review"]
        rows.append(("Review new leads", f"{n} waiting in Discover", "leadpursuit", "LeadPursuit", leads["discover_url"]))
    for lead in leads.get("follow_ups", []):
        who = ", ".join(part for part in (lead["name"], lead["company"]) if part)
        rows.append(("Follow up", who, "leadpursuit", "LeadPursuit", lead["url"]))
    auto = cards.get("autoapply") or {}
    if auto.get("needs_you"):
        n = auto["needs_you"]
        rows.append(("Answer Tsenta's questions", f"{n} application{'s' if n != 1 else ''} waiting on you",
                     "autoapply", "AutoApply", auto["needs_you_url"]))
    return rows


def by_app(rows):
    """Up next split into one table per app, in the order the apps first
    appear: [(app key, app label, [(what, who or where, url), ...]), ...]."""
    groups = {}
    for what, who, key, label, url in rows:
        groups.setdefault((key, label), []).append((what, who, url))
    return [(key, label, items) for (key, label), items in groups.items()]


def _clock(dt):
    return dt.strftime("%-I:%M %p").replace(":00 ", " ")


def when_utc(value, now_utc=None):
    """A naive-UTC time as New York wall time: "5:00 PM" style, with
    "tomorrow" or a date when it isn't today."""
    if value is None:
        return None
    local = value.replace(tzinfo=timezone.utc).astimezone(TZ)
    today = (now_utc or datetime.utcnow()).replace(tzinfo=timezone.utc).astimezone(TZ).date()
    return _day_prefix(local.date(), today) + _clock(local)


def when_local(value, today=None):
    """A naive local time (TailorKit's job.json) as a short date."""
    if value is None:
        return None
    today = today or date.today()
    if value.date() == today:
        return "today"
    if value.date() == today - timedelta(days=1):
        return "yesterday"
    return value.strftime("%b %-d") if value.year == today.year else value.strftime("%b %-d, %Y")


def _day_prefix(day, today):
    if day == today:
        return ""
    if day == today + timedelta(days=1):
        return "tomorrow "
    if day == today - timedelta(days=1):
        return "yesterday "
    return day.strftime("%b %-d") + ", "


@bp.route("/")
def index():
    cards = _gather()
    now = datetime.now(TZ)
    return render_template(
        "today/index.html",
        active_app="today",
        cards=cards,
        groups=by_app(up_next(cards)),
        date_long=now.strftime("%A, %B %-d"),
        date_short=now.strftime("%A, %b %-d"),
        when_utc=when_utc,
        when_local=when_local,
    )


@bp.route("/settings")
def settings_page():
    """One page for the whole suite (#52): each app's automation on or off,
    Apply for real, light or dark, and this device's notifications."""
    from core import settings
    values = settings.all_values()
    groups = [(key, label, [s for s in settings.SWITCHES if s.app == key]) for key, label in settings.APP_LABELS.items()]
    return render_template("today/settings.html", active_app="settings", groups=groups, values=values)


@bp.route("/settings/<key>", methods=["POST"])
def settings_set(key):
    from flask import jsonify, request
    from core import settings
    switch = settings.BY_KEY.get(key)
    if switch is None:
        return jsonify(error="no such setting"), 404
    body = request.get_json(silent=True) or {}
    if not isinstance(body.get("on"), bool):
        return jsonify(error='send {"on": true} or {"on": false}'), 400
    if switch.danger and body["on"] and body.get("confirm") is not True:   # Apply for real: asked first, every time
        return jsonify(error="confirm first"), 409
    settings.set(key, body["on"])
    return jsonify(key=key, on=settings.get(key))


def init_app(app):
    app.register_blueprint(bp)
    from core import web as core_web
    core_web.back_label(app, "today.index", "Today")   # another page's "←" link (#45)
