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

# The "leadpursuit" bind (see core/db.py). The busy timeout and SECRET_KEY are
# set once for the whole suite in the root app.py.
DATABASE_URI = f"sqlite:///{os.path.join(INSTANCE_DIR, 'emailsender.db')}"

# A lead's follow-up date is this many days after your most recent message
# to them. On that date a lead still under
# Contacted moves to Follow up on its own (services/follow_ups.py).
FOLLOW_UP_AFTER_DAYS = int(os.environ.get("FOLLOW_UP_AFTER_DAYS", "7"))
