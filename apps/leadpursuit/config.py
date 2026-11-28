"""App configuration.

Secrets live in the gitignored `.env` at the Ascend repo root (loaded here
via python-dotenv), never in the launchd plist - the plist only carries
operational vars like PORT/TZ/DRY_RUN. Read `os.environ` only after
`load_dotenv()` has run, which is why it sits at the very top.
"""
import os

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, "..", "..", ".env"))

# LEADPURSUIT_INSTANCE_DIR is for tests (the root conftest.py points it at a temp folder).
INSTANCE_DIR = os.environ.get("LEADPURSUIT_INSTANCE_DIR") or os.path.join(BASE_DIR, "instance")

os.makedirs(INSTANCE_DIR, exist_ok=True)

# A lead's follow-up date is this many days after your most recent message
# to them. On that date a lead still under
# Contacted moves to Follow up on its own (services/follow_ups.py).
FOLLOW_UP_AFTER_DAYS = int(os.environ.get("FOLLOW_UP_AFTER_DAYS", "7"))

# Phase 4b: Claude Duet saves each day's leads to a private GitHub repo as
# leads/YYYY-MM-DD.json (inbox/ until #81; the repo was leads-inbox, now
# ascend-inbox), and the worker checks it once a day at LEADS_INBOX_AT
# (New York time, 10:00 by default: Duet runs at 9). Both unset means
# the check is off (the manual /import still works). The token is a
# fine-grained one, read-only ("Contents: Read") for that one repo; it lives
# in .env only.
LEADS_INBOX_REPO = os.environ.get("LEADS_INBOX_REPO", "").strip()          # owner/name
LEADS_INBOX_TOKEN = os.environ.get("LEADS_INBOX_TOKEN", "").strip()
LEADS_INBOX_DIR = os.environ.get("LEADS_INBOX_DIR", "leads").strip().strip("/")

def _clock(value, default):
    """ "HH:MM" -> (hour, minute); anything else falls back to the default."""
    try:
        hour, minute = (int(part) for part in value.strip().split(":"))
        if 0 <= hour < 24 and 0 <= minute < 60:
            return hour, minute
    except (AttributeError, ValueError):
        pass
    return default


LEADS_INBOX_HOUR, LEADS_INBOX_MINUTE = _clock(os.environ.get("LEADS_INBOX_AT", ""), (10, 0))
