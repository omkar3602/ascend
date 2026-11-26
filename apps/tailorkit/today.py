"""What TailorKit shows on Today, the suite home. Read-only."""
from datetime import datetime

from flask import url_for

from apps.tailorkit.services import jobs


def summary():
    last = next((j for j in jobs.all_jobs() if j.get("status") == jobs.DONE), None)
    return {
        "last_company": (last.get("company") or "").strip() if last else "",
        "last_role": (last.get("role") or "").strip() if last else "",
        # job.json stores local time (datetime.now()), not UTC.
        "last_at_local": datetime.fromisoformat(last["created_at"]) if last else None,
        "last_url": url_for("tailorkit.show_job", job_id=last["id"]) if last else None,
        "url": url_for("tailorkit.index"),
    }
