"""Resume profile editor, API key status, and the Gmail OAuth handshake."""
import io
import json
import os

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

import config
from automation import gmail_poller
from db import db
from models import ResumeProfile
from services import gmail_client, llm, naming, resume_import, resume_render
from services import skills as skills_lib
from services.gmail_client import GmailNotConnected

settings_bp = Blueprint("settings", __name__, url_prefix="/settings")


def _gmail_status():
    status = {"client_secret": gmail_client.has_client_secret(), "connected": False, "email": None}
    if status["client_secret"] and gmail_client.is_connected():
        status["connected"] = True
        try:
            status["email"] = gmail_client.get_profile_email()
        except Exception as exc:  # noqa: BLE001 - show the page even if Gmail is flaky
            status["email"] = f"(couldn't read profile: {exc})"
    return status


def _default_resume_status():
    if not os.path.exists(config.DEFAULT_RESUME_PATH):
        return None
    stat = os.stat(config.DEFAULT_RESUME_PATH)
    from datetime import datetime

    # naive UTC, matching every other timestamp in this app (see app.py's
    # local_dt filter, which assumes exactly this and converts for display)
    return {"size_kb": max(1, stat.st_size // 1024), "modified": datetime.utcfromtimestamp(stat.st_mtime)}


def _render(profile, form=None, import_result=None):
    return render_template(
        "settings/settings.html",
        profile=profile,
        form=form or _form_from_profile(profile),
        import_result=import_result,
        keys={"openrouter": llm.is_configured()},
        model=config.OPENROUTER_MODEL,
        warn_above=config.BATCH_WARN_ABOVE,
        gmail=_gmail_status(),
        poller=gmail_poller.get_status(),
        client_secret_path=config.GMAIL_CLIENT_SECRET_PATH,
        default_resume=_default_resume_status(),
    )


def _skills_for_editing(skills):
    """Editable JSON for the settings textarea - always the grouped shape
    (a flat list becomes one group with no category label), so this field
    round-trips through the same "list of objects" validator as
    experience/education/projects rather than needing its own format."""
    if not skills:
        return []
    if skills_lib.is_grouped(skills):
        return skills
    return [{"category": "", "items": skills}]


def _form_from_profile(profile):
    return {
        "full_name": profile.full_name or "",
        "email": profile.email or "",
        "phone": profile.phone or "",
        "location": profile.location or "",
        "linkedin_url": profile.linkedin_url or "",
        "website_url": profile.website_url or "",
        "headline": profile.headline or "",
        "summary": profile.summary or "",
        "outreach_notes": profile.outreach_notes or "",
        "skills_json": json.dumps(_skills_for_editing(profile.skills), indent=2) if profile.skills else "",
        "experience_json": json.dumps(profile.experience, indent=2) if profile.experience else "",
        "education_json": json.dumps(profile.education, indent=2) if profile.education else "",
        "projects_json": json.dumps(profile.projects, indent=2) if profile.projects else "",
    }


def _form_from_import(data):
    return {
        "full_name": data.get("full_name") or "",
        "email": data.get("email") or "",
        "phone": data.get("phone") or "",
        "location": data.get("location") or "",
        "linkedin_url": data.get("linkedin_url") or "",
        "website_url": data.get("website_url") or "",
        "headline": data.get("headline") or "",
        "summary": data.get("summary") or "",
        "outreach_notes": "",
        "skills_json": json.dumps(_skills_for_editing(data.get("skills")), indent=2),
        "experience_json": json.dumps(data.get("experience") or [], indent=2),
        "education_json": json.dumps(data.get("education") or [], indent=2),
        "projects_json": json.dumps(data.get("projects") or [], indent=2),
    }


def _parse_json_list(raw, label, errors):
    raw = (raw or "").strip()
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except ValueError as exc:
        errors.append(f"{label}: not valid JSON ({exc.msg} at line {exc.lineno})")
        return None
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        errors.append(f"{label}: must be a JSON list of objects")
        return None
    return value


@settings_bp.route("")
def index():
    return _render(ResumeProfile.get_or_create())


@settings_bp.route("/resume", methods=["POST"])
def save_resume():
    profile = ResumeProfile.get_or_create()
    form = {k: (request.form.get(k) or "") for k in _form_from_profile(profile)}
    errors = []
    skills = _parse_json_list(form["skills_json"], "Skills", errors)
    experience = _parse_json_list(form["experience_json"], "Experience", errors)
    education = _parse_json_list(form["education_json"], "Education", errors)
    projects = _parse_json_list(form["projects_json"], "Projects", errors)
    if errors:
        for err in errors:
            flash(err, "error")
        return _render(profile, form=form)

    profile.full_name = form["full_name"].strip() or None
    profile.email = form["email"].strip() or None
    profile.phone = form["phone"].strip() or None
    profile.location = form["location"].strip() or None
    profile.linkedin_url = form["linkedin_url"].strip() or None
    profile.website_url = form["website_url"].strip() or None
    profile.headline = form["headline"].strip() or None
    profile.summary = form["summary"].strip() or None
    profile.outreach_notes = form["outreach_notes"].strip() or None
    profile.skills_json = json.dumps(skills)
    profile.experience_json = json.dumps(experience)
    profile.education_json = json.dumps(education)
    profile.projects_json = json.dumps(projects)
    db.session.commit()
    flash("Resume saved.", "info")
    return redirect(url_for("settings.index"))


@settings_bp.route("/resume/import", methods=["POST"])
def import_resume():
    profile = ResumeProfile.get_or_create()
    text = (request.form.get("resume_text") or "").strip()
    if not text:
        flash("Paste your resume text first.", "error")
        return redirect(url_for("settings.index"))
    if not llm.is_configured():
        flash("OPENROUTER_API_KEY isn't set, so the importer can't run.", "error")
        return redirect(url_for("settings.index"))
    try:
        data = resume_import.import_resume_text(text)
    except Exception as exc:  # noqa: BLE001
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("settings.index"))
    flash("Imported - review the fields below, then save.", "info")
    return _render(profile, form=_form_from_import(data), import_result=data)


@settings_bp.route("/resume/preview.pdf")
def preview_pdf():
    profile = ResumeProfile.get_or_create()
    if not profile.is_filled_in:
        abort(404)
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "preview.pdf")
        # Same hard one-page check a real batch gets - this preview should
        # never show something a batch would reject.
        resume_render.fit_to_one_page(profile.to_dict(), path, default_resume_path=config.DEFAULT_RESUME_PATH)
        with open(path, "rb") as fh:
            data = fh.read()
    return send_file(io.BytesIO(data), mimetype="application/pdf", download_name="resume-preview.pdf")


@settings_bp.route("/resume/default.pdf")
def default_resume_file():
    """The exact file uploaded below - what a batch attaches whenever it
    doesn't tailor (see automation/draft_worker.py's `variant == "default"`
    branch)."""
    if not os.path.exists(config.DEFAULT_RESUME_PATH):
        abort(404)
    profile = ResumeProfile.get_or_create()
    return send_file(
        config.DEFAULT_RESUME_PATH, mimetype="application/pdf",
        download_name=naming.resume_filename(profile.full_name),
    )


@settings_bp.route("/resume/default", methods=["POST"])
def upload_default_resume():
    upload = request.files.get("default_resume_pdf")
    if not upload or not upload.filename:
        flash("Choose a PDF file first.", "error")
        return redirect(url_for("settings.index"))
    if not upload.filename.lower().endswith(".pdf"):
        flash("That doesn't look like a PDF - save it as one first.", "error")
        return redirect(url_for("settings.index"))
    upload.save(config.DEFAULT_RESUME_PATH)
    flash("Default resume saved - it's attached exactly as-is whenever a batch doesn't tailor.", "info")
    return redirect(url_for("settings.index"))


@settings_bp.route("/resume/default", methods=["DELETE"])
def delete_default_resume():
    if os.path.exists(config.DEFAULT_RESUME_PATH):
        os.remove(config.DEFAULT_RESUME_PATH)
    return jsonify({"ok": True})


# --- Gmail OAuth -----------------------------------------------------------

@settings_bp.route("/gmail/connect")
def gmail_connect():
    redirect_uri = url_for("settings.gmail_callback", _external=True)
    try:
        auth_url, state, code_verifier = gmail_client.build_auth_url(redirect_uri)
    except GmailNotConnected as exc:
        flash(str(exc), "error")
        return redirect(url_for("settings.index"))
    session["gmail_oauth_state"] = state
    session["gmail_oauth_redirect_uri"] = redirect_uri
    session["gmail_oauth_code_verifier"] = code_verifier
    return redirect(auth_url)


@settings_bp.route("/gmail/callback")
def gmail_callback():
    state = session.pop("gmail_oauth_state", None)
    redirect_uri = session.pop("gmail_oauth_redirect_uri", None) or url_for(
        "settings.gmail_callback", _external=True
    )
    code_verifier = session.pop("gmail_oauth_code_verifier", None)
    if request.args.get("error"):
        flash(f"Google returned an error: {request.args['error']}", "error")
        return redirect(url_for("settings.index"))
    if not state or request.args.get("state") != state:
        flash("OAuth state mismatch - start the connection again.", "error")
        return redirect(url_for("settings.index"))
    if not code_verifier:
        # Started the flow in a different session (or the session cookie
        # didn't round-trip) - the token exchange would fail regardless
        # since Google already saw a code_challenge for a verifier we no
        # longer have. Restarting from /gmail/connect is the only fix.
        flash("The connection expired before Google redirected back - start the connection again.", "error")
        return redirect(url_for("settings.index"))
    try:
        gmail_client.finish_auth(redirect_uri, request.url, state, code_verifier)
    except Exception as exc:  # noqa: BLE001
        flash(f"Gmail connection failed: {exc}", "error")
        return redirect(url_for("settings.index"))
    flash("Gmail connected.", "info")
    return redirect(url_for("settings.index"))


@settings_bp.route("/gmail/disconnect", methods=["POST"])
def gmail_disconnect():
    gmail_client.disconnect()
    flash("Gmail disconnected.", "info")
    return redirect(url_for("settings.index"))


@settings_bp.route("/status.json")
def status_json():
    return jsonify({"openrouter": llm.is_configured(), "gmail": _gmail_status()})
