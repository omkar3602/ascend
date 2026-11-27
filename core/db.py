"""One SQLAlchemy object and one database for the whole suite (Phase 3).

The database is DATABASE_URL: Postgres for the service, SQLite for most
tests. Until Phase 3 each app had its own SQLite file; tools/copy_to_one_database.py
copies both into the one database.
"""
import sqlite3

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()


@event.listens_for(Engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record):
    """Put every SQLite connection in WAL mode.

    In the default "delete" journal mode a writer blocks readers outright, so
    a sync - which holds its write transaction open while it drives a browser -
    makes every page load and every other writer fail with "database is
    locked". WAL lets readers carry on against the last committed snapshot.
    synchronous=NORMAL is the standard pairing: durable across process
    crashes, and only the last transaction can be lost on a power cut.

    Writers still serialize against each other; the busy timeout in
    SQLALCHEMY_ENGINE_OPTIONS is what waits those out.

    Foreign keys are on too, as Postgres always has them, so a test on SQLite
    fails the same way the service would.
    """
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()
