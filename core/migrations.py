"""Where the database stands against migrations/, without changing anything.

The app never migrates itself at startup: live schema changes run only through
`./ascend migrate`, which backs up the database first. This module lets the
service say loudly when the database is behind the code.
"""
import logging

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from core.db import db

log = logging.getLogger(__name__)


def status(app):
    """(current revision or None, head revision) of the suite's database."""
    head = ScriptDirectory(app.extensions["migrate"].directory).get_current_head()
    with app.app_context():
        with db.engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision(), head


def warn_if_behind(app):
    """Log a warning if the database isn't at the latest revision. Returns True if it's behind."""
    current, head = status(app)
    if current != head:
        log.warning("[migrations] the database is at %s but the code expects %s: "
                    "run ./ascend migrate (it backs up first), then restart", current or "no revision", head)
        return True
    return False
