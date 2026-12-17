"""Duet's daily openings (Red 1b, #40): no download or upload by you.

Duet saves openings/YYYY-MM-DD.json to the private inbox repo (ascend-inbox) at 9 AM,
in the same shape as the leads file (#81):

    {"rows": [{"company": "Databricks", "role": "Software Engineer",
               "location": "San Francisco, CA", "link": "https://...",
               "date_posted": "2026-11-27"}]}

Once each weekday (LEADS_INBOX_AT, 9:55 AM by default; #109) the worker reads each file it
hasn't seen, through Import openings' own code (imports.import_openings):
target companies only, AutoApply's role rules, and no duplicates (the same
opening is listed once). New openings wait in Discover (#112), under the file's day. Each file is recorded by
path and git sha in instance/openings_inbox.json, so a file imports once; a
rewritten file (a new sha) is read again and adds only openings not seen yet.
"""
import csv
import io
import json
import logging
import os
import re
from datetime import datetime

from flask import current_app

from core import github_inbox, locks
from core.db import db

from apps.dreamlist import discover, imports

log = logging.getLogger(__name__)

FOLDER = "openings"
STATE_FILE = "openings_inbox.json"
LOCK_FILE = "openings_inbox.lock"
DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
COLUMNS = ("company", "role", "location", "link", "date_posted")


def _state_path():
    return os.path.join(current_app.instance_path, STATE_FILE)


def _load():
    try:
        with open(_state_path()) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _update(change):
    """Read the state file afresh, change it, save it (#171): never write back a stale copy."""
    state = _load()
    change(state)
    locks.write_json(_state_path(), state, indent=1)
    return state


def status():
    """The last check, for Discover: {checked_at (naive UTC), ok, message} or None."""
    last = _load().get("last_check")
    if not last:
        return None
    return {**last, "checked_at": datetime.fromisoformat(last["checked_at"])}


def to_csv(data):
    """Duet's JSON as the .csv Import openings reads. Raises ValueError with a reason."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"Not valid JSON: {exc}") from exc
    rows = doc.get("rows") if isinstance(doc, dict) else doc
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError('Expected {"rows": [...]}, each row an object')
    headers = []
    for row in rows:
        headers.extend(k for k in row if k not in headers)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers or COLUMNS)   # Import openings matches headers loosely: "date_posted", "Date posted"
    for row in rows:
        writer.writerow(["" if row.get(h) is None else str(row.get(h)) for h in headers])
    return out.getvalue().encode()


def check(notify=True):
    """One pass over openings/. Returns [(path, report or None, error or None)] for the files read."""
    from core import settings
    if not github_inbox.configured() or not settings.get("dreamlist.inbox"):   # off in Settings (#52)
        return []
    # One check at a time (#171): the 9:55 job and the 10 AM summary can fire together after
    # the Mac sleeps. The second waits for the first, then has nothing left to do.
    with locks.first_or_wait(os.path.join(current_app.instance_path, LOCK_FILE)) as first:
        if not first:
            log.info("[openings inbox] another check just ran; nothing to do")
            return []
        return _check(notify)


def _check(notify):
    files = _load().get("files", {})
    done = []
    try:
        listing = sorted(github_inbox.list_files(FOLDER), key=lambda e: e["name"])
        for entry in listing:
            if files.get(entry["path"], {}).get("sha") == entry["sha"]:
                continue
            record = {"sha": entry["sha"], "read_at": datetime.utcnow().isoformat(timespec="seconds")}
            report = error = None
            try:
                named = DAY_RE.search(entry["name"])
                report = imports.import_openings(entry["name"].rsplit(".", 1)[0] + ".csv", to_csv(github_inbox.download(entry["sha"])),
                                                 discover.parse_day(named and named.group(0)))
                db.session.commit()   # one file at a time: a later failure keeps the earlier ones
                record.update(added=len(report.added), already=len(report.already), skipped=len(report.skipped))
            except (ValueError, imports.SheetError) as exc:
                db.session.rollback()
                error = record["error"] = str(exc)
            files[entry["path"]] = record
            _record_file(entry["path"], record)
            done.append((entry["path"], report, error))
            log.info("[openings inbox] %s: %s", entry["path"], error or
                     f"{len(report.added)} new, {len(report.already)} already there, {len(report.skipped)} skipped")
    except github_inbox.InboxError as exc:
        db.session.rollback()
        log.warning("[openings inbox] %s", exc)
        _finish(ok=False, message=str(exc))
        return done
    except Exception:
        db.session.rollback()
        _finish(ok=False, message="The check failed; see the worker log")
        raise
    added = sum(len(r.added) for _, r, _e in done if r)
    broken_now = [p for p, _r, e in done if e]
    current = {e["path"]: e["sha"] for e in listing}
    still_broken = sorted(p for p, rec in files.items() if rec.get("error") and current.get(p) == rec.get("sha"))
    message = f"{added} new {'opening' if added == 1 else 'openings'} from {len(done)} file(s)" if done else "No new files"
    if still_broken:
        message += f"; couldn't read {', '.join(still_broken)}"
    _finish(ok=not still_broken, message=message)
    if notify and broken_now:   # new openings are in the 10 AM summary (#79); a file it can't read still pushes
        from core import push
        push.send_to_all("DreamList", f"Couldn't read {', '.join(os.path.basename(p) for p in broken_now)}.", "/dreamlist/discover")
    return done


def _record_file(path, record):
    def change(state):
        state.setdefault("files", {})[path] = record
    _update(change)


def _finish(**last):
    def change(state):
        state["last_check"] = {**last, "checked_at": datetime.utcnow().isoformat(timespec="seconds")}
    try:
        _update(change)
    except OSError:
        log.exception("[openings inbox] couldn't save its status")
