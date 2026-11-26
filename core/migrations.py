"""Where each database stands against migrations/, without changing anything.

The app never migrates itself at startup: live schema changes run only through
`./ascend migrate`, which backs up both databases first. This module lets the
service say loudly when a database is behind the code.
"""
import logging

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from core.db import db

log = logging.getLogger(__name__)


def status(app):
    """{bind: (current revision or None, head revision)} for every bind."""
    head = ScriptDirectory(app.extensions["migrate"].directory).get_current_head()
    result = {}
    with app.app_context():
        for bind in app.config.get("SQLALCHEMY_BINDS") or {}:
            with db.engines[bind].connect() as conn:
                result[bind] = (MigrationContext.configure(conn).get_current_revision(), head)
    return result


def warn_if_behind(app):
    """Log one warning per database that isn't at the latest revision. Returns the binds behind."""
    behind = []
    for bind, (current, head) in status(app).items():
        if current != head:
            behind.append(bind)
            log.warning("[migrations] the %s database is at %s but the code expects %s: "
                        "run ./ascend migrate (it backs up first), then restart", bind, current or "no revision", head)
    return behind
