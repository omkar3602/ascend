"""The Chrome extension's side of DreamList (build plan Red 1c, #39).

    POST /dreamlist/clip           the page you're on, or the popup's form
    POST /dreamlist/clip/undo      remove the card a click just made
    POST /dreamlist/clip/target    put its company on the target list

JSON, and only from an extension: a website's script can send a request here,
but not with an extension's origin, so no page you visit can add cards.
"""
from datetime import datetime
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, jsonify, request, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer

from apps.dreamlist import board, discover, imports, page_reader
from apps.dreamlist.models import OPENING_KEPT, OPENING_PENDING, STAGE_LABELS, DiscoveredOpening
from core.db import db
from core.models import CHANNEL_MANUAL, Application

bp = Blueprint("dreamlist_clip", __name__, url_prefix="/dreamlist/clip")

MAX_BYTES = 8 * 1024 * 1024
UNDO_FOR_S = 15 * 60


@bp.before_request
def only_the_extension():
    request.max_content_length = MAX_BYTES
    if not request.headers.get("Origin", "").startswith("chrome-extension://") or not request.is_json:
        abort(403)


def _signer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="dreamlist-clip")


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _card_json(card):
    stage = board.stage_of(card.status)
    return {"id": card.id, "title": card.posting.title, "company": card.posting.company_name, "stage": STAGE_LABELS[stage],
            "url": url_for("dreamlist.card", card_id=card.id), "description": len(card.posting.description or "")}


@bp.route("", methods=["POST"])
def clip():
    data = _body()
    page = {k: v if isinstance(v, str) else "" for k, v in data.items()}
    for name in ("headings", "ld"):
        page[name] = [x for x in data[name] if isinstance(x, str)] if isinstance(data.get(name), list) else []
    try:
        parts = urlsplit(page.get("url") or "")
    except ValueError:
        parts = None
    if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
        return jsonify({"status": "form", "why": ["Chrome doesn't let an extension read this page."], "opening": {"url": ""}})
    opening = page_reader.typed(page) if data.get("typed") else page_reader.read(page)
    if not opening.sure:
        return jsonify({"status": "form", "why": opening.why_not, "opening": {
            "url": opening.url, "company": opening.company, "title": opening.title, "location": opening.location, "description": opening.description}})

    # Waiting in Discover (#112): a click is its Keep, so it doesn't stay there too.
    waiting = discover.listed(opening.url)
    if waiting is not None:
        opening.location, opening.posted_at = opening.location or waiting.location or "", opening.posted_at or waiting.posted_at
    had = board.find_posting(opening.url)
    blank = [n for n in ("location", "description", "posted_at") if had is not None and not getattr(had, n)]
    card, created = board.add_opening(opening.company, opening.title, opening.url, opening.location, opening.description, opening.posted_at)
    db.session.flush()
    was = None
    if waiting is not None and waiting.status != OPENING_KEPT:
        was = [waiting.id, waiting.status]
        waiting.status, waiting.decided_at, waiting.application_id = OPENING_KEPT, datetime.utcnow(), card.id
    elif waiting is not None:
        waiting.application_id = card.id
    db.session.commit()
    text = card.posting.description or ""
    company = card.posting.company
    return jsonify({
        "status": "saved" if created else "already",
        "card": _card_json(card),
        "filled": [n for n in blank if getattr(card.posting, n)] if not created else [],
        "description": {"length": len(text), "start": " ".join(text.split())[:140], "source": opening.source if created or "description" in blank else ""},
        "off_target": bool(company) and not company.is_target,
        "undo": _signer().dumps([card.id, was]) if created else None,
    })


@bp.route("/undo", methods=["POST"])
def undo():
    """Only the card that click made, and only while nothing has been done with it."""
    try:
        card_id, was = _signer().loads(str(_body().get("undo") or ""), max_age=UNDO_FOR_S)
    except (BadSignature, TypeError, ValueError):
        return jsonify({"ok": False, "message": "Too late to undo. Remove it on its card."}), 400
    card = db.session.get(Application, card_id)
    if card is None:
        return jsonify({"ok": True})
    if card.channel != CHANNEL_MANUAL or card.status != "saved" or len(card.activities) > 1 or board.resumes(card):
        return jsonify({"ok": False, "message": "The card has changed since. Remove it on its card."}), 409
    board.delete(card)
    if was:      # back to where it was in Discover
        opening = db.session.get(DiscoveredOpening, was[0])
        if opening is not None and opening.application_id in (None, card_id):
            opening.status, opening.application_id = was[1], None
            if was[1] == OPENING_PENDING:
                opening.decided_at = None
    db.session.commit()
    return jsonify({"ok": True})


@bp.route("/target", methods=["POST"])
def target():
    """"Add to target companies" for the company of a card on the board."""
    card = db.session.get(Application, _body().get("card") if isinstance(_body().get("card"), int) else 0)
    if card is None or card.channel != CHANNEL_MANUAL or not card.posting.company_name:
        return jsonify({"ok": False, "message": "That card is gone."}), 404
    company = imports.add_target(card.posting.company_name)
    db.session.commit()
    return jsonify({"ok": True, "company": company.name})
