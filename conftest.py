"""Loaded before every app's tests, and before any app config is imported.

app.py imports every app's config, so each app's test environment is set here
rather than only in that app's own conftest.py: every instance folder points at
a throwaway temp folder (tests must never touch the live jobs.db,
emailsender.db or resume outputs), the suite's switches are a throwaway file
(so "Apply for real" is off), and TailorKit gets a fake
Azure key. DATABASE_URL is a throwaway SQLite file, or TEST_DATABASE_URL (a
Postgres database that tests empty; see tests/dbutil.py).
"""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="ascend-test-")
for _app in ("AUTOAPPLY", "LEADPURSUIT", "TAILORKIT"):
    os.environ[f"{_app}_INSTANCE_DIR"] = os.path.join(_tmp, _app.lower())
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{os.path.join(_tmp, 'ascend.db')}"
os.environ["ASCEND_SETTINGS_FILE"] = os.path.join(_tmp, "settings.json")   # never the live switches (#52)
os.environ["AUTOAPPLY_NO_BACKGROUND"] = "1"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["AZURE_OPENAI_ENDPOINT"] = "https://test-resource.openai.azure.com/"
os.environ["AZURE_OPENAI_API_KEY"] = "test-key"
