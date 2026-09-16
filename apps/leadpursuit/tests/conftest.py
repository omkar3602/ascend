"""Test bootstrap: isolated instance dir, no background threads, no API keys
(so nothing can reach the network by accident), then a fresh schema per test."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="emailsender-test-")
os.environ["INSTANCE_DIR"] = _tmp
os.environ["EMAIL_SENDER_NO_WORKERS"] = "true"
os.environ["SECRET_KEY"] = "test-secret"
# Set (not unset) so load_dotenv can't fill it from a real .env.
os.environ["OPENROUTER_API_KEY"] = ""
os.environ.pop("URL_PREFIX", None)

import pytest  # noqa: E402

from app import app as flask_app  # noqa: E402
from db import db  # noqa: E402


@pytest.fixture
def app():
    with flask_app.app_context():
        db.drop_all()
        db.create_all()
        yield flask_app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()
