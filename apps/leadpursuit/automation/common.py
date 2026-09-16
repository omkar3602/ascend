"""Bits shared by the two queue workers (search runs and draft batches)."""
import time
from datetime import datetime

from db import db

STATUS_WRITE_ATTEMPTS = 5


def commit_with_retry(app):
    """Commit, retrying through transient SQLite lock contention - a lost
    status write would strand a row in 'running' forever."""
    for attempt in range(1, STATUS_WRITE_ATTEMPTS + 1):
        try:
            db.session.commit()
            return
        except Exception:  # noqa: BLE001 - "database is locked"
            db.session.rollback()
            if attempt == STATUS_WRITE_ATTEMPTS:
                raise
            app.logger.warning("[worker] commit failed (attempt %s), retrying", attempt)
            time.sleep(attempt)


def flag_orphans(app, model, running_status, failed_status, label):
    """Anything still 'running' when the process starts was cut off by a
    crash or restart. Mark it failed rather than re-run it: an email could
    already have been sent, so we can't know what already landed."""
    orphans = model.query.filter_by(status=running_status).all()
    for row in orphans:
        row.status = failed_status
        row.finished_at = datetime.utcnow()
        row.error_message = (
            "Interrupted by a service restart mid-run. Nothing was rolled back - check "
            "what was saved, then start again if needed."
        )
        app.logger.warning("[%s] flagged orphaned %s %s as failed", label, model.__name__, row.id)
    if orphans:
        db.session.commit()


class StepLogger:
    """Tiny holder so step functions can log to the app log and the row."""

    def __init__(self, app, row, label):
        self.app = app
        self.row = row
        self.label = label

    def note(self, line):
        self.app.logger.info("[%s] %s %s: %s", self.label, type(self.row).__name__, self.row.id, line)
        self.row.append_step_log(line)
