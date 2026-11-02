"""Pull replies to sent outreach back into the app.

A fixed-interval daemon thread (replies are irregular, so there's no "next
fire time" to compute). For every thread the app has sent into, fetch it and
insert any Gmail message we haven't stored yet - keyed on gmail_message_id,
which the ThreadMessage table makes unique, so a repeat poll can't
double-insert and a delete-then-reply can't be missed the way a
message-count comparison would.
"""
import logging
import threading
import time
from datetime import datetime

from db import db
from models import MSG_SENT, EmailMessage, ThreadMessage
from services import bounce, gmail_client

log = logging.getLogger(__name__)

POLL_INTERVAL_S = 120
_started = False
_status = {"last_polled_at": None, "last_error": None, "new_replies_last_poll": 0}
_poll_lock = threading.Lock()


def start_gmail_poller(app):
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, args=(app,), daemon=True, name="gmail-poller").start()
    app.logger.info("[gmail poller] started (every %ss)", POLL_INTERVAL_S)


def get_status():
    return dict(_status)


def _loop(app):
    while True:
        try:
            with app.app_context():
                if gmail_client.is_connected():
                    poll_once(app)
        except Exception:  # noqa: BLE001 - this thread must never die
            app.logger.exception("[gmail poller] loop error - backing off")
        time.sleep(POLL_INTERVAL_S)


def poll_once(app):
    """Also called by the inbox's "check for replies" button. Returns the
    number of newly stored inbound messages."""
    if not _poll_lock.acquire(blocking=False):
        return 0
    try:
        return _poll(app)
    finally:
        _poll_lock.release()


def _poll(app):
    new_inbound = 0
    try:
        my_email = gmail_client.get_profile_email()
    except Exception as exc:  # noqa: BLE001
        _status["last_error"] = f"couldn't read Gmail profile: {exc}"
        raise

    sent = (
        EmailMessage.query.filter(EmailMessage.status == MSG_SENT, EmailMessage.gmail_thread_id.isnot(None))
        .order_by(EmailMessage.sent_at.desc())
        .all()
    )
    for message in sent:
        try:
            new_inbound += _sync_thread(app, message, my_email)
            db.session.commit()
        except Exception as exc:  # noqa: BLE001 - one thread's failure shouldn't stop the rest
            db.session.rollback()
            app.logger.warning("[gmail poller] thread %s failed: %s", message.gmail_thread_id, exc)
            _status["last_error"] = str(exc)
    _status["last_polled_at"] = datetime.utcnow()
    _status["new_replies_last_poll"] = new_inbound
    if new_inbound:
        app.logger.info("[gmail poller] stored %s new reply message(s)", new_inbound)
    return new_inbound


def _sync_thread(app, message, my_email):
    thread = gmail_client.get_thread(message.gmail_thread_id)
    known = {tm.gmail_message_id for tm in message.thread_messages}
    new_inbound = 0
    for raw in thread.get("messages") or []:
        if raw.get("id") in known:
            continue
        if ThreadMessage.query.filter_by(gmail_message_id=raw.get("id")).first() is not None:
            known.add(raw.get("id"))
            continue
        parsed = gmail_client.parse_message(raw)
        direction = "outbound" if parsed["from_address"] == my_email else "inbound"
        notice = None
        if direction == "inbound":
            notice = bounce.classify(parsed["from_address"], parsed["subject"], parsed["body_text"])
        db.session.add(
            ThreadMessage(
                email_message_id=message.id,
                gmail_message_id=parsed["gmail_message_id"],
                gmail_thread_id=parsed["gmail_thread_id"],
                direction=direction,
                delivery_notice=notice,
                from_address=parsed["from_display"] or parsed["from_address"],
                to_address=parsed["to_address"],
                subject=parsed["subject"],
                snippet=parsed["snippet"],
                body_text=parsed["body_text"],
                body_html=parsed["body_html"],
                internal_date=parsed["internal_date"],
            )
        )
        known.add(raw.get("id"))
        if direction == "inbound" and not notice:
            new_inbound += 1
    return new_inbound
