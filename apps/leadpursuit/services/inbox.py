"""The leads inbox (Phase 4b): Claude Duet's daily file, imported with no
download or upload by you.

Duet ends its daily task by saving leads/YYYY-MM-DD.json to a private GitHub
repo (LEADS_INBOX_REPO). Duet can't reach the Mac, but the Mac can reach
GitHub, so nothing on the laptop is exposed. Once a day (LEADS_INBOX_AT, 10 AM
by default, after Duet's 9 AM run) the worker lists that folder with a
read-only token and runs each new file through the import's own
parser (services/import_sheet.py) into Discover under the file's day, never
straight onto the board. Each file is recorded by path and git sha
(InboxFile), so nothing imports twice. Discover's Import a list stays the
manual fallback.

The file, in the same shape as DreamList's openings (#81):

    {"rows": [{"company": "Versana", "opening_title": "DevOps Engineer",
               "opening_link": "https://...", "recruiter_name": "David Kamp",
               "recruiter_title": "Head of Talent", "recruiter_email": "",
               "recruiter_linkedin": "https://www.linkedin.com/in/..."}]}

and {"rows": []} on a day with none. The older shape still reads: a bare list,
and the sheet's own headers ("Opening title"); headers are matched loosely.
A file is known by its name and git sha, not its folder, so files that moved
from inbox/ to leads/ (#81) aren't read again.

An .xlsx or .csv in the folder works too (first sheet only, as on /import).
"""
import json
import logging
import os
import re
from datetime import date, datetime

import requests

from apps.leadpursuit import config
from apps.leadpursuit.db import db
from apps.leadpursuit.models import InboxFile
from apps.leadpursuit.services import discover, import_sheet

log = logging.getLogger(__name__)

API = "https://api.github.com"
TIMEOUT_S = 30
DAY_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
SUFFIXES = (".json", ".xlsx", ".csv")
STATUS_FILE = "inbox_status.json"


class InboxError(RuntimeError):
    pass


def configured():
    return bool(config.LEADS_INBOX_REPO and config.LEADS_INBOX_TOKEN)


def _headers(accept="application/vnd.github+json"):
    return {"Authorization": f"Bearer {config.LEADS_INBOX_TOKEN}", "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ascend-leads-inbox"}


def _get(url, accept="application/vnd.github+json"):
    try:
        resp = requests.get(url, headers=_headers(accept), timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise InboxError(f"couldn't reach GitHub ({exc.__class__.__name__})") from exc
    if resp.status_code in (401, 403):
        raise InboxError(f"GitHub refused the token (HTTP {resp.status_code}); check LEADS_INBOX_TOKEN "
                         f"can read {config.LEADS_INBOX_REPO}")
    return resp


def list_files():
    """[{path, name, sha}] of the inbox folder's files Ascend can read; [] if the folder isn't there yet."""
    resp = _get(f"{API}/repos/{config.LEADS_INBOX_REPO}/contents/{config.LEADS_INBOX_DIR}")
    if resp.status_code == 404:
        return []
    if resp.status_code != 200:
        raise InboxError(f"GitHub answered HTTP {resp.status_code} listing {config.LEADS_INBOX_DIR}/")
    entries = resp.json()
    if not isinstance(entries, list):
        raise InboxError(f"{config.LEADS_INBOX_DIR} is a file, not a folder")
    return [{"path": e["path"], "name": e["name"], "sha": e["sha"]} for e in entries
            if e.get("type") == "file" and e.get("name", "").lower().endswith(SUFFIXES)]


def download(sha):
    resp = _get(f"{API}/repos/{config.LEADS_INBOX_REPO}/git/blobs/{sha}", accept="application/vnd.github.raw")
    if resp.status_code != 200:
        raise InboxError(f"GitHub answered HTTP {resp.status_code} for that file")
    return resp.content


def parse_json(data):
    """The JSON rows as /import's ParsedSheet: the keys become the header row."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        return import_sheet.ParsedSheet({}, [], [f"Not valid JSON: {exc}"])
    rows = doc.get("rows") if isinstance(doc, dict) else doc
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return import_sheet.ParsedSheet({}, [], ['Expected a list of rows (or {"rows": [...]}), each an object.'])
    if not rows:   # {"rows": []}: Duet ran and found nothing today
        return import_sheet.ParsedSheet({}, [], [])
    headers = []
    for row in rows:
        headers.extend(k for k in row if k not in headers)
    return import_sheet._rows_from_table([headers] + [[row.get(h) for h in headers] for row in rows])


def parse(name, data):
    return parse_json(data) if name.lower().endswith(".json") else import_sheet.parse_upload(name, data)


def import_file(entry):
    """Import one listed file into Discover and record it. Returns the InboxFile. The caller commits."""
    record = InboxFile(path=entry["path"], sha=entry["sha"])
    match = DAY_RE.search(entry["name"])
    try:
        record.day = date.fromisoformat(match.group(1)) if match else None
    except ValueError:
        record.day = None
    if record.day is None:
        record.error = "The file name needs the day, as YYYY-MM-DD.json"
    else:
        sheet = parse(entry["name"], download(entry["sha"]))
        if sheet.errors:
            record.error = "; ".join(sheet.errors)
        elif not sheet.rows:
            record.rows_added = record.rows_skipped = 0
        else:
            run, added, _already = discover.add_rows(sheet.good_rows, record.day, f"Duet inbox: {entry['name']}")
            record.run_id, record.rows_added, record.rows_skipped = run.id, added, len(sheet.bad_rows)
    db.session.add(record)
    return record


def _save_status(**status):
    path = os.path.join(config.INSTANCE_DIR, STATUS_FILE)
    try:
        with open(path + ".tmp", "w") as fh:
            json.dump({**status, "checked_at": datetime.utcnow().isoformat(timespec="seconds")}, fh)
        os.replace(path + ".tmp", path)
    except OSError:
        log.exception("[leads inbox] couldn't save its status")


def status():
    """The last check, for the Discover tab: {checked_at (naive UTC), ok, message} or None."""
    try:
        with open(os.path.join(config.INSTANCE_DIR, STATUS_FILE)) as fh:
            saved = json.load(fh)
        saved["checked_at"] = datetime.fromisoformat(saved["checked_at"])
        return saved
    except (OSError, ValueError, KeyError):
        return None


def check(notify=True):
    """One pass: import every inbox file not yet recorded. Returns the new InboxFile rows."""
    if not configured():
        return []
    done = []
    try:
        seen = {(os.path.basename(p), s) for p, s in db.session.query(InboxFile.path, InboxFile.sha)}
        listing = sorted(list_files(), key=lambda e: e["name"])
        for entry in listing:
            if (entry["name"], entry["sha"]) in seen:
                continue
            record = import_file(entry)
            db.session.commit()   # one file at a time: a later failure keeps the earlier imports
            done.append(record)
            log.info("[leads inbox] %s: %s", entry["path"],
                     record.error or f"{record.rows_added} new rows in Discover for {record.day}")
    except InboxError as exc:
        db.session.rollback()
        log.warning("[leads inbox] %s", exc)
        _save_status(ok=False, message=str(exc))
        return done
    except Exception:
        db.session.rollback()
        _save_status(ok=False, message="The check failed; see the worker log")
        raise
    added = sum(r.rows_added for r in done)
    broken = [r.path for r in done if r.error]          # new this pass: you get a push
    current = {(e["name"], e["sha"]): e["path"] for e in listing}
    still_broken = sorted({current[(os.path.basename(path), sha)] for path, sha in db.session.query(InboxFile.path, InboxFile.sha)
                           .filter(InboxFile.error.isnot(None)) if (os.path.basename(path), sha) in current})
    message = (f"{added} new rows from {len(done)} file(s)" if done else "No new files")
    if still_broken:   # until it's fixed in the repo (a new sha), every check says so
        message += f"; couldn't read {', '.join(still_broken)}"
    _save_status(ok=not still_broken, message=message)
    if notify and (added or broken):
        from core import push
        body = f"{added} new leads from Duet are waiting in Discover." if added else ""
        if broken:
            body = (body + " " if body else "") + f"Couldn't read {', '.join(os.path.basename(p) for p in broken)}."
        push.send_to_all("LeadPursuit", body, "/leadpursuit/discover")
    return done
