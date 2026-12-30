"""TailorKit inside Ascend: a job description + your instructions + your base
resume in, a one-page tailored PDF out. Its pages are under /tailorkit/resume
(the Resume tab) and /tailorkit/reachout (the Reachout tab), and its static files at /tailorkit/static. See README.md; the root
app.py calls init_app()."""
import json
import os
from datetime import datetime

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, send_file, url_for

from apps.tailorkit import config
from apps.tailorkit.services import document, jobs, library, llm, pdf_pages, reachout
from core.db import db
from core.models import JobPosting, ResumeVersion
from core.web import app_url, ask

MAX_JD_CHARS = 30000
MAX_INSTRUCTION_CHARS = 5000
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

# Templates are under templates/tailorkit/.
bp = Blueprint("tailorkit", __name__, template_folder="templates", static_folder="static",
               url_prefix="/tailorkit", static_url_path="/static")


# --- Reachout (build plan red 3) ------------------------------------------


def _reachout_page(form, draft=None, status=200):
    lead = ask("lead", form.get("lead"), default=None) if form.get("lead") else None
    runs = [j for j in jobs.all_jobs() if j["status"] == jobs.DONE][:30]
    return render_template("tailorkit/reachout.html", form=form, draft=draft, lead=lead, runs=runs,
                           channels=reachout.CHANNELS, messages=reachout.MESSAGES, made_with=reachout.made_with, has_prompt=reachout.has_prompt(),
                           note_limit=reachout.LINKEDIN_NOTE_LIMIT, can_log=bool(lead) and app_url("leads.board") is not None), status


@bp.route("/reachout/")
def reachout_page():
    """?lead=<LeadPursuit lead id> fills in who it's to; ?run=<resume run> picks the job."""
    form = {"lead": request.args.get("lead", type=int), "run": request.args.get("run", ""),
            "channel": "linkedin", "message": reachout.MESSAGES[0][0]}
    return _reachout_page(form)


@bp.route("/reachout/", methods=["POST"])
def reachout_generate():
    form = {key: (request.form.get(key) or "").strip() for key in
            ("run", "job_description", "name", "title", "company", "channel", "message", "instructions")}
    form["message"] = form["message"] or reachout.MESSAGES[0][0]
    form["lead"] = request.form.get("lead", type=int)
    lead = ask("lead", form["lead"], default=None) if form["lead"] else None
    run = jobs.load(form["run"]) if form["run"] else None
    jd = run["job_description"] if run else form["job_description"]
    recipient = {"name": lead["name"], "title": lead["title"], "company": lead["company"]} if lead else \
        {"name": form["name"], "title": form["title"], "company": form["company"] or (run or {}).get("company", "")}
    problem = None
    if not reachout.has_prompt():
        problem = "Add the Reachout prompts first (in prompts/ and prompts/templates/)."
    elif not llm.is_configured():
        problem = "Add your Azure endpoint and key to the .env file first."
    elif form["channel"] not in dict(reachout.CHANNELS) or form["message"] not in dict(reachout.MESSAGES):
        problem = "Pick a channel and a message."
    elif len(jd or "") < 50:
        problem = "Pick a tailoring run or paste the job description."
    elif not recipient["name"]:
        problem = "Who is it to? Pick a lead in LeadPursuit or type their name."
    elif len(form["instructions"]) > MAX_INSTRUCTION_CHARS:
        problem = f"Keep your instructions under {MAX_INSTRUCTION_CHARS:,} characters."
    elif not run and library.current() is None:
        problem = "Add your base resume first."
    if problem:
        flash(problem, "error")
        return _reachout_page(form, status=400)
    base = None
    if run:   # the base resume as that run had it, never the tailored one
        try:
            with open(jobs.path(run["id"], "base.json")) as fh:
                base = json.load(fh)
        except (OSError, ValueError):
            base = None
    try:
        draft = reachout.generate(jd, recipient, form["channel"], base=base, message=form["message"],
                                  instructions=form["instructions"])
    except Exception as exc:  # noqa: BLE001 - shown on the page
        flash(f"Couldn't write it: {exc}", "error")
        return _reachout_page(form, status=502)
    draft.update(recipient=recipient, lead=form["lead"], channel=form["channel"],
                 job=(run or {}).get("role") or "", job_description=jd)
    draft_id = reachout.save(draft, run_id=run["id"] if run else None)
    return redirect(url_for("tailorkit.reachout_draft", draft_id=draft_id))


@bp.route("/reachout/drafts/<draft_id>")
def reachout_draft(draft_id):
    draft = reachout.load(draft_id) or abort(404)
    form = {"lead": draft.get("lead"), "run": draft.get("run_id") or "", "channel": draft["channel"],
            "instructions": draft.get("instructions", ""), "message": draft.get("message") or reachout.MESSAGES[0][0],
            "job_description": "" if draft.get("run_id") else draft.get("job_description", ""),
            **{k: (draft.get("recipient") or {}).get(k, "") for k in ("name", "title", "company")}}
    return _reachout_page(form, draft=draft)


@bp.route("/reachout/drafts/<draft_id>/log", methods=["POST"])
def reachout_log(draft_id):
    """Sent it: log it in LeadPursuit as "You messaged them", with the prompt version."""
    draft = reachout.load(draft_id) or abort(404)
    text = f"{draft['body']}\n\n(Reachout {draft['channel']}, prompt {reachout.made_with(draft)})"
    name = ask("log_outreach", draft.get("lead"), draft["channel"], text, default=None) if draft.get("lead") else None
    if name:
        reachout.update(draft_id, logged_at=datetime.now().isoformat(timespec="seconds"))
        flash(f"Logged in LeadPursuit: {name} moves to Contacted, with a follow-up in a week.", "info")
    else:
        flash("Couldn't log it: this draft isn't for a LeadPursuit lead.", "error")
    return redirect(url_for("tailorkit.reachout_draft", draft_id=draft_id))


def init_app(app, background):
    app.register_blueprint(bp)
    # How its pages are named in another page's "←" link (#45).
    from core import web as core_web
    core_web.back_label(app, "tailorkit.show_job", lambda job_id: (lambda j: (j.get("role") or j.get("company") or "Resume") if j else None)(jobs.load(job_id)))
    core_web.back_label(app, "tailorkit.reachout_page", "Reachout")
    core_web.back_label(app, "tailorkit.index", "Resume")
    if background:
        # The worker (worker.py), never the website: a website restart leaves runs alone.
        with app.app_context():
            jobs.requeue_interrupted()
        jobs.start_runners(app)


@bp.before_request
def _limit_upload_size():
    # Only TailorKit had a request size cap; keep it to TailorKit's pages.
    request.max_content_length = MAX_UPLOAD_BYTES


@bp.context_processor
def inject():
    return {"llm_ready": llm.is_configured(), "model": llm.model_label(), "emails": config.RESUME_EMAILS}


@bp.app_template_filter("when")
def when(iso):
    return datetime.fromisoformat(iso).strftime("%b %-d, %-I:%M %p")


def _job_or_404(job_id):
    return jobs.load(job_id) or abort(404)


# --- tailoring ---------------------------------------------------------


def _index_page(prefill, status=200):
    base = library.get(prefill.get("base")) or library.current()
    resumes = []   # each resume has its own projects; the page shows the picked one's
    for entry in library.choices():
        names = library.project_names(entry)
        chosen = prefill.get("projects") if entry == base else None
        if names is not None and chosen is None:
            chosen = library.default_projects(library.structured(entry))
        resumes.append({"entry": entry, "chosen": chosen or [],
                        "projects": library.ordered_projects(names, chosen or []) if names is not None else None})
    return render_template("tailorkit/index.html", base=base, resumes=resumes, history=jobs.all_jobs()[:30],
                           prefill=prefill), status


@bp.route("/")
def home():
    return redirect(url_for("tailorkit.index"))


def _posting_prefill(posting_id):
    """?posting=<id>: a job posting from another app (DreamList's Tailor resume),
    its description filled in and the run tied to it."""
    posting = db.session.get(JobPosting, posting_id) if posting_id else None
    if posting is None:
        return {}
    text = posting.description or "\n".join(x for x in (posting.title, posting.company_label, posting.url) if x)
    return {"job_description": text, "posting_id": posting.id,
            "posting_label": f"{posting.title} at {posting.company_label}" if posting.company_label else posting.title}


@bp.route("/resume/")
def index():
    if request.args.get("posting"):
        return _index_page(_posting_prefill(request.args.get("posting", type=int)))
    return _index_page(jobs.load(request.args.get("from", "")) or {})


@bp.route("/resume/jobs", methods=["POST"])
def create_job():
    jd = (request.form.get("job_description") or "").strip()
    instructions = (request.form.get("instructions") or "").strip()
    email = (request.form.get("email") or "").strip()
    # The checkboxes are only on the form once the base resume has been
    # read; without them (None) the run uses the default projects.
    projects = request.form.getlist("projects") if request.form.get("projects_shown") else None
    base = (request.form.get("base") or "").strip()
    entry = library.get(base)
    known = library.project_names(entry)
    problem = None
    if not llm.is_configured():
        problem = "Add your Azure endpoint and key to the .env file first."
    elif library.current() is None:
        problem = "Add your base resume first."
    elif entry is None:
        problem = "That resume isn't there any more - pick another one."
        base, projects = "", None
    elif len(jd) < 50:
        problem = "Paste the job description (it looks empty)."
    elif len(jd) > MAX_JD_CHARS or len(instructions) > MAX_INSTRUCTION_CHARS:
        problem = "That's too long - trim the job description to the posting itself."
    elif email and email not in config.RESUME_EMAILS:
        problem = "Pick one of your emails (RESUME_EMAILS in .env)."
    elif projects and known is not None and not set(projects) <= set(known):
        problem = f"Those projects aren't on your {entry.label} resume - pick the projects again."
        projects = None
    posting_id = request.form.get("posting_id", type=int)
    if posting_id and db.session.get(JobPosting, posting_id) is None:
        posting_id = None
    if problem:
        flash(problem, "error")
        return _index_page({"job_description": jd, "instructions": instructions, "email": email,
                            "projects": projects, "posting_id": posting_id, "base": base}, 400)
    return redirect(url_for("tailorkit.show_job", job_id=jobs.create(jd, instructions, email=email, projects=projects,
                                                                     posting_id=posting_id, base=base)))


@bp.route("/resume/jobs/<job_id>")
def show_job(job_id):
    job = _job_or_404(job_id)
    has_docx = os.path.exists(jobs.path(job_id, "resume.docx"))  # older resumes were LaTeX-only
    version = ResumeVersion.query.filter_by(run_id=job_id).first()
    company_page = app_url("companies.detail", company_id=version.company_id) if version and version.company_id else None
    return render_template("tailorkit/job.html", job=job, history=jobs.all_jobs()[:30], has_docx=has_docx,
                           pdf_name=jobs.download_name(job),
                           company_page=company_page)


@bp.route("/resume/jobs/<job_id>/status")
def job_status(job_id):
    job = _job_or_404(job_id)
    return jsonify({k: job.get(k) for k in ("status", "step", "error")})


@bp.route("/resume/jobs/<job_id>/resume.pdf")
def job_pdf(job_id):
    job = _job_or_404(job_id)
    pdf = jobs.path(job_id, "resume.pdf")
    if job["status"] != jobs.DONE or not os.path.exists(pdf):
        abort(404)
    return send_file(pdf, mimetype="application/pdf", as_attachment=bool(request.args.get("download")),
                     download_name=jobs.download_name(job))


@bp.route("/resume/jobs/<job_id>/view")
def view_pdf(job_id):
    """The resume as page images, with a way back - what Open PDF opens (a bare
    PDF in a new tab has no back button, least of all in the installed app)."""
    job = _job_or_404(job_id)
    pdf = jobs.path(job_id, "resume.pdf")
    if job["status"] != jobs.DONE or not os.path.exists(pdf):
        abort(404)
    has_docx = os.path.exists(jobs.path(job_id, "resume.docx"))
    return render_template("tailorkit/viewer.html", job=job, pages=pdf_pages.count(pdf), has_docx=has_docx,
                           pdf_name=jobs.download_name(job))


@bp.route("/resume/jobs/<job_id>/page-<int:number>.png")
def pdf_page(job_id, number):
    _job_or_404(job_id)
    pdf = jobs.path(job_id, "resume.pdf")
    if not os.path.exists(pdf) or not 1 <= number <= pdf_pages.count(pdf):
        abort(404)
    return send_file(pdf_pages.image(pdf, number), mimetype="image/png", max_age=0)


@bp.route("/resume/jobs/<job_id>/resume.docx")
def job_docx(job_id):
    job = _job_or_404(job_id)
    docx = jobs.path(job_id, "resume.docx")
    if job["status"] != jobs.DONE or not os.path.exists(docx):
        abort(404)
    return send_file(docx, mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                     as_attachment=True, download_name=jobs.download_name(job).replace(".pdf", ".docx"))


@bp.route("/resume/jobs/<job_id>/revise", methods=["POST"])
def revise_job(job_id):
    job = _job_or_404(job_id)
    instructions = (request.form.get("instructions") or "").strip()
    if job["status"] != jobs.DONE:
        flash("Only a finished resume can be revised.", "error")
    elif not instructions:
        flash("Say what to change.", "error")
    elif len(instructions) > MAX_INSTRUCTION_CHARS:
        flash("Those instructions are too long.", "error")
    else:
        return redirect(url_for("tailorkit.show_job", job_id=jobs.create(job["job_description"], instructions, parent_id=job_id,
                                                              email=job.get("email", ""), projects=job.get("projects"),
                                                              base=job.get("base", ""))))
    return redirect(url_for("tailorkit.show_job", job_id=job_id))


@bp.route("/resume/jobs/<job_id>/delete", methods=["POST"])
def delete_job(job_id):
    _job_or_404(job_id)
    jobs.delete(job_id)
    flash("Deleted.", "info")
    return redirect(url_for("tailorkit.index"))


# --- the base resume ---------------------------------------------------


@bp.route("/resume/library")
def library_page():
    return render_template("tailorkit/library.html", base=library.current(), resumes=library.choices())


@bp.route("/resume/library", methods=["POST"])
def library_upload():
    upload = request.files.get("file")
    if not upload or not (upload.filename or "").lower().endswith(".pdf"):
        flash("Choose a PDF.", "error")
    else:
        library.save_upload(upload)
        flash("Replaced your base resume. It's read the next time you tailor.", "info")
    return redirect(url_for("tailorkit.library_page"))


def _base_or_404():
    """?resume=<key> is a variant; without it, the base resume."""
    return library.get(request.args.get("resume")) or abort(404)


@bp.route("/resume/library/original.pdf")
def library_pdf():
    return send_file(_base_or_404().path, mimetype="application/pdf")


@bp.route("/resume/library/check.pdf")
def library_check():
    """A base resume (or variant) as this app reads it, typeset with no tailoring -
    compare it with the original to catch anything misread."""
    entry = _base_or_404()
    if not llm.is_configured() and not entry.is_read:
        abort(400)
    try:
        pdf = document.build(library.structured(entry, refresh=bool(request.args.get("refresh"))), entry.check_dir)
    except Exception as exc:  # noqa: BLE001
        return f"Couldn't read this resume: {exc}", 502
    return send_file(pdf, mimetype="application/pdf", max_age=0)

