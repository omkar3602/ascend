"""One generated resume = one folder under instance/outputs/<id>/:

  job.json     inputs, status, and what changed
  base.json    the base resume it was tailored from (the facts it's held to)
  resume.json  the tailored content
  resume.docx  the Word original (what "Download .docx" gives you)
  resume.pdf   the one-page result, converted from that .docx

The folders are the history. Since Phase 3 each run also has a row in the
suite's resume_versions table (core.ResumeVersion), kept in step with job.json
by record(), so other apps can find a company's tailored resumes. Each job
runs on its own thread; the page polls job.json until it's done.
"""
import json
import logging
import os
import re
import secrets
import shutil
import threading
from contextlib import nullcontext
from datetime import datetime, timezone

from flask import current_app, has_app_context

from apps.tailorkit import config
from apps.tailorkit.services import library, tailor
from core import companies
from core.db import db
from core.models import ResumeVersion

log = logging.getLogger(__name__)

QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
_write_lock = threading.Lock()
# LibreOffice and the model calls are the slow parts; two at once is plenty.
_slots = threading.BoundedSemaphore(2)


def _dir(job_id):
    if not re.fullmatch(r"[0-9a-z-]+", job_id or ""):
        raise KeyError(job_id)
    return os.path.join(config.OUTPUTS_DIR, job_id)


def path(job_id, name):
    return os.path.join(_dir(job_id), name)


def load(job_id):
    try:
        with open(path(job_id, "job.json")) as fh:
            return json.load(fh)
    except (OSError, ValueError, KeyError):
        return None


def _read_json(job_id, name):
    with open(path(job_id, name)) as fh:
        return json.load(fh)


def _save(job):
    with _write_lock:
        tmp = path(job["id"], "job.json.tmp")
        with open(tmp, "w") as fh:
            json.dump(job, fh, indent=2)
        os.replace(tmp, path(job["id"], "job.json"))


def _update(job, **fields):
    job.update(fields)
    _save(job)
    if {"status", "company", "role"} & fields.keys():
        record(job)


def _utc(local_iso):
    """job.json's created_at is local time; the database keeps naive UTC."""
    return datetime.fromisoformat(local_iso).astimezone(timezone.utc).replace(tzinfo=None)


def record(job):
    """Bring this run's resume_versions row in line with job.json (adding it
    the first time). Needs an app context; never fails the run: the files are
    what the Resume tab reads."""
    if not has_app_context():
        return
    try:
        row = ResumeVersion.query.filter_by(run_id=job["id"]).first()
        if row is None:
            row = ResumeVersion(run_id=job["id"], created_at=_utc(job["created_at"]))
            db.session.add(row)
        row.parent_run_id = job.get("parent_id")
        row.base_label = job.get("base_label")
        row.status = job["status"]
        row.role = job.get("role") or None
        company_name = job.get("company") or None
        if company_name != row.company_name or (company_name and row.company_id is None):
            row.company_name = company_name
            company = companies.get_or_create(company_name) if company_name else None
            row.company_id = company.id if company else None
        if job.get("posting_id"):
            row.posting_id = job["posting_id"]
        if job["status"] in (DONE, FAILED) and row.finished_at is None:
            row.finished_at = datetime.utcnow()
        db.session.commit()
    except Exception:  # noqa: BLE001 - logged; the run carries on
        db.session.rollback()
        log.exception("couldn't record resume version %s", job.get("id"))


def sync_versions():
    """Add a resume_versions row for every run folder that lacks one (the
    Phase 3 copy runs this once for the runs made before it). Returns how many runs it saw."""
    found = all_jobs()
    for job in found:
        record(job)
    return len(found)


def all_jobs():
    found = []
    for name in os.listdir(config.OUTPUTS_DIR):
        job = load(name)
        if job:
            found.append(job)
    return sorted(found, key=lambda j: j["created_at"], reverse=True)


def delete(job_id):
    shutil.rmtree(_dir(job_id), ignore_errors=True)
    if has_app_context():
        ResumeVersion.query.filter_by(run_id=job_id).delete()
        db.session.commit()


def download_name(job):
    who = re.sub(r"[^A-Za-z0-9]+", "_", job.get("candidate") or "Resume").strip("_")
    where = re.sub(r"[^A-Za-z0-9]+", "_", job.get("company") or "").strip("_")
    return f"{who}_{where}.pdf" if where else f"{who}.pdf"


def create(job_description, instructions, parent_id=None, email="", projects=None, posting_id=None):
    """projects: names of the base resume's projects to include; None = the
    defaults (revisions inherit the parent's). posting_id: the suite's job
    posting it's for, when the job came from another app."""
    job_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    os.makedirs(_dir(job_id))
    job = {
        "id": job_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "status": QUEUED,
        "step": "Waiting to start",
        "base_label": library.LABEL,
        "job_description": job_description,
        "instructions": instructions,
        "parent_id": parent_id,
        "email": email,
        "projects": projects,
        "company": "", "role": "", "candidate": "",
        "changes": [], "notes": [], "pages": None, "error": None,
        "posting_id": posting_id,
    }
    _save(job)
    record(job)
    app = current_app._get_current_object() if has_app_context() else None
    threading.Thread(target=_run, args=(job_id, app), daemon=True, name=f"job-{job_id}").start()
    return job_id


def _run(job_id, app=None):
    # The run's own app context, so record() can write its row from this thread.
    with app.app_context() if app is not None else nullcontext():
        _run_job(job_id)


def _run_job(job_id):
    job = load(job_id)
    with _slots:
        _update(job, status=RUNNING)
        try:
            _work(job)
        except Exception as exc:  # noqa: BLE001 - shown on the page, never raised
            log.exception("job %s failed", job_id)
            _update(job, status=FAILED, error=str(exc), step="Failed")


def _work(job):
    out_dir = _dir(job["id"])
    parent = job.get("parent_id")
    if parent:
        _update(job, step="Loading the previous version")
        base = _read_json(parent, "base.json")
        current = _read_json(parent, "resume.json")
    else:
        entry = library.current()
        if entry is None:
            raise RuntimeError("There's no base resume - add it on the Base resume page.")
        _update(job, step="Reading your base resume" if not entry.is_read else "Loading your base resume")
        base, current = tailor.with_projects(library.structured(entry), job.get("projects")), None
    # The chosen email goes into this run's copy of the base, so every
    # fact-restore (and any revision, which reads this base.json) keeps it.
    base = tailor.with_email(base, job.get("email"))
    with open(os.path.join(out_dir, "base.json"), "w") as fh:
        json.dump(base, fh, indent=2)

    instructions = "\n\n".join(x for x in (job["instructions"], tailor.projects_note(base)) if x)
    _update(job, step="Tailoring to the job description", candidate=base.get("name", ""),
            projects=[p["name"] for p in base.get("projects") or []])
    result = tailor.tailor(base, job["job_description"], instructions, current=current)
    resume, notes = tailor.enforce_facts(base, result.resume.model_dump())
    _update(job, company=result.company, role=result.role, changes=result.changes, step="Typesetting the PDF")

    resume, pages, level, fit_notes = tailor.fit_one_page(
        resume, out_dir, base, job["job_description"], instructions,
        progress=lambda step: _update(job, step=step),
    )
    with open(os.path.join(out_dir, "resume.json"), "w") as fh:
        json.dump(resume, fh, indent=2)
    _update(job, status=DONE, step="Done", pages=pages, level=level, notes=notes + fit_notes)


def flag_orphans():
    """A job left queued/running by a restart will never finish - say so."""
    for job in all_jobs():
        if job["status"] in (QUEUED, RUNNING):
            _update(job, status=FAILED, step="Failed", error="Interrupted by an app restart - run it again.")
