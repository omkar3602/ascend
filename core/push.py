"""Web Push for the whole suite: one subscription per device, and any app can
send to every device (AutoApply's run summaries and daily reminder,
LeadPursuit's follow-up reminder). Moved here from AutoApply in Phase 1b so
apps can share it without importing each other.

VAPID (RFC 8292) is how this server proves to Apple/Google/Mozilla's push
services that a push comes from the server the browser subscribed with - no
push-service account needed, just a keypair. The private key is the file at
app.config["VAPID_PRIVATE_KEY_FILE"] (AutoApply's instance/vapid_private.pem,
set in app.py), generated on first use. It must never change: every existing
subscription is tied to it.

Subscriptions stay in jobs.db, in the push_subscriptions table AutoApply
created, until Phase 3 moves shared tables to Postgres.
"""
import json
import logging
import os
from datetime import datetime

from cryptography.hazmat.primitives import serialization
from flask import Blueprint, current_app, jsonify, request
from py_vapid import Vapid
from py_vapid.utils import b64urlencode
from pywebpush import WebPushException, webpush

from core.db import db

log = logging.getLogger(__name__)

# Contact the push services can show if they ever need to reach the sender.
VAPID_CLAIMS = {"sub": os.environ.get("VAPID_CONTACT_EMAIL", "mailto:auto-apply@localhost")}


class PushSubscription(db.Model):
    """One row per browser/device reminders are on for (a reinstall or a
    second device adds another row; endpoint is unique per subscription, so
    re-subscribing the same one updates it in place)."""

    __tablename__ = "push_subscriptions"
    __bind_key__ = "autoapply"  # jobs.db, where the table has always been

    id = db.Column(db.Integer, primary_key=True)
    endpoint = db.Column(db.Text, unique=True, nullable=False)
    p256dh = db.Column(db.Text, nullable=False)
    auth = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


_vapid = {}


def _get_vapid():
    path = current_app.config["VAPID_PRIVATE_KEY_FILE"]
    if path not in _vapid:
        # Vapid.from_file generates and saves a fresh keypair the first time
        # the file doesn't exist yet - nothing to set up by hand.
        _vapid[path] = Vapid.from_file(private_key_file=path)
    return _vapid[path]


def vapid_public_key_b64url():
    """The raw uncompressed EC point, base64url-encoded - the format
    PushManager.subscribe()'s applicationServerKey wants."""
    raw = _get_vapid().public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64urlencode(raw)


def send_to_all(title, body, url="/"):
    """Best-effort push to every stored subscription. Prunes subscriptions the
    push service reports gone (404/410: app removed, subscription expired).
    Returns (sent, failed, pruned)."""
    vapid = _get_vapid()
    payload = json.dumps({"title": title, "body": body, "url": url})
    sent, failed, pruned = 0, 0, 0

    for sub in PushSubscription.query.all():
        subscription_info = {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}
        try:
            webpush(subscription_info=subscription_info, data=payload, vapid_private_key=vapid,
                    vapid_claims=dict(VAPID_CLAIMS), ttl=3600)
            sent += 1
        except WebPushException as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status in (404, 410):
                db.session.delete(sub)
                pruned += 1
            else:
                failed += 1
                detail = exc.response.text if exc.response is not None else None
                log.warning("[push id=%s] failed (status=%s): %s - %s", sub.id, status, exc, detail)
        except Exception as exc:
            # A DNS/connection failure for one endpoint raises outside
            # WebPushException; never let it stop the rest of the batch.
            failed += 1
            log.warning("[push id=%s] failed: %r", sub.id, exc)

    if pruned:
        db.session.commit()
    return sent, failed, pruned


# --- the endpoints core/static/push.js calls -------------------------------

bp = Blueprint("push", __name__, url_prefix="/push")


@bp.get("/vapid-public-key")
def vapid_public_key():
    return jsonify({"key": vapid_public_key_b64url()})


@bp.post("/subscribe")
def subscribe():
    body = request.get_json(silent=True) or {}
    endpoint = body.get("endpoint")
    keys = body.get("keys") or {}
    p256dh, auth = keys.get("p256dh"), keys.get("auth")
    if not endpoint or not p256dh or not auth:
        return jsonify({"error": "incomplete subscription"}), 400
    sub = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if sub is None:
        sub = PushSubscription(endpoint=endpoint)
        db.session.add(sub)
    sub.p256dh = p256dh
    sub.auth = auth
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/unsubscribe")
def unsubscribe():
    body = request.get_json(silent=True) or {}
    endpoint = body.get("endpoint")
    if endpoint:
        PushSubscription.query.filter_by(endpoint=endpoint).delete()
        db.session.commit()
    return jsonify({"ok": True})


def init_app(app):
    app.register_blueprint(bp)
