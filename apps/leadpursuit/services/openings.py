"""A lead's openings, and where each one stands in DreamList (#131).

An opening belongs to its company. DreamList keeps its own copy of one you add,
so deleting the lead or the company here never removes the application."""
from apps.leadpursuit.models import LEAD_SOURCES, JobOpening
from core.models import CHANNEL_AUTO, SENT_STATUSES, Application
from core.web import ask


def for_board(company_ids):
    """{company id: its openings that came with leads, newest first, each role once}."""
    found, seen = {}, set()
    rows = JobOpening.query.filter(JobOpening.company_id.in_(list(company_ids)), JobOpening.source.in_(LEAD_SOURCES))
    for o in rows.order_by(JobOpening.created_at.desc(), JobOpening.id.desc()):
        key = (o.company_id, (o.title or "").strip().lower(), (o.url or "").strip().lower())
        if key not in seen:
            seen.add(key)
            found.setdefault(o.company_id, []).append(o)
    return found


def states(openings):
    """{opening id: {card: {url, stage}} | {sent: "Applied"} | {}}: its DreamList card, what AutoApply did
    with it, or free to add. Empty when DreamList isn't there."""
    openings = list(openings)
    find = ask("dreamlist_cards", {o.company_id for o in openings}, default=None)
    if find is None:
        return {}
    sent = {a.posting_id: a.status_label for a in Application.query.filter(
        Application.channel == CHANNEL_AUTO, Application.status.in_(SENT_STATUSES),
        Application.posting_id.in_([o.id for o in openings]))}
    out = {}
    for o in openings:
        card = find(o.company_id, o.title, o.url)
        out[o.id] = {"card": card} if card else ({"sent": sent[o.id]} if o.id in sent else {})
    return out


def add(opening):
    """Put it in DreamList under To apply. Returns ({url, stage}, created), or None without DreamList."""
    return ask("add_to_dreamlist", opening.company, opening.title, opening.url or "", opening.location or "",
               opening.description or "", opening.posted_at)
