"""App configuration.

Secrets live in the gitignored `.env` at the Ascend repo root (`.env.example`
lists what it can hold; loaded here via python-dotenv), never in the launchd
plist - the plist only carries operational vars (PORT, TZ, VAPID_CONTACT_EMAIL).
Read `os.environ` only after `load_dotenv()` has run, which is why it sits at
the very top.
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
# ascend-inbox), and the worker checks it once each weekday at LEADS_INBOX_AT
# (New York time, 9:55 by default: Duet runs at 9, the summary goes at 10). Unless both are
# set, the check is off (Discover's Import a list still works). The token is a
# fine-grained one, read-only ("Contents: Read") for that one repo; it lives
# in .env only.
# The repo, token and time (LEADS_INBOX_REPO, LEADS_INBOX_TOKEN, LEADS_INBOX_AT)
# are read by core/github_inbox.py, shared with DreamList's openings (#81).
LEADS_INBOX_DIR = os.environ.get("LEADS_INBOX_DIR", "leads").strip().strip("/")
