"""Loaded before every app's tests, and before any app config is imported.

app.py imports every app's config, so each app's test environment is set here
rather than only in that app's own conftest.py: every instance folder points at
a throwaway temp folder (tests must never touch the live instance folders
or resume outputs), the suite's switches are a throwaway file
(so "Apply for real" is off), and TailorKit gets a fake
Azure key. DATABASE_URL is a throwaway SQLite file, or TEST_DATABASE_URL (a
Postgres database that tests empty; see tests/dbutil.py).
"""
import os
import tempfile
import threading

import pytest

_tmp = tempfile.mkdtemp(prefix="ascend-test-")
for _app in ("AUTOAPPLY", "LEADPURSUIT", "TAILORKIT"):
    os.environ[f"{_app}_INSTANCE_DIR"] = os.path.join(_tmp, _app.lower())
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{os.path.join(_tmp, 'ascend.db')}"
os.environ["ASCEND_SETTINGS_FILE"] = os.path.join(_tmp, "settings.json")   # never the live switches (#52)
os.environ["SECRET_KEY"] = "test-secret"
os.environ["AZURE_OPENAI_ENDPOINT"] = "https://test-resource.openai.azure.com/"
os.environ["AZURE_OPENAI_API_KEY"] = "test-key"
if os.environ.get("TEST_DATABASE_URL"):   # a blocked lock fails its test, instead of hanging the suite (#175)
    os.environ["PGOPTIONS"] = "-c lock_timeout=10s"


def _ascend_threads():
    """Running threads whose code is Ascend's own (the workers, schedules and daily jobs)."""
    found = []
    for thread in threading.enumerate():
        target = getattr(thread, "_target", None)
        if (getattr(target, "__module__", None) or "").split(".")[0] in ("apps", "core", "today") and ".tests." not in target.__module__:
            found.append(thread)
    return found


@pytest.fixture(autouse=True)
def no_background_threads_left():
    """A worker a test starts and leaves running polls the shared test database, and can lock
    the tables a later test drops (#175). Fail the test that left it, not the later one."""
    before = set(_ascend_threads())
    yield
    left = [t for t in _ascend_threads() if t not in before]
    for thread in left:
        thread.join(2)   # one that's just finishing is fine
    left = [f"{t.name} ({t._target.__module__}.{t._target.__qualname__})" for t in left if t.is_alive()]
    assert not left, f"this test left background threads running: {', '.join(left)}"
