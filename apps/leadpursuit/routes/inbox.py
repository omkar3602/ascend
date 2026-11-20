"""The inbox: folders, message list, reading pane, edit/send/discard."""
import logging
import os
from datetime import datetime
from email.utils import parseaddr

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from sqlalchemy import func

from automation import gmail_poller
from db import db
from models import (
    MSG_DRAFT,
    MSG_FAILED,
    MSG_SENDING,
    MSG_SENT,
    Company,
    Contact,
    EmailMessage,
    ResumeProfile,
    ThreadMessage,
)
from services import gmail_client, naming
from services.gmail_client import GmailNotConnected

inbox_bp = Blueprint("inbox", __name__, url_prefix="/inbox")
log = logging.getLogger(__name__)

FOLDERS = [
    ("drafts", "Drafts"),
    ("sent", "Sent"),
    ("replies", "Replies"),
    ("failed", "Failed"),
    ("all", "All"),
]
FOLDER_KEYS = {key for key, _ in FOLDERS}


def _wants_json():
    return request.headers.get("X-Requested-With") == "fetch" or request.accept_mimetypes.best == "application/json"


def _folder_query(folder, company_id=None, batch_id=None):
    query = EmailMessage.query.join(Contact)
    if company_id:
        query = query.filter(Contact.company_id == company_id)
    if batch_id:
        query = query.filter(EmailMessage.draft_batch_id == batch_id)
    if folder == "drafts":
        query = query.filter(EmailMessage.status == MSG_DRAFT).order_by(EmailMessage.created_at.desc())
    elif folder == "sent":
        query = query.filter(EmailMessage.status == MSG_SENT).order_by(EmailMessage.sent_at.desc())
    elif folder == "failed":
        query = query.filter(EmailMessage.status.in_((MSG_FAILED, MSG_SENDING))).order_by(EmailMessage.updated_at.desc())
    elif folder == "replies":
        replied = (
            db.session.query(ThreadMessage.email_message_id)
            .filter(ThreadMessage.direction == "inbound", ThreadMessage.delivery_notice.is_(None))
            .distinct()
        )
        query = query.filter(EmailMessage.id.in_(replied)).order_by(EmailMessage.updated_at.desc())
    else:
        query = query.order_by(EmailMessage.updated_at.desc())
    return query


def _folder_counts(company_id=None, batch_id=None):
    return {key: _folder_query(key, company_id, batch_id).count() for key, _ in FOLDERS}


def _folder_for(message):
    if message.status == MSG_DRAFT:
        return "drafts"
    if message.status == MSG_SENT:
        return "replies" if message.has_replies else "sent"
    return "failed"


def _render_inbox(folder, selected=None, company_id=None, batch_id=None):
    messages = _folder_query(folder, company_id, batch_id).all()
    companies = Company.query.order_by(Company.name.asc()).all()
    return render_template(
        "inbox/inbox.html",
        folders=FOLDERS,
        folder=folder,
        counts=_folder_counts(company_id, batch_id),
        messages=messages,
        selected=selected,
        companies=companies,
        company_id=company_id,
        batch_id=batch_id,
        gmail_connected=gmail_client.is_connected(),
        poller=gmail_poller.get_status(),
    )


@inbox_bp.route("/live-status")
def live_status():
    """Polled every few seconds so the inbox notices new drafts (a batch
    finishing) and new replies (the Gmail poller landing something) without
    a manual reload. Cheap by design: one aggregate query, no row bodies."""
    company_id = request.args.get("company", type=int)
    folder = request.args.get("folder", "drafts")
    if folder not in FOLDER_KEYS:
        folder = "drafts"
    base = EmailMessage.query.join(Contact)
    if company_id:
        base = base.filter(Contact.company_id == company_id)
    latest_msg = base.with_entities(func.max(EmailMessage.updated_at)).scalar()
    latest_reply = db.session.query(func.max(ThreadMessage.synced_at)).scalar()
    total = base.count()
    signature = f"{total}:{latest_msg.isoformat() if latest_msg else ''}:{latest_reply.isoformat() if latest_reply else ''}"
    return jsonify({"signature": signature, "counts": _folder_counts(company_id, None), "folder": folder})


@inbox_bp.route("/list")
def list_fragment():
    """The message-list HTML for the current folder/company/batch filter,
    for the live-inbox poller to swap in without touching the reading pane."""
    folder = request.args.get("folder", "drafts")
    if folder not in FOLDER_KEYS:
        folder = "drafts"
    company_id = request.args.get("company", type=int)
    batch_id = request.args.get("batch", type=int)
    selected_id = request.args.get("selected", type=int)
    selected = db.session.get(EmailMessage, selected_id) if selected_id else None
    messages = _folder_query(folder, company_id, batch_id).all()
    return render_template(
        "inbox/_message_list.html", messages=messages, folder=folder, selected=selected, company_id=company_id
    )


@inbox_bp.route("")
def inbox():
    folder = request.args.get("folder", "drafts")
    if folder not in FOLDER_KEYS:
        folder = "drafts"
    company_id = request.args.get("company", type=int)
    batch_id = request.args.get("batch", type=int)
    selected_id = request.args.get("selected", type=int)
    selected = db.session.get(EmailMessage, selected_id) if selected_id else None
    return _render_inbox(folder, selected, company_id, batch_id)


@inbox_bp.route("/<int:message_id>")
def show(message_id):
    message = db.session.get(EmailMessage, message_id) or abort(404)
    folder = request.args.get("folder") or _folder_for(message)
    if folder not in FOLDER_KEYS:
        folder = _folder_for(message)
    return _render_inbox(folder, message, request.args.get("company", type=int), request.args.get("batch", type=int))


@inbox_bp.route("/<int:message_id>/pane")
def pane(message_id):
    message = db.session.get(EmailMessage, message_id) or abort(404)
    return render_template(
        "inbox/_reading_pane.html", message=message, gmail_connected=gmail_client.is_connected()
    )


@inbox_bp.route("/<int:message_id>/edit", methods=["POST"])
def edit(message_id):
    message = db.session.get(EmailMessage, message_id) or abort(404)
    if not message.is_editable:
        if _wants_json():
            return jsonify({"ok": False, "error": "Only drafts can be edited."}), 409
        flash("Only drafts can be edited.", "error")
        return redirect(url_for("inbox.show", message_id=message.id))
    subject = (request.form.get("subject") or "").strip()
    body = (request.form.get("body_text") or "").strip()
    if not subject or not body:
        if _wants_json():
            return jsonify({"ok": False, "error": "Subject and body are both required."}), 400
        flash("Subject and body are both required.", "error")
        return redirect(url_for("inbox.show", message_id=message.id))
    message.subject = subject[:500]
    message.body_text = body
    if message.status == MSG_FAILED:
        message.status = MSG_DRAFT
        message.status_message = None
    db.session.commit()

    gmail_warning = None
    if message.gmail_draft_id and gmail_client.is_connected():
        try:
            _sync_gmail_draft(message)
            db.session.commit()
        except Exception as exc:  # noqa: BLE001 - the in-app edit is already saved regardless
            gmail_warning = f"Saved here, but couldn't update the Gmail draft: {exc}"

    if _wants_json():
        return jsonify({"ok": True, "warning": gmail_warning})
    flash(gmail_warning or "Draft saved.", "error" if gmail_warning else "info")
    return redirect(url_for("inbox.show", message_id=message.id))


def _sync_gmail_draft(message):
    """Overwrite the Gmail draft's content to match this row exactly. Called
    before every send too, so what actually goes out is never stale even if
    an earlier edit's sync attempt failed."""
    contact = message.contact
    profile = ResumeProfile.get_or_create()
    attachment = message.resume_file_path if message.resume_file_path and os.path.exists(message.resume_file_path) else None
    attachment_name = naming.resume_filename(profile.full_name) if attachment else None
    gmail_msg_id, thread_id = gmail_client.update_draft(
        message.gmail_draft_id,
        to_email=contact.email,
        subject=message.subject,
        body_text=message.body_text,
        to_name=contact.display_name if contact.display_name != "Unknown" else None,
        from_name=profile.full_name or None,
        attachment_path=attachment,
        attachment_filename=attachment_name,
    )
    message.gmail_message_id = gmail_msg_id
    message.gmail_thread_id = thread_id


@inbox_bp.route("/<int:message_id>/send", methods=["POST"])
def send(message_id):
    message = db.session.get(EmailMessage, message_id) or abort(404)
    if message.status not in (MSG_DRAFT, MSG_FAILED):
        return _send_result(message, False, "This message was already sent.", 409)
    contact = message.contact
    if not contact.email:
        return _send_result(message, False, "This contact has no email address.", 400)
    if not gmail_client.is_connected():
        return _send_result(message, False, "Gmail isn't connected - connect it from Settings.", 400)

    profile = ResumeProfile.get_or_create()
    attachment = message.resume_file_path if message.resume_file_path and os.path.exists(message.resume_file_path) else None
    attachment_name = None
    if attachment:
        base = (profile.full_name or "Resume").strip().replace("/", "-")
        attachment_name = f"{base} - Resume.pdf"

    message.status = MSG_SENDING
    message.status_message = None
    db.session.commit()
    try:
        if message.gmail_draft_id:
            # Push the exact current content before sending, in case the
            # last edit's sync attempt failed - what's sent must match what's
            # on screen, not whatever Gmail's copy last happened to be.
            try:
                _sync_gmail_draft(message)
                db.session.commit()
                gmail_id, thread_id = gmail_client.send_draft(message.gmail_draft_id)
            except Exception:  # noqa: BLE001 - the draft may have been deleted/edited out from under us in real Gmail
                gmail_id, thread_id = gmail_client.send_email(
                    to_email=contact.email, subject=message.subject, body_text=message.body_text,
                    to_name=contact.display_name if contact.display_name != "Unknown" else None,
                    from_name=profile.full_name or None,
                    attachment_path=attachment, attachment_filename=attachment_name,
                )
        else:
            gmail_id, thread_id = gmail_client.send_email(
                to_email=contact.email, subject=message.subject, body_text=message.body_text,
                to_name=contact.display_name if contact.display_name != "Unknown" else None,
                from_name=profile.full_name or None,
                attachment_path=attachment, attachment_filename=attachment_name,
            )
    except (GmailNotConnected, Exception) as exc:  # noqa: BLE001 - surface any send failure on the row
        db.session.rollback()
        message = db.session.get(EmailMessage, message_id)
        message.status = MSG_FAILED
        message.status_message = f"Send failed: {exc}"
        db.session.commit()
        return _send_result(message, False, message.status_message, 502)

    message.status = MSG_SENT
    message.gmail_message_id = gmail_id
    message.gmail_thread_id = thread_id
    message.gmail_draft_id = None  # the draft is consumed by sending; nothing left to sync/delete
    message.sent_at = datetime.utcnow()
    db.session.commit()
    _pull_thread(message)
    return _send_result(message, True, "Sent.", 200)


def _pull_thread(message):
    """Best-effort: pull what we just sent into the thread view right away so
    it doesn't wait for the poller's next pass."""
    try:
        gmail_poller._sync_thread(None, message, gmail_client.get_profile_email())
        db.session.commit()
    except Exception:  # noqa: BLE001
        db.session.rollback()


@inbox_bp.route("/<int:message_id>/reply", methods=["POST"])
def reply(message_id):
    """Answer a recruiter's reply from the app, in the same Gmail thread. Goes
    to whoever wrote last (it may be a colleague of the person you emailed)."""
    message = db.session.get(EmailMessage, message_id) or abort(404)
    body = (request.form.get("body_text") or "").strip()
    latest = message.latest_reply
    if message.status != MSG_SENT or not message.gmail_thread_id or latest is None:
        return _send_result(message, False, "There's no reply to answer on this thread.", 409)
    if not body:
        return _send_result(message, False, "Write something before sending.", 400)
    if not gmail_client.is_connected():
        return _send_result(message, False, "Gmail isn't connected - connect it from Settings.", 400)
    to_name, to_email = parseaddr(latest.from_address or "")
    to_email = to_email or message.contact.email
    profile = ResumeProfile.get_or_create()
    try:
        gmail_client.send_reply(
            message.gmail_thread_id, to_email=to_email, subject=latest.subject or message.subject,
            body_text=body, to_name=to_name or None, from_name=profile.full_name or None,
        )
    except Exception as exc:  # noqa: BLE001 - surface any send failure to the user
        return _send_result(message, False, f"Reply failed: {exc}", 502)
    _pull_thread(message)
    return _send_result(message, True, "Reply sent.", 200)


def _send_result(message, ok, text, code):
    if _wants_json():
        return jsonify({"ok": ok, "status": message.status, "message": text}), code
    flash(text, "info" if ok else "error")
    return redirect(url_for("inbox.show", message_id=message.id))


@inbox_bp.route("/<int:message_id>/discard", methods=["POST"])
def discard(message_id):
    message = db.session.get(EmailMessage, message_id) or abort(404)
    if not message.is_editable:
        if _wants_json():
            return jsonify({"ok": False, "error": "Sent messages can't be discarded."}), 409
        flash("Sent messages can't be discarded.", "error")
        return redirect(url_for("inbox.show", message_id=message.id))
    if message.gmail_draft_id and gmail_client.is_connected():
        try:
            gmail_client.delete_draft(message.gmail_draft_id)
        except Exception as exc:  # noqa: BLE001 - the in-app discard proceeds regardless
            log.warning("couldn't delete Gmail draft %s: %s", message.gmail_draft_id, exc)
    folder = _folder_for(message)
    db.session.delete(message)
    db.session.commit()
    if _wants_json():
        return jsonify({"ok": True})
    flash("Draft discarded.", "info")
    return redirect(url_for("inbox.inbox", folder=folder))


@inbox_bp.route("/<int:message_id>/thread-status")
def thread_status(message_id):
    message = db.session.get(EmailMessage, message_id) or abort(404)
    return jsonify(
        {
            "status": message.status,
            "message_count": len(message.thread_messages),
            "reply_count": message.reply_count,
        }
    )


@inbox_bp.route("/<int:message_id>/resume.pdf")
def resume_pdf(message_id):
    message = db.session.get(EmailMessage, message_id) or abort(404)
    path = message.resume_file_path
    if not path or not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype="application/pdf", download_name=os.path.basename(path))


@inbox_bp.route("/check-replies", methods=["POST"])
def check_replies():
    from flask import current_app

    if not gmail_client.is_connected():
        return jsonify({"ok": False, "error": "Gmail isn't connected."}), 400
    try:
        new_count = gmail_poller.poll_once(current_app._get_current_object())
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, "new_replies": new_count})
