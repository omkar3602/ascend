"""First sightings (#154): when did a run first see each opening?

Each run records every opening it looks at, from every source, in `seen_openings`
(by normalized URL). For an opening whose posting time can't be verified, the
recency rule then uses its first sighting instead:

- first seen in this run, and the previous run that saw the same source was at most
  FRESH_GAP ago: it appeared since then, so it is new (age counts from now);
- first seen in an earlier run that met the same condition: its age counts from then,
  so after 3 hours it is old;
- first seen after a gap (first run of the day, a Monday, a source that failed): we
  can't tell how old it is, so it stays skipped as before.

Openings with a real posting time don't use any of this.
"""
import logging
from datetime import timedelta, timezone

from sqlalchemy import func

from apps.autoapply.automation import filters
from apps.autoapply.db import db
from apps.autoapply.models import SeenOpening

log = logging.getLogger(__name__)

FRESH_GAP = timedelta(minutes=70)   # runs are hourly; a little slack for a slow one
KEY_LIMIT = 1000                     # characters of normalized URL kept as the key
_CHUNK = 500


def _naive(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def note(cands, now):
    """Record this run's sightings and set `first_seen_at` / `first_seen_fresh` on each candidate.
    Never fails the run: on any trouble the candidates are left as they were (no first sighting)."""
    try:
        with db.session.begin_nested():
            _note(cands, _naive(now))
    except Exception:
        log.exception("[seen] couldn't record first sightings; openings without a posting time stay skipped")
        for c in cands:
            c.first_seen_at, c.first_seen_fresh = None, False


def _note(cands, now):
    last_pass = dict(db.session.query(SeenOpening.source, func.max(SeenOpening.last_seen_at)).group_by(SeenOpening.source).all())
    groups = {}
    for c in cands:
        key = filters.normalize_url(c.url)[:KEY_LIMIT]
        if key:
            groups.setdefault(key, []).append(c)
    keys = list(groups)
    known = {}
    for start in range(0, len(keys), _CHUNK):
        for row in SeenOpening.query.filter(SeenOpening.url_key.in_(keys[start:start + _CHUNK])):
            known[row.url_key] = row
    for key, group in groups.items():
        row = known.get(key)
        if row is None:
            first = group[0]
            previous = last_pass.get(first.source)
            row = SeenOpening(url_key=key, source=first.source, company=first.company, title=first.title,
                              first_seen_at=now, last_seen_at=now,
                              fresh=previous is not None and timedelta(0) <= now - previous <= FRESH_GAP)
            db.session.add(row)
        else:
            row.last_seen_at = max(row.last_seen_at, now)
        for c in group:
            c.first_seen_at, c.first_seen_fresh = row.first_seen_at, row.fresh
    db.session.flush()
