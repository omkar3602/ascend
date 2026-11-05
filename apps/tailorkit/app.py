"""Resume Tailor: a job description + your instructions + one of your base
resumes in, a one-page tailored PDF out. See README.md."""
import logging
import os
from datetime import datetime

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from services import jobs, latex, library, llm

MAX_JD_CHARS = 30000
MAX_INSTRUCTION_CHARS = 5000


class PrefixMiddleware:
    """Serve under URL_PREFIX (e.g. /resume) behind Tailscale Serve, whether
    or not the proxy strips the prefix. Same as email-sender's."""

    def __init__(self, wsgi_app, prefix=""):
        self.wsgi_app = wsgi_app
        self.prefix = prefix.rstrip("/")

    def __call__(self, environ, start_response):
        if self.prefix:
            path = environ.get("PATH_INFO", "")
            if path.startswith(self.prefix + "/") or path == self.prefix:
                environ["PATH_INFO"] = path[len(self.prefix):] or "/"
            environ["SCRIPT_NAME"] = self.prefix
        return self.wsgi_app(environ, start_response)


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "resume-tailor-local")
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.wsgi_app = PrefixMiddleware(app.wsgi_app, prefix=os.environ.get("URL_PREFIX", ""))
    jobs.flag_orphans()

    @app.context_processor
    def inject():
        return {"llm_ready": llm.is_configured(), "model": llm.model_label()}

    @app.template_filter("when")
    def when(iso):
        return datetime.fromisoformat(iso).strftime("%b %-d, %-I:%M %p")

    def _job_or_404(job_id):
        return jobs.load(job_id) or abort(404)

    # --- tailoring ---------------------------------------------------------

    @app.route("/")
    def index():
        prefill = jobs.load(request.args.get("from", "")) or {}
        return render_template("index.html", entries=library.entries(), history=jobs.all_jobs()[:30], prefill=prefill)

    @app.route("/jobs", methods=["POST"])
    def create_job():
        base_key = request.form.get("base") or ""
        jd = (request.form.get("job_description") or "").strip()
        instructions = (request.form.get("instructions") or "").strip()
        problem = None
        if not llm.is_configured():
            problem = "Add your Azure endpoint and key to the .env file first."
        elif library.get(base_key) is None:
            problem = "Pick a base resume."
        elif len(jd) < 50:
            problem = "Paste the job description (it looks empty)."
        elif len(jd) > MAX_JD_CHARS or len(instructions) > MAX_INSTRUCTION_CHARS:
            problem = "That's too long - trim the job description to the posting itself."
        if problem:
            flash(problem, "error")
            return render_template("index.html", entries=library.entries(), history=jobs.all_jobs()[:30],
                                   prefill={"base_key": base_key, "job_description": jd, "instructions": instructions}), 400
        return redirect(url_for("show_job", job_id=jobs.create(base_key, jd, instructions)))

    @app.route("/jobs/<job_id>")
    def show_job(job_id):
        job = _job_or_404(job_id)
        return render_template("job.html", job=job, history=jobs.all_jobs()[:30])

    @app.route("/jobs/<job_id>/status")
    def job_status(job_id):
        job = _job_or_404(job_id)
        return jsonify({k: job.get(k) for k in ("status", "step", "error")})

    @app.route("/jobs/<job_id>/resume.pdf")
    def job_pdf(job_id):
        job = _job_or_404(job_id)
        pdf = jobs.path(job_id, "resume.pdf")
        if job["status"] != jobs.DONE or not os.path.exists(pdf):
            abort(404)
        return send_file(pdf, mimetype="application/pdf", as_attachment=bool(request.args.get("download")),
                         download_name=jobs.download_name(job))

    @app.route("/jobs/<job_id>/resume.tex")
    def job_tex(job_id):
        job = _job_or_404(job_id)
        tex = jobs.path(job_id, "resume.tex")
        if job["status"] != jobs.DONE or not os.path.exists(tex):
            abort(404)
        return send_file(tex, mimetype="text/plain", as_attachment=True,
                         download_name=jobs.download_name(job).replace(".pdf", ".tex"))

    @app.route("/jobs/<job_id>/revise", methods=["POST"])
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
            return redirect(url_for("show_job", job_id=jobs.create(job["base_key"], job["job_description"], instructions, parent_id=job_id)))
        return redirect(url_for("show_job", job_id=job_id))

    @app.route("/jobs/<job_id>/delete", methods=["POST"])
    def delete_job(job_id):
        _job_or_404(job_id)
        jobs.delete(job_id)
        flash("Deleted.", "info")
        return redirect(url_for("index"))

    # --- base resume library ----------------------------------------------

    @app.route("/library")
    def library_page():
        return render_template("library.html", entries=library.entries())

    @app.route("/library", methods=["POST"])
    def library_upload():
        upload = request.files.get("file")
        if not upload or not (upload.filename or "").lower().endswith(".pdf"):
            flash("Choose a PDF.", "error")
        else:
            try:
                key = library.save_upload(request.form.get("label"), upload)
                flash(f"Saved {key.replace('_', ' ')}. It's read the first time you tailor from it.", "info")
            except ValueError as exc:
                flash(str(exc), "error")
        return redirect(url_for("library_page"))

    def _entry_or_404(key):
        return library.get(key) or abort(404)

    @app.route("/library/<key>/original.pdf")
    def library_pdf(key):
        return send_file(_entry_or_404(key).path, mimetype="application/pdf")

    @app.route("/library/<key>/check.pdf")
    def library_check(key):
        """The base resume as this app reads it, typeset with no tailoring -
        compare it with the original to catch anything misread."""
        entry = _entry_or_404(key)
        if not llm.is_configured() and not entry.is_read:
            abort(400)
        out_dir = os.path.join(entry.folder, ".check")
        try:
            pdf = latex.compile_pdf(latex.render_tex(library.structured(entry, refresh=bool(request.args.get("refresh")))), out_dir)
        except Exception as exc:  # noqa: BLE001
            return f"Couldn't read this resume: {exc}", 502
        return send_file(pdf, mimetype="application/pdf", max_age=0)

    @app.route("/library/<key>/delete", methods=["POST"])
    def library_delete(key):
        entry = _entry_or_404(key)
        library.delete(key)
        flash(f"Removed {entry.label}.", "info")
        return redirect(url_for("library_page"))

    return app


app = create_app()

if __name__ == "__main__":
    # Debug stays off: behind Tailscale the Werkzeug debugger would be
    # reachable from other devices.
    app.run(debug=False, use_reloader=False, port=int(os.environ.get("PORT", "8002")), threaded=True)
