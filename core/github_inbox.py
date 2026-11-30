"""Reading Claude Duet's files from the private inbox repo (Phase 4b, Red 1b).

Duet can't reach the Mac, but the Mac can reach GitHub: Duet saves each day's
file to a private repo, and the worker reads it with a fine-grained,
read-only token. LEADS_INBOX_REPO and LEADS_INBOX_TOKEN in .env (the same pair
LeadPursuit's leads inbox uses) turn it on; LEADS_INBOX_AT (HH:MM, New York
time, 9:55 by default, so the 10 AM summary counts what came in) is when the check runs, Monday to Friday (#109). The one GitHub reader
for both inboxes (#81): LeadPursuit reads leads/, DreamList reads openings/,
and neither imports the other.
"""
import os

import requests

API = "https://api.github.com"
TIMEOUT_S = 30


class InboxError(RuntimeError):
    pass


def repo():
    return os.environ.get("LEADS_INBOX_REPO", "").strip()


def _token():
    return os.environ.get("LEADS_INBOX_TOKEN", "").strip()


def configured():
    return bool(repo() and _token())


def check_time(default=(9, 55)):
    """(hour, minute) of the daily check, from LEADS_INBOX_AT ("HH:MM")."""
    try:
        hour, minute = (int(part) for part in os.environ.get("LEADS_INBOX_AT", "").strip().split(":"))
        if 0 <= hour < 24 and 0 <= minute < 60:
            return hour, minute
    except ValueError:
        pass
    return default


def check_time_label():
    """The daily check's time as people read it: "9:55 AM", "10 AM"."""
    hour, minute = check_time()
    return f"{hour % 12 or 12}{f':{minute:02d}' if minute else ''} {'AM' if hour < 12 else 'PM'}"


def _get(url, accept="application/vnd.github+json"):
    headers = {"Authorization": f"Bearer {_token()}", "Accept": accept,
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ascend-inbox"}
    try:
        resp = requests.get(url, headers=headers, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise InboxError(f"couldn't reach GitHub ({exc.__class__.__name__})") from exc
    if resp.status_code in (401, 403):
        raise InboxError(f"GitHub refused the token (HTTP {resp.status_code}); check LEADS_INBOX_TOKEN can read {repo()}")
    return resp


def list_files(folder, suffixes=(".json",)):
    """[{path, name, sha}] of a folder's files; [] if the folder isn't there yet."""
    resp = _get(f"{API}/repos/{repo()}/contents/{folder}")
    if resp.status_code == 404:
        return []
    if resp.status_code != 200:
        raise InboxError(f"GitHub answered HTTP {resp.status_code} listing {folder}/")
    entries = resp.json()
    if not isinstance(entries, list):
        raise InboxError(f"{folder} is a file, not a folder")
    return [{"path": e["path"], "name": e["name"], "sha": e["sha"]} for e in entries
            if e.get("type") == "file" and e.get("name", "").lower().endswith(suffixes)]


def download(sha):
    resp = _get(f"{API}/repos/{repo()}/git/blobs/{sha}", accept="application/vnd.github.raw")
    if resp.status_code != 200:
        raise InboxError(f"GitHub answered HTTP {resp.status_code} for that file")
    return resp.content
