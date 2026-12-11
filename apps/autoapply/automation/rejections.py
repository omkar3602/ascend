"""Companies that sent you a rejection email in the last two weeks (#162).

Tsenta files your job mail by category and, for most rejections, names the
company of the application it answers. Each pass reads the last REJECTED_FOR of
them (a few seconds, read-only) and hands them to filters.rule_recent_rejection.
About one in ten isn't matched to an application; for those the sender's name
and the subject are kept, and the rule looks for the job's company in them.

The last good read is kept in schedule_state, so when Tsenta's inbox can't be
read the pass goes on with that list and says so in the run's notes.
"""

from __future__ import annotations

from datetime import datetime, timezone

from apps.autoapply.automation import filters, schedule_state
from apps.autoapply.automation.candidates import parse_iso
from apps.autoapply.automation.tsenta_mcp import TsentaError
from apps.autoapply.automation.tsenta_oauth import find_needs_login

STATE_KEY = "auto_apply_recent_rejections"


def from_message(row):
    """One list-inbox-messages row -> filters.Rejection, or None without a date."""
    at = parse_iso(row.get("receivedAt"))
    if at is None:
        return None
    company = ((row.get("application") or {}).get("companyName") or "").strip() or None
    text = "" if company else " | ".join(t for t in (row.get("fromName"), row.get("subject")) if t)
    return filters.Rejection(at=at, company=company, text=text)


def _save(found):
    schedule_state.save(STATE_KEY, {
        "read_at": datetime.now(timezone.utc).isoformat(),
        "rejections": [{"at": r.at.isoformat(), "company": r.company, "text": r.text} for r in found],
    })


def _load_saved():
    """([Rejection], when it was read) from the last good read; ([], None) if there is none."""
    saved = schedule_state.load(STATE_KEY)
    if not isinstance(saved, dict):
        return [], None
    found = [filters.Rejection(at=parse_iso(r.get("at")), company=r.get("company"), text=r.get("text") or "")
             for r in saved.get("rejections") or [] if parse_iso(r.get("at"))]
    return found, parse_iso(saved.get("read_at"))


def load(client, notes):
    """Give the rule this pass's rejections. A sign-in problem propagates, like every other Tsenta read."""
    try:
        rows = client.inbox_messages("REJECTION", since_days=filters.REJECTED_FOR.days)
    except TsentaError as exc:
        if find_needs_login(exc):
            raise
        found, read_at = _load_saved()
        kept = f"used the list read {filters.day_text(read_at)}" if read_at else "recently rejected companies were not skipped"
        notes.append(f"rejection emails unavailable ({exc}): {kept}")
    else:
        found = [r for r in map(from_message, rows) if r]
        _save(found)
    filters.set_recent_rejections(found)
    return found
