"""The LeadPursuit extension's side (#167): connection requests you send on LinkedIn.

    POST /leadpursuit/clip/connection   one request: {profile_url, name, headline, company, add_new, sent_at}
    POST /leadpursuit/clip/ping         is Ascend there (the popup's status line)

JSON, and only from an extension: a website's script can send a request here, but not with an
extension's origin, so no page you visit can add or move leads. The note sent with a request is
never part of it.
"""
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, jsonify, request, url_for

from apps.leadpursuit.models import STAGE_LABELS
from apps.leadpursuit.services import connections

clip_bp = Blueprint("leadpursuit_clip", __name__, url_prefix="/clip")

MAX_BYTES = 64 * 1024
OLDEST = timedelta(days=30)                     # a request held this long while Ascend was off is still dated when sent


@clip_bp.before_request
def only_the_extension():
    request.max_content_length = MAX_BYTES
    if not request.headers.get("Origin", "").startswith("chrome-extension://") or not request.is_json:
        abort(403)


def _sent_at(raw):
    """When the extension saw it sent (naive UTC); now if missing, odd, in the future or too old."""
    now = datetime.utcnow()
    try:
        when = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return now
    if when.tzinfo is not None:
        when = when.astimezone(timezone.utc).replace(tzinfo=None)
    return when if now - OLDEST <= when <= now else now


@clip_bp.route("/ping", methods=["POST"])
def ping():
    return jsonify({"ok": True})


@clip_bp.route("/connection", methods=["POST"])
def connection():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    text = lambda key: data.get(key) if isinstance(data.get(key), str) else ""  # noqa: E731
    result = connections.record(text("profile_url"), text("name"), text("headline"), text("company"),
                                add_new=data.get("add_new") is True, when=_sent_at(data.get("sent_at")))
    lead = None
    if result.contact is not None:
        c = result.contact
        lead = {"id": c.id, "name": c.display_name, "company": c.company.name, "stage": STAGE_LABELS.get(c.stage, c.stage),
                "url": url_for("leads.lead", contact_id=c.id)}
    return jsonify({"status": result.status, "message": result.message, "lead": lead}), (400 if result.status == "invalid" else 200)
