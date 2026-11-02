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


@pytest.fixture
def library(app):
    """A resume library with a few role folders, each holding a tiny PDF
    whose bytes name the role, removed again after the test."""
    import shutil

    import config

    root = config.RESUME_LIBRARY_DIR
    for key in ("Software_Engineer", "Data_Engineer", "ML_Engineer", "Data_Scientist"):
        os.makedirs(os.path.join(root, key), exist_ok=True)
        with open(os.path.join(root, key, "Omkar_Jahagirdar.pdf"), "wb") as fh:
            fh.write(f"%PDF-{key}".encode())
    yield root
    shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(autouse=True)
def _empty_library():
    """Tests that don't ask for `library` see none, even if one leaked."""
    import shutil

    import config

    shutil.rmtree(config.RESUME_LIBRARY_DIR, ignore_errors=True)
    yield
