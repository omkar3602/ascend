"""Scraper for SimplifyJobs' New-Grad-Positions GitHub repo
(https://github.com/SimplifyJobs/New-Grad-Positions).

Unlike jobright.ai, this needs no browser automation at all: the repo's bot
publishes a structured `listings.json` on the `dev` branch that already has
everything we need, including the real employer application URL directly in
`url` - no login, no scraping, no click-through required.

Only pulls postings under 24 hours old (`common.is_recent`, using the exact
`date_posted` unix timestamp) - the full active set is ~3,100 listings across
every category, most of which are stale for a "what's new today" tab.
"""

import json
import urllib.request
from datetime import datetime, timezone

from apps.autoapply import config as cfg
from apps.autoapply.db import db
from apps.autoapply.models import Job
from apps.autoapply.scrapers import common, description_fetch
from core import job_page

REQUEST_TIMEOUT_S = 30
REREAD_LIMIT = 25   # waiting postings with a bad description, read again per sync
_reread = set()     # ... once each while the process runs: their ids


def sync_jobs(app):
    """Fetches listings.json and upserts active/visible jobs into the DB.
    Returns a summary dict. Must be called inside an app context.
    """
    with urllib.request.urlopen(cfg.SIMPLIFY_LISTINGS_URL, timeout=REQUEST_TIMEOUT_S) as resp:
        entries = json.loads(resp.read())

    now_ts = datetime.now(timezone.utc).timestamp()
    created, updated, skipped, too_old = 0, 0, 0, 0
    with description_fetch.browser_session() as fetch_description:
        for entry in entries:
            if not entry.get("active") or not entry.get("is_visible"):
                continue

            date_posted = entry.get("date_posted")
            if not common.is_recent(None if date_posted is None else now_ts - date_posted):
                too_old += 1
                continue

            data = _parse_entry(entry)
            if not data:
                skipped += 1
                continue

            existing = Job.query.filter_by(source="simplify", external_id=data["external_id"]).first()
            if existing and existing.status != "new":
                skipped += 1
                continue

            # listings.json never has a JD (see _parse_entry). Read it from the
            # posting itself - but only once per job: a description already
            # captured is kept, rather than let a transient failure on resync
            # wipe it back out. One that isn't a description (an application
            # form, a cookie notice: saved before #107) is read again.
            if existing and existing.description and (existing.id in _reread or not job_page.problem(existing.description)):
                data["description"] = existing.description
            else:
                data["description"] = fetch_description(data["job_url"])
                if existing and existing.description:
                    _reread.add(existing.id)

            is_new = common.upsert_job("simplify", data)
            if is_new:
                created += 1
            else:
                updated += 1

            # Commit per job instead of once at the end: fetch_description
            # above opens the real posting in a browser tab, so one
            # transaction around the whole run would stay open, holding its row
            # locks, for the entire sync (~12 min on a cold backfill).
            db.session.commit()
        reread = _reread_bad_descriptions(fetch_description)
    return {"created": created, "updated": updated, "skipped": skipped, "too_old": too_old, "reread": reread}


def _reread_bad_descriptions(fetch_description):
    """Postings still waiting, no longer in the fresh list, whose stored text
    isn't a description (#107): read once more. Anything applied to or passed
    on is never touched. Returns how many were read."""
    waiting = Job.query.filter(Job.source == "simplify", Job.status == "new", Job.description.isnot(None)).order_by(Job.id.desc())
    bad = [job for job in waiting if job.id not in _reread and job.description and job_page.problem(job.description)][:REREAD_LIMIT]
    for job in bad:
        _reread.add(job.id)
        job.description = fetch_description(job.job_url)
        db.session.commit()
    return len(bad)


def _parse_entry(entry):
    job_id = entry.get("id")
    title = entry.get("title")
    url = entry.get("url")
    if not job_id or not title or not url:
        return None

    locations = entry.get("locations") or []

    tags = []
    if entry.get("category"):
        tags.append(entry["category"])
    tags.extend(entry.get("degrees") or [])
    if entry.get("sponsorship") and entry["sponsorship"] != "Other":
        tags.append(entry["sponsorship"])

    return {
        "external_id": job_id,
        "title": title,
        "company": entry.get("company_name"),
        "location": ", ".join(locations) if locations else None,
        "work_mode": None,
        "posted_label": _relative_time(entry.get("date_posted")),
        "tags": ", ".join(dict.fromkeys(tags)),
        "job_url": url,
        "description": None,  # listings.json has no JD field - sync_jobs fetches it from job_url
        "raw_json": json.dumps(entry),
    }


def _relative_time(unix_ts):
    if not unix_ts:
        return None
    try:
        posted = datetime.fromtimestamp(unix_ts, tz=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None

    seconds = max(0, (datetime.now(timezone.utc) - posted).total_seconds())
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} minutes ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} hours ago"
    return f"{int(seconds // 86400)} days ago"
