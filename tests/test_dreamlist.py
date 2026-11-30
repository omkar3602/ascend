"""DreamList's board (build plan red 2), with the apps it links to (suite-level, so it may use them all). Done when: a target-company opening
goes from Saved to Applied with its tailored resume attached, and its card
links to that company's contacts in LeadPursuit."""
from datetime import datetime, timedelta

import pytest

from app import create_app
from apps.autoapply.models import Job
from apps.dreamlist import board, today
from apps.dreamlist.models import ApplicationActivity
from apps.leadpursuit.models import Contact, SearchRun
from core import companies
from core.db import db
from core.models import Application, JobPosting, ResumeVersion
from tests.dbutil import fresh_url

JD = "Senior Software Engineer, Bot Detection. Build the systems that keep bots out. " * 3


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def _add(client, **form):
    data = {"company": "Hugging Face", "title": "Senior SWE, Bot Detection", "url": "https://apply.workable.com/huggingface/j/1",
            "location": "Remote", "description": JD, **form}
    return client.post("/dreamlist/openings", data=data)


def _card():
    return Application.query.filter_by(channel="manual").one()


def _lead_at(company_name, name="Denis Yarats"):
    company = companies.get_or_create(company_name)
    company.on_leads_board = True
    run = SearchRun(company_id=company.id, kind="manual", query_text="added by hand", status="completed")
    db.session.add(run)
    db.session.flush()
    contact = Contact(company_id=company.id, first_surfaced_run_id=run.id, dedupe_key=f"name:{name.lower()}",
                      full_name=name, title="Co-Founder and CTO")
    db.session.add(contact)
    db.session.commit()
    return contact


def test_an_opening_becomes_a_card_under_saved(client):
    resp = _add(client)
    assert resp.status_code == 302
    card = _card()
    assert card.status == "saved" and card.posting.source == "dreamlist" and card.posting.description == JD.strip()
    assert card.posting.company.normalized_name == "hugging face" and not card.posting.company.on_leads_board
    assert [a.text for a in card.activities] == ["Saved"]
    _add(client)   # the same link again is the same card
    assert Application.query.count() == 1 and JobPosting.query.count() == 1
    page = client.get("/dreamlist/").get_data(as_text=True)
    assert "Hugging Face" in page and '<span class="kanban-count">1</span>' in page and "Tailor resume" in page


def test_an_opening_needs_a_company_a_role_and_a_real_link(client):
    _add(client, company="")
    _add(client, url="not a link")
    assert Application.query.count() == 0


def test_saved_to_applied_with_the_tailored_resume_and_the_companys_contacts(client, app, monkeypatch):
    """The done-when, end to end."""
    from types import SimpleNamespace

    from apps.tailorkit.services import library
    monkeypatch.setattr(library, "current", lambda: SimpleNamespace(label="Software Engineer"))   # a base resume
    monkeypatch.setattr(library, "project_names", lambda base: None)
    contact = _lead_at("Hugging Face")
    _add(client)
    card = _card()

    # 1. Tailor resume: the card stays under To apply (#98) and TailorKit opens with the job filled in.
    resp = client.post(f"/dreamlist/cards/{card.id}/tailor")
    assert resp.headers["Location"] == f"/tailorkit/resume/?posting={card.posting_id}"
    assert _card().status == "saved"
    form = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert f'name="posting_id" value="{card.posting_id}"' in form and "Build the systems that keep bots out." in form
    # TailorKit's run for that posting (made by TailorKit's worker in the service).
    db.session.add(ResumeVersion(run_id="20261127-090000-abcd", posting_id=card.posting_id, company_id=card.posting.company_id,
                                 company_name="Hugging Face", role="Senior SWE, Bot Detection", status="done"))
    db.session.commit()
    assert "Resume ready" in client.get("/dreamlist/").get_data(as_text=True)

    # 2. I applied: Applied, dated, with that resume attached.
    client.post(f"/dreamlist/cards/{card.id}/applied")
    card = _card()
    assert card.status == "applied" and card.applied_at is not None
    assert card.resume_version.run_id == "20261127-090000-abcd"
    assert "To apply → Applied (tailored resume attached)" in [a.text for a in card.activities]

    # 3. The card links to the company's contacts in LeadPursuit, and you can mark the referral.
    page = client.get(f"/dreamlist/cards/{card.id}").get_data(as_text=True)
    assert f'href="/leadpursuit/companies/{card.posting.company_id}?back=' in page
    assert f'href="/leadpursuit/{contact.id}?back=' in page and "Denis Yarats" in page
    assert 'href="/tailorkit/resume/jobs/20261127-090000-abcd?back=' in page and "sent with the application" in page
    client.post(f"/dreamlist/cards/{card.id}/referral", data={"contact_id": contact.id})
    assert _card().referral_name == "Denis Yarats"
    client.post(f"/dreamlist/cards/{card.id}/referral", data={"contact_id": 999})   # not a lead there: cleared
    assert _card().referral_name is None

    # And LeadPursuit's company page lists it as sent by you, linked to the card.
    company_page = client.get(f"/leadpursuit/companies/{card.posting.company_id}").get_data(as_text=True)
    applications = company_page.split('id="applications"')[1].split("</section>")[0]
    assert "DreamList" in applications and f'href="/dreamlist/cards/{card.id}?back=' in applications


def test_tailorkit_ties_the_run_to_the_posting(client, app, monkeypatch):
    from apps.tailorkit.services import jobs, library, llm
    _add(client)
    card = _card()
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    monkeypatch.setattr(library, "current", lambda: object())
    monkeypatch.setattr(library, "project_names", lambda base: None)
    made = []
    monkeypatch.setattr(jobs, "create", lambda *a, **kw: made.append(kw) or "20261127-100000-beef")
    client.post("/tailorkit/resume/jobs", data={"job_description": JD, "posting_id": card.posting_id})
    client.post("/tailorkit/resume/jobs", data={"job_description": JD, "posting_id": 99999})
    assert [m["posting_id"] for m in made] == [card.posting_id, None]


def test_every_move_is_logged_and_the_board_takes_drags(client):
    _add(client)
    card_id = _card().id
    for stage in ("applied", "interviewing", "offer"):
        resp = client.post(f"/dreamlist/cards/{card_id}/stage", data={"stage": stage}, headers={"X-Requested-With": "fetch"})
        assert resp.get_json() == {"ok": True, "stage": stage}
    assert client.post(f"/dreamlist/cards/{card_id}/stage", data={"stage": "hired"}, headers={"X-Requested-With": "fetch"}).status_code == 400
    texts = [a.text for a in ApplicationActivity.query.order_by(ApplicationActivity.id)]
    assert texts == ["Saved", "To apply → Applied", "Applied → Interviewing", "Interviewing → Offer"]
    assert _card().applied_at is not None   # dated even when dragged straight to Applied


def test_a_nudge_after_fourteen_quiet_days(client, app):
    _add(client)
    card = _card()
    board.move(card, "applied")
    db.session.commit()
    assert not board.nudge_due(card)
    card.status_changed_at = datetime.utcnow() - timedelta(days=15)
    db.session.commit()
    assert board.nudge_due(card)
    with app.test_request_context():
        assert today.summary() == {"built": True, "to_review": 0, "discover_url": "/dreamlist/discover", "to_apply": 0,
                                   "applied": 1, "nudges": 1, "url": "/dreamlist/"}
    assert "worth a nudge" in client.get(f"/dreamlist/cards/{card.id}").get_data(as_text=True)


def test_autoapply_never_sees_dreamlists_cards(client):
    _add(client)
    assert Job.query.count() == 0


def test_notes_and_removing_a_card(client):
    _add(client)
    card_id = _card().id
    client.post(f"/dreamlist/cards/{card_id}/note", data={"text": "Recruiter call Friday"})
    assert "Recruiter call Friday" in client.get(f"/dreamlist/cards/{card_id}").get_data(as_text=True)
    client.post(f"/dreamlist/cards/{card_id}/delete")
    assert Application.query.count() == 0 and JobPosting.query.count() == 0 and ApplicationActivity.query.count() == 0
    assert client.get(f"/dreamlist/cards/{card_id}").status_code == 404


def test_removing_a_companys_last_card_leaves_no_company_behind(client):
    """#117: DreamList's columns hold openings only, so nothing of the company stays in To apply."""
    _add(client)
    client.post(f"/dreamlist/cards/{_card().id}/delete")
    client.get("/dreamlist/")                                        # shows the "Removed" message once
    assert "Hugging Face" not in client.get("/dreamlist/").get_data(as_text=True)


def test_five_stages_everywhere(client):
    """#98: five stages in the database, the columns and the dropdowns. The two folded ones can't be chosen, and
    read as what they became on a database that migration 0007 hasn't reached yet."""
    from apps.dreamlist.models import STAGES
    keys = ["saved", "applied", "interviewing", "offer", "closed"]
    assert [k for k, _, _ in STAGES] == keys and [label for _, label, _ in STAGES] == ["To apply", "Applied", "Interviewing", "Offer", "Closed"]
    _add(client)
    card = _card()
    for stage in keys[1:] + keys[:1]:
        client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": stage})
        html = client.get(f"/dreamlist/?stage={stage}").get_data(as_text=True)
        column = html[html.index(f'id="col-{stage}"'):].split("</section>")[0]
        assert f'data-card-id="{card.id}"' in column and f'<option value="{stage}" selected>' in column, stage
        assert html.count('class="kanban-col ') == 5 and html.count("<option ") == 5
        assert f'data-current="col-{stage}"' in html                                    # the phone starts at that column
    for old, now in (("tailoring", "saved"), ("assessment", "interviewing")):
        assert client.post(f"/dreamlist/cards/{card.id}/stage", data={"stage": old}).status_code == 400
        _card().status = old                                                             # not migrated yet
        db.session.commit()
        html = client.get("/dreamlist/").get_data(as_text=True)
        assert f'data-card-id="{card.id}"' in html[html.index(f'id="col-{now}"'):].split("</section>")[0]
        page = client.get(f"/dreamlist/cards/{card.id}").get_data(as_text=True)
        assert f'<option value="{now}" selected>' in page and page.count("<option value=") >= 5
    _card().status = "tailoring"
    db.session.commit()
    with client.application.test_request_context("/"):
        assert today.summary()["to_apply"] == 1                                          # Today still counts it
    assert board.stage_of("nonsense") == "saved"


def test_the_board_is_leadpursuits(client):
    """#98: the same markup, stylesheet and drag script, so the two boards can't drift apart."""
    _add(client)
    html = client.get("/dreamlist/").get_data(as_text=True)
    leads = client.get("/leadpursuit").get_data(as_text=True)
    for shared in ("/core/static/kanban.css", "/core/static/kanban.js", 'id="board-live"', 'class="tab-header board-header"', 'class="kanban-jump"', 'class="add-menu"'):
        assert shared in html and shared in leads, shared
    assert html[html.index("data-drag-handle"):].split("</button>")[0].count("<circle ") == 6   # the six dots
    for piece in ("kcard kcard-movable", "kcard-name kcard-person", "kcard-org", "kcard-meta", "data-card-stage", "Not interested - remove"):
        assert piece in html, piece
    assert "draggable=" not in html and "dl-card\"" not in html                          # the old drag is gone
    css = client.get("/core/static/kanban.css").get_data(as_text=True)
    assert ".kcard-handle {" in css and ".kcard-handle {" not in client.get("/leadpursuit/static/css/style.css").get_data(as_text=True)


def test_the_navbar_and_the_target_list_note(client):
    """#98: the suite's navbar with two tabs; the target-list note is on the Target companies page only."""
    note = "AutoApply skips every company on your target list, so everything in Applications was sent by you."
    for path, active in (("/dreamlist/", "Applications"), ("/dreamlist/targets", "Applications"), ("/dreamlist/discover", "Discover")):
        html = client.get(path).get_data(as_text=True)
        tabs = html[html.index('<nav class="tabs">'):].split("</nav>")[0]
        assert tabs.count("<a ") == 2 and f'active" href="{"/dreamlist/discover" if active == "Discover" else "/dreamlist/"}">{active}<' in tabs, path
    html = client.get("/dreamlist/").get_data(as_text=True)
    assert note not in html and "dl-info" not in html and "dl-banner" not in html
    head = html[html.index('class="tab-header board-header"'):]
    assert head.index("Target companies") < head.index("Add an opening")
    assert note in client.get("/dreamlist/targets").get_data(as_text=True)


def test_the_board_has_no_scrollbar_and_its_columns_share_the_width(client):
    css = client.get("/core/static/kanban.css").get_data(as_text=True)
    board_css = css[css.index(".kanban {"):css.index("}", css.index(".kanban {"))]
    assert "overflow-x: auto" in board_css and "minmax(180px, 1fr)" in board_css
    own = client.get("/dreamlist/static/dreamlist.css").get_data(as_text=True)
    assert ".kanban, .kanban-cards { scrollbar-width: none; }" in own and ".kanban::-webkit-scrollbar" in own


def test_closed_is_folded_up_until_opened_on_both_boards(client):
    """#118: folded under its header by default, as wide as the other columns (the styles hide its cards until <html> has show-closed), one button, only on Closed."""
    for path, app_key in (("/dreamlist/", "dreamlist"), ("/leadpursuit", "leadpursuit")):
        html = client.get(path).get_data(as_text=True)
        assert html.count("data-toggle-closed") == 1
        closed = html[html.index('id="col-closed"'):]
        assert "data-toggle-closed" in closed[:closed.index("</header>")] and 'aria-controls="cards-closed"' in closed and 'id="cards-closed"' in closed
        assert html.index(f"ascend-closed-{app_key}") < html.index('id="board-live"')   # known before the board draws
    fragment = client.get("/leadpursuit/board-fragment").get_data(as_text=True)        # a live refresh keeps it
    assert "data-toggle-closed" in fragment
    css = client.get("/core/static/kanban.css").get_data(as_text=True)
    assert "html:not(.show-closed) .col-closed .kanban-cards { display: none; }" in css
    assert "grid-template-columns" not in css[css.index(".kanban {"):css.index(".kanban-col {")] and "--open-cols" not in css
