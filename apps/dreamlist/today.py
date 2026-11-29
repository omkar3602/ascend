"""What DreamList shows on Today: openings to review in Discover, roles saved and not yet applied to, and
Applied cards that have waited long enough for a nudge."""
from datetime import datetime

from flask import url_for

from apps.dreamlist import board, discover


def summary(now_utc=None):
    now_utc = now_utc or datetime.utcnow()
    cards = board.cards()
    return {
        "built": True,
        "to_review": discover.pending_count(),   # openings waiting in Discover, every day (#112)
        "discover_url": url_for("dreamlist.discover_page"),
        "to_apply": sum(1 for c in cards if board.stage_of(c.status) == "saved"),
        "applied": sum(1 for c in cards if c.applied_at is not None),
        "nudges": sum(1 for c in cards if board.nudge_due(c, now_utc)),
        "url": url_for("dreamlist.index"),
    }
