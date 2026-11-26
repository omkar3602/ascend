"""Test bootstrap: an isolated instance dir and a fresh schema per test."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="emailsender-test-")
os.environ["INSTANCE_DIR"] = _tmp
os.environ["SECRET_KEY"] = "test-secret"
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
