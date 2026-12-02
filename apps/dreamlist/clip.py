"""The Chrome extension's side of DreamList (build plan Red 1c, #39).

    POST /dreamlist/clip/read      the page you're on: what's on it. Saves nothing.
    POST /dreamlist/clip/save      the popup's form, when you press Save
    POST /dreamlist/clip/undo      remove the card a Save just made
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
    return {"id": card.id, "title": card.posting.title, "company": card.posting.company_label, "stage": STAGE_LABELS[stage],
            "url": url_for("dreamlist.card", card_id=card.id), "description": len(card.posting.description or "")}


def _is_link(url):
    try:
        parts = urlsplit(url or "")
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def _card_for(url):
    posting = board.find_posting(url)
    return Application.query.filter_by(posting_id=posting.id, channel=CHANNEL_MANUAL).first() if posting is not None else None


@bp.route("/read", methods=["POST"])
def read():
    """What the popup's form starts with. Nothing is saved, whatever the page is."""
    data = _body()
    page = {k: v if isinstance(v, str) else "" for k, v in data.items()}
    for name in ("headings", "ld"):
        page[name] = [x for x in data[name] if isinstance(x, str)] if isinstance(data.get(name), list) else []
    if not _is_link(page.get("url")):
        return jsonify({"why": ["Chrome doesn't let an extension read this page."], "opening": {"url": ""}, "source": "", "card": None, "waiting": False})
    opening = page_reader.read(page)
    card = _card_for(opening.url)
    waiting = discover.listed(opening.url)
    # Already on the board: what its card says, with its blanks filled in from the page.
    has = card.posting if card is not None else None
    if has is not None and has.description:
        opening.source = ""
    posted_at = (has and has.posted_at) or opening.posted_at or (waiting and waiting.posted_at)
    return jsonify({
        "why": opening.why_not if card is None else [],
        "opening": {
            "company": (has and has.company_label) or opening.company,
            "title": (has and has.title) or opening.title,
            "location": (has and has.location) or opening.location or (waiting and waiting.location) or "",
            "posted_at": posted_at.strftime("%Y-%m-%d") if posted_at else "",
            "url": (has and has.url) or opening.url,
            "description": (has and has.description) or opening.description,
        },
        "source": opening.source,
        "card": _card_json(card) if card is not None else None,
        "waiting": card is None and waiting is not None and waiting.status == OPENING_PENDING,
    })


@bp.route("/save", methods=["POST"])
def save():
    """The form as you left it: a new card, or your changes to the one it was opened on ("card")."""
    data = _body()
    form = {k: v for k, v in data.items() if isinstance(v, str)}
    if not _is_link(form.get("url")):
        return jsonify({"ok": False, "message": "It needs a link, starting with https://."}), 400
    opening = page_reader.typed(form)
    if not opening.sure:
        return jsonify({"ok": False, "message": " ".join(opening.why_not)}), 400
    if data.get("card") is not None:
        return _save_changes(data["card"], opening)

    # Waiting in Discover (#112): saving is its Keep, so it doesn't stay there too.
    waiting = discover.listed(opening.url)
    had = board.find_posting(opening.url)
    blank = [n for n in ("location", "description", "posted_at") if had is not None and not getattr(had, n)]
    card, created = board.add_opening(opening.company, opening.title, opening.url, opening.location, opening.description, opening.posted_at)
    if created and had is not None:      # a posting whose card was removed: as you typed it now
        board.edit(card.posting, opening)
    db.session.flush()
    was = None
    if waiting is not None and waiting.status != OPENING_KEPT:
        was = [waiting.id, waiting.status]
        waiting.status, waiting.decided_at, waiting.application_id = OPENING_KEPT, datetime.utcnow(), card.id
    elif waiting is not None:
        waiting.application_id = card.id
    db.session.commit()
    return _saved(card, "saved" if created else "already", filled=[n for n in blank if getattr(card.posting, n)] if not created else [],
                  undo=_signer().dumps([card.id, was]) if created else None)


def _save_changes(card_id, opening):
    card = db.session.get(Application, card_id) if isinstance(card_id, int) else None
    if card is None or card.channel != CHANNEL_MANUAL:
        return jsonify({"ok": False, "message": "That card is gone. Open this again to add it."}), 404
    other = _card_for(opening.url)
    if other is not None and other.id != card.id:
        return jsonify({"ok": False, "message": "Another card already has that link."}), 409
    changed = board.edit(card.posting, opening)
    db.session.commit()
    return _saved(card, "changed", filled=changed)


def _saved(card, status, filled=(), undo=None):
    company = card.posting.company
    return jsonify({"status": status, "card": _card_json(card), "filled": list(filled), "off_target": bool(company) and not company.is_target, "undo": undo})


@bp.route("/undo", methods=["POST"])
def undo():
    """Only the card that Save made, and only while nothing has been done with it."""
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
    if card is None or card.channel != CHANNEL_MANUAL or not card.posting.company_label:
        return jsonify({"ok": False, "message": "That card is gone."}), 404
    company = imports.add_target(card.posting.company_label)
    db.session.commit()
    return jsonify({"ok": True, "company": company.name})
