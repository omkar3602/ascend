"""A fresh database for one test.

SQLite in the test's tmp_path by default. Set TEST_DATABASE_URL to a Postgres
database to run the same tests against Postgres (CI does both); it is emptied
first, so never point it at a database you care about.
"""
import os

from sqlalchemy import create_engine, text


def fresh_url(tmp_path, name="ascend.db"):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{tmp_path / name}"
    empty(url)
    return url


def empty(url):
    """Drop every table (and Alembic's version table) in a Postgres test database."""
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("SET lock_timeout = '10s'"))
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
    finally:
        engine.dispose()
