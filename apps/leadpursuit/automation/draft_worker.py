"""Draft stage: turn one DraftBatch (chosen contacts + chosen role) into
per-recipient EmailMessage drafts.

Claim-before-work queue, same pattern as the rest of this app's background
work. Contacts arrive (from an import or the leads board) with an email
already attached; anyone without one is simply not draftable. Order of operations: partition by who has an email, fetch the
posting if the role is an imported link, tailor and render the resume once,
write a single role-level email, then copy it per recipient with the
greeting filled in.
"""
import json
import logging
import os
import shutil
import threading
import time
from datetime import datetime

import config
from automation.common import StepLogger, commit_with_retry, flag_orphans
from db import db
from models import (
    RUN_COMPLETED,
    RUN_COMPLETED_WITH_ERRORS,
    RUN_FAILED,
    RUN_QUEUED,
    RUN_RUNNING,
    Contact,
    DraftBatch,
    EmailMessage,
    ResumeProfile,
)
from ats_boards import ats_name
from services import drafting, gmail_client, llm, naming, opening_fetch, resume_library, resume_render, resume_tailor

log = logging.getLogger(__name__)

POLL_INTERVAL_S = 3
ERROR_BACKOFF_S = 5
LABEL = "draft worker"

_started = False


def start_draft_worker(app):
    global _started
    if _started:
        return
    _started = True
    with app.app_context():
        flag_orphans(app, DraftBatch, RUN_RUNNING, RUN_FAILED, LABEL)
    threading.Thread(target=_loop, args=(app,), daemon=True, name="draft-worker").start()
    app.logger.info("[%s] started", LABEL)


def _loop(app):
    while True:
        try:
            with app.app_context():
                batch_id = _claim_next_queued()
            if batch_id is None:
                time.sleep(POLL_INTERVAL_S)
                continue
            with app.app_context():
                _process_batch(app, batch_id)
        except Exception:  # noqa: BLE001 - this thread must never die
            app.logger.exception("[%s] loop error - backing off", LABEL)
            time.sleep(ERROR_BACKOFF_S)


def _claim_next_queued():
    batch = (
        DraftBatch.query.filter_by(status=RUN_QUEUED)
        .order_by(DraftBatch.created_at.asc())
        .first()
    )
    if batch is None:
        return None
    batch_id = batch.id
    batch.status = RUN_RUNNING
    batch.started_at = datetime.utcnow()
    db.session.commit()
    return batch_id


def _opening_dict(opening):
    if opening is None:
        return None
    return {
        "title": opening.title,
        "url": opening.url,
        "location": opening.location,
        "description_snippet": opening.description_snippet,
    }


def _process_batch(app, batch_id):
    batch = db.session.get(DraftBatch, batch_id)
    if batch is None:
        return
    ctx = StepLogger(app, batch, LABEL)
    company, opening = batch.company, batch.opening
    # force_general_outreach keeps job_opening_id on the record (so the link
    # stays visible) but the rest of the pipeline treats this batch exactly
    # like general outreach - no fetch, no tailoring toward it, no mention
    # of it in the drafted email.
    if batch.force_general_outreach and opening is not None:
        ctx.note(f"Drafting as general outreach - ignoring the linked opening ({opening.title})")
        opening = None
    app.logger.info("[%s] batch %s: starting for %r (%s)", LABEL, batch.id, company.name, batch.role_label)

    try:
        contacts = (
            Contact.query.filter(Contact.id.in_(batch.contact_ids), Contact.company_id == company.id)
            .order_by(Contact.id.asc())
            .all()
        )
        batch.contacts_selected = len(contacts)
        if not contacts:
            batch.error_message = "No contacts were selected."
            _finish(ctx, RUN_FAILED)
            return
        if not llm.is_configured():
            batch.error_message = "OPENROUTER_API_KEY is not set - drafting needs it."
            _finish(ctx, RUN_FAILED)
            return
        profile = ResumeProfile.get_or_create()
        if not profile.is_filled_in:
            batch.error_message = "Your resume profile is empty - fill it in on the Settings page first."
            _finish(ctx, RUN_FAILED)
            return

        reachable = _step_reachable(ctx, contacts)
        if not reachable:
            ctx.note("None of the selected contacts has an email on file - no drafts created")
            _finish(ctx, RUN_COMPLETED_WITH_ERRORS)
            return

        _step_fetch_opening(ctx, company, opening)
        snapshot = _step_resume(ctx, company, opening, profile)
        if batch.resume_only:
            ctx.note("Resume-only batch - no email drafted")
        else:
            if not _step_draft(ctx, company, opening, profile):
                _finish(ctx, RUN_FAILED)
                return
            _step_instantiate(ctx, reachable, opening, snapshot, profile)
    except Exception as exc:  # noqa: BLE001
        app.logger.exception("[%s] batch %s: unexpected failure", LABEL, batch.id)
        batch.error_message = f"Unexpected failure: {exc}"
        _finish(ctx, RUN_FAILED)
        return

    _finish(ctx, RUN_COMPLETED_WITH_ERRORS if batch.step_log_lines else RUN_COMPLETED)


def _finish(ctx, status):
    ctx.row.status = status
    ctx.row.finished_at = datetime.utcnow()
    commit_with_retry(ctx.app)
    ctx.app.logger.info("[%s] batch %s: %s", LABEL, ctx.row.id, status)


# --- steps -----------------------------------------------------------------

def _step_reachable(ctx, contacts):
    """Partition the selected contacts by whether they have an email.
    Nothing is looked up here - imported contacts always arrive with one;
    anyone without one just can't be drafted."""
    reachable = [c for c in contacts if c.email and not c.is_bounced]
    missing = [c for c in contacts if not c.email]
    bounced = [c for c in contacts if c.email and c.is_bounced]
    if bounced:
        ctx.note(f"Last email bounced for {', '.join(c.display_name for c in bounced)} - not drafted")
    if missing:
        ctx.note(f"No email on file for {', '.join(c.display_name for c in missing)} - not drafted")
    ctx.row.emails_found = len(reachable)
    commit_with_retry(ctx.app)
    return reachable


def _step_fetch_opening(ctx, company, opening):
    """Imported openings arrive as a bare link; read the posting so the
    tailor and drafter have something real to work from."""
    if opening is None or not opening.needs_fetch:
        return
    try:
        details = opening_fetch.fetch_opening(opening.url)
    except Exception as exc:  # noqa: BLE001
        ctx.note(f"Couldn't read the posting at {opening.url} ({exc}); tailoring to the title only")
        return
    if not details.found:
        ctx.note(f"The link {opening.url} doesn't look like a live posting - drafting as general interest in that role")
        return
    if details.title:
        opening.title = details.title[:500]
    if details.location and not opening.location:
        opening.location = details.location
    if details.description:
        opening.description_snippet = details.description
    if not opening.source_board or opening.source_board == "Company site":
        opening.source_board = ats_name(opening.url)
    commit_with_retry(ctx.app)


def _step_resume(ctx, company, opening, profile):
    """Pick and prepare the one resume the whole batch attaches. Returns the
    content that was rendered, for the per-message snapshot.

    batch.resume_choice (the dropdown) decides: a library resume is attached
    byte for byte; "auto" matches the role title against the library;
    "tailor" (or no choice, unless skip_tailoring) AI-tailors the profile;
    "none" attaches nothing."""
    batch = ctx.row
    if batch.resume_choice == resume_library.NONE:
        batch.resume_variant = "none"
        batch.resume_file_path = None
        batch.resume_snapshot_json = None
        commit_with_retry(ctx.app)
        return None
    content = profile.to_dict()
    variant = "default"
    title = opening.title if opening else None
    choice = batch.resume_choice
    entry = None
    if choice and choice != resume_library.TAILOR:
        entry = resume_library.pick(choice, title)
        if entry is None:
            ctx.note(f"\"{choice}\" isn't in your resume library any more - attaching your default resume")
    wants_tailoring = opening is not None and choice in (None, resume_library.TAILOR)
    if choice == resume_library.TAILOR and opening is None:
        ctx.note("No posting to tailor to - attaching a resume from your library instead")
        entry = resume_library.pick(resume_library.AUTO)
    if opening is not None and batch.skip_tailoring and choice is None:
        ctx.note("Skipping resume tailoring - sending the default resume as-is")
        wants_tailoring = False
    if wants_tailoring:
        try:
            tailored = resume_tailor.tailor_resume(content, _opening_dict(opening))
            content = resume_tailor.apply_tailoring(content, tailored)
            variant = "tailored"
        except Exception as exc:  # noqa: BLE001
            ctx.note(f"Resume tailoring failed ({exc}); using the default resume")
            entry = resume_library.pick(resume_library.AUTO, title)

    # If tailoring can't produce one page, fall back to the library resume
    # that best fits this role rather than a generic default.
    fallback = resume_library.pick(resume_library.AUTO, title)
    fallback_path = fallback.path if fallback else resume_library.default_path()
    out_path = os.path.join(
        config.RESUMES_DIR, str(company.id), f"batch-{batch.id}", naming.resume_filename(profile.full_name, company.name)
    )
    try:
        if variant == "default":
            # No AI touched the resume. Attach a real file byte for byte -
            # never a re-render of ResumeProfile, which is a lossy,
            # format-drifting reconstruction of it - and never run the
            # shortening loop, which is an AI rewrite.
            source = entry.path if entry else resume_library.default_path()
            if source:
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                shutil.copyfile(source, out_path)
                if entry:
                    variant = "library"
                    batch.resume_name = entry.label
            else:
                ctx.note("No resume in your library (Settings) - rendering from your profile instead")
                _, pages = resume_render.render_resume_pdf(content, out_path)
                if pages > resume_render.MAX_PAGES:
                    ctx.note(f"Default resume is {pages} pages - attached as-is since tailoring/shortening is skipped")
        else:
            # Hard check lives in resume_render.fit_to_one_page(): a
            # tailored resume that's still over one page after several
            # rewrite passes is rejected outright, not sent as-is. content
            # comes back None when it fell back to the fallback file instead.
            content, pages, notes = resume_render.fit_to_one_page(
                content, out_path, _opening_dict(opening), fallback_path
            )
            for note in notes:
                ctx.note(note)
            if content is None:
                variant = "library" if fallback else "default"
                batch.resume_name = fallback.label if fallback else None
                content = profile.to_dict()
        batch.resume_file_path = out_path
    except Exception as exc:  # noqa: BLE001
        ctx.note(f"Resume PDF rendering failed ({exc}); drafts have no attachment")
        batch.resume_file_path = None
    batch.resume_variant = variant
    batch.resume_snapshot_json = json.dumps(content)
    commit_with_retry(ctx.app)
    return content


def _step_draft(ctx, company, opening, profile):
    batch = ctx.row
    try:
        draft = drafting.draft_role_email(
            profile.to_dict(), {"name": company.name, "domain": company.domain}, _opening_dict(opening),
            tone=batch.tone, use_generic_persuasion=batch.skip_persuasion,
            with_resume=batch.resume_choice != resume_library.NONE,
        )
    except Exception as exc:  # noqa: BLE001
        batch.error_message = f"Drafting failed: {exc}"
        return False
    batch.subject = draft["subject"][:500]
    if batch.skip_persuasion and (batch.body_override or "").strip():
        batch.body_template = batch.body_override.strip()
        ctx.note("Using your edited email body instead of the auto-drafted one")
    else:
        batch.body_template = draft["body_template"]
    commit_with_retry(ctx.app)
    return True


def _step_instantiate(ctx, contacts, opening, snapshot, profile):
    """Create the per-recipient draft, and best-effort push a matching copy
    into the user's real Gmail Drafts folder. A Gmail failure (not
    connected, scope not granted, API hiccup) never loses the in-app draft -
    it's noted and the draft stays usable and sendable from here regardless."""
    batch = ctx.row
    created = 0
    snapshot_json = json.dumps(snapshot) if snapshot else None
    gmail_ready = gmail_client.is_connected()
    attachment_name = naming.resume_filename(profile.full_name) if batch.resume_file_path else None

    for contact in contacts:
        body_text = drafting.instantiate(batch.body_template, contact.first_name)
        message = EmailMessage(
            contact_id=contact.id,
            search_run_id=batch.search_run_id or contact.first_surfaced_run_id,
            job_opening_id=opening.id if opening else None,
            draft_batch_id=batch.id,
            subject=batch.subject,
            body_text=body_text,
            resume_variant=batch.resume_variant,
            resume_file_path=batch.resume_file_path,
            resume_snapshot_json=snapshot_json,
        )
        db.session.add(message)
        created += 1
        commit_with_retry(ctx.app)

        if gmail_ready and contact.email:
            try:
                draft_id, gmail_msg_id, thread_id = gmail_client.create_draft(
                    to_email=contact.email,
                    subject=message.subject,
                    body_text=message.body_text,
                    to_name=contact.display_name if contact.display_name != "Unknown" else None,
                    from_name=profile.full_name or None,
                    attachment_path=batch.resume_file_path,
                    attachment_filename=attachment_name,
                )
                message.gmail_draft_id = draft_id
                message.gmail_message_id = gmail_msg_id
                message.gmail_thread_id = thread_id
                commit_with_retry(ctx.app)
            except Exception as exc:  # noqa: BLE001 - the in-app draft is still complete and sendable
                ctx.note(f"Couldn't save a Gmail draft for {contact.display_name} ({exc}) - it's still in this app's Drafts")

    batch.drafts_created = created
    commit_with_retry(ctx.app)
