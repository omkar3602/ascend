import sqlite3

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()


@event.listens_for(Engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record):
    """WAL lets readers proceed while a background thread holds a write
    transaction across a slow OpenRouter/Gmail call; without it every
    page load blocks on "database is locked" for the duration. synchronous=
    NORMAL is the standard pairing - durable across process crashes, only
    loses the last transaction on a power cut, which is fine here."""
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()
