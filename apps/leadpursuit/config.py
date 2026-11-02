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
RESUMES_DIR = os.path.join(INSTANCE_DIR, "resumes")

os.makedirs(INSTANCE_DIR, exist_ok=True)
os.makedirs(RESUMES_DIR, exist_ok=True)

# Gmail OAuth artefacts. The client secret is downloaded by hand from the
# Google Cloud console; the token is written by the OAuth callback route.
GMAIL_CLIENT_SECRET_PATH = os.path.join(INSTANCE_DIR, "gmail_client_secret.json")
GMAIL_TOKEN_PATH = os.path.join(INSTANCE_DIR, "gmail_token.json")

# The user's real resume PDF, uploaded once via Settings (or dropped in by
# hand). When a batch skips tailoring, this exact file is attached - no
# re-rendering from ResumeProfile, so there's no way for it to drift from
# what the user actually wrote. Lives outside the database on purpose: a DB
# wipe should never take the one thing that's expensive to reproduce.
DEFAULT_RESUME_PATH = os.path.join(INSTANCE_DIR, "default_resume.pdf")
# Your own finished resumes, one folder per role (e.g. Software_Engineer/),
# each holding the PDF to attach as-is. See services/resume_library.py.
RESUME_LIBRARY_DIR = os.path.join(INSTANCE_DIR, "resume_library")

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")

# Any model slug from openrouter.ai/models - Claude, GPT, Gemini, Llama,
# DeepSeek, whatever. Used for every drafting / tailoring / posting-fetch call.
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "anthropic/claude-opus-5")

# Soft guard shown in the recruiter-selection UI: above this many ticked for
# one batch, the page warns before drafting - every draft is a cold email a
# real person receives.
BATCH_WARN_ABOVE = int(os.environ.get("BATCH_WARN_ABOVE", "10"))


class Config:
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{os.path.join(INSTANCE_DIR, 'emailsender.db')}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # SQLite allows a single writer at a time, and the draft worker and Gmail
    # poller both hold write transactions across slow external API calls.
    # Wait that out instead of giving up after sqlite3's 5s default. Pairs
    # with the WAL pragma in db.py.
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 30}}
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-secret")

# Days after an email goes out with no reply before the lead shows up under
# "Follow up".
FOLLOW_UP_AFTER_DAYS = int(os.environ.get("FOLLOW_UP_AFTER_DAYS", "6"))
