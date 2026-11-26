"""App configuration.

Secrets live in a gitignored `.env` at the repo root (loaded here via
python-dotenv), never in the launchd plist - the plist only carries
operational vars like PORT/TZ/URL_PREFIX. Read `os.environ` only after
`load_dotenv()` has run, which is why it sits at the very top.
"""
import os

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

INSTANCE_DIR = os.environ.get("INSTANCE_DIR") or os.path.join(BASE_DIR, "instance")

os.makedirs(INSTANCE_DIR, exist_ok=True)

class Config:
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{os.path.join(INSTANCE_DIR, 'emailsender.db')}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # Wait out a busy SQLite writer instead of giving up after sqlite3's 5s
    # default. Pairs with the WAL pragma in db.py.
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 30}}
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-secret")

# A lead's follow-up date is this many days after your most recent message
# to them. On that date a lead still under
# Contacted moves to Follow up on its own (services/follow_ups.py).
FOLLOW_UP_AFTER_DAYS = int(os.environ.get("FOLLOW_UP_AFTER_DAYS", "7"))
