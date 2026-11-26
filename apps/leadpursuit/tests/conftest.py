"""Test bootstrap: an isolated instance dir and a fresh schema per test."""
import os
import tempfile

# The root conftest.py already points this at a temp folder; set it here too
# so this file is safe on its own.
os.environ.setdefault("LEADPURSUIT_INSTANCE_DIR", tempfile.mkdtemp(prefix="leadpursuit-test-"))
os.environ["SECRET_KEY"] = "test-secret"

import pytest  # noqa: E402

from app import create_app  # noqa: E402
from apps.leadpursuit.db import BIND, db  # noqa: E402

flask_app = create_app(background=False, apps=["leadpursuit"])


@pytest.fixture
def app():
    with flask_app.app_context():
        db.drop_all(bind_key=BIND)
        db.create_all(bind_key=BIND)
        yield flask_app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()
