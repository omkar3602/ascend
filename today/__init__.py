"""Today, the suite home at /: one card per app and what's waiting on you.

Today reads from several apps, so it lives in the root, not in apps/ (an app
may never import another app). Each app provides its part through
apps/<app>/today.py summary(), which only reads. The only thing Today writes is
its own Notes card (#155, today/notes.py): a todo list and a free notes box.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, url_for

from apps.autoapply import today as autoapply_today
from apps.dreamlist import today as dreamlist_today
from apps.leadpursuit import today as leadpursuit_today
from apps.tailorkit import today as tailorkit_today
from today import notes

log = logging.getLogger(__name__)
TZ = ZoneInfo("America/New_York")

SUMMARIES = {
    "leadpursuit": leadpursuit_today.summary,
    "dreamlist": dreamlist_today.summary,
    "tailorkit": tailorkit_today.summary,
    "autoapply": autoapply_today.summary,
}

# Today so far (#142): what you did since midnight, New York time. (key, label, the app's counter)
DONE_TODAY = (
    ("leadpursuit", "leads messaged", "lead messaged", leadpursuit_today.done_today),
    ("dreamlist", "applied in DreamList", "applied in DreamList", dreamlist_today.done_today),
)

bp = Blueprint("today", __name__, template_folder="templates")


def day_start_utc(now_utc=None):
    """Midnight New York time, as naive UTC: when Today so far starts again."""
    local = (now_utc or datetime.utcnow()).replace(tzinfo=timezone.utc).astimezone(TZ)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)


def done_today(now_utc=None):
    """[(app key, label, count or None, url)] for the mounted apps; None when an app's count failed."""
    mounted = current_app.extensions.get("ascend_apps", ())
    since = day_start_utc(now_utc)
    tiles = []
    for key, many, one, counter in DONE_TODAY:
        if key not in mounted:
            continue
        try:
            found = counter(since)
            tiles.append((key, one if found["count"] == 1 else many, found["count"], found["url"]))
        except Exception:  # one app's trouble shouldn't take down the home page
            log.exception("[today] %s done_today failed", key)
            tiles.append((key, many, None, None))
    return tiles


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
    dream = cards.get("dreamlist") or {}
    if dream.get("to_review"):
        n = dream["to_review"]
        rows.append(("Review new openings", f"{n} waiting in Discover", "dreamlist", "DreamList", dream["discover_url"]))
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


def _notes_card():
    """(todos, note text, error): the Notes card still draws if its tables aren't there yet
    (code pulled before ./ascend migrate) or the database has trouble."""
    try:
        return notes.todos(day_start_utc()), notes.note_text(), False
    except Exception:
        log.exception("[today] notes failed")
        from core.db import db
        db.session.rollback()
        return [], "", True


@bp.route("/")
def index():
    cards = _gather()
    todos, note, notes_error = _notes_card()
    now = datetime.now(TZ)
    return render_template(
        "today/index.html",
        active_app="today",
        cards=cards,
        done=done_today(),
        groups=by_app(up_next(cards)),
        date_long=now.strftime("%A, %B %-d"),
        date_short=now.strftime("%A, %b %-d"),
        when_utc=when_utc,
        when_local=when_local,
        todos=todos,
        note=note,
        notes_error=notes_error,
        note_limit=notes.NOTE_LIMIT,
        todo_limit=notes.TODO_LIMIT,
    )


# ---------------------------------------------------------------- Notes card (#155)
# Each change works as a plain form post (back to Today) and, from the page's script,
# as a fetch that gets the re-drawn todo list back, so nothing reloads.

def _wants_json():
    return request.is_json or request.accept_mimetypes.best == "application/json"


def _todos_changed():
    if _wants_json():
        return jsonify(html=render_template("today/_todos.html", todos=notes.todos(day_start_utc())))
    return redirect(url_for("today.index") + "#notes")


def _form_value(name):
    body = request.get_json(silent=True) if request.is_json else request.form
    return (body or {}).get(name)


@bp.route("/notes", methods=["POST"])
def note_save():
    text, why = notes.clean(_form_value("text"), notes.NOTE_LIMIT)
    if why:
        return jsonify(error=why), 400
    notes.save_note(text)
    if _wants_json():
        return jsonify(saved=True)
    return redirect(url_for("today.index") + "#notes")


@bp.route("/todos", methods=["POST"])
def todo_add():
    text, why = notes.clean(_form_value("text"), notes.TODO_LIMIT)
    if why:
        return jsonify(error=why), 400
    text = " ".join(text.split())
    if not text:
        return jsonify(error="write the todo first"), 400
    notes.add_todo(text)
    return _todos_changed()


@bp.route("/todos/<int:todo_id>/done", methods=["POST"])
def todo_done(todo_id):
    todo = db_get_todo(todo_id)
    done = _form_value("done")
    if not request.is_json and done in ("0", "1"):   # the plain form sends "1" or "0"
        done = done == "1"
    if not isinstance(done, bool):
        return jsonify(error='send {"done": true} or {"done": false}'), 400
    notes.set_done(todo, done)
    return _todos_changed()


@bp.route("/todos/<int:todo_id>/delete", methods=["POST"])
def todo_delete(todo_id):
    notes.delete_todo(db_get_todo(todo_id))
    return _todos_changed()


@bp.route("/todos/order", methods=["POST"])
def todo_order():
    """The page's drag or arrow keys send the open todos' ids in their new order (#160)."""
    ids = _form_value("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return jsonify(error='send {"ids": [todo ids, top first]}'), 400
    notes.reorder(ids)
    return _todos_changed()


@bp.route("/todos/<int:todo_id>/move", methods=["POST"])
def todo_move(todo_id):
    """One place up or down: the handle's plain form (no script) sends "up"."""
    todo = db_get_todo(todo_id)
    step = {"up": -1, "down": 1}.get(_form_value("direction"))
    if step is None:
        return jsonify(error='send {"direction": "up"} or {"direction": "down"}'), 400
    notes.move(todo, step)
    return _todos_changed()


def db_get_todo(todo_id):
    from core.db import db
    todo = db.session.get(notes.TodayTodo, todo_id)
    if todo is None:
        abort(404)
    return todo


@bp.route("/settings")
def settings_page():
    """One page for the whole suite (#52): each app's automation on or off,
    Apply for real, light or dark, and this device's notifications."""
    from core import settings
    values = settings.all_values()
    groups = [(key, label, [s for s in settings.SWITCHES if s.app == key],
               [t for t in settings.TEXTS if t.app == key]) for key, label in settings.APP_LABELS.items()]
    return render_template("today/settings.html", active_app="settings", groups=groups, values=values,
                           text_value=settings.get_text, text_limit=settings.TEXT_LIMIT)


@bp.route("/settings/<key>", methods=["POST"])
def settings_set(key):
    from flask import jsonify, request
    from core import settings
    if key in settings.TEXT_BY_KEY:
        value = (request.get_json(silent=True) or {}).get("value")
        if not isinstance(value, str):
            return jsonify(error='send {"value": "..."}'), 400
        settings.set_text(key, value)
        return jsonify(key=key, value=settings.get_text(key))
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


def _n(count, one, many=None):
    return f"{count} {one if count == 1 else (many or one + 's')}"


def daily_summary(cards):
    """The 10 AM push (#79): (title, body), or None when nothing is waiting.
    One sentence of what's waiting across LeadPursuit, DreamList and AutoApply;
    an app with nothing waiting is left out."""
    lp, dl, aa = (cards.get(k) or {} for k in ("leadpursuit", "dreamlist", "autoapply"))
    parts = []
    if lp.get("follow_ups_due"):
        parts.append(_n(lp["follow_ups_due"], "follow-up"))
    if lp.get("to_review"):
        parts.append(_n(lp["to_review"], "new lead"))
    if dl.get("to_review"):
        parts.append(_n(dl["to_review"], "new opening"))
    if dl.get("to_apply"):
        parts.append(_n(dl["to_apply"], "role") + " to apply to")
    if dl.get("nudges"):
        parts.append(_n(dl["nudges"], "nudge") + " due")
    if aa.get("needs_you"):
        parts.append(_n(aa["needs_you"], "application") + " needing your answers")
    if aa.get("to_swipe"):
        parts.append(_n(aa["to_swipe"], "job") + " to swipe")
    if not parts:
        return None
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return "Good morning: today in Ascend", f"{listed[0].upper()}{listed[1:]}. Open Ascend to see today's to-dos."


def send_daily_summary():
    """The worker's 10 AM job: after Duet's leads and openings come in at 9:55, one push
    (Monday to Friday, #109)."""
    from core import push, settings
    if not settings.get("today.summary"):
        return None
    # Duet's files first, in case both jobs fire together after the Mac slept through
    # 9:55 and 10:00. Safe to repeat: each inbox imports a file only once (and skips
    # itself when it's off in Settings or not set up).
    from apps.dreamlist import inbox as openings_inbox
    from apps.leadpursuit.services import inbox as leads_inbox
    for check in (leads_inbox.check, openings_inbox.check):
        try:
            check()
        except Exception:
            log.exception("[daily summary] an inbox check failed; summing up what's there")
    # The worker has no web request, and the apps' summaries build their page links
    # (url_for), so they run inside a stand-in request for Today.
    with current_app.test_request_context("/"):
        message = daily_summary(_gather())
    if message:
        push.send_to_all(*message, url="/")
    return message


SUMMARY_HOUR, SUMMARY_MINUTE = 10, 0   # New York; the inboxes are read at 9:55 (core/github_inbox.py)


def init_app(app, background=False):
    app.register_blueprint(bp)
    if background:
        # #79: one push at 10 AM in place of AutoApply's 11 AM and LeadPursuit's 9 AM reminders.
        import os
        from core.daily import DailyJob
        DailyJob("daily summary", hour=SUMMARY_HOUR, minute=SUMMARY_MINUTE, tz=TZ,
                 state_file=os.path.join(app.instance_path, "daily_jobs.json"), job=send_daily_summary,
                 weekdays_only=True).start(app)
    from core import web as core_web
    core_web.back_label(app, "today.index", "Today")   # another page's "←" link (#45)
