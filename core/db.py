"""One SQLAlchemy object for the whole suite.

Each app keeps its own SQLite file as a Flask-SQLAlchemy bind
(SQLALCHEMY_BINDS["autoapply"] is jobs.db, ["leadpursuit"] is emailsender.db),
and every model names its bind with __bind_key__. There is deliberately no
default database: a query that forgets its bind fails loudly instead of
landing in the other app's file.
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
    """
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def _foreign_keys_on(dbapi_connection, connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def enforce_foreign_keys(engine):
    """Turn on SQLite foreign keys for one engine only (LeadPursuit had them
    on; AutoApply never did, and switching them on there is a separate change)."""
    if not event.contains(engine, "connect", _foreign_keys_on):
        event.listen(engine, "connect", _foreign_keys_on)


def bind_connection(bind_key):
    """The session's connection to one app's database, for raw SQL."""
    return db.session.connection(bind_arguments={"bind": db.engines[bind_key]})
